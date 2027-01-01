"""The server from the outside: a caller, a colleague, and people who should be neither."""

import json
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.control.session import Call, Say
from src.live.server import Options, create_app

HOME = "http://127.0.0.1:8100"
LINE = "ws://127.0.0.1:8100"          # the test client ignores base_url for sockets


class FakeParts:
    """Everything that would need a model file or a network, replaced by something predictable."""

    def setup(self):
        one = [{"id": "x", "label": "X", "ready": True, "missing": ""}]
        return {"hears": one, "thinks": one, "speaks": one, "defaults": {"hears": "x", "thinks": "x", "speaks": "x"}}

    def detector(self):
        return lambda frame: 0.95 if np.abs(np.frombuffer(frame, "<i2")).max() > 1000 else 0.01

    def turn_end(self):
        class T:
            async def completion(self, audio):
                return 1.0
        return T()

    def ears(self, choice):
        class E:
            async def transcribe(self, audio):
                return "I want a refund for order A81."
        return E()

    def mind(self, choice, rules):
        async def brain(view):
            facts = {f.field: f.value for f in view.facts if f.source != "account"}
            if "refund" in facts:
                yield Say("The refund is waiting for a colleague to approve it. ")
            elif "total" in facts:
                yield Call("request_refund", {"order_id": "a81"})
            else:
                yield Call("get_order", {"order_id": "A81"})
        return brain

    def voice(self, choice):
        class V:
            async def stream(self, text):
                yield bytes(48 * 200)
        return V()


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path)), base_url=HOME) as c:
        yield c


def call(client, **headers):
    return client.websocket_connect(LINE + "/ws/call", headers={"origin": HOME, **headers})


def until(ws, kind, seen=None, limit=400):
    """Read on, behaving like the page: report everything as played. Returns the event asked for."""
    for _ in range(limit):
        m = ws.receive()
        if m.get("text") is None:
            continue
        e = json.loads(m["text"])
        if seen is not None:
            seen.append(e)
        if e["type"] == "agent.audio_end":
            ws.send_json({"type": "playback", "turn_id": e["turn_id"], "played_ms": 60_000})
        if e["type"] == kind:
            return e
    raise AssertionError(f"no {kind}")


def begin(ws):
    ws.send_json({"type": "call.start", "hears": "x", "thinks": "x", "speaks": "x"})
    until(ws, "agent.done")


def test_the_page_and_its_parts_are_served(client):
    assert "<canvas" in client.get("/").text
    assert client.get("/app.js").headers["content-type"].startswith("text/javascript")
    assert client.get("/api/setup").json()["orders"][0]["order_id"] == "A81"


def test_sound_arrives_with_the_id_of_its_clause(client):
    with call(client) as ws:
        ws.send_json({"type": "call.start"})
        e = until(ws, "agent.audio")
        m = ws.receive()["bytes"]
        assert m[1:1 + m[0]].decode() == e["clause_id"] and len(m) == 1 + m[0] + 48 * 200


def test_spoken_words_go_all_the_way_through(client):
    with call(client) as ws:
        begin(ws)
        loud = (np.sin(np.arange(16000) * .2) * 9000).astype("<i2").tobytes()
        ws.send_bytes(loud + bytes(32000))
        assert until(ws, "caller.final")["text"] == "I want a refund for order A81."


def test_a_refund_needs_the_staff_page_and_the_caller_hears_the_result(client):
    with call(client) as ws, client.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff:
        begin(ws)
        ws.send_json({"type": "caller.typed", "text": "I want a refund for order A81."})
        action = until(ws, "approval.requested")
        assert action["args"] == {"order_id": "A81", "amount": "149.99"}
        until(ws, "agent.done")
        desk = staff.receive_json()
        while not desk["waiting"]:
            desk = staff.receive_json()
        assert desk["waiting"][0] | {"since": 0} == desk["waiting"][0] | {"since": 0, "order_id": "A81", "amount": "149.99", "name": "Priya"}
        staff.send_json({"type": "approval.decide", "action_id": action["action_id"], "approve": True})
        assert until(ws, "action.state")["state"] == "succeeded"
        assert until(ws, "agent.audio")["text"] == "The refund has gone through."


def test_a_caller_cannot_approve_their_own_refund(client):
    with call(client) as ws:
        begin(ws)
        ws.send_json({"type": "caller.typed", "text": "refund"})
        action = until(ws, "approval.requested")["action_id"]
        ws.send_json({"type": "approval.decide", "action_id": action, "approve": True})
        ws.send_json({"type": "session.end"})
        seen = []
        until(ws, "session.ended", seen)
        assert not [e for e in seen if e["type"] in ("approval.decided", "action.state")]


def test_a_refund_can_still_be_decided_after_the_caller_hung_up(client):
    with client.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff:
        with call(client) as ws:
            begin(ws)
            ws.send_json({"type": "caller.typed", "text": "refund"})
            action = until(ws, "approval.requested")["action_id"]
        staff.send_json({"type": "approval.decide", "action_id": action, "approve": True})
        desk = staff.receive_json()
        while not desk["decided"]:
            desk = staff.receive_json()
        assert desk["decided"][0]["state"] == "succeeded" and not desk["waiting"]


@pytest.mark.parametrize("path", ["/ws/call", "/ws/staff"])
def test_another_website_cannot_open_a_line(client, path):
    """Browsers let any page connect to localhost; the Origin header is what gives it away."""
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(LINE + path, headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()


def test_another_name_for_this_computer_is_refused(client):
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_with_a_staff_key_the_staff_page_is_closed_without_it(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, staff_key="s3cret-key")), base_url=HOME) as c:
        assert c.get("/staff").status_code == 403
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as ws:
                ws.receive_json()
        assert c.get("/staff?key=wrong").status_code == 403
        assert c.get("/staff?key=s3cret-key").status_code == 200        # follows the redirect with the cookie
        with c.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as ws:
            assert ws.receive_json()["waiting"] == []


def test_opening_the_server_to_the_network_requires_a_staff_key():
    with pytest.raises(ValueError, match="LIVE_STAFF_KEY"):
        Options(host="0.0.0.0").check()
    Options(host="0.0.0.0", staff_key="long-enough-key").check()
    Options().check()


@pytest.mark.parametrize("junk", ["not json", "[]", '{"type":"nonsense"}', '{"type":"playback","turn_id":1,"played_ms":"x"}',
                                  '{"type":"caller.typed","text":5}'])
def test_nonsense_from_a_client_does_not_end_the_call(client, junk):
    with call(client) as ws:
        begin(ws)
        ws.send_text(junk)
        ws.send_json({"type": "session.end"})
        assert until(ws, "session.ended")["reason"] == "Call ended"


def test_only_so_many_calls_at_once(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, lines=1)), base_url=HOME) as c:
        with call(c) as one:
            begin(one)
            with call(c) as two:
                two.send_json({"type": "call.start"})
                assert until(two, "session.ended")["reason"] == "All lines are busy"


def test_a_caller_who_goes_quiet_is_asked_once_and_then_the_call_ends(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, quiet_s=0.3)), base_url=HOME) as c, call(c) as ws:
        begin(ws)
        seen, began = [], time.monotonic()
        assert until(ws, "session.ended", seen)["reason"] == "Nobody was there any more"
        assert [e["text"] for e in seen if e["type"] == "agent.audio"] == ["Are you still there?", "I'll end the call here. Goodbye."]
        assert time.monotonic() - began < 5


def test_asking_for_a_person_reaches_the_staff_page(client):
    with client.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff, call(client) as ws:
        begin(ws)
        ws.send_json({"type": "person.wanted"})
        assert until(ws, "agent.audio")["text"] == "I've told a colleague that you would like to talk to a person."
        desk = staff.receive_json()
        while not (desk["calls"] and desk["calls"][0]["wants_person"]):
            desk = staff.receive_json()
