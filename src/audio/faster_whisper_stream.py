"""Faster-Whisper streaming wrapper with cross-turn context retention.

Architecture note (audio.architecture.md §STT):
  - Maintains a rolling prompt buffer (≤ MAX_PROMPT_TOKENS tokens) across turns
    to preserve entity references and reduce onset errors between utterances.
  - PCM frames are *accumulated* during speech and *transcribed* as a batch
    on TURN_ENDED to maximise Whisper accuracy while keeping per-frame overhead
    near zero.
  - Transcription runs in a thread-pool executor so the asyncio event loop is
    never blocked.
"""

import asyncio
import logging
from typing import AsyncGenerator, List, Optional

import numpy as np

logger = logging.getLogger(__name__)

# Lazy import so tests that don't install faster-whisper still run.
_WhisperModel = None


def _get_whisper_model_class():
    global _WhisperModel
    if _WhisperModel is None:
        try:
            from faster_whisper import WhisperModel  # type: ignore
            _WhisperModel = WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed. Run: pip install faster-whisper"
            ) from exc
    return _WhisperModel


import re

# Patterns identifying persistent business entities that should survive buffer trimming
_ENTITY_PATTERNS = re.compile(
    r"\b(ORD-\d+|CUST-\d+|TKT-\d+|[A-Z]{2,}-\d+|\$\d+(\.\d{2})?|\b\d{5,}\b|[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)\b",
    re.I,
)


class FasterWhisperStreamer:
    """Stateful ASR wrapper around faster-whisper with cross-turn prompt buffer.

    Typical call sequence per conversational turn:
        1. ``accumulate(frame)``  — called for every SPEECH_DETECTED frame
        2. ``transcribe_buffer()``  — called once on TURN_ENDED; yields text
        3. State is reset automatically after transcription.
    """

    def __init__(
        self,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        sample_rate: int = 16000,
        max_prompt_tokens: int = 200,
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.sample_rate = sample_rate
        self.max_prompt_tokens = max_prompt_tokens

        self._model = None                      # lazy-loaded on first transcription
        self._frame_buffer: bytearray = bytearray()
        self._prompt_history: List[str] = []   # rolling cross-turn context

    # ── Model lifecycle ────────────────────────────────────────────────────

    def _load_model(self):
        """Load (or return cached) WhisperModel."""
        if self._model is None:
            WhisperModel = _get_whisper_model_class()
            logger.info(
                "Loading faster-whisper model '%s' on %s (%s) …",
                self.model_size, self.device, self.compute_type,
            )
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
            logger.info("faster-whisper model loaded.")
        return self._model

    # ── Frame accumulation ─────────────────────────────────────────────────

    def accumulate(self, frame: bytes) -> None:
        """Append a raw 16-bit PCM frame to the turn buffer."""
        self._frame_buffer.extend(frame)

    def reset_buffer(self) -> None:
        """Discard the current turn's PCM buffer (called after transcription)."""
        self._frame_buffer = bytearray()

    @property
    def buffered_ms(self) -> float:
        """Duration of buffered audio in milliseconds."""
        # 16-bit PCM → 2 bytes per sample
        samples = len(self._frame_buffer) // 2
        return (samples / self.sample_rate) * 1000.0

    # ── Audio conversion ───────────────────────────────────────────────────

    def _pcm_to_float32(self, pcm_bytes: bytes) -> np.ndarray:
        """Convert raw signed 16-bit little-endian PCM to float32 [-1, 1]."""
        audio = np.frombuffer(pcm_bytes, dtype=np.int16)
        return audio.astype(np.float32) / 32768.0

    # ── Rolling prompt buffer with entity prioritization ───────────────────

    @staticmethod
    def _contains_entity(text: str) -> bool:
        """Check if an utterance contains key business identifiers."""
        return bool(_ENTITY_PATTERNS.search(text))

    def _build_initial_prompt(self) -> Optional[str]:
        """Return the rolling cross-turn context string, or None if empty."""
        if not self._prompt_history:
            return None
        return " ".join(self._prompt_history)

    def _update_prompt(self, text: str) -> None:
        """Append new transcript to the prompt buffer; trim to token budget.

        Uses entity-prioritized retention: non-entity turns are evicted first,
        ensuring key entity identifiers (order numbers, account IDs) survive
        budget trimming.
        """
        if not text.strip():
            return
        self._prompt_history.append(text.strip())
        # Rough heuristic: 1 token ≈ 4 characters
        budget_chars = self.max_prompt_tokens * 4

        while (
            len(self._prompt_history) > 1
            and sum(len(p) for p in self._prompt_history) > budget_chars
        ):
            # Try to evict the oldest turn that does NOT contain an entity first
            evicted = False
            for idx in range(len(self._prompt_history) - 1):  # preserve most recent
                if not self._contains_entity(self._prompt_history[idx]):
                    self._prompt_history.pop(idx)
                    evicted = True
                    break

            # If all older turns contain entities, evict oldest
            if not evicted:
                self._prompt_history.pop(0)

    # ── Transcription ──────────────────────────────────────────────────────

    async def transcribe_buffer(self) -> AsyncGenerator[str, None]:
        """Transcribe the accumulated PCM buffer and yield text segments.

        Runs the Whisper model in a thread-pool executor to keep the event
        loop responsive. Resets the frame buffer after transcription.

        Yields:
            Transcribed text segments (one per Whisper segment).
        """
        if self.buffered_ms < 100:
            # Too short — likely a click or silence artifact; skip.
            self.reset_buffer()
            return

        model = self._load_model()
        audio_f32 = self._pcm_to_float32(bytes(self._frame_buffer))
        initial_prompt = self._build_initial_prompt()
        loop = asyncio.get_event_loop()

        try:
            segments, _info = await loop.run_in_executor(
                None,
                lambda: model.transcribe(
                    audio_f32,
                    beam_size=5,
                    language="en",
                    initial_prompt=initial_prompt,
                    word_timestamps=False,
                    vad_filter=False,   # VAD handled by VADProcessor upstream
                ),
            )

            full_turn_text = ""
            for segment in segments:
                text = segment.text.strip()
                if text:
                    full_turn_text += text + " "
                    yield text

            self._update_prompt(full_turn_text)

        except Exception as exc:
            logger.error("Transcription error: %s", exc)
            yield f"[transcription error: {exc}]"

        finally:
            self.reset_buffer()

    # ── Legacy per-frame interface (kept for backward compatibility) ────────

    async def consume(self, frame: bytes) -> AsyncGenerator[str, None]:
        """Accumulate a frame but do NOT transcribe immediately.

        Transcription fires on TURN_ENDED via ``transcribe_buffer()``.
        This stub signature is preserved so existing orchestrator code
        calling ``consume()`` does not break during the transition.
        """
        self.accumulate(frame)
        # Make this a proper async generator without yielding anything.
        return
        yield  # pragma: no cover — makes the function an async generator
