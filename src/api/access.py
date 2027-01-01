"""Who may decide about money, and who may run the tools that move it."""

import hmac
import ipaddress
import secrets

from fastapi import HTTPException, Request

from src.config import settings
from src.tools.registry import tool_registry

# Known to this process, and to other machines only if MCP_KEY is set on both sides.
TOOL_KEY = settings.mcp_key or secrets.token_urlsafe(32)


def _here(name: str | None) -> bool:
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address((name or "").strip("[]")).is_loopback
    except ValueError:
        return False


def staff_only(request: Request) -> None:
    """With STAFF_KEY set, the key decides. Without it, only somebody at this computer may.

    The Host header is checked too: a website can point its own name at 127.0.0.1, but the browser still sends that name."""
    if settings.staff_key:
        if not hmac.compare_digest(request.headers.get("x-staff-key", "").encode(), settings.staff_key.encode()):
            raise HTTPException(status_code=401, detail="Staff key missing or wrong.")
        return
    forwarded = "x-forwarded-for" in request.headers or "forwarded" in request.headers
    if forwarded or not request.client or not _here(request.client.host) or not _here(request.url.hostname):
        raise HTTPException(status_code=403, detail="Set STAFF_KEY on the server to decide from another computer.")


def check_tool_key(tool: str, key: str | None) -> None:
    """Looking things up is open to whoever reaches the port. Moving money is not, whatever evidence they claim to have."""
    if tool_registry.get_risk_tier(tool) == "BINDING" and not hmac.compare_digest((key or "").encode(), TOOL_KEY.encode()):
        raise HTTPException(status_code=403, detail=f"'{tool}' runs only after an approval in this system.")
