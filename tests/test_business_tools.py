"""Tests for the business tool suite (Phase 1).

Verifies that all 11 tools return correctly structured results and that
the ToolRegistry properly enforces the BINDING gate.
"""

import asyncio
import pytest

from src.tools.registry import ToolRegistry
from src.tools.business_tools import (
    get_customer, get_customer_history, get_order, get_order_status,
    check_refund_eligibility, request_refund, create_ticket, update_ticket,
    get_ticket, schedule_callback, escalate_to_human,
)


# ── Data retrieval tools ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_customer_known():
    result = await get_customer("C4521")
    assert result["found"] is True
    assert result["customer_id"] == "C4521"
    assert result["tier"] == "premium"


@pytest.mark.asyncio
async def test_get_customer_unknown():
    result = await get_customer("UNKNOWN99")
    assert result["found"] is False
    assert "error" in result


@pytest.mark.asyncio
async def test_get_customer_history():
    result = await get_customer_history("C4521", limit=3)
    assert result["found"] is True
    assert isinstance(result["history"], list)
    assert len(result["history"]) <= 3


@pytest.mark.asyncio
async def test_get_order_known():
    result = await get_order("A81")
    assert result["found"] is True
    assert result["order_id"] == "A81"
    assert result["status"] == "delivered"


@pytest.mark.asyncio
async def test_get_order_unknown():
    result = await get_order("NONEXISTENT-ORDER")
    assert result["found"] is False


@pytest.mark.asyncio
async def test_get_order_status():
    result = await get_order_status("A81")
    assert result["found"] is True
    assert "status" in result
    assert "payment_status" in result


# ── Ticket tools ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_and_retrieve_ticket():
    create_result = await create_ticket(
        caller_id="C4521",
        title="Payment not reflected",
        severity="high",
    )
    ticket_id = create_result["ticket_id"]
    assert ticket_id.startswith("TCK-")
    assert create_result["status"] == "open"

    get_result = await get_ticket(ticket_id)
    assert get_result["found"] is True
    assert get_result["ticket_id"] == ticket_id


@pytest.mark.asyncio
async def test_update_ticket():
    create_result = await create_ticket(caller_id="C1001", title="Test ticket")
    ticket_id = create_result["ticket_id"]
    update_result = await update_ticket(ticket_id=ticket_id, status="resolved", notes="Issue resolved.")
    assert update_result["found"] is True
    assert update_result["status"] == "resolved"


@pytest.mark.asyncio
async def test_get_ticket_not_found():
    result = await get_ticket("TCK-99999")
    assert result["found"] is False


# ── Refund eligibility ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_check_refund_eligibility_eligible():
    result = await check_refund_eligibility("A81", customer_id="C4521")
    assert isinstance(result["eligible"], bool)
    assert "order_id" in result
    assert "payment_status" in result
    assert "recommended_action" in result


@pytest.mark.asyncio
async def test_check_refund_eligibility_not_found():
    result = await check_refund_eligibility("NOORDER")
    assert result["eligible"] is False
    assert "reason" in result


# ── Registry BINDING gate ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_registry_binding_gate_blocks_without_evidence_ref():
    """BINDING tools must fail gracefully without an evidence_ref."""
    registry = ToolRegistry()
    record = await registry.execute(
        tool_name="request_refund",
        call_id="test_call",
        arguments={"order_id": "A81", "customer_id": "C4521", "amount": 149.99, "reason": "test"},
        policy_approved=True,
        evidence_ref=None,   # No evidence_ref — should be blocked
    )
    assert record.error is not None
    assert "evidence_ref" in record.error
    assert record.result is None


@pytest.mark.asyncio
async def test_registry_binding_gate_passes_with_evidence_ref():
    """BINDING tools succeed when evidence_ref is provided."""
    registry = ToolRegistry()
    record = await registry.execute(
        tool_name="request_refund",
        call_id="test_call",
        arguments={"order_id": "A81", "customer_id": "C4521", "amount": 149.99, "reason": "payment_mismatch"},
        policy_approved=True,
        evidence_ref="EVT-testref123",
    )
    assert record.error is None
    assert record.result is not None
    assert record.result["success"] is True
    assert "refund_id" in record.result


@pytest.mark.asyncio
async def test_registry_policy_gate_blocks():
    """policy_approved=False must block all tools."""
    registry = ToolRegistry()
    record = await registry.execute(
        tool_name="get_customer",
        call_id="test_call",
        arguments={"customer_id": "C4521"},
        policy_approved=False,
    )
    assert record.error is not None
    assert record.result is None


@pytest.mark.asyncio
async def test_registry_lists_all_tools():
    registry = ToolRegistry()
    tools = registry.list_tools()
    # 11 business tools + 3 legacy stubs
    assert len(tools) >= 11
    # Check key tools present
    for name in ["get_customer", "request_refund", "escalate_to_human"]:
        assert name in tools
    # Check risk tiers
    assert tools["request_refund"] == "BINDING"
    assert tools["escalate_to_human"] == "BINDING"
    assert tools["get_customer"] == "INFORMATIONAL"
