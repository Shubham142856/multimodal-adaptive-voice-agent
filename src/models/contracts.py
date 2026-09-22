"""Strongly-typed Pydantic contracts for cross-module communication."""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class MemoryProvenance(str, Enum):
    """Origin and verification tier of a memory record."""
    USER_CLAIM = "user_claim"
    ASR_INFERRED = "asr_inferred"
    TOOL_VERIFIED = "tool_verified"
    AGENT_INFERENCE = "agent_inference"
    HUMAN_OVERRIDE = "human_override"


class ComputeBudgetRoute(str, Enum):
    """Dynamic compute budget allocation path per turn."""
    FAST_PATH = "fast_path"         # < 150ms: direct / cached
    NORMAL_PATH = "normal_path"     # ~ 500ms: standard RAG + verification
    DEEP_PATH = "deep_path"         # > 1200ms: extended reasoning + tool check


class CommitmentRiskTier(str, Enum):
    """Risk tier of generated or drafted agent statements."""
    INFORMATIONAL = "informational"   # General FAQ, product info
    RECOMMENDATION = "recommendation" # Suggestions, non-binding advice
    ACTIONABLE = "actionable"         # Account lookups, ticket modifications
    BINDING = "binding"               # Financial promises, SLA/refund commitments


class TranscriptSegment(BaseModel):
    """Represents a speech recognition transcript segment with acoustic confidence."""
    call_id: str
    text: str
    token_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    endpoint_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    is_final: bool = True
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class UncertaintyVector(BaseModel):
    """5-component uncertainty decomposition — measures epistemic confidence, not risk.

    Intentionally excludes policy risk (r_policy), which is a separate categorical
    gate on the risk side of CognitiveState. See architecture decision note in
    audio.architecture.md §Uncertainty-vs-Risk Split.
    """
    u_asr: float = Field(ge=0.0, le=1.0, description="1 - mean(token_conf, endpoint_conf)")
    u_semantic: float = Field(ge=0.0, le=1.0, description="Semantic novelty vs. caller memory cluster")
    u_acoustic: float = Field(ge=0.0, le=1.0, description="Prosodic anomaly vs. per-caller baseline")
    u_retrieval: float = Field(ge=0.0, le=1.0, description="Retrieval entropy over top-k distances")
    u_memory: float = Field(ge=0.0, le=1.0, description="Contradiction score against tool-verified facts")
    composite_risk: float = Field(ge=0.0, le=1.0, description="Weighted sum of 5 U components")
    # Pure-uncertainty recommended route — may be overridden by r_policy gating in CognitiveState.
    recommended_route: ComputeBudgetRoute = ComputeBudgetRoute.NORMAL_PATH


# Policy risk threshold below which Fast Path is permitted (maps to INFORMATIONAL tier)
_R_POLICY_FAST_CEILING: float = 0.10
# U_t ceiling for Fast Path (unchanged)
_U_T_FAST_CEILING: float = 0.25
# U_t floor for Deep Path (unchanged)
_U_T_DEEP_FLOOR: float = 0.65


class CognitiveState(BaseModel):
    """Unified per-turn state bundling uncertainty (U) and policy risk (R).

    ``r_policy`` is computed by PolicyScorer from the draft text and lives here
    — not inside UncertaintyVector — because it measures *claim risk*, not
    *epistemic uncertainty*. It gates routing independently: any r_policy >= 0.10
    (RECOMMENDATION or above) forces at least a Normal-path Verifier pass,
    regardless of how low U_t is.

    ``operative_route`` is the authoritative routing decision.  Always read this,
    never ``uncertainty.recommended_route``, when deciding which execution path to take.
    """
    uncertainty: UncertaintyVector
    r_policy: float = Field(ge=0.0, le=1.0, description="PolicyScorer output — claim risk, not uncertainty")
    caller_id: str = "unknown"
    call_id: str = "unknown"
    turn_index: int = 0

    @property
    def operative_route(self) -> ComputeBudgetRoute:
        """f(U_t, r_policy) — the actual compute route for this turn.

        Gating rules (in priority order):
        1. U_t >= 0.65 OR u_memory >= 0.60 → Deep Path (high uncertainty or severe contradiction).
        2. r_policy >= 0.10  →  minimum Normal (cheap Verifier pass required).
        3. U_t >= 0.25  →  Normal.
        4. r_policy < 0.10 AND U_t < 0.25  →  Fast (no Verifier).
        """
        u_t = self.uncertainty.composite_risk
        if u_t >= _U_T_DEEP_FLOOR or self.uncertainty.u_memory >= 0.60:
            return ComputeBudgetRoute.DEEP_PATH
        if self.r_policy >= _R_POLICY_FAST_CEILING:
            # Any policy risk at or above INFORMATIONAL boundary → Normal at minimum
            return ComputeBudgetRoute.NORMAL_PATH
        if u_t >= _U_T_FAST_CEILING:
            return ComputeBudgetRoute.NORMAL_PATH
        return ComputeBudgetRoute.FAST_PATH

    @property
    def fast_path_eligible(self) -> bool:
        """True only when BOTH r_policy and U_t are below their Fast ceilings."""
        return (
            self.r_policy < _R_POLICY_FAST_CEILING
            and self.uncertainty.composite_risk < _U_T_FAST_CEILING
        )


class TemporalMemoryEvent(BaseModel):
    """Represents a structured, time-stamped memory event with provenance and decay tracking."""
    id: Optional[int] = None
    caller_id: str
    call_id: str
    event_type: str
    content: str
    provenance: MemoryProvenance = MemoryProvenance.USER_CLAIM
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    evidence_ref: Optional[str] = None
    status: Literal["pending", "resolved", "contradicted", "escalated"] = "pending"
    recurrence_count: int = 1
    semantic_novelty_score: float = 0.0
    acoustic_novelty_score: float = 0.0
    decay_lambda: float = 0.05
    retention_score: float = 1.0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_updated_at: datetime = Field(default_factory=datetime.utcnow)


class ToolExecutionRecord(BaseModel):
    """Structured audit record for a guarded tool execution."""
    id: Optional[int] = None
    call_id: str
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    policy_approved: bool = True
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    execution_time_ms: float = 0.0
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class VerifierVerdict(BaseModel):
    """Outcome of the speculative compliance verification check."""
    call_id: str
    passed: bool
    risk_tier: CommitmentRiskTier = CommitmentRiskTier.INFORMATIONAL
    failed_checks: List[Literal["policy", "memory_consistency", "transcript_consistency", "unsupported_commitment"]] = Field(default_factory=list)
    rationale: str
    action: Literal["commit", "revise", "clarify", "escalate"] = "commit"
    revised_text: Optional[str] = None
    requires_human_escalation: bool = False


# ── Phase 3+ Agent Loop Contracts ────────────────────────────────────────────

class CaseStatus(str, Enum):
    """Case lifecycle state machine states."""
    OPEN            = "open"
    TRIAGED         = "triaged"
    INVESTIGATING   = "investigating"
    ACTION_REQUIRED = "action_required"   # BINDING action awaiting human approval
    VERIFYING       = "verifying"
    RESOLVED        = "resolved"
    FOLLOW_UP       = "follow_up"
    ESCALATED       = "escalated"


class CaseRecord(BaseModel):
    """Operational case record managed by the AgentOrchestrator."""
    case_id: str
    customer_id: str
    call_id: str
    status: CaseStatus = CaseStatus.OPEN
    issue_type: str = "unknown"
    utterance: str = ""
    risk_level: str = "unknown"
    next_action: Optional[str] = None
    pending_tool: Optional[str] = None
    pending_evidence_refs: Optional[str] = None   # JSON-serialised list
    resolved_by: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class AgentPlanStep(BaseModel):
    """A single step in the agent's resolution plan."""
    tool: str
    risk: str                               # "INFORMATIONAL" | "ACTIONABLE" | "BINDING"
    description: str
    requires_approval: bool = False
    status: Literal["pending", "running", "done", "failed", "awaiting_approval"] = "pending"
    result: Optional[Dict[str, Any]] = None
    evidence_ref: Optional[str] = None
    executed_at: Optional[datetime] = None


class EvidenceRecord(BaseModel):
    """Grounded evidence item tied to a specific tool execution.

    Implements V_t (evidence validity/provenance) in the control policy
    a_t* = π(U_t, R_t, V_t, C_t, K_t).
    """
    evidence_id: str
    case_id: str
    call_id: str
    tool_name: str
    provenance: MemoryProvenance
    result_summary: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class FollowUpTask(BaseModel):
    """Proactive follow-up task scheduled by the agent after case resolution."""
    task_id: Optional[int] = None
    case_id: str
    customer_id: str
    trigger_event: str            # e.g. "delivery_confirmed", "timer_24h"
    action: str                   # e.g. "contact_customer", "check_order_status"
    condition: Optional[str] = None   # e.g. "only_if_delivered"
    scheduled_at: datetime = Field(default_factory=datetime.utcnow)
    executed_at: Optional[datetime] = None
    status: Literal["pending", "executed", "cancelled"] = "pending"

