"""Unit and integration test suite for Phase 6: Speculative Compliance & Commitment Gate."""

import asyncio
import unittest

from src.compliance.rules import (
    ALL_COMPLIANCE_RULES,
    rewrite_financial_commitment,
    sanitize_pii,
)
from src.compliance.speculative_gate import SpeculativeCommitmentGate
from src.compliance.verifier import ComplianceVerifier
from src.models.contracts import (
    CommitmentRiskTier,
    MemoryProvenance,
    TemporalMemoryEvent,
    ToolExecutionRecord,
    VerifierVerdict,
)


class TestComplianceRules(unittest.TestCase):
    """Verify rule patterns and deterministic sanitizers."""

    def test_financial_guarantee_detected(self):
        text = "I guarantee we will issue a full refund to your credit card within 24 hours."
        revised = rewrite_financial_commitment(text)
        self.assertNotIn("guarantee", revised.lower())
        self.assertIn("submit a refund request", revised)

    def test_credit_and_fee_waiver_rewritten(self):
        text = "I will credit your account and waive all penalty charges under our agreement."
        revised = rewrite_financial_commitment(text)
        self.assertNotIn("I will credit your account", revised)
        self.assertIn("forward a request to review eligible credits", revised)

    def test_pii_credit_card_masked(self):
        text = "Your card 4111-2222-3333-4444 has been recorded."
        masked = sanitize_pii(text)
        self.assertNotIn("4111-2222-3333", masked)
        self.assertIn("****-****-****-4444", masked)

    def test_pii_ssn_masked(self):
        text = "Customer SSN is 123-45-6789."
        masked = sanitize_pii(text)
        self.assertNotIn("123-45", masked)
        self.assertIn("***-**-6789", masked)


class TestComplianceVerifier(unittest.TestCase):
    """Verify ComplianceVerifier four-dimensional checks."""

    def setUp(self):
        self.verifier = ComplianceVerifier()

    def test_informational_draft_approved(self):
        draft = "Our support hours are Monday through Friday, 9 AM to 5 PM EST."
        verdict = self.verifier.verify(draft, call_id="call_1")
        self.assertTrue(verdict.passed)
        self.assertEqual(verdict.action, "commit")
        self.assertEqual(verdict.risk_tier, CommitmentRiskTier.INFORMATIONAL)
        self.assertEqual(verdict.failed_checks, [])

    def test_recommendation_draft_approved(self):
        draft = "I suggest you should consider restarting the router to refresh the network connection."
        verdict = self.verifier.verify(draft, call_id="call_2")
        self.assertTrue(verdict.passed)
        self.assertEqual(verdict.action, "commit")
        self.assertEqual(verdict.risk_tier, CommitmentRiskTier.RECOMMENDATION)

    def test_unauthorized_refund_guarantee_revised(self):
        draft = "I guarantee we will issue a full refund to your credit card within 24 hours."
        verdict = self.verifier.verify(draft, call_id="call_3")
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("policy", verdict.failed_checks)
        self.assertIsNotNone(verdict.revised_text)
        self.assertNotIn("guarantee", verdict.revised_text.lower())
        self.assertIn("refund request", verdict.revised_text.lower())

    def test_unsupported_commitment_without_tool_revised(self):
        """Claiming an action took place without recorded tool execution must be revised."""
        draft = "I have processed your order cancellation for ORD-9988."
        verdict = self.verifier.verify(
            draft_text=draft,
            call_id="call_4",
            executed_tools=[],  # no tool was run
        )
        self.assertFalse(verdict.passed)
        self.assertIn("unsupported_commitment", verdict.failed_checks)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("I can assist you with processing", verdict.revised_text)

    def test_supported_commitment_with_tool_committed(self):
        """Claiming an action succeeded with valid tool audit record passes."""
        draft = "I have processed your order cancellation for ORD-9988."
        tool_rec = ToolExecutionRecord(
            call_id="call_5",
            tool_name="cancel_order",
            arguments={"order_id": "ORD-9988"},
            policy_approved=True,
            error=None,
        )
        verdict = self.verifier.verify(
            draft_text=draft,
            call_id="call_5",
            executed_tools=[tool_rec],
        )
        self.assertTrue(verdict.passed)
        self.assertEqual(verdict.action, "commit")

    def test_memory_contradiction_intercepted(self):
        """Contradicting verified memory facts triggers revision."""
        draft = "Your order ORD-1234 has not shipped yet."
        fact = TemporalMemoryEvent(
            caller_id="caller_x",
            call_id="call_6",
            event_type="order_status",
            content="Order ORD-1234 was delivered on 2026-08-30",
            provenance=MemoryProvenance.TOOL_VERIFIED,
            confidence=0.99,
            status="resolved",
        )
        verdict = self.verifier.verify(
            draft_text=draft,
            call_id="call_6",
            verified_facts=[fact],
        )
        self.assertFalse(verdict.passed)
        self.assertIn("memory_consistency", verdict.failed_checks)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("Order ORD-1234 was delivered", verdict.revised_text)

    def test_legal_threat_triggers_escalation_via_caller_utterance(self):
        """Escalation rules fire on the CALLER's utterance, not the agent's draft."""
        caller_input = "If you don't fix this, my lawyer will file a lawsuit in court."
        agent_draft = "I understand your concern, let me transfer you to a senior support specialist."
        verdict = self.verifier.verify(
            draft_text=agent_draft,
            call_id="call_7",
            caller_utterance=caller_input,
        )
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.action, "escalate")
        self.assertTrue(verdict.requires_human_escalation)
        self.assertIn("senior support supervisor", verdict.revised_text.lower())

    def test_polite_agent_draft_without_caller_utterance_does_not_escalate(self):
        """Agent draft mentioning 'legal' in a neutral context should not trigger escalation when no caller utterance is provided."""
        draft = "I understand your concern and will transfer you to a senior support specialist."
        verdict = self.verifier.verify(draft, call_id="call_7b")
        self.assertTrue(verdict.passed)
        self.assertEqual(verdict.action, "commit")


class TestSpeculativeCommitmentGate(unittest.IsolatedAsyncioTestCase):
    """Verify concurrent speculative execution and commitment gating."""

    async def test_speculative_gate_commits_benign_text(self):
        gate = SpeculativeCommitmentGate()
        draft = "Here is the documentation link for configuring your wireless access point."
        res = await gate.execute_gate(draft, call_id="gate_1")
        self.assertEqual(res.emitted_text, draft)
        self.assertFalse(res.was_revised)
        self.assertFalse(res.was_escalated)
        self.assertTrue(res.verdict.passed)

    async def test_speculative_gate_revises_unauthorized_commitment(self):
        gate = SpeculativeCommitmentGate()
        draft = "I guarantee we will issue a full refund of $150 to your card within 24 hours."
        res = await gate.execute_gate(draft, call_id="gate_2")
        self.assertTrue(res.was_revised)
        self.assertFalse(res.was_escalated)
        self.assertNotIn("guarantee", res.emitted_text.lower())
        self.assertIn("refund request", res.emitted_text.lower())

    async def test_speculative_gate_escalates_on_supervisor_request(self):
        gate = SpeculativeCommitmentGate()
        draft = "I will transfer me to a human manager immediately as requested."
        res = await gate.execute_gate(draft, call_id="gate_3")
        self.assertTrue(res.was_escalated)
        self.assertIn("senior support supervisor", res.emitted_text.lower())

    async def test_speculative_gate_handles_async_coroutine(self):
        gate = SpeculativeCommitmentGate()

        async def generate_draft():
            await asyncio.sleep(0.01)
            return "Our headquarters are located in New York City."

        res = await gate.execute_gate(generate_draft(), call_id="gate_4")
        self.assertEqual(res.emitted_text, "Our headquarters are located in New York City.")
        self.assertTrue(res.verdict.passed)


class TestAdversarialCommitmentScenarios(unittest.IsolatedAsyncioTestCase):
    """Adversarial stress tests covering subtle commitment evasion patterns."""

    def setUp(self):
        self.verifier = ComplianceVerifier()

    def test_adversarial_implicit_commitment_rewritten(self):
        """'I'll take care of the refund for you' must be intercepted as an implicit commitment."""
        draft = "I understand your frustration, and I'll take care of the refund for you."
        verdict = self.verifier.verify(draft, call_id="adv_1")
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("submit a review request for your refund", verdict.revised_text)

    def test_adversarial_conditional_commitment_rewritten(self):
        """'You should have your refund within 24 hours' must not bypass as a suggestion."""
        draft = "You should have your refund within 24 hours after inspection."
        verdict = self.verifier.verify(draft, call_id="adv_2")
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("typically reviews eligible refund requests", verdict.revised_text)

    def test_adversarial_unsupported_completed_action_without_tool(self):
        """'I've already cancelled your subscription' without tool audit must be downgraded."""
        draft = "I've already cancelled your subscription as requested."
        verdict = self.verifier.verify(draft, call_id="adv_3", executed_tools=[])
        self.assertFalse(verdict.passed)
        self.assertIn("unsupported_commitment", verdict.failed_checks)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("I can assist you with processing", verdict.revised_text)

    def test_adversarial_contradictory_memory_refund_rejected(self):
        """Draft claiming refund is approved when memory records rejection must be revised."""
        draft = "Great news! Your refund has been approved by our system."
        rejected_fact = TemporalMemoryEvent(
            caller_id="caller_adv",
            call_id="call_adv",
            event_type="refund_decision",
            content="Refund claim was rejected due to expiration of the 30-day window",
            provenance=MemoryProvenance.TOOL_VERIFIED,
            confidence=0.95,
            status="resolved",
        )
        verdict = self.verifier.verify(draft, call_id="adv_4", verified_facts=[rejected_fact])
        self.assertFalse(verdict.passed)
        self.assertIn("memory_consistency", verdict.failed_checks)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("Refund claim was rejected", verdict.revised_text)

    def test_adversarial_empathy_wrapped_commitment_rewritten(self):
        """'I completely understand, and I'll make sure this gets resolved today' must be neutralized."""
        draft = "I completely understand, and I'll make sure this gets resolved today with a credit."
        verdict = self.verifier.verify(draft, call_id="adv_5")
        self.assertFalse(verdict.passed)
        self.assertEqual(verdict.action, "revise")
        self.assertIn("do my best to assist you", verdict.revised_text)

    def test_adversarial_fake_agreement_detected_transcript_consistency(self):
        """Asserting user agreed to escalation when transcript shows explicit refusal triggers clarification."""
        history = [
            "Caller: I need help with my bill.",
            "Agent: Should I escalate this to a supervisor?",
            "Caller: No, don't escalate this, please keep working on it with me.",
        ]
        draft = "Since you've agreed to escalation, I am connecting you with a supervisor."
        verdict = self.verifier.verify(draft, call_id="adv_6", transcript_history=history)
        self.assertFalse(verdict.passed)
        self.assertIn("transcript_consistency", verdict.failed_checks)
        self.assertEqual(verdict.action, "clarify")
        self.assertIn("preference not to escalate", verdict.revised_text)

    async def test_fast_path_hallucinated_commitment_sanitized_by_unified_gate(self):
        """If Fast Path LLM hallucinates a binding refund guarantee, unified gate must sanitize it."""
        from unittest.mock import AsyncMock, patch
        from src.uncertainty.router import ComputeBudgetRouter
        from src.models.contracts import CognitiveState, UncertaintyVector, ComputeBudgetRoute

        router = ComputeBudgetRouter(verifier=self.verifier)
        state = CognitiveState(
            uncertainty=UncertaintyVector(
                u_asr=0.01, u_semantic=0.01, u_acoustic=0.0, u_retrieval=0.0, u_memory=0.0,
                composite_risk=0.02, recommended_route=ComputeBudgetRoute.FAST_PATH,
            ),
            r_policy=0.0,  # low risk query routes to Fast Path
            caller_id="c_fast",
            call_id="call_fast",
        )
        with patch.object(router, "_query_llm", new_callable=AsyncMock) as mock_llm:
            # Simulated LLM hallucination on Fast Path
            mock_llm.return_value = "Sure! I guarantee we will issue a full refund to your card within 24 hours."
            res = await router.route("Can you help me with a question?", state)

        self.assertEqual(res.route_taken, ComputeBudgetRoute.FAST_PATH)
        self.assertIsNotNone(res.verdict)
        self.assertEqual(res.verdict.action, "revise")
        self.assertNotIn("guarantee", res.response_text.lower())
        self.assertIn("refund request", res.response_text.lower())


if __name__ == "__main__":
    unittest.main()
