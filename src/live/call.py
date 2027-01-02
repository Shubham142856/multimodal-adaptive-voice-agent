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
from dataclasses import replace
from datetime import datetime
from typing import Any, AsyncIterator, Awaitable, Callable

from starlette.websockets import WebSocket, WebSocketDisconnect

from src.control import protocol
from src.control.actions import GrantError, Outcome, PolicyRefusal, State
from src.control.gate import CommitmentGate
from src.control.session import Call, Message, Session, Tool, View
from src.control.turns import Frame, TurnConfig, TurnMachine

from src.maths.identify import spelled

from .brain import FROM_ACCOUNT, NEED_NUMBER
from .assistants import MAVA, rules_for, sentences, tools_of
from .ears import FRAME_MS, Frames
from .hindi import NO as HI_NO, PERSON as HI_PERSON, YES as HI_YES, Hindi, readable, wants_money_back
from .identity import Codes, six_digits
from .numbers import Numbers
from .receipt import PHOTOS, Receipts, make
from .record import Shelf, Tape, deeds
from .patience import Patience
from .shop import Store
from .stores import StoreDown
from .understood import understood

CODE_SENT = ("If that order is in our records, a code is on its way to the email or phone that belongs to it. "
             "Please read me the six digits, or type them.")
CODE_WRONG = "That code is not right, or it is too old. Please try again, or ask for a new one."
CODE_SHORT = "I didn't get six digits. Please say them one by one, or type them."
CODE_ENOUGH = "No more codes can be sent for this order at the moment. Should a colleague help you?"
SHOP_DOWN = "I can't reach our records at the moment. Should a colleague help you?"
SIGNED_IN = "Thank you, {}. What can I do for you?"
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


def _says(english: re.Pattern[str], hindi: re.Pattern[str], text: str) -> bool:
    return bool(english.match(text.strip()) or hindi.match(text.strip()))


def wants_person(text: str, before: str) -> bool:
    """A colleague is called because the caller asked or agreed, not because the model was at a loss."""
    if _says(_NO, HI_NO, text):
        return False
    return bool(_ASKS.search(text) or HI_PERSON.search(text) or _says(_YES, HI_YES, text) and before.rstrip().endswith("?") and _ASKS.search(before))


def agreed(text: str, before: str) -> bool:
    """A plain yes to an offered colleague, and nothing else to answer. Then there is nothing left for the model to decide."""
    asked = re.split(r"(?<=[.!?])\s+", before.strip())[-1]
    return (asked.endswith("?") and bool(_ASKS.search(asked)) and not _MONEY.search(asked)
            and len(text.split()) <= 8 and _says(_YES, HI_YES, text) and not _says(_NO, HI_NO, text))


class Desk:
    """Open calls, refunds that wait for a decision, and what was decided."""

    def __init__(self, shop: Store, ledger: Any, shelf: Shelf | None = None, trouble: Callable[[], str] = lambda: "",
                 numbers: Numbers | None = None, patience: Patience | None = None, receipts: Receipts | None = None,
                 retry_s: tuple[float, ...] = (5, 30, 120, 600)) -> None:
        self.codes, self._retry, self._jobs = Codes(), retry_s, set()
        self._shop_says = ""                       # why a decision could not be carried out
        self.receipts = receipts or Receipts()
        self.patience = patience or Patience()
        self._trouble, self.numbers = trouble, numbers
        self.shop, self.ledger, self.shelf = shop, ledger, shelf or Shelf()
        self.calls: dict[str, LiveCall] = {}
        self._owner: dict[str, LiveCall] = {}
        self._asked: dict[str, str] = {}
        self._watchers: set[asyncio.Queue[dict[str, Any]]] = set()
        ledger.recover()

    async def start(self) -> None:
        """After a restart: whose refunds are waiting, and what became of the payments that were under way?"""
        for a in self.ledger.pending():
            try:
                await self.shop.refresh(a.customer_id)
            except StoreDown:
                break
        for a in self.ledger.pending(State.UNKNOWN):
            self.later(self._ask_again(a.id))

    def later(self, work: Any) -> None:
        job = asyncio.ensure_future(work)
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)

    def close(self) -> None:
        for j in self._jobs:
            j.cancel()

    def requested(self, action_id: str, call: "LiveCall") -> None:
        self._owner[action_id], self._asked[action_id] = call, call.last_said
        self.receipts.about_order(call.id, self.ledger.get(action_id).args["order_id"], call.customer)

    async def decide(self, action_id: str, approve: bool, approver: str) -> None:
        """A colleague has decided. The shop is asked for the order once more, then the money moves, and no other call waits for it."""
        try:
            a = self.ledger.get(action_id)
            if not approve:
                self.ledger.reject(action_id, approver, "declined by staff")
                self._tell(action_id, False, approver)
            else:
                await self.shop.refresh(a.customer_id)
                args, key = self.ledger.begin(action_id, self.ledger.approve(action_id, approver))
                self._shop_says = ""
                if s := self._session(action_id):
                    s.decided(action_id, True, approver)
                self.changed()
                done = self.ledger.finish(action_id, await self._pay(args, key))
                self._tell(action_id)
                if done.state is State.UNKNOWN:
                    self.later(self._ask_again(action_id))
        except StoreDown as e:
            self._shop_says = f"{e}. Nothing was paid, and the decision is still open."
        except PolicyRefusal:
            self._tell(action_id, True, approver)          # approved, but the rules no longer allow it: recorded as refused
        except (GrantError, KeyError):
            pass                       # two colleagues clicked: the snapshot shows the truth
        self.changed()

    async def _pay(self, args: dict[str, str], key: str) -> Outcome:
        try:
            return await asyncio.wait_for(self.shop.pay(args, key), 20)
        except Exception as e:         # no answer is not the same as "no"
            return Outcome(State.UNKNOWN, {"reason": f"{type(e).__name__}: {e}"})

    async def _ask_again(self, action_id: str) -> None:
        """The same request with the same key: the shop pays at most once, and says what became of it."""
        for wait in self._retry:
            await asyncio.sleep(wait)
            a = self.ledger.get(action_id)
            outcome = await self._pay(a.args, self.ledger.key(action_id))
            if outcome.state is not State.UNKNOWN:
                self.ledger.reconcile(action_id, lambda key: outcome)
                self._tell(action_id)
                return self.changed()

    def _session(self, action_id: str) -> Session | None:
        call = self._owner.get(action_id)
        return call.session if call and call.id in self.calls else None

    def _tell(self, action_id: str, approved: bool | None = None, approver: str = "") -> None:
        if s := self._session(action_id):
            if approved is not None:
                s.decided(action_id, approved, approver)
            s.settled(action_id)

    def snapshot(self) -> dict[str, Any]:
        rows = [self.ledger.get(h["action_id"]) for h in self.ledger.history() if h["event"] == "proposed"]
        show = [{"action_id": a.id, "order_id": a.args["order_id"], "amount": a.args["amount"], "state": a.state.value,
                 "name": self.shop.name_of(a.customer_id), "by_hand": self.shop.by_hand, "since": a.changed_at, "asked": self._asked.get(a.id, ""),
                 "on_call": (o := self._owner.get(a.id)) is not None and o.id in self.calls, "call_id": o.id if o else "", "approver": a.approver,
                 "order": self.shop.order_for(a.customer_id, a.args["order_id"]), "photos": self.receipts.photos(a.customer_id, a.args["order_id"])} for a in rows]
        return {"now": time.time(), "trouble": self._shop_says or self._trouble(),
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
        self.id, self.name, self.since = uuid.uuid4().hex[:8], desk.shop.name_of(customer_id), time.time()
        self.key, self.photos = secrets.token_urlsafe(18), 0        # whoever has the key sees the receipt, so it is in no record
        self.lines: list[dict[str, str]] = []
        self.wants_person, self.last_said, self.assistant = False, "", assistant
        self.session: Session | None = None
        self._ws, self._desk, self._parts, self._choice, self._customer = ws, desk, parts, choice, customer_id
        self._mind: Any = None
        self._quiet, self._longest = quiet_s, longest_s
        self._out: asyncio.Queue[str | bytes | None] = asyncio.Queue()
        self._why = "Call ended"
        self._waiting: set[str] = set()
        self._watching: set[asyncio.Queue[str | bytes | None]] = set()
        self._person, self._was_wanted = "", False                 # the id of a colleague's sound while they are on the line
        self.tape = Tape(sound=desk.shelf.most > 0)

    # ── the session and what it is connected to ─────────────────────────────

    def _open(self) -> Session:
        p, c, shop, codes = self._parts, self._choice, self._desk.shop, self._desk.codes
        me = self.assistant
        orders: list[dict[str, Any]] = []             # of the caller, as soon as it is proven who that is
        tools: dict[str, Tool] = {}
        actions: dict[str, Any] = {}

        async def get_order(args: dict[str, Any]) -> dict[str, Any] | None:
            await shop.refresh(self._customer)
            return shop.order_for(self._customer, str(args["order_id"]))

        hindi = me.get("lang") == "hi"
        tongue = Hindi(dict(zip(sentences(me["knows"]), me["knows_hi"].splitlines()))) if hindi else None

        def heard(text: str) -> list[Call | Message]:
            text = readable(text) if hindi else text
            if codes.waits(self.id) and len(spelled(text)) > 2:
                return [Call("check_code", {"code": six_digits(text)})]
            before = next((m.text for m in reversed(s.history) if m.role == "agent"), "")
            if agreed(text, before) and not self.wants_person:
                return [Call("get_person", {})]
            return [*understood(text, orders, (s.evidence.about or "").removeprefix("order:"), bent),
                    *([Message("note", "In English, the caller says: I want my money back.")] if hindi and wants_money_back(text) else [])]

        def bent(text: str, order: str) -> None:
            s.evidence.add_tool_result("line", f"order:{order}", {"heard_as": text}, int(s.now()))

        def know(customer: str) -> None:
            """From now on this is the caller. Until then the model has no tool and no rule that concerns orders."""
            self._customer, self.name = customer, shop.name_of(customer)
            orders[:] = shop.orders_of(customer) if me["orders"] else []
            if orders:
                tools["get_order"] = Tool(get_order, lambda a: f"order:{str(a['order_id']).strip().upper()}", ttl_ms=300_000)
            if me["orders"] and me["refunds"] and customer:
                actions["request_refund"] = ("refund", None)               # paid by the desk, when a colleague has approved it
            self._mind = p.mind(c["thinks"], rules_for(me, self.name, orders, bool(customer), shop.sends_codes), tools_of(me, bool(customer), shop.sends_codes))

        def account() -> None:
            for o in orders:            # which orders are theirs is known from the start
                s.evidence.add_tool_result("account", f"order:{o['order_id']}", {"order_id": o["order_id"], "item": o["item"]}, int(s.now()))
            if self._customer:
                s.evidence.add_tool_result("account", "customer", {"name": self.name}, int(s.now()))
            s.evidence.about = None

        async def send_code(args: dict[str, Any]) -> str:
            order = str(args.get("order_id", "")).strip().upper()
            if not re.fullmatch(r"[A-Z0-9-]{2,24}", order):
                return "I need the order number for that. What is it?"
            if not (code := codes.new(self.id, order)):
                return CODE_ENOUGH
            try:
                if customer := await shop.send_code(order, code):
                    await shop.refresh(customer)
                    codes.belongs(self.id, customer)
            except StoreDown:
                codes.forget(self.id)
                return SHOP_DOWN
            return CODE_SENT

        def check_code(args: dict[str, Any]) -> str:
            if not args["code"]:
                return CODE_SHORT
            if not (customer := codes.check(self.id, args["code"])):
                return CODE_WRONG
            know(customer)
            s.customer_id = customer
            account()
            s.note(f"The caller has proven to be {self.name}. You may now talk about their orders.")
            self._desk.changed()
            return SIGNED_IN.format(self.name)

        first = NEED_NUMBER if shop.sends_codes else FROM_ACCOUNT                   # what a caller has to do who is not known yet
        know(self._customer)
        s = Session(
            customer_id=self._customer, machine=TurnMachine(TurnConfig(frame_ms=FRAME_MS, wait=self._desk.patience.wait)), transcriber=p.ears(c["hears"], "hi") if hindi else p.ears(c["hears"]),
            turn_model=p.turn_end(), brain=self._with_amount(lambda view: self._mind(view)), voice=p.voice(c["speaks"], me), tongue=tongue,
            tools=tools, actions=actions, gate=CommitmentGate(judge=getattr(p, "judge", None)),
            ledger=self._desk.ledger, send=self._event, send_audio=self._audio, draft_from=0.1,
            anticipate=heard, dead_end=lambda: WAITING if self.wants_person else first if me["orders"] and not self._customer else OFFER, settle_ms=900, bridge_after_ms=1300,
            notices={"get_person": (self._want_person, PERSON, lambda text, before: self.wants_person or wants_person(text, before), OFFER),
                     **({} if self._customer or not me["orders"] else {"send_code": (send_code, CODE_SENT), "check_code": (check_code, CODE_WRONG)})}, opening=me["greet"], must_know=me.get("must_know", ""),
            partial_every_ms=None if hindi else getattr(p, "partial_every_ms", lambda hears: None)(c["hears"]))
        account()
        s.evidence.know("business", sentences(me["knows"]) + ([] if self._customer or not me["orders"] else [first]))
        s.evidence.about = None
        return s

    def _with_amount(self, brain: Any) -> Callable[[View], AsyncIterator[Any]]:
        """The model names the order. The amount comes from the order itself, never from the model."""
        async def ask(view: View) -> AsyncIterator[Any]:
            if self.assistant.get("lang") == "hi":                 # right beside what was said, or a quick model answers in the caller's language
                at = next((i for i in range(len(view.history) - 1, -1, -1) if view.history[i].role == "caller"), None)
                if at is not None:
                    view = replace(view, history=[*view.history[:at + 1], Message("note", "Write your answer in English."), *view.history[at + 1:]])
            async for part in brain(view):
                if isinstance(part, Call) and part.tool == "request_refund":
                    oid = str(part.args.get("order_id", "")).strip().upper()
                    part = Call(part.tool, {"order_id": oid, "amount": self._desk.shop.refundable(self._customer, oid)})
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
            self._desk.codes.forget(self.id)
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
                 "last": self.last_said, "customer": self._customer}
        if self._desk.numbers:
            self._desk.numbers.add(self.id, about, self.tape.log)
        if self._desk.shelf.most:
            about["print"] = await asyncio.to_thread(self.tape.print)
        self._desk.shelf.keep(self.id, self.tape, about)

    @property
    def customer(self) -> str:
        return self._customer

    def _want_person(self, args: dict[str, Any] | None = None) -> str | None:
        if self.wants_person:
            return WAITING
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
