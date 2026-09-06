"""Unit tests for Pydantic contracts and data models."""

import unittest
from datetime import datetime
from src.models.contracts import (
    CommitmentRiskTier,
    ComputeBudgetRoute,
    MemoryProvenance,
    TemporalMemoryEvent,
    ToolExecutionRecord,
    TranscriptSegment,
    UncertaintyVector,
    VerifierVerdict,
)


class TestContracts(unittest.TestCase):

    def test_transcript_segment_validation(self):
        """Verify TranscriptSegment model creation and bounds."""
        segment = TranscriptSegment(
            call_id="call_001",
            text="I need help with my recent order ORD-123.",
            token_confidence=0.95,
            endpoint_confidence=0.92,
        )
        self.assertEqual(segment.call_id, "call_001")
        self.assertEqual(segment.token_confidence, 0.95)
        self.assertTrue(segment.is_final)

    def test_uncertainty_vector_creation(self):
        """Verify UncertaintyVector 5-component score assignment.

        u_policy is intentionally absent — it moved to CognitiveState.r_policy
        to preserve the U/R separation (see architecture decision, Phase 4A review).
        """
        u = UncertaintyVector(
            u_asr=0.08,
            u_semantic=0.15,
            u_acoustic=0.10,
            u_retrieval=0.12,
            u_memory=0.05,
            composite_risk=0.11,
            recommended_route=ComputeBudgetRoute.FAST_PATH,
        )
        self.assertEqual(u.recommended_route, ComputeBudgetRoute.FAST_PATH)
        self.assertEqual(u.composite_risk, 0.11)
        self.assertFalse(hasattr(u, "u_policy"),
            "u_policy must not exist on UncertaintyVector — it lives on CognitiveState.r_policy")

    def test_temporal_memory_event_provenance(self):
        """Verify TemporalMemoryEvent supports provenance tags and variable decay."""
        event = TemporalMemoryEvent(
            caller_id="cust_99",
            call_id="call_001",
            event_type="refund_requested",
            content="Customer requested refund for damaged headset.",
            provenance=MemoryProvenance.USER_CLAIM,
            confidence=0.95,
            status="pending",
            decay_lambda=0.02,
            retention_score=1.0,
        )
        self.assertEqual(event.provenance, MemoryProvenance.USER_CLAIM)
        self.assertEqual(event.status, "pending")
        self.assertEqual(event.decay_lambda, 0.02)

    def test_verifier_verdict_risk_tier(self):
        """Verify VerifierVerdict risk categorization and fail safe action."""
        verdict = VerifierVerdict(
            call_id="call_001",
            passed=False,
            risk_tier=CommitmentRiskTier.BINDING,
            failed_checks=["unsupported_commitment"],
            rationale="Draft promised immediate financial credit without tool confirmation.",
            action="revise",
        )
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.risk_tier, CommitmentRiskTier.BINDING)
        self.assertEqual(verdict.action, "revise")


if __name__ == "__main__":
    unittest.main()
