"""Streaming orchestrator — ties VAD, ASR, and latency instrumentation together.

Pipeline per frame:
    PCM frame → VADProcessor → [SPEECH_DETECTED] → FasterWhisperStreamer.accumulate()
                             → [TURN_ENDED]       → FasterWhisperStreamer.transcribe_buffer()
                             → [BARGE_IN]         → interrupt TTS + accumulate

Latency tracking:
    - ``speech_start_ts``  records the monotonic time of the first SPEECH_DETECTED frame.
    - On TURN_ENDED the orchestrator records ``asr_done_ts`` after transcription completes.
    - These timestamps are surfaced in the result dict so the API layer can log
      p50 / p95 distributions per call (Phase 4 harness will aggregate them).
"""

import asyncio
import logging
import time
from collections import deque
from typing import AsyncGenerator, Callable, Any, Deque, Optional

from src.audio.vad import VADProcessor, VADState
from src.audio.faster_whisper_stream import FasterWhisperStreamer
from src.audio.filler_generator import FillerGenerator

logger = logging.getLogger(__name__)


class LatencyTracker:
    """Rolling p50 / p95 latency tracker (audio-in → first transcript byte)."""

    def __init__(self, window: int = 100) -> None:
        self._samples: Deque[float] = deque(maxlen=window)

    def record(self, latency_ms: float) -> None:
        self._samples.append(latency_ms)

    def percentile(self, p: float) -> Optional[float]:
        """Return the p-th percentile (0–100) from the rolling window."""
        if not self._samples:
            return None
        sorted_vals = sorted(self._samples)
        idx = int(len(sorted_vals) * p / 100)
        return sorted_vals[min(idx, len(sorted_vals) - 1)]

    @property
    def p50(self) -> Optional[float]:
        return self.percentile(50)

    @property
    def p95(self) -> Optional[float]:
        return self.percentile(95)

    def stats(self) -> dict:
        return {
            "samples": len(self._samples),
            "p50_ms": round(self.p50, 2) if self.p50 is not None else None,
            "p95_ms": round(self.p95, 2) if self.p95 is not None else None,
        }


class StreamingOrchestrator:
    """Orchestrates real-time audio ingestion, VAD, ASR transcription, and filler masking.

    Args:
        audio_source: Async callable that yields raw 16-bit PCM frames (30ms).
        on_transcript: Optional callback invoked with the final turn transcript.
        whisper_model: faster-whisper model size (``"base"``, ``"small"``, …).
        enable_filler: Whether to dispatch Speaker-Thinker filler acknowledgment on turn end.
        filler_generator: Optional custom FillerGenerator instance.
    """

    def __init__(
        self,
        audio_source: Callable[[], AsyncGenerator[bytes, None]],
        on_transcript: Optional[Callable[[str], Any]] = None,
        whisper_model: str = "base",
        enable_filler: bool = False,
        filler_generator: Optional[FillerGenerator] = None,
    ) -> None:
        self.audio_source = audio_source
        self.on_transcript = on_transcript
        self.vad = VADProcessor()
        self.transcriber = FasterWhisperStreamer(model_size=whisper_model)
        self.latency = LatencyTracker()
        self.enable_filler = enable_filler
        self.filler_generator = filler_generator or FillerGenerator()
        self._running = False
        self._speech_start_ts: Optional[float] = None

    # ── Core processing loop ───────────────────────────────────────────────

    async def _process(self) -> AsyncGenerator[dict, None]:
        """Yield result dicts for every VAD frame transition and transcription."""
        async for frame in self.audio_source():
            state, metadata = self.vad.process_frame(frame)
            result: dict = {"vad_state": state, "metadata": metadata}

            if state == VADState.SPEECH_DETECTED:
                # Record speech onset time for latency measurement
                if self._speech_start_ts is None:
                    self._speech_start_ts = time.monotonic()
                self.transcriber.accumulate(frame)

            elif state == VADState.BARGE_IN:
                # Caller interrupted agent — accumulate and mark barge-in
                if self._speech_start_ts is None:
                    self._speech_start_ts = time.monotonic()
                self.transcriber.accumulate(frame)
                result["barge_in"] = True

            elif state == VADState.TURN_ENDED:
                endpoint_ts = time.monotonic()
                if self.enable_filler:
                    filler_text, filler_dur, filler_cat = self.filler_generator.select_filler()
                    result["filler_event"] = {
                        "text": filler_text,
                        "duration_ms": filler_dur,
                        "category": filler_cat,
                        "dispatch_latency_ms": round((time.monotonic() - endpoint_ts) * 1000, 2),
                    }
                    yield dict(result)

                # Transcribe the accumulated turn audio
                speech_start = self._speech_start_ts
                asr_start = time.monotonic()
                full_transcript = ""

                async for segment_text in self.transcriber.transcribe_buffer():
                    if not full_transcript:
                        # Record latency to *first* transcript byte
                        first_byte_ms = (time.monotonic() - asr_start) * 1000
                        result["asr_first_byte_ms"] = round(first_byte_ms, 2)

                    full_transcript += segment_text + " "
                    result["partial_transcript"] = segment_text.strip()

                    if self.on_transcript:
                        self.on_transcript(segment_text.strip())

                    yield dict(result)   # yield intermediate partial results

                # Record end-to-end latency (speech onset → transcript done)
                if speech_start is not None:
                    e2e_ms = (time.monotonic() - speech_start) * 1000
                    self.latency.record(e2e_ms)
                    result["e2e_latency_ms"] = round(e2e_ms, 2)

                if full_transcript.strip():
                    result["final_transcript"] = full_transcript.strip()

                result["latency_stats"] = self.latency.stats()
                self._speech_start_ts = None   # reset for next turn

            yield result

    # ── Lifecycle ──────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Run the orchestrator loop until ``stop()`` is called."""
        if self._running:
            return
        self._running = True
        try:
            async for _ in self._process():
                if not self._running:
                    break
        finally:
            self._running = False

    def stop(self) -> None:
        """Signal the orchestrator to stop after the current frame."""
        self._running = False

    # ── Test helpers ───────────────────────────────────────────────────────

    @staticmethod
    async def dummy_audio_source() -> AsyncGenerator[bytes, None]:
        """Yield silent PCM frames — used for unit tests and WebSocket smoke tests."""
        for _ in range(10):
            await asyncio.sleep(0.03)
            yield b"\x00" * (16000 // 2 * 30 // 1000 * 2)  # 30ms @ 16kHz 16-bit
