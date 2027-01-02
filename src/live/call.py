"""One caller on one WebSocket, and the desk where colleagues decide.

The caller's socket can speak, type, hang up and ask for a person. Approving is
not in its vocabulary: decisions come only through ``Desk.decide``, which the
server connects to the staff socket.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
import uuid
from datetime import datetime
from typing import Any, AsyncIterator, Awaitable, Callable

from starlette.websockets import WebSocket, WebSocketDisconnect

from src.control import protocol
from src.control.actions import GrantError, PolicyRefusal, State
from src.control.gate import CommitmentGate
from src.control.session import Call, Message, Session, Tool, View
from src.control.turns import Frame, TurnConfig, TurnMachine

from .assistants import MAVA, rules_for, sentences, tools_of
from .ears import FRAME_MS, Frames
from .numbers import Numbers
from .receipt import PHOTOS, Receipts, make
from .record import Shelf, Tape, deeds
from .patience import Patience
from .shop import CUSTOMERS, Shop
from .understood import understood

STILL_THERE = "Are you still there?"
GOODBYE = "I'll end the call here. Goodbye."
BACK = "This is {} again. Is there anything else I can help with?"
WAITING = "A colleague has been told. I'm still here if you need anything else."
PHOTO = "Thank you, your photo has arrived."
PERSON = "I've told a colleague that you would like to talk to a person."
OFFER = "I can't answer that myself. Should a colleague help you?"

_ASKS = re.compile(r"\b(?:person|human|colleague|someone|somebody|agent|representative|manager|supervisor|operator|staff|put me through|"
                   r"transfer me|call me back)\b", re.I)
_YES = re.compile(r"(?:oh |um |uh )?(?:yes|yeah|yep|yup|sure|ok|okay|please|go ahead|do that|that would|alright|all right|fine|great|of course|"
                  r"definitely|absolutely|i would|i'd)\b", re.I)
_MONEY = re.compile(r"\b(?:refund|money|pay|approve|cancel|return|replace)", re.I)
_NO = re.compile(r"(?:no|nope|nah|not)\b|.*\b(?:don't|do not) (?:want|need)\b", re.I)


def wants_person(text: str, before: str) -> bool:
    """A colleague is called because the caller asked or agreed, not because the model was at a loss."""
    if _NO.match(text.strip()):
        return False
    return bool(_ASKS.search(text) or _YES.match(text.strip()) and before.rstrip().endswith("?") and _ASKS.search(before))


def agreed(text: str, before: str) -> bool:
    """A plain yes to an offered colleague, and nothing else to answer. Then there is nothing left for the model to decide."""
    asked = re.split(r"(?<=[.!?])\s+", before.strip())[-1]
    return (asked.endswith("?") and bool(_ASKS.search(asked)) and not _MONEY.search(asked)
            and len(text.split()) <= 8 and bool(_YES.match(text.strip())) and not _NO.match(text.strip()))


class Desk:
    """Open calls, refunds that wait for a decision, and what was decided."""

    def __init__(self, shop: Shop, ledger: Any, shelf: Shelf | None = None, trouble: Callable[[], str] = lambda: "",
                 numbers: Numbers | None = None, patience: Patience | None = None, receipts: Receipts | None = None) -> None:
        self.receipts = receipts or Receipts()
        self.patience = patience or Patience()
        self._trouble, self.numbers = trouble, numbers
        self.shop, self.ledger, self.shelf = shop, ledger, shelf or Shelf()
        self.calls: dict[str, LiveCall] = {}
        self._owner: dict[str, LiveCall] = {}
        self._asked: dict[str, str] = {}
        self._watchers: set[asyncio.Queue[dict[str, Any]]] = set()
        ledger.recover()

    def requested(self, action_id: str, call: "LiveCall") -> None:
        self._owner[action_id], self._asked[action_id] = call, call.last_said
        self.receipts.about_order(call.id, self.ledger.get(action_id).args["order_id"])

    def decide(self, action_id: str, approve: bool, approver: str) -> None:
        call = self._owner.get(action_id)
        try:
            if call and call.session and call.id in self.calls:
                call.session.on_decision(action_id, approve, approver)
            elif approve:
                self.ledger.execute(action_id, self.ledger.approve(action_id, approver), self.shop.pay_back)
            else:
                self.ledger.reject(action_id, approver, "declined by staff")
        except (GrantError, PolicyRefusal, KeyError):
            pass                       # two colleagues clicked, or the rules changed: the snapshot shows the truth
        self.changed()

    def snapshot(self) -> dict[str, Any]:
        rows = [self.ledger.get(h["action_id"]) for h in self.ledger.history() if h["event"] == "proposed"]
        show = [{"action_id": a.id, "order_id": a.args["order_id"], "amount": a.args["amount"], "state": a.state.value,
                 "name": CUSTOMERS.get(a.customer_id, a.customer_id), "since": a.changed_at, "asked": self._asked.get(a.id, ""),
                 "on_call": (o := self._owner.get(a.id)) is not None and o.id in self.calls, "call_id": o.id if o else "", "approver": a.approver,
                 "order": self.shop.order_for(a.customer_id, a.args["order_id"]), "photos": self.receipts.photos(a.customer_id, a.args["order_id"])} for a in rows]
        return {"now": time.time(), "trouble": self._trouble(),
                "calls": [{"id": c.id, "name": c.name, "assistant": c.assistant["name"], "by": c.assistant["id"], "taken": c.taken, "since": c.since, "wants_person": c.wants_person, "lines": c.lines[-6:]}
                          for c in self.calls.values()],
                "waiting": [x for x in show if x["state"] == State.PROPOSED],
                "decided": [x for x in reversed(show) if x["state"] != State.PROPOSED][:12]}

    def state_of(self, action_id: str) -> str | None:
        try:
            return self.ledger.get(action_id).state.value
        except KeyError:
            return None

    def changed(self) -> None:
        if self._watchers:
            now = self.snapshot()
            for q in self._watchers:
                q.put_nowait(now)

    async def watch(self) -> AsyncIterator[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._watchers.add(q)
        try:
            yield self.snapshot()
            while True:
                yield await q.get()
        finally:
            self._watchers.discard(q)


class LiveCall:
    def __init__(self, ws: WebSocket, desk: Desk, parts: Any, choice: dict[str, str], customer_id: str,
                 quiet_s: float = 12, longest_s: float = 900, assistant: dict[str, Any] = MAVA) -> None:
        self.id, self.name, self.since = uuid.uuid4().hex[:8], CUSTOMERS[customer_id], time.time()
        self.key, self.photos = secrets.token_urlsafe(18), 0        # whoever has the key sees the receipt, so it is in no record
        self.lines: list[dict[str, str]] = []
        self.wants_person, self.last_said, self.assistant = False, "", assistant
        self.session: Session | None = None
        self._ws, self._desk, self._parts, self._choice, self._customer = ws, desk, parts, choice, customer_id
        self._quiet, self._longest = quiet_s, longest_s
        self._out: asyncio.Queue[str | bytes | None] = asyncio.Queue()
        self._why = "Call ended"
        self._waiting: set[str] = set()
        self._watching: set[asyncio.Queue[str | bytes | None]] = set()
        self._person, self._was_wanted = "", False                 # the id of a colleague's sound while they are on the line
        self.tape = Tape(sound=desk.shelf.most > 0)

    # ── the session and what it is connected to ─────────────────────────────

    def _open(self) -> Session:
        p, c, shop, who = self._parts, self._choice, self._desk.shop, self._customer
        me = self.assistant
        orders = shop.orders_of(who) if me["orders"] else []
        refunds = me["orders"] and me["refunds"]

        async def get_order(args: dict[str, Any]) -> dict[str, Any] | None:
            return shop.order_for(who, str(args["order_id"]))

        def heard(text: str) -> list[Call | Message]:
            before = next((m.text for m in reversed(s.history) if m.role == "agent"), "")
            if agreed(text, before) and not self.wants_person:
                return [Call("get_person", {})]
            return understood(text, orders, (s.evidence.about or "").removeprefix("order:"), bent)

        def bent(text: str, order: str) -> None:
            s.evidence.add_tool_result("line", f"order:{order}", {"heard_as": text}, int(s.now()))

        s = Session(
            customer_id=who, machine=TurnMachine(TurnConfig(frame_ms=FRAME_MS, wait=self._desk.patience.wait)), transcriber=p.ears(c["hears"]),
            turn_model=p.turn_end(), brain=self._with_amount(p.mind(c["thinks"], rules_for(me, self.name, orders), tools_of(me))), voice=p.voice(c["speaks"], me),
            tools={"get_order": Tool(get_order, lambda a: f"order:{str(a['order_id']).strip().upper()}", ttl_ms=300_000)} if orders else {},
            actions={"request_refund": ("refund", shop.pay_back)} if refunds else {}, gate=CommitmentGate(judge=getattr(p, "judge", None)),
            ledger=self._desk.ledger, send=self._event, send_audio=self._audio, draft_from=0.1,
            anticipate=heard, dead_end=lambda: WAITING if self.wants_person else OFFER, settle_ms=900, bridge_after_ms=1300,
            notices={"get_person": (self._want_person, lambda: WAITING if self._was_wanted else PERSON, lambda text, before: self.wants_person or wants_person(text, before), OFFER)}, opening=me["greet"],
            partial_every_ms=getattr(p, "partial_every_ms", lambda hears: None)(c["hears"]))
        for o in orders:                # the caller is signed in: which orders are theirs is known from the start
            s.evidence.add_tool_result("account", f"order:{o['order_id']}", {"order_id": o["order_id"], "item": o["item"]}, 0)
        s.evidence.add_tool_result("account", "customer", {"name": self.name}, 0)
        s.evidence.know("business", sentences(me["knows"]))
        s.evidence.about = None
        return s

    def _with_amount(self, brain: Any) -> Callable[[View], AsyncIterator[Any]]:
        """The model names the order. The amount comes from the order itself, never from the model."""
        async def ask(view: View) -> AsyncIterator[Any]:
            async for part in brain(view):
                if isinstance(part, Call) and part.tool == "request_refund":
                    oid = str(part.args.get("order_id", "")).strip().upper()
                    order = self._desk.shop.order_for(self._customer, oid)
                    part = Call(part.tool, {"order_id": oid, "amount": order["total"] if order else 0})
                yield part
        return ask

    def _event(self, e: dict[str, Any]) -> None:
        kind = e["type"]
        if kind == "session.started":
            e |= {"call_id": self.id, "assistant": {k: self.assistant[k] for k in ("id", "name", "business", "base", "col", "c")}}
        elif kind in ("person.joined", "person.left"):
            self._person = e.get("clause_id", "")
        if kind == "caller.final":
            self.last_said = e["text"]
            self.lines.append({"who": "caller", "text": e["text"]})
        elif kind == "agent.audio":
            self.lines.append({"who": "agent", "text": e["text"]})
        elif kind == "approval.requested":
            self._waiting.add(e["action_id"])
            self._desk.requested(e["action_id"], self)
        elif kind == "action.state":
            self._waiting.discard(e["action_id"])
        self.tape.event(e)
        self._to_all(json.dumps(e, default=str))
        if kind in ("caller.final", "agent.audio", "approval.requested", "action.state", "person.joined", "person.left"):
            self._desk.changed()

    def _audio(self, clause_id: str, pcm: bytes) -> None:
        self.tape.agent(clause_id, clause_id.rpartition(".")[0], pcm)
        cid = clause_id.encode()
        self._to_all(bytes([len(cid)]) + cid + pcm)

    def _to_all(self, m: str | bytes) -> None:
        self._out.put_nowait(m)
        for q in self._watching:
            q.put_nowait(b"\x02" + m if isinstance(m, bytes) else m)

    # ── colleagues ──────────────────────────────────────────────────────────

    async def watch(self, ws: WebSocket) -> None:
        """A colleague sees and hears this call, may whisper to the assistant, and may take over."""
        q: asyncio.Queue[str | bytes | None] = asyncio.Queue()
        await ws.send_text(json.dumps({"type": "watch.start", "id": self.id, "name": self.name, "assistant": self.assistant,
                                       "now": self.session.now(), "log": self.tape.timeline()}, default=str))
        self._watching.add(q)
        mine = False

        async def pass_on() -> None:
            while (m := await q.get()) is not None:
                await (ws.send_bytes(m) if isinstance(m, bytes) else ws.send_text(m))
            await ws.close()
        job = asyncio.ensure_future(pass_on())
        try:
            while True:
                m = await ws.receive()
                if m["type"] == "websocket.disconnect":
                    return
                if m.get("bytes"):
                    if mine and self._person:
                        self.tape.person(self._person, m["bytes"], self.session.now())
                        cid = self._person.encode()
                        self._out.put_nowait(bytes([len(cid)]) + cid + m["bytes"])
                elif (e := protocol.from_client(m.get("text") or "")) is None:
                    continue
                elif e["type"] == "call.whisper" and e["text"].strip():
                    self.session.whisper(e["text"].strip()[:200])
                elif e["type"] == "call.take" and not self.taken:
                    mine, self.wants_person = True, False
                    self.session.hand_over()
                    self._desk.changed()
                elif e["type"] == "call.return" and mine:
                    mine = False
                    self.session.hand_back(BACK.format(self.assistant["name"]))
                    self._desk.changed()
        finally:
            job.cancel()
            self._watching.discard(q)
            if mine and self.id in self._desk.calls:
                self.session.hand_back(BACK.format(self.assistant["name"]))
                self._desk.changed()

    @property
    def taken(self) -> bool:
        return bool(self.session and self.session.away)

    # ── running ─────────────────────────────────────────────────────────────

    async def run(self) -> None:
        if hasattr(self._parts, "prepare"):
            await self._parts.prepare(self._choice)
        self.session = self._open()
        self._desk.calls[self.id] = self
        self._desk.changed()
        jobs = [asyncio.ensure_future(j) for j in (self._send(), self._receive(), self._watch())]
        try:
            self._out.put_nowait(json.dumps(protocol.event("call.key", 0, key=self.key)))
            self.session.start()
            await asyncio.wait(jobs[1:], return_when=asyncio.FIRST_COMPLETED)
            self._desk.calls.pop(self.id, None)
            self.session.end(self._why)
            self._desk.patience.learn(self.session.pauses)
            await self._keep()
            for q in (self._out, *self._watching):     # only now, so that the recording is there when they look for it
                q.put_nowait(None)
            await asyncio.wait([jobs[0]], timeout=2)
        finally:
            self.session.close()               # first what must happen, then what may be interrupted
            self._desk.calls.pop(self.id, None)
            self._desk.changed()
            for j in jobs:
                j.cancel()
            await asyncio.wait(jobs)

    def photo(self, jpeg: bytes) -> None:
        """The caller sent a picture. The model is told that there is one and never what is on it, because it cannot know."""
        if self.photos >= PHOTOS:
            raise OverflowError
        self.photos += 1
        s = self.session
        order = (s.evidence.about or "").removeprefix("order:") if (s.evidence.about or "").startswith("order:") else ""
        self._desk.receipts.add_photo(self.id, self._customer, order, jpeg)
        self._event(protocol.event("photo.received", s.now(), order_id=order))
        s.note(f"The caller has sent a photo{f' about order {order}' if order else ''}. You can't see it. A colleague sees it beside the refund request.")
        s.announce(PHOTO)
        self._desk.changed()

    async def _keep(self) -> None:
        if kept := make(self.tape.log, self._desk.receipts.sent(self.id), self._was_wanted, at=self.since, customer=self._customer,
                        assistant={k: self.assistant[k] for k in ("name", "business", "col")}):
            self._desk.receipts.put(self.key, kept)
        if not any(l["who"] == "caller" for l in self.lines):
            return
        did = deeds(self.tape.log) + (["Told a colleague that a person was wanted"] if self._was_wanted else [])
        about = {"name": self.name, "since": self.since, "seconds": round(self.tape.ms / 1000, 1), "did": did,
                 "assistant": self.assistant, "person": self._was_wanted or any(e["type"] == "person.joined" for e in self.tape.log),
                 "last": self.last_said}
        if self._desk.numbers:
            self._desk.numbers.add(self.id, about, self.tape.log)
        if self._desk.shelf.most:
            about["print"] = await asyncio.to_thread(self.tape.print)
        self._desk.shelf.keep(self.id, self.tape, about)

    def _want_person(self) -> None:
        if self.wants_person:
            return
        self.wants_person = self._was_wanted = True
        self._desk.changed()

    async def _send(self) -> None:
        while (m := await self._out.get()) is not None:
            await (self._ws.send_bytes(m) if isinstance(m, bytes) else self._ws.send_text(m))

    async def _receive(self) -> None:
        frames, speech, s = Frames(), self._parts.detector(), self.session
        try:
            while True:
                m = await self._ws.receive()
                if m["type"] == "websocket.disconnect":
                    return
                if m.get("bytes"):
                    self.tape.caller(m["bytes"], s.now())
                    for q in self._watching:
                        q.put_nowait(b"\x01" + m["bytes"])
                    for pcm in frames.push(m["bytes"]):
                        s.on_frame(Frame(round(s.now()), pcm, speech(pcm)))
                elif (e := protocol.from_client(m.get("text") or "")) is None:
                    continue
                elif e["type"] == "session.end":
                    return
                elif e["type"] == "playback":
                    self.tape.played(e["turn_id"], e["played_ms"], s.now())
                    s.on_playback(e["turn_id"], e["played_ms"])
                elif e["type"] == "caller.typed" and e["text"].strip():
                    s.on_text(e["text"].strip()[:300])
                elif e["type"] == "person.wanted" and not self.wants_person:
                    self._want_person()
                    s.announce(PERSON)
        except WebSocketDisconnect:
            return

    async def _watch(self) -> None:
        """Nobody there? Ask once, then end politely. Somebody waiting for a colleague may be quiet for longer."""
        s, asked, since = self.session, False, time.monotonic()
        began = since
        while time.monotonic() - began < self._longest:
            await asyncio.sleep(min(0.25, self._quiet / 4))
            if not s.idle or s.away:
                since, asked = time.monotonic(), asked and s.saying_alone
            elif time.monotonic() - since > self._quiet * (8 if self._waiting else 1):
                s.announce(GOODBYE if asked else STILL_THERE)
                while not s.idle:
                    await asyncio.sleep(0.05)
                if asked:
                    self._why = "Nobody was there any more"
                    return
                asked, since = True, time.monotonic()
        self._why = "The call reached its time limit"


async def busy(ws: WebSocket) -> None:
    await ws.send_text(json.dumps(protocol.event("session.ended", 0, reason="All lines are busy")))
