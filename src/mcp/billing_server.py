"""MCP Billing Server — payment and refund tool endpoints.

Exposes:
  GET  /mcp/billing/health
  GET  /mcp/billing/tools
  POST /mcp/billing/invoke

Tools:
  check_refund_eligibility  — ACTIONABLE (read-only eligibility check)
  request_refund            — BINDING    (requires evidence_ref + policy_approved)

The BINDING gate is enforced at the ToolRegistry level; this server adds an
explicit annotation in its tool descriptor so MCP clients and the agent
orchestrator can identify it as requiring human approval before invocation.
"""

from fastapi import APIRouter, Header
from pydantic import BaseModel
from typing import Any, Dict, Optional

from src.api.access import check_tool_key
from src.tools.registry import tool_registry
from src.models.contracts import ToolExecutionRecord

router = APIRouter(prefix="/mcp/billing", tags=["mcp-billing"])

_TOOLS = {
    "check_refund_eligibility": {
        "name": "check_refund_eligibility",
        "description": "Check whether an order is eligible for a refund.",
        "risk_tier": "ACTIONABLE",
        "parameters": {
            "order_id": "string (required)",
            "customer_id": "string (optional)",
        },
    },
    "request_refund": {
        "name": "request_refund",
        "description": "Process a refund for an order. BINDING — requires human approval and evidence_ref.",
        "risk_tier": "BINDING",
        "requires_approval": True,
        "parameters": {
            "order_id": "string (required)",
            "customer_id": "string (required)",
            "amount": "float (required)",
            "reason": "string (required)",
            "approved_by": "string (optional)",
            "evidence_ref": "string (REQUIRED for BINDING execution)",
        },
    },
}


class InvokeRequest(BaseModel):
    tool: str
    arguments: Dict[str, Any]
    call_id: str = "mcp_call"
    evidence_ref: Optional[str] = None
    policy_approved: bool = True


@router.get("/health")
async def health() -> Dict[str, Any]:
    return {"server": "billing", "status": "healthy", "tools": list(_TOOLS)}


@router.get("/tools")
async def list_tools() -> Dict[str, Any]:
    return {"server": "billing", "tools": list(_TOOLS.values())}


@router.post("/invoke", response_model=ToolExecutionRecord)
async def invoke(req: InvokeRequest, x_tool_key: Optional[str] = Header(None)) -> ToolExecutionRecord:
    check_tool_key(req.tool, x_tool_key)
    if req.tool not in _TOOLS:
        return ToolExecutionRecord(
            call_id=req.call_id, tool_name=req.tool, arguments=req.arguments,
            policy_approved=req.policy_approved,
            error=f"Tool '{req.tool}' not available on billing MCP server.",
            execution_time_ms=0.0,
        )
    return await tool_registry.execute(
        tool_name=req.tool,
        call_id=req.call_id,
        arguments=req.arguments,
        policy_approved=req.policy_approved,
        evidence_ref=req.evidence_ref,
    )
