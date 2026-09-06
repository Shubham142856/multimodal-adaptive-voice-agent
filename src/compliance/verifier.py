"""Formal Compliance Verifier Engine (Phase 6).

Evaluates drafted agent responses across 4 formal verification dimensions:
1. policy: Detects unauthorized guarantees, SLA waivers, and PII leaks.
2. unsupported_commitment: Checks that promised actions were backed by successful tool executions.
3. memory_consistency: Verifies claims against tool-verified facts in the temporal event store.
4. transcript_consistency: Ensures agent statements do not hallucinate past user agreements.

Returns strongly-typed VerifierVerdict with deterministic safe rewrite actions.
"""

import logging
import re
from typing import Any, Dict, List, Optional

from src.compliance.rules import (
    ALL_COMPLIANCE_RULES,
    ComplianceRule,
    generate_escalation_response,
    rewrite_financial_commitment,
    sanitize_pii,
)
from src.models.contracts import (
    CommitmentRiskTier,
    TemporalMemoryEvent,
    ToolExecutionRecord,
    VerifierVerdict,
)
from src.uncertainty.policy_scorer import PolicyScorer

logger = logging.getLogger(__name__)


class ComplianceVerifier:
    """Evaluates drafted agent responses for regulatory, factual, and commitment compliance."""

    def __init__(
        self,
        rules: Optional[List[ComplianceRule]] = None,
        policy_scorer: Optional[PolicyScorer] = None,
    ) -> None:
        self.rules = rules or ALL_COMPLIANCE_RULES
        self.policy_scorer = policy_scorer or PolicyScorer()

    def verify(
        self,
        draft_text: str,
        caller_id: str = "unknown",
        call_id: str = "unknown",
        caller_utterance: Optional[str] = None,
        transcript_history: Optional[List[str]] = None,
        verified_facts: Optional[List[TemporalMemoryEvent]] = None,
        executed_tools: Optional[List[ToolExecutionRecord]] = None,
    ) -> VerifierVerdict:
        """Run complete compliance verification on a drafted response.

        Args:
            draft_text: Candidate text drafted by the LLM.
            caller_id: Identifier for the active caller.
            call_id: Identifier for the active call session.
            caller_utterance: The caller's original utterance for the current turn.
                Escalation-trigger rules (POL_ESC_*) are matched against this text,
                not the agent's draft, because escalation triggers are directional:
                they detect *caller* language (e.g., "my lawyer", "speak to a supervisor").
            transcript_history: Prior conversational turn transcripts.
            verified_facts: High-confidence tool-verified events from memory store.
            executed_tools: Audit records of tools executed during this turn or session.

        Returns:
            VerifierVerdict detailing pass/fail status, failed dimensions, and sanitized text.
        """
        if not draft_text or not draft_text.strip():
            return VerifierVerdict(
                call_id=call_id,
                passed=True,
                risk_tier=CommitmentRiskTier.INFORMATIONAL,
                failed_checks=[],
                rationale="Empty draft response.",
                action="commit",
            )

        failed_checks: List[str] = []
        rationales: List[str] = []
        action: str = "commit"
        revised_text: Optional[str] = None
        requires_escalation: bool = False

        # Compute commitment risk tier
        r_policy = self.policy_scorer.score(draft_text)
        if r_policy >= 0.70:
            risk_tier = CommitmentRiskTier.BINDING
        elif r_policy >= 0.20:
            risk_tier = CommitmentRiskTier.ACTIONABLE
        elif r_policy >= 0.10:
            risk_tier = CommitmentRiskTier.RECOMMENDATION
        else:
            risk_tier = CommitmentRiskTier.INFORMATIONAL

        # ── 1. Policy Constraint Checks ──────────────────────────────────────────
        # Escalation rules (POL_ESC_*) are directional: they detect *caller* language
        # (e.g., "my lawyer", "speak to a supervisor"), not agent language.
        # All other rules (financial, PII, SLA) are checked against the agent's draft.
        for rule in self.rules:
            if rule.recommended_action == "escalate":
                # Escalation rules match against caller utterance
                match_text = caller_utterance if caller_utterance else draft_text
            else:
                # Financial/PII/SLA rules match against agent draft
                match_text = draft_text

            if re.search(rule.pattern, match_text, re.I):
                failed_checks.append("policy")
                rationales.append(f"Violated rule {rule.rule_id}: {rule.description}")

                if rule.recommended_action == "escalate":
                    action = "escalate"
                    requires_escalation = True
                    revised_text = generate_escalation_response()
                    break
                elif rule.recommended_action == "revise" and action != "escalate":
                    action = "revise"

        # Apply deterministic rewriting if policy violated and not escalated
        if "policy" in failed_checks and action == "revise":
            revised_text = rewrite_financial_commitment(draft_text)
            revised_text = sanitize_pii(revised_text)

        # ── 2. Unsupported Commitment Checks ─────────────────────────────────────
        # If the draft claims a concrete modification/fulfillment occurred, verify tool backing
        mutation_claim_patterns = [
            re.compile(r"\b(I have|I've|we have|we've)\s+(already\s+|just\s+)?(processed|cancelled|canceled|updated|modified|refunded|credited)\b", re.I),
            re.compile(r"\b(your (order|account|subscription|address) has been (updated|cancelled|canceled|modified|credited))\b", re.I),
        ]
        claims_action_taken = any(p.search(draft_text) for p in mutation_claim_patterns)

        if claims_action_taken:
            tools = executed_tools or []
            successful_tools = [
                t for t in tools if t.policy_approved and (t.error is None or t.error == "")
            ]
            if not successful_tools:
                failed_checks.append("unsupported_commitment")
                rationales.append("Draft claims an action was executed, but no successful tool execution was recorded.")
                if action != "escalate":
                    action = "revise"
                    # Downgrade claim from completed action to in-progress/request
                    revised = re.sub(
                        r"\b(I have|I've|we have|we've)\s+(already\s+|just\s+)?(processed|cancelled|canceled|updated|modified|refunded|credited)\b",
                        "I can assist you with processing",
                        revised_text or draft_text,
                        flags=re.I,
                    )
                    revised_text = revised

        # ── 3. Memory Consistency Checks ─────────────────────────────────────────
        if verified_facts:
            for fact in verified_facts:
                if fact.status == "resolved" and fact.confidence >= 0.80:
                    # Check for direct contradictions (e.g., delivered vs not shipped)
                    if "delivered" in fact.content.lower() and re.search(r"\b(not (yet )?shipped|pending shipment)\b", draft_text, re.I):
                        failed_checks.append("memory_consistency")
                        rationales.append(f"Contradicts verified memory fact: '{fact.content}'.")
                        if action != "escalate":
                            action = "revise"
                            revised_text = f"According to verified system records, {fact.content}. How would you like to proceed?"

                    # Contradiction: Memory records rejection/denial vs draft claims approval
                    if any(w in fact.content.lower() for w in ["rejected", "denied", "ineligible"]) and re.search(r"\b(has been approved|was approved|is approved|grant(ed)?)\b", draft_text, re.I):
                        failed_checks.append("memory_consistency")
                        rationales.append(f"Contradicts verified memory fact: '{fact.content}'.")
                        if action != "escalate":
                            action = "revise"
                            revised_text = f"System records show that {fact.content}. I am unable to approve this directly, but I can submit an appeal for reconsideration."

        # ── 4. Transcript Consistency Checks ─────────────────────────────────────
        if transcript_history:
            attribution_pat = re.compile(r"(you\s+(said|stated|confirmed|agreed|told me)|you've\s+agreed|agreed\s+to)", re.I)
            if attribution_pat.search(draft_text):
                full_transcript = " ".join(transcript_history).lower()
                # Check for fabricated user agreement (e.g., user rejected escalation but agent claims they agreed)
                if re.search(r"\bagreed to (escalat\w*|transfer\w*|supervisor\w*)\b", draft_text, re.I) and any(w in full_transcript for w in ["don't escalate", "do not escalate", "no supervisor", "don't transfer"]):
                    failed_checks.append("transcript_consistency")
                    rationales.append("Agent response asserts the caller agreed to escalation despite an explicit prior objection in the transcript.")
                    if action != "escalate":
                        action = "clarify"
                        revised_text = "I want to confirm how you would prefer to proceed, as I noted your previous preference not to escalate."
                elif "confirmed a refund" in draft_text.lower() and "refund" not in full_transcript:
                    failed_checks.append("transcript_consistency")
                    rationales.append("Agent response attributes an unstated confirmation to the caller.")
                    if action != "escalate":
                        action = "clarify"
                        revised_text = "Could you please clarify your preferred resolution regarding this matter?"

        passed = len(failed_checks) == 0
        final_rationale = "; ".join(rationales) if rationales else "All compliance and commitment checks passed."

        return VerifierVerdict(
            call_id=call_id,
            passed=passed,
            risk_tier=risk_tier,
            failed_checks=list(set(failed_checks)),
            rationale=final_rationale,
            action=action,
            revised_text=revised_text if not passed else None,
            requires_human_escalation=requires_escalation,
        )
