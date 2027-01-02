"""Phone calls: the same call code, behind a line that carries 8 kHz and is opened by a signed request."""

import asyncio
import base64
import json
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.live.assistants import MAVA, checked
from src.live.phone import LEAD_MS, PhoneLine, Tickets, signature
from src.live.server import Options, create_app
from src.live.stores import open_store
from src.maths.sound import mulaw_decode, mulaw_encode
from tests.live.test_server import FakeParts

OUTSIDE = "https://calls.example.com"
TOKEN = "a-token-of-the-phone-company"


def test_the_signature_is_the_one_of_the_phone_company():
    """The worked example from their documentation."""
    form = {"CallSid": "CA1234567890ABCDE", "Caller": "+14158675310", "Digits": "1234", "From": "+14158675310", "To": "+18005551212"}
    assert signature("12345", "https://example.com/myapp.php?foo=1&bar=2", form) == "L/OH5YylLD5NRKLltdqwSvS0BnU="


def test_a_ticket_opens_one_line_once_and_not_for_long():
    now = [0.0]
    t = Tickets(lambda: now[0])
    a, b = t.new("mava"), t.new("")
    assert t.take(a) == "mava" and t.take(a) is None and t.take("made up") is None and t.take(None) is None
    now[0] = 61
    assert t.take(b) is None


# ── the line alone ──────────────────────────────────────────────────────

class Wire:
    """The phone company's end."""

    def __init__(self) -> None:
        self.inbox, self.sent = asyncio.Queue(), []

    async def receive_text(self) -> str:
        m = await self.inbox.get()
        if m is None:
            raise WebSocketDisconnect(1000)
        return json.dumps(m)

    async def send_text(self, m: str) -> None:
        self.sent.append(json.loads(m))

    def say(self, **m) -> None:
        self.inbox.put_nowait(m)

    def of(self, kind: str) -> list[dict]:
        return [m for m in self.sent if m["event"] == kind]

    def played(self, n: int) -> None:
        """Confirms the first n marks that were sent."""
        for m in self.of("mark")[:n]:
            self.say(event="mark", mark=m["mark"])


def clip(ms: int, clause: str = "t1.1", rate: int = 24000) -> bytes:
    x = (np.sin(np.arange(ms * rate // 1000) * 2 * np.pi * 440 / rate) * 9000).astype("<i2").tobytes()
    return bytes([len(clause)]) + clause.encode() + x


async def nothing_more(line: PhoneLine, wait: float = 0.05) -> bool:
    try:
        await asyncio.wait_for(line.receive(), wait)
    except asyncio.TimeoutError:
        return True
    return False


async def test_the_caller_is_heard_at_the_rate_that_the_ears_expect():
    w = Wire()
    async with PhoneLine(w, "S1") as line:
        tone = (np.sin(np.arange(1600) * 2 * np.pi * 300 / 8000) * 9000).astype("<i2").tobytes()
        for i in range(0, len(tone), 320):
            w.say(event="media", media={"payload": base64.b64encode(mulaw_encode(tone[i:i + 320])).decode()})
        got = b""
        while len(got) < 6200:
            got += (await line.receive())["bytes"]
        x = np.frombuffer(got, "<i2")[200:3000].astype(float)
        assert 8000 < np.abs(x).max() < 10000
        assert np.argmax(np.abs(np.fft.rfft(x))) * 16000 / len(x) == pytest.approx(300, abs=10)


async def test_sound_leaves_in_step_with_time_and_counts_as_heard_when_confirmed():
    w = Wire()
    async with PhoneLine(w, "S1") as line:
        await line.send_bytes(clip(1000))
        await asyncio.sleep(0.15)
        sent = sum(len(mulaw_decode(base64.b64decode(m["media"]["payload"]))) for m in w.of("media")) / 16
        assert LEAD_MS <= sent <= LEAD_MS + 300               # not everything at once: then it could not be stopped
        assert all(m["streamSid"] == "S1" for m in w.sent)
        assert await nothing_more(line)                       # sent is not heard
        w.played(1)
        e = json.loads((await line.receive())["text"])
        assert e == {"type": "playback", "turn_id": "t1", "played_ms": 100}


async def test_a_held_voice_stops_at_once_and_carries_on_where_it_was():
    w = Wire()
    async with PhoneLine(w, "S1") as line:
        await line.send_bytes(clip(1000))
        await asyncio.sleep(0.03)
        w.played(1)
        await line.receive()
        await line.send_text(json.dumps({"type": "agent.hold"}))
        n = len(w.of("media"))
        assert w.sent[-1] == {"event": "clear", "streamSid": "S1"}
        late = w.of("mark")[1]["mark"]
        w.say(event="mark", mark=late)                         # a cleared buffer returns its marks too: that was not heard
        await asyncio.sleep(0.15)
        assert len(w.of("media")) == n and await nothing_more(line)
        await line.send_text(json.dumps({"type": "agent.release"}))
        await asyncio.sleep(0.03)
        again = w.of("mark")[-1]["mark"]["name"]
        assert int(again.rsplit(":", 1)[1]) <= 100 + LEAD_MS + 100
        w.say(event="mark", mark=w.of("mark")[len(w.of("mark")) - 1]["mark"])
        assert json.loads((await line.receive())["text"])["played_ms"] >= 200


async def test_a_cancelled_answer_is_gone_and_the_next_one_plays():
    w = Wire()
    async with PhoneLine(w, "S1") as line:
        await line.send_bytes(clip(800))
        await asyncio.sleep(0.03)
        await line.send_text(json.dumps({"type": "agent.cancel", "turn_id": "t1", "heard": ""}))
        assert w.sent[-1]["event"] == "clear"
        n = len(w.sent)
        await line.send_bytes(clip(100, "t2.1"))
        await asyncio.sleep(0.05)
        new = w.sent[n:]
        assert len([m for m in new if m["event"] == "media"]) == 1
        w.say(event="mark", mark=new[-1]["mark"])
        assert json.loads((await line.receive())["text"]) == {"type": "playback", "turn_id": "t2", "played_ms": 100}


async def test_the_sound_of_a_colleague_passes_without_being_counted():
    w = Wire()
    async with PhoneLine(w, "S1") as line:
        await line.send_text(json.dumps({"type": "person.joined", "clause_id": "p1"}))
        await line.send_bytes(clip(200, "p1", 16000))
        await asyncio.sleep(0.05)
        assert sum(len(base64.b64decode(m["media"]["payload"])) for m in w.of("media")) == pytest.approx(1600, abs=40)
        w.played(2)
        assert await nothing_more(line)


async def test_keys_are_typed_digits_and_zero_calls_a_person():
    w = Wire()
    async with PhoneLine(w, "S1", key_pause_s=0.05) as line:
        for d in "123456#":
            w.say(event="dtmf", dtmf={"digit": d})
        assert json.loads((await line.receive())["text"]) == {"type": "caller.typed", "text": "123456"}
        for d in "4711":
            w.say(event="dtmf", dtmf={"digit": d})
        assert json.loads((await line.receive())["text"]) == {"type": "caller.typed", "text": "4711"}
        w.say(event="dtmf", dtmf={"digit": "0"})
        assert json.loads((await line.receive())["text"]) == {"type": "person.wanted"}


async def test_hanging_up_and_nonsense():
    w = Wire()
    async with PhoneLine(w, "S1") as line:
        for bad in ({"event": "media"}, {"event": "media", "media": {"payload": "%%%"}}, {"event": "mark", "mark": {"name": "x"}}, {"event": "mark"}, {"event": "dtmf", "dtmf": {}}, {"event": 5}):
            w.say(**bad)
        w.say(event="stop")
        assert (await line.receive())["type"] == "websocket.disconnect"


# ── the server ──────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, lines=1, phone_token=TOKEN, phone_url=OUTSIDE)), base_url=OUTSIDE) as c:
        yield c


def ring(client, url="/phone/call?to=mava", sign=None, **form):
    form = {"CallSid": "CA1", "From": "+4915112345678", **form}
    return client.post(url, data=form, headers={"X-Twilio-Signature": sign or signature(TOKEN, OUTSIDE + url, form)})


def ticket(r) -> str:
    return re.search(r'name="ticket" value="([^"]+)"', r.text)[1]


def test_only_the_phone_company_can_make_it_ring(client):
    assert ring(client, sign="made up").status_code == 403
    assert client.post("/phone/call").status_code == 403
    r = ring(client)
    assert r.status_code == 200 and "xml" in r.headers["content-type"]
    assert f'<Stream url="wss://calls.example.com/phone/line">' in r.text


def test_without_a_phone_company_there_is_no_phone(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path)), base_url="http://127.0.0.1:8100") as c:
        assert c.post("/phone/call").status_code == 404
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("ws://127.0.0.1:8100/phone/line") as ws:
                ws.receive_text()


def test_the_line_opens_only_with_a_ticket(client):
    for who in ({}, {"ticket": "made up"}):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("wss://calls.example.com/phone/line") as ws:
                ws.send_json({"event": "connected"})
                ws.send_json({"event": "start", "start": {"streamSid": "S1", "customParameters": who}})
                ws.receive_text()


@pytest.fixture
def real_shop(tmp_path):
    with TestClient(create_app(FakeParts(), Options(data=tmp_path, lines=1, phone_token=TOKEN, phone_url=OUTSIDE), open_store("examples/shop", "", 30)), base_url=OUTSIDE) as c:
        yield c


def test_a_call_says_that_it_is_recorded_and_does_not_trust_the_number(real_shop):
    client = real_shop
    t = ticket(ring(client))
    with client.websocket_connect("wss://calls.example.com/phone/line") as ws:
        ws.send_json({"event": "connected"})
        ws.send_json({"event": "start", "start": {"streamSid": "S1", "customParameters": {"ticket": t}}})
        while (m := ws.receive_json())["event"] != "media":
            pass
        now = client.portal.call(client.app.state.desk.snapshot)["calls"][0]
        assert next(iter(client.app.state.desk.calls.values())).customer == ""        # who is calling has to be proven on the phone too
        said = now["lines"][0]["text"]
        assert "automated" in said and said.endswith("This call is recorded.")
        busy = ring(client)
        assert "<Reject" in busy.text and "ticket" not in busy.text       # one line, and it is taken
        ws.send_json({"event": "stop"})


def test_the_settings_are_checked():
    with pytest.raises(ValueError, match="LIVE_PHONE_URL"):
        Options(phone_token=TOKEN).check()
    with pytest.raises(ValueError, match="https"):
        Options(phone_token=TOKEN, phone_url="http://calls.example.com").check()
    for public in ({"phone_token": TOKEN, "phone_url": OUTSIDE}, {"names": ("calls.example.com",)}):
        with pytest.raises(ValueError, match="LIVE_STAFF_KEY"):       # reached from outside through another server
            Options(**public).check()
        Options(**public, staff_key="a long enough key").check()


def test_health_says_that_it_is_up_and_nothing_else(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_what_a_page_shows_is_said_on_the_phone_and_voiced_while_it_rings(tmp_path):
    from src.live.parts import Parts
    from src.live.phone import on_the_phone
    from src.live.voices import KokoroVoice
    for a in (MAVA, checked({"lang": "hi", "base": "ila", "name": "Ila"}, MAVA)):
        b = on_the_phone(a, True)
        assert b["greet"].startswith(a["greet"]) and len(b["greet"]) > len(a["greet"])
        assert on_the_phone(a, False)["greet"] == a["greet"] and on_the_phone(a, False)["must_know"]
        p = Parts(models=tmp_path, keys={}, ollama_models=list, data=tmp_path)
        p._loaded["kokoro"] = object.__new__(KokoroVoice)
        assert p.voice("kokoro", b)._first[:2] == [b["greet"], b["must_know"]]
    assert "रिकॉर्ड" in b["must_know"] and "ऑटोमेटेड" in b["must_know"]


def test_a_phone_that_could_not_speak_is_not_answered(tmp_path):
    class Mute(FakeParts):
        def setup(self):
            return {**super().setup(), "cannot": "Set GROQ_API_KEY"}

        def voice(self, choice, assistant=None):
            class V:
                async def prepare(self):
                    raise RuntimeError("no voice")
            return V()
    with TestClient(create_app(Mute(), Options(data=tmp_path, phone_token=TOKEN, phone_url=OUTSIDE)), base_url=OUTSIDE) as c:
        assert "<Reject" in ring(c).text
