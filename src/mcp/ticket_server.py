"""MCP Ticket Server — support ticket tool endpoints.

Exposes:
  GET  /mcp/ticket/health
  GET  /mcp/ticket/tools
  POST /mcp/ticket/invoke

Tools: create_ticket (ACTIONABLE), update_ticket (ACTIONABLE), get_ticket (INFORMATIONAL)
"""

from fastapi import APIRouter, Header
from pydantic import BaseModel
from typing import Any, Dict, Optional

from src.api.access import check_tool_key
from src.tools.registry import tool_registry
from src.models.contracts import ToolExecutionRecord

router = APIRouter(prefix="/mcp/ticket", tags=["mcp-ticket"])

_TOOLS = {
    "create_ticket": {
        "name": "create_ticket",
        "description": "Create a support ticket for a caller.",
        "risk_tier": "ACTIONABLE",
        "parameters": {
            "caller_id": "string (required)",
            "title": "string (required)",
            "severity": "string (default 'medium')",
            "case_id": "string (optional)",
        },
    },
    "update_ticket": {
        "name": "update_ticket",
        "description": "Update a ticket status and add notes.",
        "risk_tier": "ACTIONABLE",
        "parameters": {
            "ticket_id": "string (required)",
            "status": "string (required)",
            "notes": "string (optional)",
        },
    },
    "get_ticket": {
        "name": "get_ticket",
        "description": "Retrieve a support ticket by ID.",
        "risk_tier": "INFORMATIONAL",
        "parameters": {"ticket_id": "string (required)"},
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
    return {"server": "ticket", "status": "healthy", "tools": list(_TOOLS)}


@router.get("/tools")
async def list_tools() -> Dict[str, Any]:
    return {"server": "ticket", "tools": list(_TOOLS.values())}


@router.post("/invoke", response_model=ToolExecutionRecord)
async def invoke(req: InvokeRequest, x_tool_key: Optional[str] = Header(None)) -> ToolExecutionRecord:
    check_tool_key(req.tool, x_tool_key)
    if req.tool not in _TOOLS:
        return ToolExecutionRecord(
            call_id=req.call_id, tool_name=req.tool, arguments=req.arguments,
            policy_approved=req.policy_approved,
            error=f"Tool '{req.tool}' not available on ticket MCP server.",
            execution_time_ms=0.0,
        )
    return await tool_registry.execute(
        tool_name=req.tool,
        call_id=req.call_id,
        arguments=req.arguments,
        policy_approved=req.policy_approved,
        evidence_ref=req.evidence_ref,
    )
