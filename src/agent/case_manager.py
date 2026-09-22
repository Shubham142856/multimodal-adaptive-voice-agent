"""Case Manager — case lifecycle state machine for MAVA.

Manages the Case Lifecycle:
    OPEN → TRIAGED → INVESTIGATING → ACTION_REQUIRED → VERIFYING → RESOLVED → FOLLOW_UP

Each state transition is:
  1. Persisted to the SQLite 'cases' table.
  2. Emitted as a structured timeline event to 'case_timeline_events'.
  3. Logged for the audit trail.

The CaseManager is intentionally thin — it does not contain any LLM or
retrieval logic.  It is a pure state machine used by the AgentOrchestrator.
"""

import logging
import time
import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from src.memory.store import MemoryStore

logger = logging.getLogger(__name__)


class CaseStatus(str, Enum):
    """Case lifecycle states."""
    OPEN             = "open"
    TRIAGED          = "triaged"
    INVESTIGATING    = "investigating"
    ACTION_REQUIRED  = "action_required"   # BINDING action awaiting human approval
    VERIFYING        = "verifying"
    RESOLVED         = "resolved"
    FOLLOW_UP        = "follow_up"
    ESCALATED        = "escalated"


# Valid transitions from each state
_TRANSITIONS: Dict[str, List[str]] = {
    CaseStatus.OPEN:            [CaseStatus.TRIAGED, CaseStatus.ESCALATED],
    CaseStatus.TRIAGED:         [CaseStatus.INVESTIGATING, CaseStatus.ESCALATED],
    CaseStatus.INVESTIGATING:   [CaseStatus.ACTION_REQUIRED, CaseStatus.VERIFYING, CaseStatus.ESCALATED],
    CaseStatus.ACTION_REQUIRED: [CaseStatus.VERIFYING, CaseStatus.ESCALATED, CaseStatus.INVESTIGATING],
    CaseStatus.VERIFYING:       [CaseStatus.RESOLVED, CaseStatus.INVESTIGATING, CaseStatus.ESCALATED],
    CaseStatus.RESOLVED:        [CaseStatus.FOLLOW_UP],
    CaseStatus.FOLLOW_UP:       [CaseStatus.RESOLVED, CaseStatus.INVESTIGATING],
    CaseStatus.ESCALATED:       [],
}


class CaseManager:
    """Manages case lifecycle state and timeline events in SQLite."""

    def __init__(self, memory_store: Optional[MemoryStore] = None) -> None:
        self.store = memory_store or MemoryStore()

    # ── Case creation ──────────────────────────────────────────────────────

    def create_case(
        self,
        customer_id: str,
        call_id: str,
        utterance: str,
        issue_type: str = "unknown",
    ) -> Dict[str, Any]:
        """Create a new case and persist to the cases table."""
        case_id = f"MAVA-{uuid.uuid4().hex[:6].upper()}"
        now = datetime.utcnow().isoformat()

        with self.store._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO cases (
                    case_id, customer_id, call_id, status, issue_type,
                    utterance, risk_level, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (case_id, customer_id, call_id, CaseStatus.OPEN,
                 issue_type, utterance, "unknown", now, now),
            )
            conn.commit()

        self._add_timeline_event(
            case_id=case_id,
            event_type="case_created",
            description=f"Case created from utterance: \"{utterance[:120]}\"",
            provenance="agent_inference",
        )
        logger.info("Case %s created for customer %s", case_id, customer_id)
        return self.get_case(case_id)

    # ── State transitions ──────────────────────────────────────────────────

    def transition(
        self,
        case_id: str,
        new_status: str,
        reason: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Advance the case to a new lifecycle state."""
        case = self.get_case(case_id)
        current = case["status"]

        allowed = _TRANSITIONS.get(current, [])
        if new_status not in allowed:
            raise ValueError(
                f"Invalid transition: {current} → {new_status}. "
                f"Allowed: {allowed}"
            )

        now = datetime.utcnow().isoformat()
        with self.store._get_connection() as conn:
            conn.execute(
                "UPDATE cases SET status=?, updated_at=? WHERE case_id=?",
                (new_status, now, case_id),
            )
            conn.commit()

        self._add_timeline_event(
            case_id=case_id,
            event_type="status_change",
            description=f"{current} → {new_status}" + (f": {reason}" if reason else ""),
            provenance="agent_inference",
            metadata=metadata,
        )
        logger.info("Case %s: %s → %s", case_id, current, new_status)
        return self.get_case(case_id)

    # ── Timeline events ────────────────────────────────────────────────────

    def _add_timeline_event(
        self,
        case_id: str,
        event_type: str,
        description: str,
        provenance: str = "agent_inference",
        tool_name: Optional[str] = None,
        evidence_ref: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> int:
        """Append a structured event to the case timeline."""
        import json
        now = datetime.utcnow().isoformat()
        with self.store._get_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO case_timeline_events (
                    case_id, event_type, description, provenance,
                    tool_name, evidence_ref, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    case_id, event_type, description, provenance,
                    tool_name, evidence_ref,
                    json.dumps(metadata) if metadata else None,
                    now,
                ),
            )
            conn.commit()
            return cur.lastrowid

    def add_investigation_step(
        self,
        case_id: str,
        tool_name: str,
        description: str,
        result: Optional[Dict[str, Any]] = None,
        provenance: str = "tool_verified",
        evidence_ref: Optional[str] = None,
        success: bool = True,
    ) -> int:
        """Record a tool-execution step in the case timeline."""
        status_icon = "✓" if success else "⚠"
        full_desc = f"{status_icon} {description}"
        return self._add_timeline_event(
            case_id=case_id,
            event_type="investigation_step",
            description=full_desc,
            provenance=provenance,
            tool_name=tool_name,
            evidence_ref=evidence_ref,
            metadata={"result_summary": str(result)[:300]} if result else None,
        )

    def add_approval_request(
        self,
        case_id: str,
        tool_name: str,
        action_summary: str,
        evidence_refs: List[str],
        amount: Optional[float] = None,
    ) -> int:
        """Record a BINDING action that is awaiting human approval."""
        return self._add_timeline_event(
            case_id=case_id,
            event_type="approval_required",
            description=f"⚠ BINDING: {action_summary}",
            provenance="agent_inference",
            tool_name=tool_name,
            metadata={
                "evidence_refs": evidence_refs,
                "amount": amount,
                "requires_approval": True,
            },
        )

    # ── Read operations ────────────────────────────────────────────────────

    def get_case(self, case_id: str) -> Dict[str, Any]:
        """Retrieve a case record by ID."""
        with self.store._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM cases WHERE case_id=?", (case_id,)
            ).fetchone()
        if not row:
            raise KeyError(f"Case '{case_id}' not found.")
        return dict(row)

    def get_case_timeline(self, case_id: str) -> List[Dict[str, Any]]:
        """Retrieve ordered timeline events for a case."""
        with self.store._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM case_timeline_events WHERE case_id=? ORDER BY id ASC",
                (case_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_customer_cases(self, customer_id: str) -> List[Dict[str, Any]]:
        """Retrieve all cases for a customer."""
        with self.store._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM cases WHERE customer_id=? ORDER BY created_at DESC",
                (customer_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_case_field(self, case_id: str, field: str, value: Any) -> None:
        """Update a single field on a case record."""
        allowed_fields = {
            "issue_type", "risk_level", "next_action",
            "pending_tool", "pending_evidence_refs", "resolved_by",
        }
        if field not in allowed_fields:
            raise ValueError(f"Field '{field}' is not updatable via this method.")
        now = datetime.utcnow().isoformat()
        with self.store._get_connection() as conn:
            conn.execute(
                f"UPDATE cases SET {field}=?, updated_at=? WHERE case_id=?",
                (value, now, case_id),
            )
            conn.commit()
