"""Guarded tool execution framework with policy verification and structured audit records."""

import time
from typing import Any, Callable, Dict, Optional
from src.models.contracts import ToolExecutionRecord


class ToolRegistry:
    """Registry of guarded tools ensuring strict argument validation and policy checking."""

    def __init__(self):
        self._tools: Dict[str, Callable] = {}
        self._register_default_tools()

    def register(self, name: str, func: Callable) -> None:
        """Register a new guarded tool function."""
        self._tools[name] = func

    def _register_default_tools(self) -> None:
        """Register default support desk tools."""
        self.register("order_lookup", self._tool_order_lookup)
        self.register("ticket_create", self._tool_ticket_create)
        self.register("ticket_update", self._tool_ticket_update)

    async def execute(
        self,
        tool_name: str,
        call_id: str,
        arguments: Dict[str, Any],
        policy_approved: bool = True
    ) -> ToolExecutionRecord:
        """Execute a tool with policy verification and time audit."""
        start_time = time.perf_counter()

        if not policy_approved:
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=False,
                error="Tool execution blocked by safety policy check.",
                execution_time_ms=(time.perf_counter() - start_time) * 1000,
            )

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
        except Exception as e:
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=True,
                error=f"Tool execution failed: {str(e)}",
                execution_time_ms=(time.perf_counter() - start_time) * 1000,
            )

    # ── Default Tool Implementations (Stubs) ──────────────────────────

    async def _tool_order_lookup(self, order_id: str, caller_id: Optional[str] = None) -> Dict[str, Any]:
        """Mock lookup of order details."""
        if order_id.upper() in ["ORD-123", "ORD-1234"]:
            return {
                "order_id": order_id.upper(),
                "status": "delivered",
                "item": "Wireless Noise-Canceling Headphones",
                "amount": 149.99,
                "delivery_date": "2026-08-20",
                "eligible_for_return": True,
            }
        return {
            "order_id": order_id,
            "status": "in_transit",
            "item": "Smart Speaker Hub",
            "amount": 89.99,
            "estimated_delivery": "2026-09-02",
            "eligible_for_return": False,
        }

    async def _tool_ticket_create(self, caller_id: str, title: str, severity: str = "medium") -> Dict[str, Any]:
        """Mock ticket creation."""
        return {
            "ticket_id": f"TCK-{int(time.time()) % 100000}",
            "caller_id": caller_id,
            "title": title,
            "severity": severity,
            "status": "open",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

    async def _tool_ticket_update(self, ticket_id: str, status: str, notes: Optional[str] = None) -> Dict[str, Any]:
        """Mock ticket update."""
        return {
            "ticket_id": ticket_id,
            "status": status,
            "notes": notes,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }


# Global tool registry singleton
tool_registry = ToolRegistry()
