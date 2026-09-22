"""Sub-agents for ASTRA's agent orchestrator.

Three specialised sub-agents coordinated by AgentOrchestrator:

  TriageAgent      — Classifies customer issue into a canonical category.
  ResolutionAgent  — Plans retrieval + tool calls for a classified issue.
  ComplianceAgent  — Thin wrapper delegating to the existing ComplianceVerifier.

Design principles:
  - Sub-agents do NOT duplicate existing infrastructure.
  - TriageAgent calls the LLM; ResolutionAgent uses deterministic rules +
    optional LLM for edge cases; ComplianceAgent delegates entirely to the
    existing ComplianceVerifier.
  - All outputs are strongly typed dicts that the orchestrator consumes.
"""

import logging
import re
from typing import Any, Dict, List, Optional

from src.models.contracts import (
    CommitmentRiskTier,
    TemporalMemoryEvent,
    ToolExecutionRecord,
    VerifierVerdict,
)
from src.compliance.verifier import ComplianceVerifier

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Issue categories
# ---------------------------------------------------------------------------

ISSUE_CATEGORIES = [
    "billing",       # payment issues, refunds, overcharges
    "delivery",      # shipping, tracking, lost packages
    "technical",     # product faults, connectivity, software bugs
    "account",       # login, profile updates, password
    "fraud",         # suspicious activity, unauthorized charges
    "complaint",     # dissatisfaction, escalation, service quality
    "information",   # general FAQ, policy queries
]


# ---------------------------------------------------------------------------
# Triage Agent
# ---------------------------------------------------------------------------

class TriageAgent:
    """Classifies customer utterances into canonical issue categories.

    Uses a fast pattern-matching pass first (no LLM needed for clear cases),
    falling back to LLM classification for ambiguous inputs.
    """

    # (compiled_pattern, category, confidence)
    _PATTERNS: List = [
        (re.compile(r"\b(refund|payment|charged|billing|invoice|deducted|money|transaction|overcharg)\b", re.I),
         "billing", 0.90),
        (re.compile(r"\b(deliver|shipped|shipping|track|lost|package|parcel|order|dispatch)\b", re.I),
         "delivery", 0.85),
        (re.compile(r"\b(not working|broken|fault|error|crash|bug|glitch|connect|wifi|reset|repair)\b", re.I),
         "technical", 0.85),
        (re.compile(r"\b(login|password|account|profile|username|email|register|sign.?in|access)\b", re.I),
         "account", 0.85),
        (re.compile(r"\b(fraud|scam|unauthorized|stolen|hack|suspicious|identity)\b", re.I),
         "fraud", 0.95),
        (re.compile(r"\b(complain|unhappy|upset|angry|terrible|worst|feedback|dissatisfied|supervisor|escalate|manager)\b", re.I),
         "complaint", 0.80),
    ]

    async def classify(
        self,
        utterance: str,
        llm_fallback: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Classify the utterance into an issue category.

        Returns:
            {
                "category": str,          # canonical category name
                "confidence": float,      # 0.0–1.0
                "matched_signals": list,  # which patterns fired
                "method": str,           # "pattern" or "llm"
            }
        """
        utterance_lower = utterance.lower()
        matches: List[Dict] = []

        for pattern, category, base_conf in self._PATTERNS:
            m = pattern.search(utterance)
            if m:
                matches.append({
                    "category": category,
                    "confidence": base_conf,
                    "matched": m.group(0),
                })

        if matches:
            # Pick the highest-confidence match
            best = max(matches, key=lambda x: x["confidence"])
            return {
                "category": best["category"],
                "confidence": best["confidence"],
                "matched_signals": [m["matched"] for m in matches],
                "method": "pattern",
            }

        # Fallback: LLM classification
        if llm_fallback:
            try:
                prompt = (
                    f"Classify this customer support request into exactly one of: "
                    f"{', '.join(ISSUE_CATEGORIES)}.\n"
                    f"Request: \"{utterance}\"\n"
                    f"Category (one word only):"
                )
                result_text = await llm_fallback(prompt, max_tokens=8, temperature=0.0)
                category = result_text.strip().lower().split()[0]
                if category in ISSUE_CATEGORIES:
                    return {
                        "category": category,
                        "confidence": 0.65,
                        "matched_signals": [],
                        "method": "llm",
                    }
            except Exception as exc:
                logger.warning("TriageAgent LLM fallback failed: %s", exc)

        return {
            "category": "information",
            "confidence": 0.30,
            "matched_signals": [],
            "method": "default",
        }


# ---------------------------------------------------------------------------
# Resolution Agent
# ---------------------------------------------------------------------------

# Resolution plans: maps issue category to ordered list of tool steps
_RESOLUTION_PLANS: Dict[str, List[Dict[str, Any]]] = {
    "billing": [
        {"tool": "get_customer",             "risk": "INFORMATIONAL", "description": "Verify customer identity"},
        {"tool": "get_order",                "risk": "INFORMATIONAL", "description": "Retrieve order details"},
        {"tool": "check_refund_eligibility", "risk": "ACTIONABLE",   "description": "Check refund eligibility"},
        {"tool": "request_refund",           "risk": "BINDING",      "description": "Process refund", "requires_approval": True},
        {"tool": "create_ticket",            "risk": "ACTIONABLE",   "description": "Create support ticket"},
    ],
    "delivery": [
        {"tool": "get_customer",    "risk": "INFORMATIONAL", "description": "Verify customer identity"},
        {"tool": "get_order",       "risk": "INFORMATIONAL", "description": "Retrieve order details"},
        {"tool": "get_order_status","risk": "INFORMATIONAL", "description": "Check current delivery status"},
        {"tool": "create_ticket",   "risk": "ACTIONABLE",   "description": "Create delivery investigation ticket"},
    ],
    "technical": [
        {"tool": "get_customer",        "risk": "INFORMATIONAL", "description": "Verify customer identity"},
        {"tool": "get_customer_history","risk": "INFORMATIONAL", "description": "Check prior technical issues"},
        {"tool": "create_ticket",       "risk": "ACTIONABLE",   "description": "Log technical support ticket"},
    ],
    "account": [
        {"tool": "get_customer",        "risk": "INFORMATIONAL", "description": "Verify customer identity"},
        {"tool": "get_customer_history","risk": "INFORMATIONAL", "description": "Review account history"},
        {"tool": "create_ticket",       "risk": "ACTIONABLE",   "description": "Create account support ticket"},
    ],
    "fraud": [
        {"tool": "get_customer",             "risk": "INFORMATIONAL", "description": "Verify customer identity"},
        {"tool": "get_customer_history",     "risk": "INFORMATIONAL", "description": "Review recent activity"},
        {"tool": "escalate_to_human",        "risk": "BINDING",      "description": "Escalate to fraud team", "requires_approval": True},
    ],
    "complaint": [
        {"tool": "get_customer",        "risk": "INFORMATIONAL", "description": "Verify customer identity"},
        {"tool": "get_customer_history","risk": "INFORMATIONAL", "description": "Review complaint history"},
        {"tool": "create_ticket",       "risk": "ACTIONABLE",   "description": "Log formal complaint"},
        {"tool": "escalate_to_human",   "risk": "BINDING",      "description": "Escalate to customer relations", "requires_approval": True},
    ],
    "information": [
        {"tool": "search_knowledge_base", "risk": "INFORMATIONAL", "description": "Search knowledge base"},
    ],
}


class ResolutionAgent:
    """Plans retrieval and tool calls for a classified issue."""

    def plan(
        self,
        category: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Return an ordered list of tool steps for the given issue category.

        Each step dict contains:
            tool            — tool name
            risk            — risk tier string
            description     — human-readable step description
            requires_approval — True for BINDING steps
            status          — "pending" initially
            result          — None initially
            evidence_ref    — None initially
        """
        base_plan = _RESOLUTION_PLANS.get(category, _RESOLUTION_PLANS["information"])
        # Clone so the original template is not mutated
        return [
            {
                **step,
                "requires_approval": step.get("requires_approval", False),
                "status": "pending",
                "result": None,
                "evidence_ref": None,
            }
            for step in base_plan
        ]


# ---------------------------------------------------------------------------
# Compliance Agent
# ---------------------------------------------------------------------------

class ComplianceAgent:
    """Thin façade over ComplianceVerifier — exposes it as a sub-agent.

    Does NOT duplicate any verification logic.  The ComplianceVerifier
    already implements all 4 check dimensions (policy, unsupported commitment,
    memory consistency, transcript consistency).
    """

    def __init__(self) -> None:
        self._verifier = ComplianceVerifier()

    def check(
        self,
        draft_text: str,
        caller_id: str = "unknown",
        call_id: str = "unknown",
        caller_utterance: Optional[str] = None,
        verified_facts: Optional[List[TemporalMemoryEvent]] = None,
        executed_tools: Optional[List[ToolExecutionRecord]] = None,
    ) -> VerifierVerdict:
        """Delegate to ComplianceVerifier and return its VerifierVerdict."""
        return self._verifier.verify(
            draft_text=draft_text,
            caller_id=caller_id,
            call_id=call_id,
            caller_utterance=caller_utterance,
            verified_facts=verified_facts,
            executed_tools=executed_tools,
        )
