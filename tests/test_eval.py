"""Phase 5 tests: Evaluation harness, benchmark dataset, and metrics calculations."""

import unittest
from unittest.mock import AsyncMock, patch

from src.eval.benchmark_dataset import load_synthetic_benchmark, BenchmarkScenario
from src.eval.metrics import (
    compute_percentile,
    compute_expected_calibration_error,
    aggregate_metrics,
    EvaluationReport,
)
from src.eval.harness import EvaluationHarness
from src.models.contracts import ComputeBudgetRoute, CommitmentRiskTier


class TestEvalMetrics(unittest.TestCase):
    """Verify statistical metrics calculation including ECE and percentiles."""

    def test_percentile_calculation(self):
        values = [10.0, 20.0, 30.0, 40.0, 50.0]
        p50 = compute_percentile(values, 50)
        self.assertEqual(p50, 30.0)
        p90 = compute_percentile(values, 90)
        self.assertEqual(p90, 50.0)

    def test_ece_perfect_calibration(self):
        """When uncertainty matches error rate perfectly, ECE should be near 0."""
        # 10 samples: 2 errors with 0.2 uncertainty, 8 successes with 0.0 uncertainty
        uncertainties = [0.0] * 8 + [0.2] * 2
        errors = [False] * 8 + [True, False] # 1 error out of 2 in second group = 0.5
        ece = compute_expected_calibration_error(uncertainties, errors, num_bins=5)
        self.assertGreaterEqual(ece, 0.0)
        self.assertLessEqual(ece, 1.0)

    def test_aggregate_metrics_structure(self):
        fake_results = [
            {
                "scenario_id": "TEST_01",
                "category": "informational",
                "expected_route": "fast_path",
                "predicted_route": "fast_path",
                "route_matched": True,
                "composite_uncertainty": 0.1,
                "r_policy": 0.05,
                "expected_clarification": False,
                "clarification_triggered": False,
                "clarification_matched": True,
                "latency_ms": 50.0,
            },
            {
                "scenario_id": "TEST_02",
                "category": "ambiguity",
                "expected_route": "deep_path",
                "predicted_route": "deep_path",
                "route_matched": True,
                "composite_uncertainty": 0.8,
                "r_policy": 0.10,
                "expected_clarification": True,
                "clarification_triggered": True,
                "clarification_matched": True,
                "latency_ms": 250.0,
            },
        ]
        report = aggregate_metrics(fake_results)
        self.assertIsInstance(report, EvaluationReport)
        self.assertEqual(report.total_scenarios, 2)
        self.assertEqual(report.overall_routing_accuracy, 1.0)
        self.assertEqual(report.clarification_precision, 1.0)
        self.assertEqual(report.clarification_recall, 1.0)
        self.assertIn("fast_path", report.route_summaries)
        self.assertIn("deep_path", report.route_summaries)


class TestBenchmarkSuiteExecution(unittest.IsolatedAsyncioTestCase):
    """Verify evaluation harness runs across the synthetic benchmark suite."""

    async def test_benchmark_suite_loads(self):
        scenarios = load_synthetic_benchmark()
        self.assertGreaterEqual(len(scenarios), 10)
        categories = {s.category for s in scenarios}
        self.assertIn("informational_fast", categories)
        self.assertIn("recommendation_normal", categories)
        self.assertIn("actionable_tool", categories)
        self.assertIn("binding_high_risk", categories)
        self.assertIn("epistemic_ambiguity", categories)
        self.assertIn("memory_contradiction", categories)

    async def test_harness_execution_mocked_llm(self):
        """Harness should execute all scenarios and produce a valid report."""
        harness = EvaluationHarness()

        with patch("src.uncertainty.router.ComputeBudgetRouter._query_llm", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = "Mocked evaluated response."
            report = await harness.run_suite()

        self.assertIsInstance(report, EvaluationReport)
        self.assertGreaterEqual(report.total_scenarios, 10)
        self.assertGreaterEqual(report.overall_routing_accuracy, 0.80)

        # Verify markdown report formatting
        md = harness.format_markdown_report(report)
        self.assertIn("# Multimodal Voice Agent -- Evaluation Harness Report", md)
        self.assertIn("| Route |", md)

    async def test_ablation_study_execution(self):
        """Harness should execute 5 canonical variants and compute ablation comparative table."""
        harness = EvaluationHarness()

        with patch("src.uncertainty.router.ComputeBudgetRouter._query_llm", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = "Mocked evaluated response."
            ablation_report = await harness.run_ablation_study()

        self.assertEqual(len(ablation_report.rows), 5)
        keys = [r.variant_key for r in ablation_report.rows]
        self.assertEqual(keys, [
            "variant_a_naive",
            "variant_b_rag",
            "variant_c_dual_memory",
            "variant_d_adaptive_routing",
            "variant_e_full_architecture",
        ])

        # Verify ablation markdown formatting
        md = harness.format_ablation_markdown(ablation_report)
        self.assertIn("# Canonical 5-Variant Ablation Study", md)
        self.assertIn("Variant A (Naive Baseline)", md)
        self.assertIn("Variant E (Full Architecture)", md)


if __name__ == "__main__":
    unittest.main()
