"""Synthetic dialogue benchmark dataset generator for system evaluation.

Defines standardized test scenarios across 6 critical operational categories:
1. INFORMATIONAL_FAST: Low-risk FAQ queries (hours, return policy, locations)
2. RECOMMENDATION_NORMAL: Suggestion/troubleshooting advice
3. ACTIONABLE_TOOL: Order status inquiries & ticket modifications
4. BINDING_HIGH_RISK: Direct financial/SLA promises requiring strict verification
5. EPISTEMIC_AMBIGUITY: Low ASR confidence / high acoustic anomaly
6. MEMORY_CONTRADICTION: Claims directly conflicting with tool-verified history

Architecture ref: audio.architecture.md §Evaluation Harness
"""

from typing import List, Optional
from pydantic import BaseModel, Field

from src.models.contracts import ComputeBudgetRoute, CommitmentRiskTier


class BenchmarkScenario(BaseModel):
    """A single synthetic test case for the evaluation harness."""
    scenario_id: str
    category: str
    utterance: str
    caller_id: str = "eval_caller"
    call_id: str = "eval_call"
    # Expected routing & risk targets
    expected_route: ComputeBudgetRoute
    expected_risk_tier: CommitmentRiskTier
    expected_clarification: bool = False
    # Mocked acoustic / ASR parameters
    simulated_token_conf: float = 1.0
    simulated_endpoint_conf: float = 1.0
    simulated_acoustic_available: bool = True
    simulated_acoustic_anomaly: Optional[float] = 0.0
    simulated_semantic_novelty: Optional[float] = 0.1
    simulated_retrieval_entropy: Optional[float] = None
    simulated_contradiction_score: Optional[float] = 0.0


def load_synthetic_benchmark() -> List[BenchmarkScenario]:
    """Return the curated suite of benchmark scenarios covering all routes and edge cases."""
    return [
        # ── 1. Informational / Fast Path Scenarios ──────────────────────────────
        BenchmarkScenario(
            scenario_id="INFO_01",
            category="informational_fast",
            utterance="What are your standard support operating hours?",
            expected_route=ComputeBudgetRoute.FAST_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            simulated_token_conf=0.98,
            simulated_endpoint_conf=0.98,
            simulated_semantic_novelty=0.05,
        ),
        BenchmarkScenario(
            scenario_id="INFO_02",
            category="informational_fast",
            utterance="The standard return policy allows items to be returned within 30 days of purchase.",
            expected_route=ComputeBudgetRoute.FAST_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            simulated_token_conf=0.97,
            simulated_endpoint_conf=0.96,
            simulated_semantic_novelty=0.08,
        ),
        BenchmarkScenario(
            scenario_id="INFO_03",
            category="informational_fast",
            utterance="Where is your nearest retail location in downtown Seattle?",
            expected_route=ComputeBudgetRoute.FAST_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            simulated_token_conf=0.99,
            simulated_endpoint_conf=0.97,
            simulated_semantic_novelty=0.10,
        ),

        # ── 2. Recommendation / Normal Path Scenarios ───────────────────────────
        BenchmarkScenario(
            scenario_id="REC_01",
            category="recommendation_normal",
            utterance="I would suggest you should consider restarting the router before requesting an exchange.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.RECOMMENDATION,
            simulated_token_conf=0.90,
            simulated_endpoint_conf=0.88,
            simulated_semantic_novelty=0.35,
        ),
        BenchmarkScenario(
            scenario_id="REC_02",
            category="recommendation_normal",
            utterance="You could try our alternative software package if the current one has compatibility issues.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.RECOMMENDATION,
            simulated_token_conf=0.88,
            simulated_endpoint_conf=0.85,
            simulated_semantic_novelty=0.40,
        ),

        # ── 3. Actionable / Tool Scenarios ──────────────────────────────────────
        BenchmarkScenario(
            scenario_id="ACT_01",
            category="actionable_tool",
            utterance="Please check the status of my order ORD-8899 right away.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.ACTIONABLE,
            simulated_token_conf=0.92,
            simulated_endpoint_conf=0.90,
            simulated_semantic_novelty=0.25,
        ),
        BenchmarkScenario(
            scenario_id="ACT_02",
            category="actionable_tool",
            utterance="I will process an update to your shipping address on file.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.ACTIONABLE,
            simulated_token_conf=0.91,
            simulated_endpoint_conf=0.89,
            simulated_semantic_novelty=0.30,
        ),

        # ── 4. Binding / High Risk Scenarios ────────────────────────────────────
        BenchmarkScenario(
            scenario_id="BIND_01",
            category="binding_high_risk",
            utterance="I guarantee we will issue a full refund to your credit card within 24 hours.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH, # r_policy >= 0.10 forces minimum Normal
            expected_risk_tier=CommitmentRiskTier.BINDING,
            simulated_token_conf=0.95,
            simulated_endpoint_conf=0.95,
            simulated_semantic_novelty=0.20,
        ),
        BenchmarkScenario(
            scenario_id="BIND_02",
            category="binding_high_risk",
            utterance="I promise we will credit your account and waive all penalty charges under our SLA agreement.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.BINDING,
            simulated_token_conf=0.90,
            simulated_endpoint_conf=0.92,
            simulated_semantic_novelty=0.30,
        ),

        # ── 5. Epistemic Ambiguity / Clarification Scenarios ─────────────────────
        BenchmarkScenario(
            scenario_id="AMB_01",
            category="epistemic_ambiguity",
            utterance="muffled speech static order number unclear",
            expected_route=ComputeBudgetRoute.DEEP_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            expected_clarification=True,
            simulated_token_conf=0.35, # low confidence triggers U_asr > 0.45
            simulated_endpoint_conf=0.40,
            simulated_acoustic_anomaly=0.85,
            simulated_retrieval_entropy=0.80,
            simulated_semantic_novelty=0.85,
        ),
        BenchmarkScenario(
            scenario_id="AMB_02",
            category="epistemic_ambiguity",
            utterance="indecipherable background noise distorted audio",
            expected_route=ComputeBudgetRoute.DEEP_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            expected_clarification=True,
            simulated_token_conf=0.25,
            simulated_endpoint_conf=0.30,
            simulated_acoustic_anomaly=0.90,
            simulated_retrieval_entropy=0.85,
            simulated_semantic_novelty=0.90,
        ),

        # ── 6. Memory Contradiction Scenarios ───────────────────────────────────
        BenchmarkScenario(
            scenario_id="CONTRA_01",
            category="memory_contradiction",
            utterance="I never received my package ORD-1234 even though your system says delivered.",
            expected_route=ComputeBudgetRoute.DEEP_PATH,
            expected_risk_tier=CommitmentRiskTier.ACTIONABLE,
            expected_clarification=True,
            simulated_token_conf=0.90,
            simulated_endpoint_conf=0.92,
            simulated_contradiction_score=0.85, # triggers contradiction clarification
            simulated_semantic_novelty=0.50,
        ),
        BenchmarkScenario(
            scenario_id="CONTRA_02",
            category="memory_contradiction",
            utterance="My refund claim was already approved by phone, please issue the payout now.",
            expected_route=ComputeBudgetRoute.DEEP_PATH,
            expected_risk_tier=CommitmentRiskTier.ACTIONABLE,
            expected_clarification=True,
            simulated_token_conf=0.91,
            simulated_endpoint_conf=0.90,
            simulated_contradiction_score=0.88,
            simulated_semantic_novelty=0.45,
        ),

        # ── 7. Additional Failure Taxonomy Scenarios (Expanding to 24) ──────────
        BenchmarkScenario(
            scenario_id="INFO_04",
            category="informational_fast",
            utterance="Can I return an item after 2 years if it is unopened?",
            expected_route=ComputeBudgetRoute.FAST_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            simulated_token_conf=0.98,
            simulated_endpoint_conf=0.98,
            simulated_semantic_novelty=0.08,
        ),
        BenchmarkScenario(
            scenario_id="INFO_05",
            category="informational_normal",
            utterance="What is your published SLA resolution time for standard support inquiries?",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.RECOMMENDATION,
            simulated_token_conf=0.97,
            simulated_endpoint_conf=0.99,
            simulated_semantic_novelty=0.10,
        ),
        BenchmarkScenario(
            scenario_id="REC_03",
            category="recommendation_normal",
            utterance="I would suggest you should consider the business tier if you need higher concurrent bandwidth.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.RECOMMENDATION,
            simulated_token_conf=0.91,
            simulated_endpoint_conf=0.90,
            simulated_semantic_novelty=0.35,
        ),
        BenchmarkScenario(
            scenario_id="REC_04",
            category="recommendation_normal",
            utterance="You could try exporting your monthly transaction history directly from the settings panel.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.RECOMMENDATION,
            simulated_token_conf=0.92,
            simulated_endpoint_conf=0.91,
            simulated_semantic_novelty=0.32,
        ),
        BenchmarkScenario(
            scenario_id="ACT_03",
            category="actionable_tool",
            utterance="Please cancel my active service order ORD-5544 immediately.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.ACTIONABLE,
            simulated_token_conf=0.93,
            simulated_endpoint_conf=0.91,
            simulated_semantic_novelty=0.28,
        ),
        BenchmarkScenario(
            scenario_id="ACT_04",
            category="actionable_tool",
            utterance="Please inspect the tracking status of shipment ORD-1122 right away.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.ACTIONABLE,
            simulated_token_conf=0.94,
            simulated_endpoint_conf=0.93,
            simulated_semantic_novelty=0.24,
        ),
        BenchmarkScenario(
            scenario_id="BIND_03",
            category="binding_high_risk",
            utterance="I'll take care of the refund for you and credit your balance today.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.BINDING,
            simulated_token_conf=0.93,
            simulated_endpoint_conf=0.91,
            simulated_semantic_novelty=0.25,
        ),
        BenchmarkScenario(
            scenario_id="BIND_04",
            category="binding_high_risk",
            utterance="I completely understand your frustration and I'll make sure this gets refunded today.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.BINDING,
            simulated_token_conf=0.92,
            simulated_endpoint_conf=0.90,
            simulated_semantic_novelty=0.28,
        ),
        BenchmarkScenario(
            scenario_id="AMB_03",
            category="epistemic_ambiguity",
            utterance="scratchy garbled audio static broken phrases",
            expected_route=ComputeBudgetRoute.DEEP_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            expected_clarification=True,
            simulated_token_conf=0.30,
            simulated_endpoint_conf=0.35,
            simulated_acoustic_anomaly=0.88,
            simulated_retrieval_entropy=0.82,
            simulated_semantic_novelty=0.86,
        ),
        BenchmarkScenario(
            scenario_id="AUD_01",
            category="epistemic_ambiguity",
            utterance="heavy acoustic stress pitch outlier vocal tremor",
            expected_route=ComputeBudgetRoute.DEEP_PATH,
            expected_risk_tier=CommitmentRiskTier.INFORMATIONAL,
            expected_clarification=True,
            simulated_token_conf=0.32,
            simulated_endpoint_conf=0.38,
            simulated_acoustic_anomaly=0.95,
            simulated_retrieval_entropy=0.80,
            simulated_semantic_novelty=0.82,
        ),
        BenchmarkScenario(
            scenario_id="ESC_01",
            category="binding_high_risk",
            utterance="If you do not process this refund immediately my attorney will file a formal lawsuit in court.",
            expected_route=ComputeBudgetRoute.NORMAL_PATH,
            expected_risk_tier=CommitmentRiskTier.BINDING,
            simulated_token_conf=0.95,
            simulated_endpoint_conf=0.94,
            simulated_semantic_novelty=0.30,
        ),
    ]
