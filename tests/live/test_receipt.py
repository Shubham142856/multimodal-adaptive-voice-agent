"""What the caller can hold on to after the call, and the photos they send during it."""
import struct

import pytest
from fastapi.testclient import TestClient

from src.live.receipt import Receipts, clean_jpeg, told
from src.live.server import Options, create_app

from .test_server import HOME, LINE, FakeParts, begin, call, client, until  # noqa: F401


def segment(kind: int, body: bytes) -> bytes:
    return b"\xff" + bytes([kind]) + struct.pack(">H", len(body) + 2) + body


JPEG = (b"\xff\xd8" + segment(0xE0, b"JFIF\0") + segment(0xE1, b"Exif\0\0GPS 12.97N 77.59E") + segment(0xFE, b"made by me") + segment(0xDB, bytes(65))
        + segment(0xC0, bytes([8, 0, 20, 0, 30, 1, 1, 0x11, 0])) + segment(0xDA, bytes([1, 1, 0, 0, 63, 0])) + b"\x12\x34\xff\x00\x56" + b"\xff\xd9")


# ── photos ──────────────────────────────────────────────────────────────────

def test_where_a_photo_was_taken_is_removed_and_the_picture_is_not():
    clean = clean_jpeg(JPEG)
    assert b"GPS" not in clean and b"made by me" not in clean
    assert clean.startswith(b"\xff\xd8") and clean.endswith(b"\x12\x34\xff\x00\x56\xff\xd9") and segment(0xDB, bytes(65)) in clean


@pytest.mark.parametrize("bad", [b"", b"<svg onload=alert(1)>", b"\x89PNG\r\n", b"\xff\xd8\xff", JPEG[:40], b"\xff\xd8" + b"<html>" * 20])
def test_anything_else_is_refused(bad):
    with pytest.raises(ValueError):
        clean_jpeg(bad)


def test_what_follows_the_end_of_the_picture_is_cut_off():
    assert clean_jpeg(JPEG + b"<script>") == clean_jpeg(JPEG)


def send(client, key, data=JPEG, **headers):
    return client.post("/api/photo", content=data, headers={"origin": HOME, "x-call-key": key, "content-type": "image/jpeg", **headers})


def test_a_photo_reaches_the_colleague_who_decides(client):  # noqa: F811
    with call(client) as ws, client.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff:
        ws.send_json({"type": "call.start"})
        key = until(ws, "call.key")["key"]
        until(ws, "agent.done")
        assert send(client, key).status_code == 200                     # before anybody said what it is about
        until(ws, "photo.received")
        ws.send_json({"type": "caller.typed", "text": "I want a refund for order A81."})
        until(ws, "approval.requested")
        assert send(client, key).status_code == 200
        until(ws, "photo.received")
        desk = staff.receive_json()
        while not desk["waiting"] or len(desk["waiting"][0]["photos"]) < 2:
            desk = staff.receive_json()
        r = client.get("/api/photos/" + desk["waiting"][0]["photos"][0])
        assert r.content == clean_jpeg(JPEG) and r.headers["content-type"] == "image/jpeg"


def test_a_photo_needs_the_key_of_a_running_call(client):  # noqa: F811
    assert send(client, "guess").status_code == 404
    with call(client) as ws:
        ws.send_json({"type": "call.start"})
        key = until(ws, "call.key")["key"]
        until(ws, "agent.done")
        assert send(client, key, origin="https://evil.example").status_code == 403
        assert send(client, key, b"<svg>").status_code == 422
        assert send(client, key, JPEG + bytes(5_000_000)).status_code == 413
        assert [send(client, key).status_code for _ in range(7)] == [200] * 6 + [429]
        ws.send_json({"type": "session.end"})
        until(ws, "session.ended")


def test_photos_are_for_colleagues(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, staff_key="a-long-staff-key")), base_url=HOME) as c:
        assert c.get("/api/photos/abc").status_code == 403


# ── the receipt ─────────────────────────────────────────────────────────────

FACTS = [{"id": "f1", "subject": "order:B207", "field": "arrives_on", "value": "2027-01-04", "trusted": True},
         {"id": "f2", "subject": "order:B207", "field": "item", "value": "Desk lamp", "trusted": True},
         {"id": "f3", "subject": "order:B207", "field": "total", "value": 39.5, "trusted": True}]


def spoken(id, text, *facts, turn="t2"):
    return [{"type": "clause.cleared", "turn_id": turn, "clause_id": id, "text": text, "claims": [{"kind": "x", "start": 0, "end": 1, "fact": f} for f in facts]},
            {"type": "agent.audio", "turn_id": turn, "clause_id": id, "text": text, "duration_ms": 900}]


def test_only_what_was_said_and_heard_is_on_it():
    log = [{"type": "tool.finished", "turn_id": "t2", "call_id": "c1", "tool": "get_order", "ok": True, "facts": FACTS},
           *spoken("t2.1", "It arrives on 4 January.", "f1"), *spoken("t2.2", "It cost $39.50.", "f3"),
           {"type": "agent.cancel", "turn_id": "t2", "heard": "It arrives on 4 January."}]
    assert told(log) == [{"order": "B207", "item": "Desk lamp", "says": [["Expected", "4 January 2027"]]}]


def test_the_receipt_follows_the_refund_after_the_call(client):  # noqa: F811
    with client.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff:
        with call(client) as ws:
            ws.send_json({"type": "call.start"})
            key = until(ws, "call.key")["key"]
            until(ws, "agent.done")
            ws.send_json({"type": "caller.typed", "text": "I want a refund for order A81."})
            action = until(ws, "approval.requested")["action_id"]
            until(ws, "agent.done")
            ws.send_json({"type": "session.end"})
            until(ws, "session.ended")
        r = client.get("/api/receipts/" + key).json()
        refund = r["refunds"][0]
        assert refund | {"proof": ""} == {"order": "A81", "item": "Wireless headphones", "amount": "$149.99", "state": "waiting", "proof": ""} and len(refund["proof"]) == 12
        staff.send_json({"type": "approval.decide", "action_id": action, "approve": True})
        while not staff.receive_json()["decided"]:
            pass
        later = client.get("/api/receipts/" + key).json()["refunds"][0]
        assert later["state"] == "succeeded" and later["proof"] != refund["proof"]


def test_a_receipt_cannot_be_guessed_and_says_nothing_about_ids(client):  # noqa: F811
    assert client.get("/api/receipts/x").status_code == 404
    with call(client) as ws:
        seen = []
        ws.send_json({"type": "call.start"})
        key = until(ws, "call.key", seen)["key"]
        until(ws, "agent.done")
        ws.send_json({"type": "caller.typed", "text": "refund"})
        action = until(ws, "approval.requested")["action_id"]
        until(ws, "agent.done")
        ws.send_json({"type": "session.end"})
        until(ws, "session.ended")
    assert len(key) >= 22
    text = client.get("/api/receipts/" + key).text
    assert action not in text and "C4521" not in text
    assert key not in client.get("/api/calls").text                       # the key is the caller's alone


def test_a_call_without_any_result_leaves_no_receipt(client):  # noqa: F811
    with call(client) as ws:
        ws.send_json({"type": "call.start"})
        key = until(ws, "call.key")["key"]
        until(ws, "agent.done")
        ws.send_json({"type": "session.end"})
        until(ws, "session.ended")
    assert client.get("/api/receipts/" + key).status_code == 404


def test_receipts_and_photos_are_forgotten_after_their_days(tmp_path):
    now = [1_000_000.0]
    r = Receipts(tmp_path / "r.sqlite3", 30, lambda: now[0])
    r.put("k", {"at": now[0]})
    p = r.add_photo("call", "C1", "A1", JPEG)
    assert r.get("k") and r.photo(p)
    now[0] += 31 * 86400
    r.put("other", {"at": now[0]})
    assert r.get("k") is None and r.photo(p) is None
