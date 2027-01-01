"""Business tool implementations for ASTRA's guarded tool registry.

All tools use deterministic seeded data (dict lookups) so the same customer /
order / payment IDs always return consistent results — no external HTTP calls
required.  Each tool carries a ``RISK_TIER`` annotation used by the registry
and the agent orchestrator to decide whether human approval is needed before
execution.

Risk tier mapping (mirrors CommitmentRiskTier):
    INFORMATIONAL  — read-only, no side-effects
    ACTIONABLE     — state-reading with possible side-effects (ticket writes)
    BINDING        — financial / irreversible changes; require approval gate
"""

import time
import hashlib
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

# ---------------------------------------------------------------------------
# Deterministic seed data
# ---------------------------------------------------------------------------

_CUSTOMERS: Dict[str, Dict[str, Any]] = {
    "C4521": {
        "customer_id": "C4521",
        "name": "Rahul Verma",
        "email": "rahul.verma@example.com",
        "tier": "premium",
        "account_active": True,
        "created_at": "2024-03-12",
        "phone": "+91-98765-43210",
        "address": "12 MG Road, Bangalore, KA 560001",
        "open_cases": 1,
        "lifetime_value": 14820.00,
    },
    "C1001": {
        "customer_id": "C1001",
        "name": "Priya Sharma",
        "email": "priya.sharma@example.com",
        "tier": "standard",
        "account_active": True,
        "created_at": "2025-01-08",
        "phone": "+91-87654-32109",
        "address": "45 Connaught Place, New Delhi, DL 110001",
        "open_cases": 0,
        "lifetime_value": 3200.00,
    },
    "C2200": {
        "customer_id": "C2200",
        "name": "Arjun Nair",
        "email": "arjun.nair@example.com",
        "tier": "enterprise",
        "account_active": True,
        "created_at": "2023-07-22",
        "phone": "+91-76543-21098",
        "address": "78 Jubilee Hills, Hyderabad, TS 500033",
        "open_cases": 2,
        "lifetime_value": 89000.00,
    },
}

_ORDERS: Dict[str, Dict[str, Any]] = {
    "A81": {
        "order_id": "A81",
        "customer_id": "C4521",
        "status": "delivered",
        "items": [{"name": "Wireless Noise-Canceling Headphones", "qty": 1, "price": 149.99}],
        "total": 149.99,
        "currency": "USD",
        "placed_at": "2026-09-01",
        "delivered_at": "2026-09-05",
        "payment_id": "P19",
        "payment_status": "pending",          # mismatch — drives the demo scenario
        "eligible_for_return": True,
        "return_deadline": "2026-10-05",
    },
    "ORD-123": {
        "order_id": "ORD-123",
        "customer_id": "C1001",
        "status": "in_transit",
        "items": [{"name": "Smart Speaker Hub", "qty": 1, "price": 89.99}],
        "total": 89.99,
        "currency": "USD",
        "placed_at": "2026-09-15",
        "estimated_delivery": "2026-09-25",
        "payment_id": "P44",
        "payment_status": "completed",
        "eligible_for_return": False,
        "return_deadline": None,
    },
    "ENT-007": {
        "order_id": "ENT-007",
        "customer_id": "C2200",
        "status": "processing",
        "items": [
            {"name": "Enterprise License — 50 seats", "qty": 1, "price": 4999.00},
            {"name": "Priority Support Add-on", "qty": 1, "price": 999.00},
        ],
        "total": 5998.00,
        "currency": "USD",
        "placed_at": "2026-09-20",
        "estimated_delivery": "2026-09-23",
        "payment_id": "P77",
        "payment_status": "completed",
        "eligible_for_return": False,
        "return_deadline": None,
    },
}

_PAYMENTS: Dict[str, Dict[str, Any]] = {
    "P19": {
        "payment_id": "P19",
        "order_id": "A81",
        "customer_id": "C4521",
        "amount": 149.99,
        "currency": "USD",
        "status": "COMPLETED",
        "gateway": "Stripe",
        "settled_at": "2026-09-01T14:23:11Z",
        "refund_id": None,
    },
    "P44": {
        "payment_id": "P44",
        "order_id": "ORD-123",
        "customer_id": "C1001",
        "amount": 89.99,
        "currency": "USD",
        "status": "COMPLETED",
        "gateway": "Razorpay",
        "settled_at": "2026-09-15T09:11:04Z",
        "refund_id": None,
    },
    "P77": {
        "payment_id": "P77",
        "order_id": "ENT-007",
        "customer_id": "C2200",
        "amount": 5998.00,
        "currency": "USD",
        "status": "COMPLETED",
        "gateway": "Stripe",
        "settled_at": "2026-09-20T16:45:00Z",
        "refund_id": None,
    },
}

_TICKETS: Dict[str, Dict[str, Any]] = {}

# ---------------------------------------------------------------------------
# Risk tier annotations (used by registry and orchestrator)
# ---------------------------------------------------------------------------

RISK_TIER = {
    # Customer domain
    "get_customer":             "INFORMATIONAL",
    "get_customer_history":     "INFORMATIONAL",
    # Order domain
    "get_order":                "INFORMATIONAL",
    "get_order_status":         "INFORMATIONAL",
    # Support domain
    "create_ticket":            "ACTIONABLE",
    "update_ticket":            "ACTIONABLE",
    "get_ticket":               "INFORMATIONAL",
    # Billing domain
    "check_refund_eligibility": "ACTIONABLE",
    "request_refund":           "BINDING",          # requires human approval
    # Agent coordination
    "schedule_callback":        "ACTIONABLE",
    "escalate_to_human":        "BINDING",           # requires human approval
}


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

async def get_customer(customer_id: str) -> Dict[str, Any]:
    """Retrieve customer profile from CRM. INFORMATIONAL — no side-effects."""
    record = _CUSTOMERS.get(customer_id.upper())
    if record:
        return {"found": True, **record}
    return {
        "found": False,
        "customer_id": customer_id,
        "error": f"Customer '{customer_id}' not found in CRM.",
    }


async def get_customer_history(
    customer_id: str,
    limit: int = 10,
) -> Dict[str, Any]:
    """Return a customer's recent interaction history. INFORMATIONAL."""
    cust = _CUSTOMERS.get(customer_id.upper())
    if not cust:
        return {"found": False, "customer_id": customer_id, "history": []}

    # Deterministic synthetic history based on customer_id hash
    seed = int(hashlib.md5(customer_id.encode()).hexdigest(), 16) % 1000
    history = []
    base_date = datetime(2026, 9, 1)
    event_types = ["order_placed", "support_call", "ticket_created",
                   "refund_requested", "delivery_confirmed"]
    for i in range(min(limit, 5)):
        ev_type = event_types[(seed + i) % len(event_types)]
        history.append({
            "event_id": f"EVT-{seed + i * 7}",
            "event_type": ev_type,
            "timestamp": (base_date - timedelta(days=i * 3)).isoformat(),
            "summary": f"{ev_type.replace('_', ' ').capitalize()} event",
        })
    return {"found": True, "customer_id": customer_id, "history": history}


async def get_order(order_id: str) -> Dict[str, Any]:
    """Retrieve full order details. INFORMATIONAL."""
    record = _ORDERS.get(order_id.upper())
    if record:
        return {"found": True, **record}
    return {
        "found": False,
        "order_id": order_id,
        "error": f"Order '{order_id}' not found.",
    }


async def get_order_status(order_id: str) -> Dict[str, Any]:
    """Return just the status fields of an order. INFORMATIONAL."""
    record = _ORDERS.get(order_id.upper())
    if record:
        return {
            "found": True,
            "order_id": record["order_id"],
            "status": record["status"],
            "payment_status": record["payment_status"],
            "payment_id": record["payment_id"],
            "delivered_at": record.get("delivered_at"),
            "estimated_delivery": record.get("estimated_delivery"),
        }
    return {"found": False, "order_id": order_id, "error": "Order not found."}


async def create_ticket(
    caller_id: str,
    title: str,
    severity: str = "medium",
    case_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a support ticket. ACTIONABLE — writes to ticket store."""
    ticket_id = f"TCK-{int(time.time()) % 100000:05d}"
    ticket = {
        "ticket_id": ticket_id,
        "caller_id": caller_id,
        "case_id": case_id,
        "title": title,
        "severity": severity,
        "status": "open",
        "created_at": datetime.utcnow().isoformat(),
        "updated_at": datetime.utcnow().isoformat(),
        "notes": [],
    }
    _TICKETS[ticket_id] = ticket
    return ticket


async def update_ticket(
    ticket_id: str,
    status: str,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Update a ticket's status and notes. ACTIONABLE."""
    ticket = _TICKETS.get(ticket_id)
    if not ticket:
        return {"found": False, "ticket_id": ticket_id, "error": "Ticket not found."}
    ticket["status"] = status
    ticket["updated_at"] = datetime.utcnow().isoformat()
    if notes:
        ticket["notes"].append({
            "text": notes,
            "timestamp": datetime.utcnow().isoformat(),
        })
    return {"found": True, **ticket}


async def get_ticket(ticket_id: str) -> Dict[str, Any]:
    """Retrieve a ticket by ID. INFORMATIONAL."""
    ticket = _TICKETS.get(ticket_id)
    if ticket:
        return {"found": True, **ticket}
    return {"found": False, "ticket_id": ticket_id, "error": "Ticket not found."}


def orders_of(customer_id: str) -> list[str]:
    """Order numbers on this customer's account."""
    return [k for k, o in _ORDERS.items() if o["customer_id"] == customer_id.upper()]


async def check_refund_eligibility(
    order_id: str,
    customer_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Check whether an order is eligible for refund. ACTIONABLE — read-only."""
    order = _ORDERS.get(order_id.upper())
    if not order or (customer_id and order["customer_id"] != customer_id.upper()):
        return {
            "eligible": False,
            "order_id": order_id,
            "reason": "Order not found.",
        }

    payment = _PAYMENTS.get(order.get("payment_id", ""))
    payment_completed = payment and payment["status"] == "COMPLETED"
    order_delivered = order["status"] == "delivered"
    within_window = order.get("eligible_for_return", False)
    payment_mismatch = (
        order["payment_status"] != "completed" and payment_completed
    )

    refunded = bool(payment and payment["refund_id"])
    eligible = bool(within_window and payment_completed and not refunded)
    reason_parts = []
    if payment_mismatch:
        reason_parts.append("payment_mismatch: payment settled but order status not updated")
    if not within_window:
        reason_parts.append("return window expired" if order_delivered else "it has not been delivered yet")
    if not payment_completed:
        reason_parts.append("payment not confirmed in billing system")
    if refunded:
        reason_parts.append("it was already refunded")

    return {
        "eligible": eligible,
        "order_id": order_id,
        "order_status": order["status"],
        "payment_status": payment["status"] if payment else "unknown",
        "payment_mismatch": payment_mismatch,
        "return_deadline": order.get("return_deadline"),
        "refund_amount": order["total"] if eligible else 0.0,
        "reason": "; ".join(reason_parts) if reason_parts else "eligible for refund",
        "recommended_action": "request_refund" if eligible else "deny_refund",
    }


async def request_refund(
    order_id: str,
    customer_id: str,
    amount: float,
    reason: str,
    approved_by: Optional[str] = None,
    evidence_ref: Optional[str] = None,
) -> Dict[str, Any]:
    """Process a refund. BINDING — requires human approval + evidence_ref.

    The registry enforces that this tool is only called when:
      policy_approved=True AND evidence_ref is not None.
    Whoever calls it, the order decides: its owner, its total, its return window, and one refund per order.
    """
    order = _ORDERS.get(order_id.upper())
    if not order or order["customer_id"] != customer_id.upper():
        return {"success": False, "error": f"Order '{order_id}' not found."}
    if not 0 < amount <= order["total"]:      # also refuses "not a number"
        return {"success": False, "error": f"The amount must be above 0 and at most {order['total']}."}

    payment = _PAYMENTS[order["payment_id"]] if order.get("payment_id") in _PAYMENTS else None
    repeated = bool(payment and payment["refund_id"])
    if not repeated:
        check = await check_refund_eligibility(order_id, customer_id)
        if not check["eligible"]:
            return {"success": False, "error": f"Order {order['order_id']} cannot be refunded: {check['reason']}."}
        payment.update(refund_id=f"REF-{int(time.time()) % 100000:05d}", refunded=amount)
    refund_id, amount = payment["refund_id"], payment["refunded"]

    return {
        "success": True,
        "refund_id": refund_id,
        "order_id": order_id,
        "customer_id": customer_id,
        "amount_refunded": amount,
        "already_refunded": repeated,
        "currency": order.get("currency", "USD"),
        "reason": reason,
        "approved_by": approved_by or "system",
        "evidence_ref": evidence_ref,
        "eta_days": "3-5 business days",
        "processed_at": datetime.utcnow().isoformat(),
    }


async def schedule_callback(
    customer_id: str,
    case_id: str,
    reason: str,
    scheduled_at: Optional[str] = None,
    channel: str = "voice",
) -> Dict[str, Any]:
    """Schedule a follow-up callback. ACTIONABLE."""
    cb_time = scheduled_at or (
        datetime.utcnow() + timedelta(hours=24)
    ).isoformat()
    return {
        "callback_id": f"CB-{int(time.time()) % 100000:05d}",
        "customer_id": customer_id,
        "case_id": case_id,
        "reason": reason,
        "scheduled_at": cb_time,
        "channel": channel,
        "status": "scheduled",
    }


async def escalate_to_human(
    customer_id: str,
    case_id: str,
    reason: str,
    summary: str,
    evidence_refs: Optional[list] = None,
    priority: str = "normal",
) -> Dict[str, Any]:
    """Escalate case to a human agent queue. BINDING — irreversible queue entry."""
    return {
        "escalation_id": f"ESC-{int(time.time()) % 100000:05d}",
        "customer_id": customer_id,
        "case_id": case_id,
        "reason": reason,
        "summary": summary,
        "evidence_refs": evidence_refs or [],
        "priority": priority,
        "queue_position": 3,
        "estimated_wait_min": 8,
        "escalated_at": datetime.utcnow().isoformat(),
        "status": "queued",
    }
