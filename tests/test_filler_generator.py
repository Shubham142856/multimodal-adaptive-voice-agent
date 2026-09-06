"""Unit tests for the Speaker-Thinker FillerGenerator and latency-masking metrics."""

import unittest
from src.audio.filler_generator import FillerGenerator, FillerCoverageMetrics, FILLER_LIBRARY
from src.models.contracts import ComputeBudgetRoute


class TestFillerGenerator(unittest.TestCase):
    """Test suite for contextual filler generation and latency-masking math."""

    def setUp(self):
        self.generator = FillerGenerator(seed=42)

    def test_phrase_selection_by_route_fast_path(self):
        text, duration, cat = self.generator.select_filler(route=ComputeBudgetRoute.FAST_PATH)
        self.assertEqual(cat, "fast_informational")
        self.assertGreater(duration, 500.0)
        self.assertIn((text, duration), FILLER_LIBRARY["fast_informational"])

    def test_phrase_selection_by_route_normal_path(self):
        text, duration, cat = self.generator.select_filler(route=ComputeBudgetRoute.NORMAL_PATH)
        self.assertEqual(cat, "transactional_action")
        self.assertGreater(duration, 1000.0)
        self.assertIn((text, duration), FILLER_LIBRARY["transactional_action"])

    def test_phrase_selection_by_route_deep_path(self):
        text, duration, cat = self.generator.select_filler(route=ComputeBudgetRoute.DEEP_PATH)
        self.assertEqual(cat, "complex_epistemic")
        self.assertGreater(duration, 1200.0)
        self.assertIn((text, duration), FILLER_LIBRARY["complex_epistemic"])

    def test_phrase_selection_by_utterance_keywords(self):
        text, duration, cat = self.generator.select_filler(caller_utterance="Where is my refund for order 123?")
        self.assertEqual(cat, "transactional_action")

        text, duration, cat = self.generator.select_filler(caller_utterance="Can you explain your legal liability policy?")
        self.assertEqual(cat, "complex_epistemic")

        text, duration, cat = self.generator.select_filler(caller_utterance="What are your store hours today?")
        self.assertEqual(cat, "fast_informational")

    def test_metric_computation_fully_covered(self):
        # Case 1: Fast hosted inference (500ms turnaround), 1200ms filler duration, 100ms dispatch
        # Total masked window = 1300ms > 500ms -> 100% covered, 0ms dead air.
        metrics = self.generator.compute_metrics(
            endpoint_to_filler_ms=100.0,
            endpoint_to_response_ms=500.0,
            filler_duration_ms=1200.0,
            filler_text="Looking up your account details now.",
            filler_type="transactional_action",
        )
        self.assertTrue(metrics.covered)
        self.assertEqual(metrics.perceived_wait_time_ms, 0.0)
        self.assertEqual(metrics.endpoint_to_filler_ms, 100.0)
        self.assertEqual(metrics.endpoint_to_response_ms, 500.0)

    def test_metric_computation_unmasked_dead_air(self):
        # Case 2: Slow local CPU inference (4200ms turnaround), 1200ms filler duration, 150ms dispatch
        # Total masked window = 1350ms < 4200ms -> Not covered, perceived dead air = 4200 - 1350 = 2850ms
        metrics = self.generator.compute_metrics(
            endpoint_to_filler_ms=150.0,
            endpoint_to_response_ms=4200.0,
            filler_duration_ms=1200.0,
            filler_text="One moment please.",
            filler_type="fast_informational",
        )
        self.assertFalse(metrics.covered)
        self.assertEqual(metrics.perceived_wait_time_ms, 2850.0)

    def test_latency_budget_analysis(self):
        # Local CPU baseline analysis
        budget_cpu = self.generator.calculate_filler_coverage_budget(
            mean_response_latency_ms=4200.0,
            filler_duration_ms=1300.0,
            endpoint_to_filler_ms=150.0,
        )
        self.assertFalse(budget_cpu["is_fully_masked"])
        self.assertEqual(budget_cpu["total_masked_window_ms"], 1450.0)
        self.assertEqual(budget_cpu["unmasked_dead_air_ms"], 2750.0)
        self.assertEqual(budget_cpu["max_tolerable_llm_latency_ms"], 1450.0)

        # Hosted accelerated baseline analysis
        budget_hosted = self.generator.calculate_filler_coverage_budget(
            mean_response_latency_ms=650.0,
            filler_duration_ms=1000.0,
            endpoint_to_filler_ms=120.0,
        )
        self.assertTrue(budget_hosted["is_fully_masked"])
        self.assertEqual(budget_hosted["unmasked_dead_air_ms"], 0.0)


if __name__ == "__main__":
    unittest.main()
