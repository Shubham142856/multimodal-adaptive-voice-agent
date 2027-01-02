"""Phone calls.

A phone company that offers media streams (Twilio's format, which others have copied) asks ``/phone/call`` what to do with
a call, and is told to open a socket to ``/phone/line``. That socket carries JSON with 8 kHz mu-law sound. ``PhoneLine`` makes
it look like the browser's socket, so the call itself is the same code for both.

Who may ring: only requests signed with the account's token. They receive a ticket that opens one line, once, within a minute.
Who is calling: nobody knows. A caller's number can be faked, so it proves nothing here. A code does, as on the page.

What the caller heard: sound is sent in step with time and only ``LEAD_MS`` ahead, each piece followed by a mark that comes back
when it has been played. Marks that come back because the buffer was emptied belong to an older round and are ignored.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time
from collections import deque
from typing import Any, Callable, Mapping
from xml.sax.saxutils import quoteattr

import numpy as np
from starlette.websockets import WebSocketDisconnect

from src.maths.sound import Resampler, mulaw_decode, mulaw_encode, to_pcm

LEAD_MS = 200
PIECE_MS = 100
RECORDED = {"en": "This call is recorded.", "hi": "यह कॉल रिकॉर्ड की जा रही है।"}
ASSISTANT = {"en": "You are talking to an automated assistant.", "hi": "आप एक ऑटोमेटेड असिस्टेंट से बात कर रहे हैं।"}
GONE = {"type": "websocket.disconnect"}


def on_the_phone(assistant: dict[str, Any], recorded: bool) -> dict[str, Any]:
    """The page shows that it is a machine and that it records. Here it has to be said, also to somebody who talks over the greeting."""
    a, lang = assistant, assistant["lang"]
    also = [RECORDED[lang]] if recorded else []
    return {**a, "greet": " ".join([a["greet"], *also]), "must_know": " ".join([ASSISTANT[lang], *also])}


def signature(token: str, url: str, form: Mapping[str, str]) -> str:
    said = url + "".join(k + form[k] for k in sorted(form))
    return base64.b64encode(hmac.new(token.encode(), said.encode(), hashlib.sha1).digest()).decode()


def answer(url: str, ticket: str) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response><Connect><Stream url={quoteattr(url)}>'
            f'<Parameter name="ticket" value={quoteattr(ticket)}/></Stream></Connect></Response>')


BUSY = '<?xml version="1.0" encoding="UTF-8"?><Response><Reject reason="busy"/></Response>'


class Tickets:
    def __init__(self, clock: Callable[[], float] = time.monotonic, good_for_s: float = 60) -> None:
        self._clock, self._good, self._open = clock, good_for_s, {}

    def new(self, assistant: str) -> str:
        now = self._clock()
        self._open = {k: v for k, v in self._open.items() if v[1] > now}
        key = secrets.token_urlsafe(24)
        self._open[key] = (assistant, now + self._good)
        return key

    def take(self, key: Any) -> str | None:
        """Which assistant was called. None: no such ticket, too old, or used before."""
        found = self._open.pop(key, None) if isinstance(key, str) else None
        return found[0] if found and found[1] > self._clock() else None


async def start_of(ws: Any) -> dict[str, Any] | None:
    """The first messages of a line: who it is and what came with it."""
    for _ in range(3):
        try:
            m = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
        except (ValueError, asyncio.TimeoutError):
            return None
        if isinstance(m, dict) and m.get("event") == "start" and isinstance(m.get("start"), dict):
            return m["start"]
    return None


class PhoneLine:
    """Has the three methods of a WebSocket that ``LiveCall`` uses."""

    def __init__(self, ws: Any, stream: str, key_pause_s: float = 2.0) -> None:
        self._ws, self._stream, self._key_pause = ws, stream, key_pause_s
        self._inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._wait: deque[tuple[bytes, str, int]] = deque()          # sound, turn, how much of the turn is heard after it
        self._sent: deque[tuple[str, tuple[bytes, str, int]]] = deque()     # sent and not confirmed yet
        self._length: dict[str, float] = {}                          # milliseconds of each turn so far
        self._round, self._held, self._edge = 0, False, 0.0
        self._news, self._one = asyncio.Event(), asyncio.Lock()
        self._up, self._down = Resampler(8000, 16000), {24000: Resampler(24000, 8000), 16000: Resampler(16000, 8000)}
        self._person, self._keys, self._keys_at = "", "", None
        self._jobs: list[asyncio.Future[Any]] = []

    async def __aenter__(self) -> "PhoneLine":
        self._jobs = [asyncio.ensure_future(self._listen()), asyncio.ensure_future(self._speak())]
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._keys_at:
            self._keys_at.cancel()
        for j in self._jobs:
            j.cancel()
        await asyncio.gather(*self._jobs, return_exceptions=True)

    # ── from the caller ─────────────────────────────────────────────────────

    async def receive(self) -> dict[str, Any]:
        return await self._inbox.get()

    def _tell(self, kind: str, **fields: Any) -> None:
        self._inbox.put_nowait({"type": "websocket.receive", "text": json.dumps({"type": kind, **fields})})

    async def _listen(self) -> None:
        try:
            while True:
                try:
                    m = json.loads(await self._ws.receive_text())
                    kind = m.get("event")
                    if kind == "media":
                        pcm = np.frombuffer(mulaw_decode(base64.b64decode(m["media"]["payload"], validate=True)), "<i2")
                        self._inbox.put_nowait({"type": "websocket.receive", "bytes": to_pcm(self._up.push(pcm / 32768))})
                    elif kind == "mark":
                        self._confirmed(m["mark"]["name"])
                    elif kind == "dtmf":
                        self._key(m["dtmf"]["digit"])
                    elif kind == "stop":
                        return
                except (ValueError, KeyError, TypeError, AttributeError, binascii.Error):
                    continue                                   # not what was agreed: as if it had not been sent
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self._inbox.put_nowait(GONE)

    def _confirmed(self, name: str) -> None:
        if not any(n == name for n, _ in self._sent):
            return
        while self._sent:
            n, (_, turn, heard) = self._sent.popleft()
            if n == name:
                if turn:
                    self._tell("playback", turn_id=turn, played_ms=heard)
                return

    def _key(self, digit: str) -> None:
        if self._keys_at:
            self._keys_at.cancel()
        if digit == "#":
            return self._typed()
        self._keys = "" if digit == "*" else (self._keys + digit[:1])[-32:]
        self._keys_at = asyncio.get_running_loop().call_later(self._key_pause, self._typed)

    def _typed(self) -> None:
        keys, self._keys = self._keys, ""
        if keys == "0":
            self._tell("person.wanted")
        elif keys:
            self._tell("caller.typed", text=keys)

    # ── to the caller ───────────────────────────────────────────────────────

    async def send_text(self, text: str) -> None:
        e = json.loads(text)
        kind = e["type"]
        if kind in ("agent.hold", "agent.cancel"):
            self._round += 1
            self._held = kind == "agent.hold"
            if self._held:                                     # what nobody has confirmed is played again afterwards
                self._wait.extendleft(reversed([piece for _, piece in self._sent]))
            else:
                self._wait.clear()
            self._sent.clear()
            self._edge = 0.0
            await self._put(event="clear")
        elif kind == "agent.release":
            self._held = False
        elif kind == "person.joined":
            self._person = e["clause_id"]
        elif kind == "person.left":
            self._person = ""
        self._news.set()

    async def send_bytes(self, data: bytes) -> None:
        clause, pcm = data[1:1 + data[0]].decode(), np.frombuffer(data[1 + data[0]:], "<i2")
        person = clause == self._person
        rate, turn = (16000, "") if person else (24000, clause.rpartition(".")[0])
        sound = mulaw_encode(to_pcm(self._down[rate].push(pcm / 32768)))
        before = self._length.get(turn, 0.0)
        end = self._length[turn] = before + len(pcm) * 1000 / rate
        size = PIECE_MS * 8
        cuts = range(0, max(1, len(sound)), size)
        for i, at in enumerate(cuts):
            self._wait.append((sound[at:at + size], turn, round(end if i == len(cuts) - 1 else before + (i + 1) * PIECE_MS)))
        self._news.set()

    async def _speak(self) -> None:
        try:
            while True:
                self._news.clear()
                early = self._edge - time.monotonic() - LEAD_MS / 1000
                if self._held or not self._wait:
                    await self._news.wait()
                elif early > 0:
                    try:
                        await asyncio.wait_for(self._news.wait(), early)
                    except asyncio.TimeoutError:
                        pass
                else:
                    piece = self._wait.popleft()
                    name = f"{self._round}:{piece[1]}:{piece[2]}"
                    self._sent.append((name, piece))
                    self._edge = max(self._edge, time.monotonic()) + len(piece[0]) / 8000
                    await self._put(event="media", media={"payload": base64.b64encode(piece[0]).decode()})
                    if name.startswith(f"{self._round}:"):
                        await self._put(event="mark", mark={"name": name})
        except (WebSocketDisconnect, RuntimeError):
            self._inbox.put_nowait(GONE)

    async def _put(self, **message: Any) -> None:
        async with self._one:
            await self._ws.send_text(json.dumps({**message, "streamSid": self._stream}))
