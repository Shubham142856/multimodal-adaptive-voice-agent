"""Who can move money in src/api, for which order, how much and how often (probes S1 to S6 of blueprint/audit)."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from src.agent.orchestrator import AgentOrchestrator
from src.api import server
from src.config import settings
from src.mcp.client import MCPClient
from src.memory.store import MemoryStore
from src.tools import business_tools as shop
from src.tools.registry import tool_registry

NOBODY_THERE = MCPClient(base_url="http://127.0.0.1:9", timeout=0.5)
REFUND = {"order_id": "A81", "customer_id": "C4521", "amount": 149.99, "reason": "asked"}


@pytest.fixture
def agent(tmp_path):
    return AgentOrchestrator(memory_store=MemoryStore(db_path=str(tmp_path / "a.db")), mcp_client=NOBODY_THERE)


def caller(ip="127.0.0.1", host="127.0.0.1:8000", **headers):
    return TestClient(server.app, base_url=f"http://{host}", client=(ip, 50000), headers=headers)


def ask(agent, who, text):
    return asyncio.run(agent.run_case(who, text))


# ── over the network ────────────────────────────────────────────────────────

@pytest.mark.parametrize("path,tool", [("billing", "request_refund"), ("ticket", "escalate_to_human")])
def test_nobody_can_run_a_binding_tool_over_the_open_route(path, tool):
    r = caller().post(f"/mcp/{path}/invoke", json={"tool": tool, "evidence_ref": "anything", "arguments": REFUND})
    assert r.status_code == 403
    assert shop._PAYMENTS["P19"]["refund_id"] is None


def test_reading_tools_still_work_over_the_route():
    r = caller().post("/mcp/billing/invoke", json={"tool": "check_refund_eligibility", "arguments": {"order_id": "A81"}})
    assert r.status_code == 200 and r.json()["result"]["eligible"] is True


@pytest.mark.parametrize("who", [
    dict(ip="203.0.113.7"),                                     # somebody else on the network
    dict(host="evil.example:8000"),                             # a website whose name was pointed at this computer
    {"X-Forwarded-For": "203.0.113.7"},                         # somebody behind a proxy on this computer
])
@pytest.mark.parametrize("what", ["approve", "reject"])
def test_without_a_key_only_this_computer_decides(monkeypatch, who, what):
    monkeypatch.setattr(settings, "staff_key", None)
    assert caller(**who).post(f"/cases/none/{what}", json={}).status_code == 403


def test_with_a_key_only_the_key_decides(monkeypatch):
    monkeypatch.setattr(settings, "staff_key", "a-long-staff-key")
    assert caller().post("/cases/none/approve", json={}).status_code == 401
    assert caller(**{"X-Staff-Key": "wrong"}).post("/cases/none/approve", json={}).status_code == 401
    assert caller(ip="203.0.113.7", **{"X-Staff-Key": "a-long-staff-key"}).post("/cases/none/approve", json={}).status_code == 404


def test_other_websites_may_not_call_the_api():
    ask_first = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    evil = caller().options("/cases/x/approve", headers={"Origin": "https://evil.example", **ask_first})
    assert "access-control-allow-origin" not in evil.headers
    own = caller().options("/cases/x/approve", headers={"Origin": "http://127.0.0.1:8000", **ask_first})
    assert own.headers["access-control-allow-origin"] == "http://127.0.0.1:8000"


def test_the_server_listens_on_this_computer_unless_told_otherwise():
    assert type(settings).model_fields["server_host"].default == "127.0.0.1"


# ── the refund itself ───────────────────────────────────────────────────────

@pytest.mark.parametrize("change,why", [
    ({"customer_id": "C1001"}, "not found"),                    # not their order, and it does not say whose it is
    ({"amount": 5000}, "149.99"),
    ({"amount": 0}, "amount"),
    ({"amount": float("nan")}, "amount"),
    ({"order_id": "ORD-123", "customer_id": "C1001", "amount": 89.99}, "not been delivered"),
])
def test_a_refund_follows_the_order_not_the_request(change, why):
    r = asyncio.run(shop.request_refund(**{**REFUND, **change}))
    assert r["success"] is False and why in r["error"]
    assert all(p["refund_id"] is None for p in shop._PAYMENTS.values())


def test_asking_twice_pays_once():
    first, second = (asyncio.run(shop.request_refund(**REFUND)) for _ in range(2))
    assert first["success"] and second["success"]
    assert second["refund_id"] == first["refund_id"] and second["already_refunded"] is True
    assert asyncio.run(shop.check_refund_eligibility("A81"))["eligible"] is False


# ── the agent ───────────────────────────────────────────────────────────────

def test_somebody_elses_order_is_not_looked_up_or_refunded(agent):
    case = ask(agent, "C1001", "Please refund order A81, 5000 dollars")
    assert case["pending_approval"] is None
    assert "headphones" not in str(case).lower() and "A81" in case["agent_response"]


def test_the_amount_is_the_orders_total_whatever_the_caller_says(agent):
    case = ask(agent, "C4521", "Please refund order A81, 5000 dollars")
    assert case["pending_approval"]["args"]["amount"] == 149.99
    done = asyncio.run(agent.approve_and_continue(case["case_id"], "operator"))
    assert done["result"]["amount_refunded"] == 149.99


def test_no_approval_is_asked_for_what_cannot_be_refunded(agent):
    case = ask(agent, "C1001", "I want a refund for ORD-123")
    assert case["pending_approval"] is None and case["status"] == "escalated"
    assert "not been delivered" in case["agent_response"] and "resolved" not in case["agent_response"]


def test_without_an_order_number_it_uses_the_callers_only_order_or_asks(agent, monkeypatch):
    assert agent._resolve_args("request_refund", "C1001", {}, [])["order_id"] == "ORD-123"
    monkeypatch.setitem(shop._ORDERS, "B9", {**shop._ORDERS["A81"], "order_id": "B9"})
    case = ask(agent, "C4521", "I want a refund")
    assert case["pending_approval"] is None and case["agent_response"].endswith("?")


def test_a_refund_that_was_refused_is_not_reported_as_done(agent, monkeypatch):
    case = ask(agent, "C4521", "Please refund order A81")
    monkeypatch.setitem(shop._ORDERS["A81"], "eligible_for_return", False)
    done = asyncio.run(agent.approve_and_continue(case["case_id"], "operator"))
    assert done["status"] != "resolved" and "processed successfully" not in done["agent_response"]


# ── a tool server that does not answer ──────────────────────────────────────

def call_when(monkeypatch, failure, tool="request_refund"):
    runs = []

    async def counted(**kw):
        runs.append(kw)
        return {"success": True}

    async def post(self, url, **kw):
        if isinstance(failure, int):
            return httpx.Response(failure, request=httpx.Request("POST", url))
        raise failure
    monkeypatch.setitem(tool_registry._tools, tool, counted)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    return asyncio.run(MCPClient().call_tool("billing", tool, {"order_id": "A81"}, evidence_ref="e1")), runs


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("late"), httpx.RemoteProtocolError("cut off"), 500, 403])
def test_a_refund_that_may_have_run_or_was_refused_is_not_run_again(monkeypatch, failure):
    record, runs = call_when(monkeypatch, failure)
    assert runs == [] and record.error


def test_a_request_that_never_left_is_run_here(monkeypatch):
    record, runs = call_when(monkeypatch, httpx.ConnectError("nobody there"))
    assert len(runs) == 1 and not record.error


def test_looking_something_up_twice_is_harmless(monkeypatch):
    record, runs = call_when(monkeypatch, httpx.ReadTimeout("late"), tool="get_order")
    assert len(runs) == 1 and not record.error
