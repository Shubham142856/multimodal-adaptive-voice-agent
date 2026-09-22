"""MCP integration package for ASTRA.

Provides a lightweight Model Context Protocol (MCP) client and four
MCP server sub-applications:

  customer_server   — CRM tools (get_customer, get_customer_history)
  ticket_server     — Support tools (create_ticket, update_ticket, get_ticket)
  billing_server    — Billing tools (check_refund_eligibility, request_refund)
  knowledge_server  — Knowledge base search (wraps SemanticMemoryStore)

Each server is a FastAPI sub-application that can be mounted on the main app
at /mcp/<domain> and exposes a standard JSON-RPC-style tool invocation
endpoint compatible with the MCP July 2026 stateless-core spec.
"""

from src.mcp.client import MCPClient

__all__ = ["MCPClient"]
