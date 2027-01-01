"""MCP Knowledge Server — semantic knowledge base search endpoint.

Exposes:
  GET  /mcp/knowledge/health
  GET  /mcp/knowledge/tools
  POST /mcp/knowledge/invoke

Tools:
  search_knowledge_base  — INFORMATIONAL (wraps SemanticMemoryStore retrieval)

This server makes ASTRA's existing ChromaDB vector store accessible via the
standard MCP protocol, enabling the agent orchestrator and sub-agents to
retrieve grounding context through the same interface as external business tools.
"""

from fastapi import APIRouter, Header
from pydantic import BaseModel
from typing import Any, Dict, List, Optional
import time

from src.models.contracts import ToolExecutionRecord

router = APIRouter(prefix="/mcp/knowledge", tags=["mcp-knowledge"])

_TOOLS = {
    "search_knowledge_base": {
        "name": "search_knowledge_base",
        "description": "Semantic search over ASTRA's grounding knowledge base.",
        "risk_tier": "INFORMATIONAL",
        "parameters": {
            "query": "string (required)",
            "caller_id": "string (optional, scopes search to caller context)",
            "n_results": "int (default 3, max 10)",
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
    return {"server": "knowledge", "status": "healthy", "tools": list(_TOOLS)}


@router.get("/tools")
async def list_tools() -> Dict[str, Any]:
    return {"server": "knowledge", "tools": list(_TOOLS.values())}


@router.post("/invoke", response_model=ToolExecutionRecord)
async def invoke(req: InvokeRequest, x_tool_key: Optional[str] = Header(None)) -> ToolExecutionRecord:
    check_tool_key(req.tool, x_tool_key)
    start = time.perf_counter()

    if req.tool != "search_knowledge_base":
        return ToolExecutionRecord(
            call_id=req.call_id, tool_name=req.tool, arguments=req.arguments,
            policy_approved=req.policy_approved,
            error=f"Tool '{req.tool}' not available on knowledge MCP server.",
            execution_time_ms=0.0,
        )

    # Lazy import to avoid circular dependency at module load time
    from src.memory.semantic_store import SemanticMemoryStore
    store = SemanticMemoryStore()

    query: str = req.arguments.get("query", "")
    caller_id: str = req.arguments.get("caller_id", "global")
    n_results: int = min(int(req.arguments.get("n_results", 3)), 10)

    results: List[Dict[str, Any]] = store.retrieve_relevant_context(
        caller_id=caller_id,
        query=query,
        n_results=n_results,
    )

    elapsed = (time.perf_counter() - start) * 1000
    return ToolExecutionRecord(
        call_id=req.call_id,
        tool_name="search_knowledge_base",
        arguments=req.arguments,
        policy_approved=True,
        result={"results": results, "count": len(results), "query": query},
        execution_time_ms=round(elapsed, 2),
    )
