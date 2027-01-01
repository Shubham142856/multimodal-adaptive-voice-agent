"""One caller on one WebSocket, and the desk where colleagues decide.

The caller's socket can speak, type, hang up and ask for a person. Approving is
not in its vocabulary: decisions come only through ``Desk.decide``, which the
server connects to the staff socket.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime
from typing import Any, AsyncIterator, Awaitable, Callable

from starlette.websockets import WebSocket, WebSocketDisconnect

from src.control import protocol
from src.control.actions import GrantError, PolicyRefusal, State
from src.control.gate import CommitmentGate
from src.control.session import Call, Session, Tool, View
from src.control.turns import Frame, TurnConfig, TurnMachine

from .brain import RULES
from .ears import FRAME_MS, Frames
from .shop import CUSTOMERS, Shop

STILL_THERE = "Are you still there?"
GOODBYE = "I'll end the call here. Goodbye."
PERSON = "I've told a colleague that you would like to talk to a person."


class Desk:
    """Open calls, refunds that wait for a decision, and what was decided."""

    def __init__(self, shop: Shop, ledger: Any) -> None:
        self.shop, self.ledger = shop, ledger
        self.calls: dict[str, LiveCall] = {}
        self._owner: dict[str, LiveCall] = {}
        self._asked: dict[str, str] = {}
        self._watchers: set[asyncio.Queue[dict[str, Any]]] = set()
        ledger.recover()

    def requested(self, action_id: str, call: "LiveCall") -> None:
        self._owner[action_id], self._asked[action_id] = call, call.last_said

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
                 "on_call": (o := self._owner.get(a.id)) is not None and o.id in self.calls, "approver": a.approver,
                 "order": self.shop.order_for(a.customer_id, a.args["order_id"])} for a in rows]
        return {"now": time.time(),
                "calls": [{"id": c.id, "name": c.name, "since": c.since, "wants_person": c.wants_person, "lines": c.lines[-6:]}
                          for c in self.calls.values()],
                "waiting": [x for x in show if x["state"] == State.PROPOSED],
                "decided": [x for x in reversed(show) if x["state"] != State.PROPOSED][:12]}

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
                 quiet_s: float = 12, longest_s: float = 900) -> None:
        self.id, self.name, self.since = uuid.uuid4().hex[:8], CUSTOMERS[customer_id], time.time()
        self.lines: list[dict[str, str]] = []
        self.wants_person, self.last_said = False, ""
        self.session: Session | None = None
        self._ws, self._desk, self._parts, self._choice, self._customer = ws, desk, parts, choice, customer_id
        self._quiet, self._longest = quiet_s, longest_s
        self._out: asyncio.Queue[str | bytes | None] = asyncio.Queue()
        self._why = "Call ended"
        self._waiting: set[str] = set()

    # ── the session and what it is connected to ─────────────────────────────

    def _open(self) -> Session:
        p, c, shop, who = self._parts, self._choice, self._desk.shop, self._customer
        orders = shop.orders_of(who)
        rules = RULES.format(name=self.name, orders=", ".join(f"{o['order_id']} ({o['item'].lower()})" for o in orders))

        async def get_order(args: dict[str, Any]) -> dict[str, Any] | None:
            return shop.order_for(who, str(args["order_id"]))

        s = Session(
            customer_id=who, machine=TurnMachine(TurnConfig(frame_ms=FRAME_MS)), transcriber=p.ears(c["hears"]),
            turn_model=p.turn_end(), brain=self._with_amount(p.mind(c["thinks"], rules)), voice=p.voice(c["speaks"]),
            tools={"get_order": Tool(get_order, lambda a: f"order:{str(a['order_id']).strip().upper()}", ttl_ms=300_000)},
            actions={"request_refund": ("refund", shop.pay_back)}, gate=CommitmentGate(judge=getattr(p, "judge", None)),
            ledger=self._desk.ledger, send=self._event, send_audio=self._audio, draft_from=0.1,
            anticipate=lambda text: [Call("get_order", {"order_id": i}) for i in shop.mentioned(who, text)], bridge_after_ms=1300,
            notices={"get_person": (self._want_person, PERSON)},
            partial_every_ms=getattr(p, "partial_every_ms", lambda hears: None)(c["hears"]))
        for o in orders:                # the caller is signed in: which orders are theirs is known from the start
            s.evidence.add_tool_result("account", f"order:{o['order_id']}", {"order_id": o["order_id"], "item": o["item"]}, 0)
        s.evidence.add_tool_result("account", "customer", {"name": self.name}, 0)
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
        self._out.put_nowait(json.dumps(e, default=str))
        if kind in ("caller.final", "agent.audio", "approval.requested", "action.state"):
            self._desk.changed()

    def _audio(self, clause_id: str, pcm: bytes) -> None:
        cid = clause_id.encode()
        self._out.put_nowait(bytes([len(cid)]) + cid + pcm)

    # ── running ─────────────────────────────────────────────────────────────

    async def run(self) -> None:
        if hasattr(self._parts, "prepare"):
            await self._parts.prepare(self._choice)
        self.session = self._open()
        self._desk.calls[self.id] = self
        self._desk.changed()
        jobs = [asyncio.ensure_future(j) for j in (self._send(), self._receive(), self._watch())]
        try:
            self.session.start()
            await asyncio.wait(jobs[1:], return_when=asyncio.FIRST_COMPLETED)
            self._desk.calls.pop(self.id, None)
            self.session.end(self._why)
            self._out.put_nowait(None)
            await asyncio.wait([jobs[0]], timeout=2)
        finally:
            self.session.close()               # first what must happen, then what may be interrupted
            self._desk.calls.pop(self.id, None)
            self._desk.changed()
            for j in jobs:
                j.cancel()
            await asyncio.wait(jobs)

    def _want_person(self) -> None:
        self.wants_person = True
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
                    for pcm in frames.push(m["bytes"]):
                        s.on_frame(Frame(round(s.now()), pcm, speech(pcm)))
                elif (e := protocol.from_client(m.get("text") or "")) is None:
                    continue
                elif e["type"] == "session.end":
                    return
                elif e["type"] == "playback":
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
            if not s.idle:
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
