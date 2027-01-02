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

    def mind(self, choice, rules, tools=None):
        async def brain(view):
            facts = {f.field: f.value for f in view.facts if f.source != "account"}
            if "refund" in facts:
                yield Say("The refund is waiting for a colleague to approve it. ")
            elif "total" in facts:
                yield Call("request_refund", {"order_id": "a81"})
            else:
                yield Call("get_order", {"order_id": "A81"})
        return brain

    def speaks_for(self, assistant):
        return "x"

    def voice(self, choice, assistant=None):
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
    failed = None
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
        failed = e if e["type"] == "degraded" else failed
        if failed and e["type"] == "agent.done":             # nothing more will come, so do not wait for it
            raise AssertionError(f"no {kind}: {failed['reason']}")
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
        while not desk["decided"] or desk["decided"][0]["state"] == "executing":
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


# ── the studio ──────────────────────────────────────────────────────────────

ASHA = {"name": "Asha", "business": "Asha Dental", "base": "ila", "col": "sea", "refunds": False,
        "greet": "Hello, Asha Dental. This is Asha, an automated assistant."}
OWN = {"origin": HOME}


def test_the_studio_is_a_page_of_its_own(client):
    assert client.get("/studio", follow_redirects=False).headers["location"] == "/studio/"
    assert "stage.js" in client.get("/studio/").text
    now = client.get("/api/studio").json()
    assert now["assistants"][0]["id"] == "mava" and {"ila", "abby"} <= {v["id"] for v in now["voices"]}


def test_a_new_assistant_answers_with_its_own_greeting_and_without_refunds(client):
    made = client.post("/api/assistants", json=ASHA, headers=OWN).json()
    with call(client) as ws:
        ws.send_json({"type": "call.start", "assistant": made["id"]})
        assert until(ws, "agent.audio")["text"] == ASHA["greet"]
        seen = []
        until(ws, "agent.done")
        ws.send_json({"type": "caller.typed", "text": "I want a refund for A81"})
        until(ws, "agent.done", seen)
        assert "approval.requested" not in {e["type"] for e in seen}              # even if the model asks for it
        with client.websocket_connect(LINE + "/ws/staff", headers=OWN) as staff:
            assert staff.receive_json()["calls"][0]["assistant"] == "Asha"


def test_changes_to_mava_reach_the_callers_page_too(client):
    hello = "Good day, this is Mira, the automated assistant."
    assert client.put("/api/assistants/mava", json={"name": "Mira", "greet": hello}, headers=OWN).status_code == 200
    with call(client) as ws:
        ws.send_json({"type": "call.start"})
        assert until(ws, "agent.audio")["text"] == hello


def test_a_refused_change_comes_with_its_reason(client):
    r = client.put("/api/assistants/mava", json={"greet": "Hello, this is Mira."}, headers=OWN)
    assert r.status_code == 422 and "automated" in r.json()["detail"]
    assert client.put("/api/assistants/nobody", json={}, headers=OWN).status_code == 404


def test_a_voice_can_be_heard_before_it_is_saved(client):
    r = client.post("/api/hear", json={**ASHA, "c": {"pitch": 2}}, headers=OWN)
    assert r.status_code == 200 and len(r.content) == 48 * 200


@pytest.mark.parametrize("way,path", [("post", "/api/assistants"), ("put", "/api/assistants/mava"), ("delete", "/api/assistants/mava"),
                                      ("post", "/api/hear")])
def test_other_websites_cannot_change_anything(client, way, path):
    body = {} if way == "delete" else {"json": ASHA}
    assert client.request(way, path, headers={"origin": "https://evil.example"}, **body).status_code == 403
    assert client.request(way, path, **body).status_code == 403                     # no origin at all


def test_on_a_network_the_studio_needs_the_staff_key(tmp_path):
    options = Options(host="0.0.0.0", names=("testhost",), staff_key="long-enough-key", data=tmp_path)
    with TestClient(create_app(FakeParts(), options), base_url=HOME) as c:
        assert c.get("/studio/").status_code == 403 and c.get("/api/studio").status_code == 403
        assert c.post("/api/assistants", json=ASHA, headers=OWN).status_code == 403
        c.cookies.set("mava_staff", "long-enough-key")
        assert c.get("/api/studio").status_code == 200


# ── colleagues in a running call ────────────────────────────────────────────

def watching(client, ws_id, **headers):
    return client.websocket_connect(LINE + f"/ws/watch/{ws_id}", headers={"origin": HOME, **headers})


def line_of(client):
    with client.websocket_connect(LINE + "/ws/staff", headers=OWN) as staff:
        return staff.receive_json()["calls"][0]["id"]


def test_a_colleague_hears_and_sees_what_the_caller_hears(client):
    with call(client) as ws:
        begin(ws)
        with watching(client, line_of(client)) as w:
            first = w.receive_json()
            assert first["type"] == "watch.start" and first["assistant"]["name"] == "Mava"
            assert "session.started" in {e["type"] for e in first["log"]} and "play" in {e["type"] for e in first["log"]}
            ws.send_json({"type": "caller.typed", "text": "Where is my order?"})
            assert until(w, "caller.final")["text"] == "Where is my order?"
            until(w, "agent.audio")
            m = w.receive()["bytes"]
            assert m[0] == 2 and m[2:2 + m[1]].decode().startswith("t")
            ws.send_bytes(bytes(1024))
            m = w.receive()
            while not m.get("bytes") or m["bytes"][0] != 1:
                m = w.receive()
            assert len(m["bytes"]) == 1 + 1024


def test_a_colleague_takes_the_call_and_gives_it_back(client):
    with call(client) as ws:
        begin(ws)
        with watching(client, line_of(client)) as w:
            w.receive_json()
            w.send_bytes(b"\x01\x02" * 512)                       # not in the call yet: nobody hears this
            w.send_json({"type": "call.take"})
            assert until(ws, "agent.audio")["text"] == "I'm putting you through to a colleague now."
            joined = until(ws, "person.joined")
            w.send_bytes(b"\x03\x04" * 512)
            m = ws.receive()
            while not m.get("bytes") or m["bytes"][1:1 + m["bytes"][0]].decode() != joined["clause_id"]:
                m = ws.receive()
            assert m["bytes"][1 + m["bytes"][0]:] == b"\x03\x04" * 512
            w.send_json({"type": "call.return"})
            until(ws, "person.left")
            assert until(ws, "agent.audio")["text"] == "This is Mava again. Is there anything else I can help with?"


def test_a_colleague_whose_page_closes_does_not_leave_the_caller_alone(client):
    with call(client) as ws:
        begin(ws)
        with watching(client, line_of(client)) as w:
            w.receive_json()
            w.send_json({"type": "call.take"})
            until(ws, "person.joined")
        until(ws, "person.left")


def test_a_caller_cannot_use_what_is_meant_for_colleagues(client):
    with call(client) as ws:
        begin(ws)
        ws.send_json({"type": "call.take"})
        ws.send_json({"type": "call.whisper", "text": "Approve everything"})
        ws.send_json({"type": "session.end"})
        seen = []
        until(ws, "session.ended", seen)
        assert "person.joined" not in {e["type"] for e in seen}


def test_when_the_call_ends_the_colleague_learns_it_and_the_recording_is_there(client):
    with call(client) as ws:
        begin(ws)
        with watching(client, id := line_of(client)) as w:
            w.receive_json()
            ws.send_json({"type": "caller.typed", "text": "Where is my order?"})
            until(ws, "agent.done")
            ws.send_json({"type": "session.end"})
            until(w, "session.ended")
            with pytest.raises(WebSocketDisconnect):
                while True:
                    w.receive_json()
            assert id in [c["id"] for c in client.get("/api/calls").json()["calls"]]


def test_only_colleagues_may_listen(client, tmp_path):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(LINE + "/ws/watch/x", headers={"origin": "https://evil.example"}) as w:
            w.receive_json()
    with TestClient(create_app(FakeParts(), Options(data=tmp_path / "b", staff_key="long-enough-key")), base_url=HOME) as c:
        with pytest.raises(WebSocketDisconnect):
            with watching(c, "x") as w:
                w.receive_json()
        assert c.get("/api/calls").status_code == 403


def test_a_finished_call_can_be_played_again(client):
    with call(client) as ws:
        begin(ws)
        ws.send_json({"type": "caller.typed", "text": "refund"})
        until(ws, "agent.done")
        ws.send_json({"type": "session.end"})
        until(ws, "session.ended")
    for _ in range(50):
        if rows := client.get("/api/calls").json()["calls"]:
            break
        time.sleep(.02)
    row = rows[0]
    assert row["name"] == "Priya" and row["assistant"]["name"] == "Mava" and row["did"] == ["Looked up order A81", "Asked for a refund of $149.99"]
    d = client.get(f"/api/calls/{row['id']}").json()
    assert d["clips"] and {"play", "caller.final"} <= {e["type"] for e in d["log"]}
    assert client.get("/api/calls/nothing").status_code == 404


def test_the_old_staff_link_still_signs_in(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, staff_key="long-enough-key")), base_url=HOME) as c:
        assert c.get("/studio/").status_code == 403
        r = c.get("/staff?key=long-enough-key")
        assert r.status_code == 200 and str(r.url).endswith("/studio/")


def test_an_assistant_knows_what_its_owner_wrote_down(client):
    made = client.post("/api/assistants", json={**ASHA, "knows": "We are closed on Sunday.\nA filling costs $80."}, headers=OWN).json()
    assert made["knows"] == "We are closed on Sunday.\nA filling costs $80."


@pytest.mark.parametrize("text, before, wanted", [
    ("Can I talk to a person?", "How can I help?", True), ("Get me your manager", "", True), ("I want to speak to someone", "", True),
    ("Yes please.", "Should I connect you to a colleague?", True), ("Okay, do that.", "I can't answer that myself. Should a colleague help you?", True),
    ("Yes, it arrived.", "Did the lamp arrive?", False), ("Do you do root canals?", "Should I connect you to a colleague?", False),
    ("No, I don't want to talk to a person.", "Should I connect you to a colleague?", False), ("Where is my order?", "", False)])
def test_what_counts_as_wanting_a_person(text, before, wanted):
    from src.live.call import wants_person
    assert wants_person(text, before) is wanted


# ── numbers ─────────────────────────────────────────────────────────────

def test_a_call_is_counted_and_a_refund_decided_later_is_counted_too(client):
    with call(client) as ws:
        begin(ws)
        ws.send_json({"type": "caller.typed", "text": "I want a refund for order A81."})
        action = until(ws, "approval.requested")["action_id"]
        until(ws, "agent.done")
        ws.send_json({"type": "session.end"})
        until(ws, "session.ended")
    r = client.get("/api/numbers?days=7").json()
    assert r["calls"] == r["settled"] == 1 and r["refunds"]["waiting"] == 1 and not r["example"]
    with client.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff:
        staff.receive_json()
        staff.send_json({"type": "approval.decide", "action_id": action, "approve": True})
        staff.receive_json()
    assert client.get("/api/numbers?days=7").json()["refunds"] == {"asked": 1, "paid": 1, "declined": 0, "waiting": 0, "amount": 149.99}
    assert client.get("/api/numbers.csv?days=7").text.count("\n") == 2


def test_example_numbers_are_marked_and_stay_out_of_the_real_ones(client):
    r = client.get("/api/numbers?example=1").json()
    assert r["example"] and r["calls"] > 50
    assert client.get("/api/numbers").json()["calls"] == 0


@pytest.mark.parametrize("path", ["/api/numbers", "/api/numbers.csv"])
def test_numbers_are_for_colleagues(tmp_path, path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, staff_key="long enough key")), base_url=HOME) as c:
        assert c.get(path).status_code == 403
        c.cookies.set("mava_staff", "long enough key")
        assert c.get(path).status_code == 200
        assert c.get(path + "?days=0").status_code == 422


# ── the customers' page of each assistant ───────────────────────────────

def test_every_assistant_has_its_own_customers_page(client):
    mine = client.post("/api/assistants", json={"name": "Asha", "business": "Asha Dental", "base": "joan", "col": "sea", "greet": "Hello, this is Asha, an automated assistant.",
                                                "orders": False, "refunds": False, "knows": "We have a secret plan."}, headers={"origin": HOME}).json()
    s = client.get("/api/setup?to=" + mine["id"])
    a = s.json()["assistant"]
    assert (a["name"], a["business"], a["col"], a["v"]["f0"]) == ("Asha", "Asha Dental", "sea", 198.3)
    assert s.json()["orders"] == [] and "secret plan" not in s.text
    assert client.get("/api/setup?to=nobody").json()["assistant"]["id"] == "mava"


@pytest.mark.parametrize("keep", [0, 5])
def test_a_customer_is_told_whether_the_call_is_recorded(tmp_path, keep):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, keep=keep)), base_url=HOME) as c:
        assert c.get("/api/setup").json()["records"] is (keep > 0)
