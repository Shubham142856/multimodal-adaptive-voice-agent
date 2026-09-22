"""Guarded tool execution framework with policy verification and structured audit records.

All 11 business tools are registered here with risk-tier annotations.  The
registry enforces two invariants at execution time:

1. POLICY GATE — any tool called with policy_approved=False is blocked and
   returns an error ToolExecutionRecord without calling the underlying function.

2. BINDING GATE — tools annotated BINDING (request_refund, escalate_to_human)
   additionally require a non-None evidence_ref argument.  This implements the
   Commitment Safety Invariant: BINDING utterances must register a backing
   evidence ID before execution is permitted.
"""

import time
from typing import Any, Callable, Dict, Optional, Set
from src.models.contracts import ToolExecutionRecord


# Tools that require human approval + a backing evidence_ref
_BINDING_TOOLS: Set[str] = {"request_refund", "escalate_to_human"}


class ToolRegistry:
    """Registry of guarded tools ensuring strict argument validation and policy checking."""

    def __init__(self) -> None:
        self._tools: Dict[str, Callable] = {}
        self._risk_tiers: Dict[str, str] = {}
        self._register_all_tools()

    def register(self, name: str, func: Callable, risk_tier: str = "INFORMATIONAL") -> None:
        """Register a guarded tool with its risk tier annotation."""
        self._tools[name] = func
        self._risk_tiers[name] = risk_tier

    def get_risk_tier(self, tool_name: str) -> str:
        """Return the risk tier for a registered tool."""
        return self._risk_tiers.get(tool_name, "INFORMATIONAL")

    def list_tools(self) -> Dict[str, str]:
        """Return a {tool_name: risk_tier} mapping of all registered tools."""
        return dict(self._risk_tiers)

    def _register_all_tools(self) -> None:
        """Register all business and legacy tools with risk annotations."""
        from src.tools.business_tools import (
            RISK_TIER,
            get_customer,
            get_customer_history,
            get_order,
            get_order_status,
            create_ticket,
            update_ticket,
            get_ticket,
            check_refund_eligibility,
            request_refund,
            schedule_callback,
            escalate_to_human,
        )
        # Business tool suite (Phase 1)
        self.register("get_customer",             get_customer,             RISK_TIER["get_customer"])
        self.register("get_customer_history",     get_customer_history,     RISK_TIER["get_customer_history"])
        self.register("get_order",                get_order,                RISK_TIER["get_order"])
        self.register("get_order_status",         get_order_status,         RISK_TIER["get_order_status"])
        self.register("create_ticket",            create_ticket,            RISK_TIER["create_ticket"])
        self.register("update_ticket",            update_ticket,            RISK_TIER["update_ticket"])
        self.register("get_ticket",               get_ticket,               RISK_TIER["get_ticket"])
        self.register("check_refund_eligibility", check_refund_eligibility, RISK_TIER["check_refund_eligibility"])
        self.register("request_refund",           request_refund,           RISK_TIER["request_refund"])
        self.register("schedule_callback",        schedule_callback,        RISK_TIER["schedule_callback"])
        self.register("escalate_to_human",        escalate_to_human,        RISK_TIER["escalate_to_human"])

        # Legacy stubs kept for backward compatibility with existing tests/API
        self.register("order_lookup",   self._tool_order_lookup,   "INFORMATIONAL")
        self.register("ticket_create",  self._tool_ticket_create,  "ACTIONABLE")
        self.register("ticket_update",  self._tool_ticket_update,  "ACTIONABLE")

    async def execute(
        self,
        tool_name: str,
        call_id: str,
        arguments: Dict[str, Any],
        policy_approved: bool = True,
        evidence_ref: Optional[str] = None,
    ) -> ToolExecutionRecord:
        """Execute a tool with policy verification and time audit.

        Invariants enforced (in order):
          1. policy_approved must be True.
          2. BINDING tools additionally require evidence_ref to be set.
          3. Tool must exist in registry.
        """
        start_time = time.perf_counter()

        # ── Gate 1: policy approval ────────────────────────────────────────
        if not policy_approved:
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=False,
                error="Tool execution blocked by safety policy check.",
                execution_time_ms=(time.perf_counter() - start_time) * 1000,
            )

        # ── Gate 2: BINDING tools require evidence_ref ─────────────────────
        if tool_name in _BINDING_TOOLS and not evidence_ref:
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=True,
                error=(
                    f"BINDING tool '{tool_name}' requires a backing evidence_ref. "
                    "Obtain tool-verified evidence before execution."
                ),
                execution_time_ms=(time.perf_counter() - start_time) * 1000,
            )

        # ── Gate 3: tool must exist ────────────────────────────────────────
        tool_fn = self._tools.get(tool_name)
        if not tool_fn:
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=True,
                error=f"Tool '{tool_name}' not found in registry.",
                execution_time_ms=(time.perf_counter() - start_time) * 1000,
            )

        # ── Execution ──────────────────────────────────────────────────────
        try:
            result = await tool_fn(**arguments) if callable(tool_fn) else {}
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=True,
                result=result,
                execution_time_ms=(time.perf_counter() - start_time) * 1000,
            )
        except Exception as exc:
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=True,
                error=f"Tool execution failed: {str(exc)}",
                execution_time_ms=(time.perf_counter() - start_time) * 1000,
            )

    # ── Legacy stub implementations (kept for backward-compat) ─────────────

    async def _tool_order_lookup(self, order_id: str, caller_id: Optional[str] = None) -> Dict[str, Any]:
        """Legacy order lookup stub — delegates to get_order."""
        from src.tools.business_tools import get_order
        return await get_order(order_id)

    async def _tool_ticket_create(self, caller_id: str, title: str, severity: str = "medium") -> Dict[str, Any]:
        """Legacy ticket creation stub — delegates to create_ticket."""
        from src.tools.business_tools import create_ticket
        return await create_ticket(caller_id=caller_id, title=title, severity=severity)

    async def _tool_ticket_update(self, ticket_id: str, status: str, notes: Optional[str] = None) -> Dict[str, Any]:
        """Legacy ticket update stub — delegates to update_ticket."""
        from src.tools.business_tools import update_ticket
        return await update_ticket(ticket_id=ticket_id, status=status, notes=notes)


# Global tool registry singleton
tool_registry = ToolRegistry()

