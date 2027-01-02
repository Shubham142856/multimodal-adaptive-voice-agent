"""In the studio: a call that went wrong becomes a test."""

import json

from src.live.stores import open_store
from fastapi.testclient import TestClient

from src.live.server import Options, create_app
from tests.live.test_server import HOME, FakeParts, call, client, until  # noqa: F401


def one_call(client, **start):
    with call(client) as ws:
        ws.send_json({"type": "call.start", **start})
        until(ws, "agent.done")
        ws.send_json({"type": "caller.typed", "text": "I want a refund for A81."})
        said = [until(ws, "agent.audio")["text"]]
        until(ws, "agent.done")
        ws.send_json({"type": "session.end"})
        until(ws, "session.ended")
    return client.get("/api/calls").json()["calls"][0]["id"], said


def test_a_recording_is_kept_and_runs_from_then_on(client):
    before = client.get("/api/tests").json()["tests"]
    assert len(before) >= 3 and all(t["passed"] and not t["yours"] for t in before)
    id, _ = one_call(client)
    r = client.post("/api/tests", json={"call": id, "title": "Said too much", "never": ["The money is on its way."]}, headers={"origin": HOME})
    assert r.status_code == 200, r.text
    mine = next(t for t in client.get("/api/tests").json()["tests"] if t["yours"])
    assert mine["title"] == "Said too much" and mine["passed"] and mine["lines"][1]["text"] == "I want a refund for A81."
    assert client.delete(f"/api/tests/{mine['id']}", headers={"origin": HOME}).status_code == 200
    assert client.delete(f"/api/tests/{before[0]['id']}", headers={"origin": HOME}).status_code == 404          # it belongs to the program
    assert len(client.get("/api/tests").json()["tests"]) == len(before)


def test_a_test_that_fails_says_what_was_wrong(client):
    id, said = one_call(client)
    assert client.post("/api/tests", json={"call": id, "title": "Still wrong", "never": said}, headers={"origin": HOME}).json()["passed"] is False
    mine = next(t for t in client.get("/api/tests").json()["tests"] if t["yours"])
    assert not mine["passed"] and any(said[0] in p for p in mine["problems"])


def test_what_cannot_be_kept(client):
    for body, code in (({"call": "nope", "title": "x", "never": []}, 404), ({"call": "nope"}, 422), ({"call": 1, "title": "x", "never": "x"}, 422)):
        assert client.post("/api/tests", json=body, headers={"origin": HOME}).status_code == code
    assert client.post("/api/tests", json={"call": "x", "title": "x", "never": []}, headers={"origin": "http://evil"}).status_code == 403


def test_a_kept_call_of_a_real_shop_has_the_orders_but_not_the_name(tmp_path):
    from src.live.identity import Links
    key = "k" * 40
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, link_key=key), open_store("examples/shop", "", 30)), base_url=HOME) as c:
        id, _ = one_call(c, who=Links(key).sign("7"))
        assert c.post("/api/tests", json={"call": id, "title": "Real", "never": []}, headers={"origin": HOME}).status_code == 200
        kept = (tmp_path / "kept" / "real.json").read_text(encoding="utf-8")
    assert "Cotton saree" in kept and "Asha" not in kept and json.loads(kept)["customer"] == "kept"
