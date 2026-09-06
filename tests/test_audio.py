"""Phase 2 tests: VAD state machine, FasterWhisperStreamer, LatencyTracker."""

import asyncio
import unittest
import math


class TestVADStateMachine(unittest.TestCase):
    """Unit tests for VADProcessor state transitions."""

    def setUp(self):
        from src.audio.vad import VADProcessor, VADState
        self.VADState = VADState
        self.vad = VADProcessor(
            sample_rate=16000,
            frame_duration_ms=30,
            silence_threshold_ms=90,   # 3 frames of silence to end turn
            min_speech_duration_ms=30, # 1 frame of speech to detect onset
        )

    def _make_silent_frame(self) -> bytes:
        """30ms of silence at 16kHz, 16-bit."""
        return b"\x00" * (16000 * 30 // 1000 * 2)

    def _make_speech_frame(self, amplitude: float = 0.3) -> bytes:
        """30ms of a 440Hz sine wave at given amplitude."""
        import struct
        n_samples = 16000 * 30 // 1000
        samples = [
            int(amplitude * 32767 * math.sin(2 * math.pi * 440 * i / 16000))
            for i in range(n_samples)
        ]
        return struct.pack(f"<{n_samples}h", *samples)

    def test_initial_state_is_idle(self):
        frame = self._make_silent_frame()
        state, _ = self.vad.process_frame(frame)
        self.assertEqual(state, self.VADState.IDLE)

    def test_speech_onset_detected(self):
        """Single high-amplitude frame should trigger SPEECH_DETECTED."""
        frame = self._make_speech_frame(amplitude=0.5)
        state, metadata = self.vad.process_frame(frame)
        self.assertEqual(state, self.VADState.SPEECH_DETECTED)
        self.assertGreater(metadata["speech_prob"], 0.5)

    def test_turn_end_after_silence(self):
        """Speech followed by enough silence should reach TURN_ENDED."""
        # First: trigger speech onset
        for _ in range(3):
            self.vad.process_frame(self._make_speech_frame(amplitude=0.5))

        # Then: 3 silent frames (= 90ms, matching silence_threshold_ms)
        final_state = self.VADState.SPEECH_DETECTED
        for _ in range(3):
            final_state, _ = self.vad.process_frame(self._make_silent_frame())

        self.assertEqual(final_state, self.VADState.TURN_ENDED)

    def test_barge_in_when_agent_speaking(self):
        """Speech while agent is speaking should emit BARGE_IN."""
        self.vad.set_agent_speaking(True)
        for _ in range(5):
            state, metadata = self.vad.process_frame(
                self._make_speech_frame(amplitude=0.5)
            )
        self.assertEqual(state, self.VADState.BARGE_IN)
        self.assertTrue(metadata.get("barge_in", False))

    def test_reset_clears_state(self):
        """reset_turn() should return to IDLE."""
        self.vad.process_frame(self._make_speech_frame(amplitude=0.5))
        self.vad.reset_turn()
        state, _ = self.vad.process_frame(self._make_silent_frame())
        self.assertEqual(state, self.VADState.IDLE)

    def test_metadata_keys_present(self):
        """process_frame should always return required metadata keys."""
        _, metadata = self.vad.process_frame(self._make_silent_frame())
        required = {
            "speech_prob", "endpoint_confidence",
            "consecutive_speech_ms", "consecutive_silence_ms",
            "is_agent_speaking",
        }
        self.assertTrue(required.issubset(set(metadata.keys())))


class TestFasterWhisperStreamerBuffer(unittest.TestCase):
    """Tests for PCM accumulation and buffer management (no model load needed)."""

    def setUp(self):
        from src.audio.faster_whisper_stream import FasterWhisperStreamer
        self.streamer = FasterWhisperStreamer()

    def test_accumulate_grows_buffer(self):
        frame = b"\x00" * 960
        self.streamer.accumulate(frame)
        self.assertEqual(len(self.streamer._frame_buffer), 960)

    def test_reset_clears_buffer(self):
        self.streamer.accumulate(b"\x00" * 960)
        self.streamer.reset_buffer()
        self.assertEqual(len(self.streamer._frame_buffer), 0)

    def test_buffered_ms_calculation(self):
        # 16000 samples/s × 2 bytes/sample × 0.5s = 16000 bytes → 500ms
        self.streamer.accumulate(b"\x00" * 16000)
        self.assertAlmostEqual(self.streamer.buffered_ms, 500.0, delta=1.0)

    def test_prompt_buffer_builds_correctly(self):
        self.streamer._update_prompt("Hello I need help")
        self.streamer._update_prompt("My order number is ORD-123")
        prompt = self.streamer._build_initial_prompt()
        self.assertIn("ORD-123", prompt)

    def test_prompt_buffer_trimmed_within_budget(self):
        """Prompt buffer should stay within max_prompt_tokens × 4 chars."""
        for i in range(50):
            self.streamer._update_prompt(f"utterance number {i} " * 10)
        budget_chars = self.streamer.max_prompt_tokens * 4
        total_chars = sum(len(p) for p in self.streamer._prompt_history)
        self.assertLessEqual(total_chars, budget_chars)

    def test_entity_prioritization_survives_trimming(self):
        """Entity-bearing utterances (e.g. ORD-999) must be preserved over generic filler."""
        # Config small budget to force eviction
        self.streamer.max_prompt_tokens = 20  # ~80 chars

        # Turn 1: Contains entity ORD-9999
        self.streamer._update_prompt("My order is ORD-9999 please check it.")
        # Turn 2, 3, 4: Generic filler
        self.streamer._update_prompt("Okay sure thanks a lot.")
        self.streamer._update_prompt("Can you also tell me the status.")
        self.streamer._update_prompt("I have been waiting.")

        prompt = self.streamer._build_initial_prompt()
        # Even after multiple turns and buffer overflow, the entity ORD-9999 should survive
        self.assertIn("ORD-9999", prompt)


class TestLatencyTracker(unittest.TestCase):
    """Tests for rolling p50/p95 latency statistics."""

    def setUp(self):
        from src.audio.streaming_orchestrator import LatencyTracker
        self.tracker = LatencyTracker(window=10)

    def test_empty_tracker_returns_none(self):
        self.assertIsNone(self.tracker.p50)
        self.assertIsNone(self.tracker.p95)

    def test_p50_approximate(self):
        for ms in [100, 200, 300, 400, 500]:
            self.tracker.record(ms)
        # Median of [100,200,300,400,500] = 300
        self.assertAlmostEqual(self.tracker.p50, 300.0, delta=50.0)

    def test_p95_greater_than_p50(self):
        for ms in range(1, 101):
            self.tracker.record(float(ms))
        self.assertGreater(self.tracker.p95, self.tracker.p50)

    def test_window_evicts_old_samples(self):
        tracker = __import__(
            "src.audio.streaming_orchestrator",
            fromlist=["LatencyTracker"]
        ).LatencyTracker(window=3)
        for ms in [1000, 2000, 3000, 10]:  # 10 should evict 1000
            tracker.record(float(ms))
        self.assertEqual(len(tracker._samples), 3)
        self.assertNotIn(1000.0, tracker._samples)

    def test_stats_dict_structure(self):
        self.tracker.record(250.0)
        stats = self.tracker.stats()
        self.assertIn("samples", stats)
        self.assertIn("p50_ms", stats)
        self.assertIn("p95_ms", stats)
        self.assertEqual(stats["samples"], 1)


class TestStreamingOrchestratorDummySource(unittest.IsolatedAsyncioTestCase):
    """Integration smoke test — dummy audio source through the full orchestrator."""

    async def test_dummy_source_emits_results(self):
        from src.audio.streaming_orchestrator import StreamingOrchestrator
        orchestrator = StreamingOrchestrator(
            StreamingOrchestrator.dummy_audio_source
        )
        results = []
        async for result in orchestrator._process():
            results.append(result)

        self.assertGreater(len(results), 0)
        # Every result must have vad_state and metadata
        for r in results:
            self.assertIn("vad_state", r)
            self.assertIn("metadata", r)

    async def test_orchestrator_with_filler_enabled(self):
        from src.audio.streaming_orchestrator import StreamingOrchestrator
        from src.audio.vad import VADState
        import math, struct

        def make_speech_and_silence():
            frames = []
            # 3 speech frames
            n_samples = 16000 * 30 // 1000
            for _ in range(3):
                samples = [int(0.5 * 32767 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(n_samples)]
                frames.append(struct.pack(f"<{n_samples}h", *samples))
            # 4 silence frames to trigger TURN_ENDED (threshold is 3 frames / 90ms)
            for _ in range(4):
                frames.append(b"\x00" * (n_samples * 2))
            return frames

        async def speech_source():
            for f in make_speech_and_silence():
                yield f

        orchestrator = StreamingOrchestrator(
            speech_source,
            enable_filler=True,
        )
        # Fast silence threshold
        orchestrator.vad.silence_threshold_ms = 90

        filler_events = []
        async for res in orchestrator._process():
            if "filler_event" in res:
                filler_events.append(res["filler_event"])

        self.assertGreaterEqual(len(filler_events), 1)
        fe = filler_events[0]
        self.assertIn("text", fe)
        self.assertIn("duration_ms", fe)
        self.assertIn("category", fe)
        self.assertIn("dispatch_latency_ms", fe)
        self.assertLess(fe["dispatch_latency_ms"], 200.0)  # sub-200ms dispatch


if __name__ == "__main__":
    unittest.main()
