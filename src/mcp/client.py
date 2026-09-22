"""Lightweight MCP client for ASTRA.

Implements HTTP tool invocation compatible with the MCP July 2026
stateless-core specification.  Each call is an independent HTTP POST
to /mcp/<server>/invoke with a JSON body:

    {"tool": "<tool_name>", "arguments": {...}}

The client wraps the ToolRegistry for in-process execution when the
MCP server is mounted on the same FastAPI instance (which is the default
local deployment mode).  Remote MCP servers can be configured via
base_url overrides.

Fallback behaviour: if an MCP server is unreachable (timeout or connection
error), the client falls back to calling the tool directly through the
local ToolRegistry, logs a warning, and continues — ensuring the agent
loop is never blocked by an unavailable MCP server.
"""

import logging
from typing import Any, Dict, Optional

import httpx

from src.tools.registry import tool_registry
from src.models.contracts import ToolExecutionRecord

logger = logging.getLogger(__name__)

# Default base URL for in-process MCP servers (same FastAPI instance)
_DEFAULT_BASE = "http://localhost:8000"

# Timeout for MCP HTTP calls in seconds
_TIMEOUT_S = 5.0


class MCPClient:
    """Thin HTTP client for invoking tools via MCP server endpoints.

    Usage:
        client = MCPClient()
        result = await client.call_tool("billing", "check_refund_eligibility",
                                        {"order_id": "A81"}, call_id="call_123")
    """

    def __init__(
        self,
        base_url: str = _DEFAULT_BASE,
        timeout: float = _TIMEOUT_S,
        fallback_to_registry: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.fallback_to_registry = fallback_to_registry

    async def call_tool(
        self,
        server: str,
        tool_name: str,
        arguments: Dict[str, Any],
        call_id: str = "mcp_call",
        evidence_ref: Optional[str] = None,
        policy_approved: bool = True,
    ) -> ToolExecutionRecord:
        """Invoke a tool through the specified MCP server.

        Args:
            server: MCP server domain ("customer", "ticket", "billing", "knowledge").
            tool_name: Name of the tool to invoke.
            arguments: Tool arguments dict.
            call_id: Parent call/case identifier for audit.
            evidence_ref: Optional evidence reference (required for BINDING tools).
            policy_approved: Whether the policy gate has been cleared.

        Returns:
            ToolExecutionRecord with result or error.
        """
        url = f"{self.base_url}/mcp/{server}/invoke"
        payload = {
            "tool": tool_name,
            "arguments": arguments,
            "call_id": call_id,
            "evidence_ref": evidence_ref,
            "policy_approved": policy_approved,
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                # Deserialise the ToolExecutionRecord returned by the server
                return ToolExecutionRecord(**data)

        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            logger.warning(
                "MCP server '%s' unreachable (%s); falling back to local registry.",
                server, exc,
            )
            if self.fallback_to_registry:
                return await tool_registry.execute(
                    tool_name=tool_name,
                    call_id=call_id,
                    arguments=arguments,
                    policy_approved=policy_approved,
                    evidence_ref=evidence_ref,
                )
            # No fallback — return an error record
            import time
            return ToolExecutionRecord(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
                policy_approved=policy_approved,
                error=f"MCP server '{server}' unreachable: {exc}",
                execution_time_ms=0.0,
            )

    async def health_check(self, server: str) -> Dict[str, Any]:
        """Return health status for an MCP server."""
        url = f"{self.base_url}/mcp/{server}/health"
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(url)
                return {"server": server, "status": "healthy", "code": resp.status_code}
        except Exception as exc:
            return {"server": server, "status": "unreachable", "error": str(exc)}

    async def list_tools(self, server: str) -> Dict[str, Any]:
        """Return tool listing from an MCP server."""
        url = f"{self.base_url}/mcp/{server}/tools"
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:
            return {"server": server, "error": str(exc), "tools": []}


# Shared singleton — used by the agent orchestrator
mcp_client = MCPClient()
