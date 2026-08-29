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
    """Multi-factor uncertainty decomposition for turn risk control."""
    u_asr: float = Field(ge=0.0, le=1.0, description="1.0 - ASR token/endpoint confidence")
    u_semantic: float = Field(ge=0.0, le=1.0, description="Semantic distance / novelty")
    u_acoustic: float = Field(ge=0.0, le=1.0, description="Prosodic anomaly vs. baseline")
    u_retrieval: float = Field(ge=0.0, le=1.0, description="Retrieval entropy / distance variance")
    u_policy: float = Field(ge=0.0, le=1.0, description="Ambiguity against policy guardrails")
    u_memory: float = Field(ge=0.0, le=1.0, description="Contradiction score against past facts")
    composite_risk: float = Field(ge=0.0, le=1.0, description="Fused turn risk score")
    recommended_route: ComputeBudgetRoute = ComputeBudgetRoute.NORMAL_PATH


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
