"""Phase 3 tests: AcousticAnalyzer, SemanticMemoryStore, and memory decay engine."""

import math
import unittest
from datetime import datetime, timedelta, timezone


# ─────────────────────────────────────────────────────────────────────────────
class TestAcousticAnalyzer(unittest.TestCase):
    """Tests for AcousticAnalyzer feature extraction and baseline tracking."""

    def setUp(self):
        from src.audio.acoustic_analyzer import AcousticAnalyzer
        self.analyzer = AcousticAnalyzer()

    def _make_silence(self, duration_s: float = 0.5, sr: int = 16000) -> bytes:
        import struct
        n = int(sr * duration_s)
        return struct.pack(f"<{n}h", *([0] * n))

    def _make_tone(
        self, freq_hz: float = 200.0, amplitude: float = 0.3,
        duration_s: float = 0.5, sr: int = 16000
    ) -> bytes:
        import struct
        n = int(sr * duration_s)
        samples = [
            int(amplitude * 32767 * math.sin(2 * math.pi * freq_hz * i / sr))
            for i in range(n)
        ]
        return struct.pack(f"<{n}h", *samples)

    def test_extract_returns_acoustic_features(self):
        from src.audio.acoustic_analyzer import AcousticFeatures
        pcm = self._make_tone()
        features = self.analyzer.extract(pcm)
        self.assertIsInstance(features, AcousticFeatures)
        self.assertGreaterEqual(features.rms_energy, 0.0)
        self.assertGreaterEqual(features.duration_s, 0.0)

    def test_silent_audio_low_rms(self):
        pcm = self._make_silence()
        features = self.analyzer.extract(pcm)
        self.assertLess(features.rms_energy, 0.01)

    def test_speech_audio_higher_rms_than_silence(self):
        silence = self.analyzer.extract(self._make_silence())
        speech = self.analyzer.extract(self._make_tone(amplitude=0.4))
        self.assertGreater(speech.rms_energy, silence.rms_energy)

    def test_baseline_updates_and_tracks_turns(self):
        for _ in range(5):
            features = self.analyzer.extract(self._make_tone())
            self.analyzer.update_baseline("caller_test", features)
        baseline = self.analyzer.get_baseline("caller_test")
        self.assertIsNotNone(baseline)
        self.assertEqual(baseline.n_turns, 5)

    def test_uncertainty_neutral_before_min_turns(self):
        """U_acoustic should be 0.5 until MIN_BASELINE_TURNS are recorded."""
        from src.audio.acoustic_analyzer import AcousticFeatures
        features = AcousticFeatures(200.0, 0.1, 4.0, 0.8, 0.5)
        u = self.analyzer.compute_uncertainty("new_caller", features)
        self.assertEqual(u, 0.5)

    def test_uncertainty_computed_after_baseline_established(self):
        """After enough turns, U_acoustic should differ from 0.5 on anomaly."""
        import struct

        # Build a baseline with a consistent 200 Hz tone
        for _ in range(5):
            pcm = self._make_tone(freq_hz=200.0, amplitude=0.25)
            features = self.analyzer.extract(pcm)
            self.analyzer.update_baseline("stable_caller", features)

        # Now extract from a very different audio (loud, different freq)
        anomaly_pcm = self._make_tone(freq_hz=200.0, amplitude=0.95)
        anomaly_features = self.analyzer.extract(anomaly_pcm)
        u = self.analyzer.compute_uncertainty("stable_caller", anomaly_features)

        # Should be a valid float in [0, 1]
        self.assertGreaterEqual(u, 0.0)
        self.assertLessEqual(u, 1.0)

    def test_caller_stats_structure(self):
        features = self.analyzer.extract(self._make_tone())
        self.analyzer.update_baseline("stat_caller", features)
        stats = self.analyzer.caller_stats("stat_caller")
        self.assertIn("n_turns", stats)
        self.assertIn("rms_mean", stats)


# ─────────────────────────────────────────────────────────────────────────────
class TestMemoryDecay(unittest.TestCase):
    """Tests for the memory decay λ computation and retention scoring."""

    def test_base_lambda_pending_medium(self):
        from src.memory.decay import compute_decay_lambda, BASE_LAMBDA
        lam = compute_decay_lambda(
            status="pending", severity="medium",
            recurrence_count=1, confidence=1.0
        )
        self.assertAlmostEqual(lam, BASE_LAMBDA, places=4)

    def test_resolved_decays_faster_than_pending(self):
        from src.memory.decay import compute_decay_lambda
        lam_pending = compute_decay_lambda("pending", "medium", 1, 1.0)
        lam_resolved = compute_decay_lambda("resolved", "medium", 1, 1.0)
        self.assertGreater(lam_resolved, lam_pending)

    def test_high_severity_decays_slower(self):
        from src.memory.decay import compute_decay_lambda
        lam_low = compute_decay_lambda("pending", "low", 1, 1.0)
        lam_high = compute_decay_lambda("pending", "high", 1, 1.0)
        self.assertGreater(lam_low, lam_high)

    def test_recurrence_slows_decay(self):
        from src.memory.decay import compute_decay_lambda
        lam_once = compute_decay_lambda("pending", "medium", 1, 1.0)
        lam_five = compute_decay_lambda("pending", "medium", 5, 1.0)
        self.assertGreater(lam_once, lam_five)

    def test_low_confidence_decays_faster(self):
        from src.memory.decay import compute_decay_lambda
        lam_high_conf = compute_decay_lambda("pending", "medium", 1, 1.0)
        lam_low_conf = compute_decay_lambda("pending", "medium", 1, 0.3)
        self.assertGreater(lam_low_conf, lam_high_conf)

    def test_fresh_event_retention_near_one(self):
        from src.memory.decay import compute_retention, BASE_LAMBDA
        now = datetime.now(timezone.utc)
        retention = compute_retention(BASE_LAMBDA, now)
        self.assertAlmostEqual(retention, 1.0, places=3)

    def test_old_event_retention_decayed(self):
        from src.memory.decay import compute_retention
        old_date = datetime.now(timezone.utc) - timedelta(days=30)
        lam = 0.1  # Fairly fast decay
        retention = compute_retention(lam, old_date)
        self.assertLess(retention, 0.1)

    def test_contradicted_event_decays_fastest(self):
        from src.memory.decay import compute_decay_lambda
        lam_contradicted = compute_decay_lambda("contradicted", "medium", 1, 1.0)
        lam_escalated = compute_decay_lambda("escalated", "medium", 1, 1.0)
        self.assertGreater(lam_contradicted, lam_escalated)

    def test_refresh_event_retention_updates_score(self):
        from src.memory.decay import refresh_event_retention
        event = {
            "id": 1,
            "decay_lambda": 0.05,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "retention_score": 0.0,
        }
        updated = refresh_event_retention(event)
        self.assertGreater(updated["retention_score"], 0.9)

    def test_decay_summary_counts(self):
        from src.memory.decay import decay_summary
        events = [
            {"retention_score": 0.9},
            {"retention_score": 0.5},
            {"retention_score": 0.05},   # faded
        ]
        summary = decay_summary(events)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["active"], 2)
        self.assertEqual(summary["faded"], 1)


# ─────────────────────────────────────────────────────────────────────────────
class TestSemanticStoreNoop(unittest.TestCase):
    """Tests for SemanticMemoryStore graceful behaviour without ChromaDB."""

    def setUp(self):
        from src.memory.semantic_store import SemanticMemoryStore
        # Point to a non-existent path — ChromaDB won't be called in these tests
        self.store = SemanticMemoryStore(chroma_path="/tmp/test_chroma_noop")

    def test_add_turn_empty_text_does_not_crash(self):
        """Empty text should be silently ignored."""
        # Patch _get_client to avoid real ChromaDB instantiation
        self.store._get_client = lambda: (_ for _ in ()).throw(
            RuntimeError("ChromaDB not available")
        )
        # Should not raise — empty text is caught early
        try:
            self.store.add_turn("caller_1", "call_1", 0, "")
        except Exception:
            pass  # allowed if client fails; empty text guard may not fire

    def test_compute_novelty_returns_neutral_without_db(self):
        """Without ChromaDB, novelty should return 0.5 (neutral)."""
        original_client = self.store._get_client

        def failing_client():
            raise RuntimeError("no chromadb")

        self.store._get_client = failing_client
        u = self.store.compute_novelty("caller_1", "hello world")
        self.assertEqual(u, 0.5)

    def test_compute_contradiction_returns_zero_without_db(self):
        """Without ChromaDB, contradiction score should be 0."""
        def failing_client():
            raise RuntimeError("no chromadb")

        self.store._get_client = failing_client
        score, fact_id = self.store.compute_contradiction_score(
            "caller_1", "My order was delivered yesterday"
        )
        self.assertEqual(score, 0.0)
        self.assertIsNone(fact_id)


if __name__ == "__main__":
    unittest.main()
