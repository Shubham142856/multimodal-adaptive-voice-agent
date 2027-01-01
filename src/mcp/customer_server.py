"""MCP Customer Server — CRM tool endpoints.

Exposes:
  GET  /mcp/customer/health
  GET  /mcp/customer/tools
  POST /mcp/customer/invoke

Tools: get_customer, get_customer_history
Risk:  INFORMATIONAL (read-only, no side-effects)
"""

from fastapi import APIRouter, Header
from pydantic import BaseModel
from typing import Any, Dict, Optional

from src.api.access import check_tool_key
from src.tools.registry import tool_registry
from src.models.contracts import ToolExecutionRecord

router = APIRouter(prefix="/mcp/customer", tags=["mcp-customer"])

_TOOLS = {
    "get_customer": {
        "name": "get_customer",
        "description": "Retrieve customer profile from CRM.",
        "risk_tier": "INFORMATIONAL",
        "parameters": {"customer_id": "string (required)"},
    },
    "get_customer_history": {
        "name": "get_customer_history",
        "description": "Return a customer's recent interaction history.",
        "risk_tier": "INFORMATIONAL",
        "parameters": {"customer_id": "string (required)", "limit": "int (default 10)"},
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
    return {"server": "customer", "status": "healthy", "tools": list(_TOOLS)}


@router.get("/tools")
async def list_tools() -> Dict[str, Any]:
    return {"server": "customer", "tools": list(_TOOLS.values())}


@router.post("/invoke", response_model=ToolExecutionRecord)
async def invoke(req: InvokeRequest, x_tool_key: Optional[str] = Header(None)) -> ToolExecutionRecord:
    check_tool_key(req.tool, x_tool_key)
    if req.tool not in _TOOLS:
        import time
        return ToolExecutionRecord(
            call_id=req.call_id, tool_name=req.tool, arguments=req.arguments,
            policy_approved=req.policy_approved,
            error=f"Tool '{req.tool}' not available on customer MCP server.",
            execution_time_ms=0.0,
        )
    return await tool_registry.execute(
        tool_name=req.tool,
        call_id=req.call_id,
        arguments=req.arguments,
        policy_approved=req.policy_approved,
        evidence_ref=req.evidence_ref,
    )
