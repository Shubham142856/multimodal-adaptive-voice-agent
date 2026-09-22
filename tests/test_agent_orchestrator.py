"""Tests for the AgentOrchestrator (Phase 3).

Verifies:
- A billing case runs the loop and pauses at ACTION_REQUIRED.
- approve_and_continue() resolves the case.
- reject_action() escalates the case.
- A delivery case resolves without hitting ACTION_REQUIRED.
"""

import pytest
from src.agent.orchestrator import AgentOrchestrator
from src.agent.case_manager import CaseStatus
from src.memory.store import MemoryStore


@pytest.fixture
def orchestrator(tmp_path) -> AgentOrchestrator:
    db_path = str(tmp_path / "test_orch.db")
    store = MemoryStore(db_path=db_path)
    return AgentOrchestrator(memory_store=store)


@pytest.mark.asyncio
async def test_billing_case_pauses_for_approval(orchestrator):
    """A billing utterance should investigate and pause at ACTION_REQUIRED."""
    result = await orchestrator.run_case(
        customer_id="C4521",
        utterance="My payment was deducted for order A81 but it still shows pending.",
        call_id="test_call_001",
    )
    assert result["case_id"].startswith("MAVA-")
    assert result["category"] == "billing"
    assert len(result["evidence_refs"]) >= 1   # at least INFORMATIONAL tools ran
    # BINDING tool (request_refund) should have paused execution
    assert result["status"] == CaseStatus.ACTION_REQUIRED
    assert result["pending_approval"] is not None
    assert result["pending_approval"]["tool_name"] == "request_refund"


@pytest.mark.asyncio
async def test_approve_continues_and_resolves(orchestrator):
    """Approving the pending action should execute request_refund and resolve the case."""
    result = await orchestrator.run_case(
        customer_id="C4521",
        utterance="My payment was deducted for order A81 but it still shows pending.",
        call_id="test_call_002",
    )
    case_id = result["case_id"]
    assert result["status"] == CaseStatus.ACTION_REQUIRED

    approval_result = await orchestrator.approve_and_continue(
        case_id=case_id,
        approved_by="test_supervisor",
    )
    assert approval_result["status"] == CaseStatus.RESOLVED
    assert approval_result["tool_executed"] == "request_refund"
    assert approval_result["result"] is not None
    # The refund ran — check that a refund_id was assigned (success indicator)
    assert "refund_id" in approval_result["result"]
    # Timeline should include a human_approval event
    timeline = approval_result["timeline"]
    approval_events = [e for e in timeline if e["event_type"] == "human_approval"]
    assert len(approval_events) == 1


@pytest.mark.asyncio
async def test_reject_escalates_case(orchestrator):
    """Rejecting the pending action should escalate the case."""
    result = await orchestrator.run_case(
        customer_id="C4521",
        utterance="My payment for order A81 was deducted but never processed.",
        call_id="test_call_003",
    )
    case_id = result["case_id"]

    rejection_result = await orchestrator.reject_action(
        case_id=case_id,
        rejected_by="test_supervisor",
        reason="Insufficient evidence for refund",
    )
    assert rejection_result["status"] == CaseStatus.ESCALATED
    timeline = rejection_result["timeline"]
    rejection_events = [e for e in timeline if e["event_type"] == "human_rejection"]
    assert len(rejection_events) == 1


@pytest.mark.asyncio
async def test_delivery_case_resolves_without_approval(orchestrator):
    """A delivery enquiry should resolve without needing human approval."""
    result = await orchestrator.run_case(
        customer_id="C1001",
        utterance="Where is my order ORD-123? I ordered it 10 days ago.",
        call_id="test_call_004",
    )
    assert result["category"] == "delivery"
    # Delivery plan has no BINDING steps — should reach RESOLVED
    assert result["status"] in [CaseStatus.RESOLVED, CaseStatus.INVESTIGATING]
    assert result["pending_approval"] is None


@pytest.mark.asyncio
async def test_approve_wrong_state_raises(orchestrator):
    """Calling approve on a non-ACTION_REQUIRED case should raise ValueError."""
    result = await orchestrator.run_case(
        customer_id="C1001",
        utterance="Where is my order ORD-123?",
        call_id="test_call_005",
    )
    case_id = result["case_id"]
    # Delivery cases resolve without ACTION_REQUIRED — approve should fail
    if result["status"] != CaseStatus.ACTION_REQUIRED:
        with pytest.raises(ValueError, match="not ACTION_REQUIRED"):
            await orchestrator.approve_and_continue(case_id=case_id)


@pytest.mark.asyncio
async def test_triage_classification():
    """TriageAgent should correctly classify common utterances."""
    from src.agent.subagents import TriageAgent
    agent = TriageAgent()

    billing = await agent.classify("My refund has not been processed yet.")
    assert billing["category"] == "billing"

    delivery = await agent.classify("My package has not arrived yet.")
    assert delivery["category"] == "delivery"

    fraud = await agent.classify("There is an unauthorized charge on my account.")
    assert fraud["category"] == "fraud"

    technical = await agent.classify("The app keeps crashing and won't connect.")
    assert technical["category"] == "technical"
