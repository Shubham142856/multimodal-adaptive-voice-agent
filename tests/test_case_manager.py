"""Tests for the CaseManager state machine (Phase 3).

Verifies:
- Case creation and persistence.
- All valid state transitions.
- Invalid transition guard.
- Timeline event recording.
- Approval request recording.
"""

import pytest
from src.agent.case_manager import CaseManager, CaseStatus
from src.memory.store import MemoryStore


@pytest.fixture
def cm(tmp_path) -> CaseManager:
    """CaseManager backed by a fresh in-memory SQLite database."""
    db_path = str(tmp_path / "test_astra.db")
    store = MemoryStore(db_path=db_path)
    return CaseManager(memory_store=store)


def test_create_case(cm):
    case = cm.create_case(
        customer_id="C4521",
        call_id="call_test",
        utterance="My payment was deducted but order still shows unpaid.",
    )
    assert case["case_id"].startswith("MAVA-")
    assert case["status"] == CaseStatus.OPEN
    assert case["customer_id"] == "C4521"


def test_create_case_timeline_has_created_event(cm):
    case = cm.create_case("C1001", "call_002", "Delivery not received.")
    timeline = cm.get_case_timeline(case["case_id"])
    assert len(timeline) >= 1
    assert timeline[0]["event_type"] == "case_created"


def test_valid_transition_open_to_triaged(cm):
    case = cm.create_case("C4521", "call_003", "Payment issue.")
    updated = cm.transition(case["case_id"], CaseStatus.TRIAGED, reason="Classified as billing")
    assert updated["status"] == CaseStatus.TRIAGED


def test_valid_full_lifecycle(cm):
    case = cm.create_case("C4521", "call_004", "Refund request.")
    cid = case["case_id"]
    cm.transition(cid, CaseStatus.TRIAGED)
    cm.transition(cid, CaseStatus.INVESTIGATING)
    cm.transition(cid, CaseStatus.ACTION_REQUIRED)
    cm.transition(cid, CaseStatus.VERIFYING)
    resolved = cm.transition(cid, CaseStatus.RESOLVED)
    assert resolved["status"] == CaseStatus.RESOLVED


def test_invalid_transition_raises(cm):
    case = cm.create_case("C4521", "call_005", "Test.")
    cid = case["case_id"]
    with pytest.raises(ValueError, match="Invalid transition"):
        cm.transition(cid, CaseStatus.RESOLVED)   # OPEN → RESOLVED is not valid


def test_investigation_step_recorded(cm):
    case = cm.create_case("C4521", "call_006", "Order status query.")
    cid = case["case_id"]
    cm.add_investigation_step(
        case_id=cid,
        tool_name="get_order",
        description="Retrieved order A81",
        result={"order_id": "A81", "status": "delivered"},
        provenance="tool_verified",
        evidence_ref="EVT-abc123",
        success=True,
    )
    timeline = cm.get_case_timeline(cid)
    step_events = [e for e in timeline if e["event_type"] == "investigation_step"]
    assert len(step_events) == 1
    assert step_events[0]["evidence_ref"] == "EVT-abc123"
    assert step_events[0]["tool_name"] == "get_order"


def test_approval_request_recorded(cm):
    case = cm.create_case("C4521", "call_007", "Refund request.")
    cid = case["case_id"]
    cm.add_approval_request(
        case_id=cid,
        tool_name="request_refund",
        action_summary="Process $149.99 refund for order A81",
        evidence_refs=["EVT-001", "EVT-002"],
        amount=149.99,
    )
    timeline = cm.get_case_timeline(cid)
    approval_events = [e for e in timeline if e["event_type"] == "approval_required"]
    assert len(approval_events) == 1
    assert "BINDING" in approval_events[0]["description"]


def test_get_customer_cases(cm):
    cm.create_case("C9999", "call_a", "Issue A")
    cm.create_case("C9999", "call_b", "Issue B")
    cases = cm.get_customer_cases("C9999")
    assert len(cases) == 2
    assert all(c["customer_id"] == "C9999" for c in cases)


def test_case_not_found_raises(cm):
    with pytest.raises(KeyError):
        cm.get_case("NONEXISTENT-CASE")
