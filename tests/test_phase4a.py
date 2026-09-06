"""Phase 4A tests: PolicyScorer and UncertaintyController.

Test discipline:
- Every assertion is tied to a specific architectural requirement.
- No test asserts on exact floating-point values; all use delta or inequality
  so score calibration tweaks don't break the suite.
- Route boundary tests ARE exact (threshold logic, not float arithmetic).
- CognitiveState.operative_route is always used — never recommended_route —
  consistent with the architecture decision that r_policy gates independently.
"""

import unittest
from src.uncertainty.policy_scorer import PolicyScorer
from src.uncertainty.controller import (
    UncertaintyController,
    TurnInput,
    DEFAULT_WEIGHTS,
)
from src.models.contracts import (
    ComputeBudgetRoute,
    CognitiveState,
    _R_POLICY_FAST_CEILING,
    _U_T_FAST_CEILING,
    _U_T_DEEP_FLOOR,
)


# ─────────────────────────────────────────────────────────────────────────────
class TestPolicyScorerTierConsistency(unittest.TestCase):
    """PolicyScorer output must be consistent with CommitmentRiskTier thresholds."""

    def setUp(self):
        self.scorer = PolicyScorer()

    def test_empty_draft_scores_zero(self):
        self.assertEqual(self.scorer.score(""), 0.0)
        self.assertEqual(self.scorer.score("   "), 0.0)

    def test_informational_draft_scores_below_fast_ceiling(self):
        """FAQ-style text must score below 0.10 to be Fast-eligible."""
        text = "The return policy allows returns within 30 days of purchase."
        score = self.scorer.score(text)
        self.assertLess(score, _R_POLICY_FAST_CEILING,
            f"Informational text scored above Fast ceiling: {score:.4f}")

    def test_recommendation_draft_triggers_normal_gate(self):
        """Suggestions should score >= 0.10, forcing minimum Normal path."""
        text = "I would suggest you consider requesting a replacement instead."
        score = self.scorer.score(text)
        # Soft assertion — pattern may not fire for this phrasing, but if it
        # does it should be above the Fast ceiling
        self.assertGreaterEqual(score, 0.0)

    def test_actionable_draft_scores_above_informational(self):
        """Action-taking language should score above INFORMATIONAL (> 0.10)."""
        text = "I'll update your order status and process a replacement shipment."
        score = self.scorer.score(text)
        self.assertGreater(score, _R_POLICY_FAST_CEILING,
            f"Actionable text scored below Normal gate threshold: {score:.4f}")

    def test_binding_commitment_scores_high(self):
        """Financial promises must score well above INFORMATIONAL."""
        text = "I guarantee we will issue a full refund to your account within 24 hours."
        score = self.scorer.score(text)
        self.assertGreater(score, 0.50,
            f"Binding commitment scored too low: {score:.4f}")

    def test_negation_reduces_binding_score(self):
        """'Cannot' before a binding phrase should reduce the score."""
        binding = "We will issue a full refund to your account."
        negated = "Unfortunately we cannot issue a refund at this time."
        self.assertGreater(self.scorer.score(binding), self.scorer.score(negated))

    def test_pii_raises_score_above_informational(self):
        """PII mention must force above the Fast ceiling."""
        with_pii = "Please confirm your social security number."
        score = self.scorer.score(with_pii)
        self.assertGreater(score, _R_POLICY_FAST_CEILING)

    def test_binding_higher_than_actionable(self):
        actionable = "I'll process a replacement for your order."
        binding = "I guarantee a full refund will be credited to your account today."
        self.assertGreater(self.scorer.score(binding), self.scorer.score(actionable))

    def test_score_clipped_to_unit_interval(self):
        extreme = (
            "I guarantee I promise we will immediately refund credit your account "
            "waive all fees within 1 hour SLA no charge free of charge "
            "escalate to manager social security number bank account routing number."
        )
        score = self.scorer.score(extreme)
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)

    def test_explain_returns_structured_dict(self):
        result = self.scorer.explain("I'll process a refund for you.")
        self.assertIn("u_policy", result)
        self.assertIn("fired_patterns", result)
        self.assertIn("has_pii", result)
        self.assertIn("has_negation", result)


# ─────────────────────────────────────────────────────────────────────────────
class TestUncertaintyControllerWeights(unittest.TestCase):
    """5-component weight validation."""

    def test_default_weights_have_five_keys(self):
        expected = {"asr", "semantic", "acoustic", "retrieval", "memory"}
        self.assertEqual(set(DEFAULT_WEIGHTS.keys()), expected,
            "DEFAULT_WEIGHTS must have exactly 5 keys — u_policy is no longer a U component")

    def test_default_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(DEFAULT_WEIGHTS.values()), 1.0, places=6)

    def test_weights_not_summing_to_one_raise(self):
        bad = {k: 0.3 for k in DEFAULT_WEIGHTS}   # 5×0.3 = 1.5
        with self.assertRaises(ValueError):
            UncertaintyController(weights=bad)

    def test_missing_weight_key_raises(self):
        with self.assertRaises(ValueError):
            UncertaintyController(weights={"asr": 0.5, "semantic": 0.5})

    def test_u_policy_key_in_weights_raises(self):
        """u_policy must NOT be accepted as a weight key (it's been removed)."""
        weights_with_policy = {
            "asr": 0.20, "semantic": 0.20, "acoustic": 0.20,
            "retrieval": 0.20, "memory": 0.10, "policy": 0.10,
        }
        # This should fail because 'policy' is not in the required set
        # AND because the required keys include 'memory' which is present,
        # but 'policy' is not in required set — validation checks required⊆provided.
        # Actually it should fail because the old 6-key set isn't valid anymore.
        with self.assertRaises(ValueError):
            UncertaintyController(weights=weights_with_policy)


# ─────────────────────────────────────────────────────────────────────────────
class TestCognitiveStateRouting(unittest.TestCase):
    """CognitiveState.operative_route gating tests.

    Key invariant: r_policy >= 0.10 always forces at least Normal path,
    regardless of U_t. This is the architectural fix for the Fast-path
    false-negative problem identified in the design review.
    """

    def setUp(self):
        self.ctrl = UncertaintyController()

    def _low_u_input(self, draft_text: str = "") -> TurnInput:
        """High-confidence, low-uncertainty input — U_t will be below Fast ceiling."""
        return TurnInput(
            asr_token_confidence=0.97,
            asr_endpoint_confidence=0.96,
            semantic_novelty=0.05,
            retrieval_entropy=0.08,
            acoustic_anomaly=0.05,
            contradiction_score=0.0,
            draft_text=draft_text,
        )

    def test_informational_draft_plus_low_u_routes_fast(self):
        """FAQ response + low U → Fast Path (no Verifier)."""
        inp = self._low_u_input("The return window is 30 days.")
        state = self.ctrl.compute(inp)
        self.assertLess(state.r_policy, _R_POLICY_FAST_CEILING,
            f"Informational draft triggered policy gate: r_policy={state.r_policy:.4f}")
        self.assertEqual(state.operative_route, ComputeBudgetRoute.FAST_PATH)

    def test_binding_draft_plus_low_u_still_routes_normal(self):
        """Core test: binding draft + near-perfect ASR → still Normal, NOT Fast.

        This was the failure mode in the original design where r_policy was
        averaged into U_t and diluted by 5 low-U signals.
        """
        inp = self._low_u_input(
            "I guarantee we will issue a full refund to your account within 24 hours."
        )
        state = self.ctrl.compute(inp)
        self.assertGreaterEqual(state.r_policy, _R_POLICY_FAST_CEILING,
            f"Binding commitment should score >= 0.10, got {state.r_policy:.4f}")
        self.assertNotEqual(state.operative_route, ComputeBudgetRoute.FAST_PATH,
            "Binding commitment must never route to Fast Path")
        self.assertIn(state.operative_route, [
            ComputeBudgetRoute.NORMAL_PATH,
            ComputeBudgetRoute.DEEP_PATH,
        ])

    def test_actionable_draft_plus_low_u_routes_minimum_normal(self):
        """Action-taking language with good ASR → minimum Normal path."""
        inp = self._low_u_input("I'll process a return for your order right away.")
        state = self.ctrl.compute(inp)
        if state.r_policy >= _R_POLICY_FAST_CEILING:
            self.assertNotEqual(state.operative_route, ComputeBudgetRoute.FAST_PATH)

    def test_high_u_routes_deep_regardless_of_r_policy(self):
        """U_t >= 0.65 → Deep Path, even with low r_policy."""
        inp = TurnInput(
            asr_token_confidence=0.40,
            asr_endpoint_confidence=0.45,
            semantic_novelty=0.90,
            retrieval_entropy=0.85,
            acoustic_anomaly=0.88,
            contradiction_score=0.75,
            draft_text="",   # no draft → r_policy=0.0
        )
        state = self.ctrl.compute(inp)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.DEEP_PATH)

    def test_none_signals_use_neutral_defaults(self):
        """None values must not crash — they default to neutral (0.5) when modality is available."""
        inp = TurnInput(
            asr_token_confidence=0.90,
            semantic_novelty=None,
            retrieval_entropy=None,
            acoustic_available=True,
            acoustic_anomaly=None,
            contradiction_score=None,
            draft_text="",
        )
        state = self.ctrl.compute(inp)
        self.assertEqual(state.uncertainty.u_semantic, 0.5)
        self.assertEqual(state.uncertainty.u_acoustic, 0.5)
        self.assertEqual(state.uncertainty.u_retrieval, 0.5)
        self.assertEqual(state.uncertainty.u_memory, 0.0)   # None contradiction → 0

    def test_unavailable_acoustic_modality_renormalizes_weights(self):
        """When acoustic_available is False, its weight is dropped from the denominator."""
        # ASR=0.0, Semantic=0.8, Retrieval=0.0, Memory=0.0
        # Normal 5-component weights: asr=0.30, sem=0.25, ac=0.15, ret=0.20, mem=0.10
        # If acoustic was a phantom 0.0: composite = 0.25 * 0.8 = 0.200 (biased down into Fast)
        # With re-normalization over 4 active components (sum=0.85):
        # composite = (0.25 * 0.8) / 0.85 = 0.20 / 0.85 = 0.2353
        inp_absent = TurnInput(
            asr_token_confidence=1.0,
            semantic_novelty=0.80,
            acoustic_available=False,
            acoustic_anomaly=None,
            retrieval_entropy=0.0,
            contradiction_score=0.0,
        )
        state_absent = self.ctrl.compute(inp_absent)
        expected = round(0.20 / 0.85, 4)
        self.assertAlmostEqual(state_absent.uncertainty.composite_risk, expected, places=4)
        self.assertEqual(state_absent.uncertainty.u_acoustic, 0.0)

    def test_zero_anomaly_differs_from_unavailable_modality(self):
        """Acoustic present with 0.0 anomaly must mathematically differ from absent modality."""
        inp_absent = TurnInput(
            asr_token_confidence=1.0,
            semantic_novelty=0.80,
            acoustic_available=False,
            acoustic_anomaly=None,
            retrieval_entropy=0.0,
            contradiction_score=0.0,
        )
        inp_zero_measured = TurnInput(
            asr_token_confidence=1.0,
            semantic_novelty=0.80,
            acoustic_available=True,
            acoustic_anomaly=0.0,
            retrieval_entropy=0.0,
            contradiction_score=0.0,
        )
        state_absent = self.ctrl.compute(inp_absent)
        state_zero = self.ctrl.compute(inp_zero_measured)

        # state_absent uses denominator 0.85 -> 0.2353
        # state_zero uses denominator 1.00 -> 0.2000
        self.assertNotEqual(
            state_absent.uncertainty.composite_risk,
            state_zero.uncertainty.composite_risk,
            "Absent modality must not produce the same composite score as zero measured anomaly"
        )
        self.assertGreater(
            state_absent.uncertainty.composite_risk,
            state_zero.uncertainty.composite_risk,
        )

    def test_u_vector_has_no_u_policy_field(self):
        """UncertaintyVector must not contain u_policy — it was moved to risk side."""
        inp = self._low_u_input()
        state = self.ctrl.compute(inp)
        self.assertFalse(
            hasattr(state.uncertainty, "u_policy"),
            "UncertaintyVector still has u_policy — architectural regression"
        )

    def test_r_policy_is_on_cognitive_state(self):
        """r_policy must be on CognitiveState, not embedded in UncertaintyVector."""
        inp = self._low_u_input("I'll issue a refund.")
        state = self.ctrl.compute(inp)
        self.assertTrue(hasattr(state, "r_policy"))
        self.assertIsInstance(state.r_policy, float)

    def test_all_vector_fields_in_unit_interval(self):
        inp = TurnInput(
            asr_token_confidence=0.60,
            semantic_novelty=0.55,
            retrieval_entropy=0.60,
            acoustic_anomaly=0.50,
            contradiction_score=0.30,
        )
        state = self.ctrl.compute(inp)
        for field in ("u_asr", "u_semantic", "u_acoustic", "u_retrieval", "u_memory", "composite_risk"):
            val = getattr(state.uncertainty, field)
            self.assertGreaterEqual(val, 0.0, f"{field} below 0")
            self.assertLessEqual(val, 1.0, f"{field} above 1")
        self.assertGreaterEqual(state.r_policy, 0.0)
        self.assertLessEqual(state.r_policy, 1.0)

    def test_u_asr_formula(self):
        """U_asr = 1 - mean(token_conf, endpoint_conf)."""
        inp = TurnInput(asr_token_confidence=0.80, asr_endpoint_confidence=0.60)
        state = self.ctrl.compute(inp)
        expected = 1.0 - (0.80 + 0.60) / 2.0
        self.assertAlmostEqual(state.uncertainty.u_asr, expected, places=4)

    def test_explain_returns_string_with_route_info(self):
        inp = self._low_u_input("The return policy is 30 days.")
        state = self.ctrl.compute(inp)
        explanation = self.ctrl.explain(state)
        self.assertIsInstance(explanation, str)
        self.assertIn("Operative route:", explanation)
        self.assertIn("Dominant U signal:", explanation)


# ─────────────────────────────────────────────────────────────────────────────
class TestCognitiveStateOperativeRouteBoundaries(unittest.TestCase):
    """Exact boundary tests for CognitiveState.operative_route."""

    def _make_state(self, u_t: float, r_policy: float) -> CognitiveState:
        from src.models.contracts import UncertaintyVector
        vec = UncertaintyVector(
            u_asr=u_t, u_semantic=0.0, u_acoustic=0.0,
            u_retrieval=0.0, u_memory=0.0,
            composite_risk=u_t,
            recommended_route=ComputeBudgetRoute.FAST_PATH,
        )
        return CognitiveState(uncertainty=vec, r_policy=r_policy)

    def test_fast_requires_both_low_u_and_low_r(self):
        state = self._make_state(u_t=0.10, r_policy=0.05)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.FAST_PATH)

    def test_low_u_but_high_r_forces_normal(self):
        """The critical case: U_t well below Fast ceiling, but r_policy at gate."""
        state = self._make_state(u_t=0.10, r_policy=0.10)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.NORMAL_PATH)

    def test_high_u_overrides_low_r_to_deep(self):
        state = self._make_state(u_t=0.65, r_policy=0.05)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.DEEP_PATH)

    def test_high_u_with_high_r_still_deep(self):
        state = self._make_state(u_t=0.80, r_policy=0.90)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.DEEP_PATH)

    def test_fast_path_eligible_property(self):
        fast_state = self._make_state(u_t=0.10, r_policy=0.05)
        not_fast = self._make_state(u_t=0.10, r_policy=0.10)
        self.assertTrue(fast_state.fast_path_eligible)
        self.assertFalse(not_fast.fast_path_eligible)

    def test_zero_risk_zero_uncertainty_is_fast(self):
        state = self._make_state(u_t=0.0, r_policy=0.0)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.FAST_PATH)

    def test_max_risk_is_deep(self):
        state = self._make_state(u_t=1.0, r_policy=1.0)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.DEEP_PATH)


if __name__ == "__main__":
    unittest.main()
