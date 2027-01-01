"""One call, from audio frames in to checked speech out.

    frames -> TurnMachine -> transcribe -> model <-> tools -> evidence
                                             |                    |
                                             v                    v
                                      ClauseChunker -> CommitmentGate -> voice -> client
                                                                                   |
                          history <- HeardLedger <- playback reports <-------------+

The session owns the order of things and nothing else. Speech recognition, the
language model, the voice and the tools are passed in, so each can be replaced,
and a test can replace all of them.

Private until committed: a reply may be drafted while the caller is merely
pausing. Looking things up, checking and even synthesising the first clause are
allowed in that time. Sending audio, writing history or proposing an action is
not, until ``TURN_ENDED`` makes the draft official.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Iterator, Protocol

from . import protocol
from .actions import Action, ActionLedger, Execute, PolicyRefusal, State
from .clauses import ClauseChunker
from .evidence import EvidenceSet, Fact
from .gate import CommitmentGate, Decision
from .heard import HeardLedger
from .providers import ProviderError
from .speakable import speakable
from .trace import TurnTrace
from .turns import Frame, TurnEvent, TurnMachine

OPENING = "Hi, this is Mava, an automated assistant for the store. How can I help?"
TROUBLE = "I'm having trouble on my side. I can put you through to a person."


@dataclass(frozen=True)
class Say:
    text: str


@dataclass(frozen=True)
class Call:
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Message:
    role: str            # caller | agent | note
    text: str


@dataclass(frozen=True)
class View:
    """Everything the model is allowed to see when it writes."""

    history: list[Message]
    facts: list[Fact]


@dataclass(frozen=True)
class Tool:
    """A read-only lookup. Actions are never tools; they go through the ledger."""

    run: Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]]
    subject: Callable[[dict[str, Any]], str]
    ttl_ms: int | None = 60_000


class Transcriber(Protocol):
    async def transcribe(self, audio: bytes) -> str: ...


class TurnModel(Protocol):
    async def completion(self, audio: bytes) -> float | None: ...


class Voice(Protocol):
    async def synthesize(self, text: str) -> int: ...        # returns the duration in ms; audio goes to the client


Brain = Callable[[View], "AsyncIterator[Say | Call] | Iterator[Say | Call]"]


@dataclass
class _Turn:
    id: str
    speech_ms: int = 0
    audio: bytes = b""
    committed: asyncio.Event = field(default_factory=asyncio.Event)
    later: list[Callable[[], None]] = field(default_factory=list)     # what to publish once committed
    task: asyncio.Task[None] | None = None
    planned: dict[str, str] = field(default_factory=dict)             # clause id -> text cleared for speech
    queue: asyncio.Queue[tuple[str, str] | None] = field(default_factory=asyncio.Queue)
    sent_ms: int = 0
    written: bool = False
    trace: TurnTrace = field(init=False)

    def __post_init__(self) -> None:
        self.trace = TurnTrace(self.id)


class Session:
    MAX_ROUNDS = 4       # model -> tool -> model ... before giving up on this turn

    def __init__(self, *, customer_id: str, machine: TurnMachine, transcriber: Transcriber, turn_model: TurnModel,
                 brain: Brain, tools: dict[str, Tool], actions: dict[str, tuple[str, Execute]], voice: Voice,
                 gate: CommitmentGate, ledger: ActionLedger, send: Callable[[dict[str, Any]], None],
                 speculate: bool = True) -> None:
        self.customer_id = customer_id
        self.history: list[Message] = []
        self.evidence = EvidenceSet()
        self._machine, self._stt, self._turn_model, self._brain = machine, transcriber, turn_model, brain
        self._tools, self._actions, self._voice = tools, actions, voice
        self._gate, self._ledger, self._send, self._speculate = gate, ledger, send, speculate
        self._heard = HeardLedger()
        self._loop = asyncio.get_running_loop()
        self._t0 = self._loop.time()
        self._turns = self._calls = 0
        self._draft: _Turn | None = None          # private, may vanish
        self._live: _Turn | None = None           # official, the agent has the floor
        self._pause_task: asyncio.Task[None] | None = None
        self._overlap_task: asyncio.Task[None] | None = None
        self._news: list[str] = []                # results that arrived while somebody was talking

    def now(self) -> float:
        return (self._loop.time() - self._t0) * 1000

    @property
    def idle(self) -> bool:
        return self._live is None and self._draft is None and not self._machine.caller_active

    # ── inputs ──────────────────────────────────────────────────────────────

    def start(self) -> None:
        self._emit("session.started", customer_id=self.customer_id)
        self._say_alone(OPENING)

    def on_frame(self, f: Frame) -> None:
        for e in self._machine.push(f):
            getattr(self, f"_on_{e.kind.value}")(e)

    def on_playback(self, turn_id: str, played_ms: int) -> None:
        t = self._live
        if t is None or t.id != turn_id or not t.sent_ms:
            return                                 # a late report about a cancelled reply
        if played_ms > 0 and "playback_started" not in t.trace.marks:
            t.trace.mark("playback_started", self.now())
            if (wait := t.trace.wait_ms()) is not None:
                self._emit("turn.trace", turn_id=t.id, wait_ms=wait, stages=t.trace.stages())
        self._heard.ack(t.id, played_ms)
        self._finish_if_heard(t)

    def on_decision(self, action_id: str, approve: bool, approver: str) -> None:
        """From a signed-in member of staff, never from the call itself.

        ``ActionLedger.execute`` blocks while the payment provider answers. In a
        server, run it on a worker thread with its own ledger connection.
        """
        if not approve:
            self._ledger.reject(action_id, approver, "declined by staff")
            self._emit("approval.decided", action_id=action_id, approved=False, approver=approver)
        else:
            token = self._ledger.approve(action_id, approver)
            self._emit("approval.decided", action_id=action_id, approved=True, approver=approver)
            kind = self._ledger.get(action_id).kind
            run = next(ex for k, ex in self._actions.values() if k == kind)
            try:
                self._ledger.execute(action_id, token, run)
            except PolicyRefusal:
                pass                               # recorded as refused; the line below says so
        a = self._ledger.get(action_id)
        self._note_action(a)
        self._emit("action.state", action_id=action_id, state=a.state.value)
        self._news.append(self._gate.state_line(self.evidence))
        self._say_news()

    # ── decisions of the turn machine ───────────────────────────────────────

    def _on_speech_started(self, e: TurnEvent) -> None:
        self._emit("caller.speaking")

    def _on_paused(self, e: TurnEvent) -> None:
        self._emit("caller.paused")
        self._draft = self._new_turn(e)
        self._pause_task = asyncio.ensure_future(self._judge_pause(e.audio))
        if self._speculate:
            self._draft.task = asyncio.ensure_future(self._reply(self._draft))

    def _on_resumed(self, e: TurnEvent) -> None:
        self._emit("caller.resumed")
        self._drop_draft()

    def _on_turn_ended(self, e: TurnEvent) -> None:
        t = self._draft
        if t is None or t.speech_ms != e.speech_ms:
            self._drop_draft()
            t = self._new_turn(e)
        _stop(self._pause_task)
        self._draft, self._live = None, t
        t.trace.mark("speech_end", self.now() - e.silence_ms)
        t.trace.mark("turn_ended", self.now())
        for publish in t.later:
            publish()
        t.committed.set()
        if t.task is None:
            t.task = asyncio.ensure_future(self._reply(t))

    def _on_hold_playback(self, e: TurnEvent) -> None:
        self._emit("agent.hold")
        self._overlap_task = asyncio.ensure_future(self._listen_to_overlap())

    def _on_release_playback(self, e: TurnEvent) -> None:
        _stop(self._overlap_task)
        self._emit("agent.release")

    def _on_interrupted(self, e: TurnEvent) -> None:
        _stop(self._overlap_task)
        t, self._live = self._live, None
        if t is None:
            return
        _stop(t.task)
        heard = self._heard.heard_text(t.id) if t.sent_ms else ""
        missed = [x for cid, x in t.planned.items() if not (t.sent_ms and self._heard.was_heard(t.id, cid))]
        if heard:
            self.history.append(Message("agent", heard))
        if missed:
            self.history.append(Message("note", "The caller did not hear all of: " + " ".join(missed)))
        self._emit("agent.cancel", turn_id=t.id, heard=heard)

    async def _judge_pause(self, audio: bytes) -> None:
        self._machine.set_completion(await self._turn_model.completion(audio))

    async def _listen_to_overlap(self) -> None:
        """Short partial transcripts decide between "mm-hmm" and "stop"."""
        while True:
            if text := await self._stt.transcribe(self._machine.current_audio()):
                self._machine.set_overlap_text(text)
            await asyncio.sleep(0.06)

    # ── one reply ───────────────────────────────────────────────────────────

    async def _reply(self, t: _Turn) -> None:
        try:
            text = await self._stt.transcribe(t.audio)
            t.trace.mark("stt_final", self.now())
            view = [*self.history, Message("caller", text)]
            self._publish(t, lambda: self.history.append(Message("caller", text)))
            self._tell(t, "caller.final", turn_id=t.id, text=text)
            await self._with_voice(t, self._write(t, view))
        except Exception as e:                     # silence on the line is the one thing we never want
            await t.committed.wait()
            self._emit("degraded", turn_id=t.id, reason=str(e) or repr(e))
            await self._say_fixed(t, TROUBLE)
        t.written = True
        await t.committed.wait()
        self._finish_if_heard(t)

    async def _say_fixed(self, t: _Turn, text: str) -> None:
        try:
            await self._with_voice(t, self._speak(t, text, fixed=True))
        except Exception as e:                     # no voice left: the client plays the line it has on disk
            self._emit("degraded", turn_id=t.id, reason=f"voice: {e}")

    async def _with_voice(self, t: _Turn, work: Awaitable[Any]) -> None:
        """Write and voice at the same time, so a lookup never waits for a sentence to be synthesised."""
        t.queue = asyncio.Queue()
        voice = asyncio.ensure_future(self._voice_clauses(t))
        try:
            try:
                await work
            finally:
                t.queue.put_nowait(None)
        except asyncio.CancelledError:             # interrupted: stop at once
            voice.cancel()
            raise
        except Exception:                          # the writer failed: what is cleared may still be said
            await voice
            raise
        await voice

    async def _voice_clauses(self, t: _Turn) -> None:
        while (item := await t.queue.get()) is not None:
            clause_id, text = item
            duration = await self._voice.synthesize(speakable(text))
            t.trace.mark("tts_first_audio", self.now())
            await t.committed.wait()                                 # private until here
            if t.sent_ms == 0:
                self._machine.agent_started(asking=text.rstrip().endswith("?"))
            self._heard.sent(t.id, clause_id, text, duration)
            t.sent_ms += duration
            self._emit("agent.audio", turn_id=t.id, clause_id=clause_id, text=text, duration_ms=duration)

    async def _write(self, t: _Turn, history: list[Message]) -> None:
        for _ in range(self.MAX_ROUNDS):
            chunker, called = ClauseChunker(), False
            facts = [f for f in self.evidence.trusted() if f.fresh(int(self.now()))]
            async for part in _each(self._brain(View(list(history), facts))):
                t.trace.mark("llm_first_token", self.now())
                called = called or isinstance(part, Call)
                for clause in chunker.flush() if isinstance(part, Call) else chunker.push(part.text):
                    if not await self._speak(t, clause):
                        return                     # the rest of this draft builds on something unproven
                    history.append(Message("agent", clause))
                if isinstance(part, Call):
                    await self._call(t, part)
            for clause in chunker.flush():
                if not await self._speak(t, clause):
                    return
            if not called:
                return
        raise ProviderError("bad_response", "model", f"still calling tools after {self.MAX_ROUNDS} rounds")

    async def _speak(self, t: _Turn, clause: str, fixed: bool = False) -> bool:
        """Check a clause and queue it for the voice. Returns False when it had to be replaced."""
        ids = {"turn_id": t.id, "clause_id": f"{t.id}.{len(t.planned) + 1}"}
        t.trace.mark("clause_ready", self.now())
        self._tell(t, "clause.held", **ids, text=clause)
        text, ok = clause, True
        if fixed:
            self._tell(t, "clause.cleared", **ids, text=text, claims=[])
        else:
            r = await self._gate.check(clause, self.evidence, int(self.now()))
            if ok := r.decision is Decision.SPEAK:
                self._tell(t, "clause.cleared", **ids, text=text, claims=[
                    {"kind": c.kind, "start": c.start, "end": c.end, "fact": c.fact_id} for c in r.claims])
            else:
                text = r.replacement
                self._tell(t, "clause.replaced", **ids, draft=clause, text=text, reason=r.reason)
                self._publish(t, lambda: self.history.append(Message("note", f"Not said, unproven: {clause}")))
        t.trace.mark("gate_passed", self.now())
        t.planned[ids["clause_id"]] = text
        t.queue.put_nowait((ids["clause_id"], text))
        return ok

    # ── tools and actions ───────────────────────────────────────────────────

    async def _call(self, t: _Turn, c: Call) -> None:
        if c.tool in self._actions:
            await t.committed.wait()                                 # a draft never asks for an action
        self._calls += 1
        ids = {"turn_id": t.id, "call_id": f"call{self._calls}", "tool": c.tool}
        self._emit("tool.started", **ids, args=c.args)
        facts, ok, asked = self._propose(t, c) if c.tool in self._actions else await self._look_up(c)
        self._emit("tool.finished", **ids, ok=ok, facts=[
            {"id": f.id, "subject": f.subject, "field": f.field, "value": f.value, "trusted": f.trusted} for f in facts])
        if asked:
            self._emit("approval.requested", action_id=asked.id, action=asked.kind, args=asked.args)

    async def _look_up(self, c: Call) -> tuple[list[Fact], bool, None]:
        now, tool = int(self.now()), self._tools.get(c.tool)
        if tool is None:
            return [self.evidence.add_tool_failure(c.tool, "tool", "no such tool", now)], False, None
        try:
            subject = tool.subject(c.args)
            data = await tool.run(c.args)
        except Exception as e:
            return [self.evidence.add_tool_failure(c.tool, "tool", repr(e), now)], False, None
        if data is None:
            return [self.evidence.add_tool_failure(c.tool, subject, "not found", now)], False, None
        return self.evidence.add_tool_result(c.tool, subject, data, int(self.now()), tool.ttl_ms), True, None

    def _propose(self, t: _Turn, c: Call) -> tuple[list[Fact], bool, Action | None]:
        kind, _ = self._actions[c.tool]
        subject = f"order:{str(c.args.get('order_id', '')).upper()}"
        try:
            a = self._ledger.propose(kind, c.args, self.customer_id, t.id)
        except (PolicyRefusal, KeyError) as e:
            self.evidence.add_tool_failure(c.tool, subject, str(e), int(self.now()))
            return self.evidence.add_tool_result("ledger", subject, {kind: "refused"}, int(self.now())), False, None
        return [self._note_action(a)], True, a if a.state is State.PROPOSED else None

    def _note_action(self, a: Action) -> Fact:
        value = "waiting" if a.state is State.PROPOSED else a.state.value
        subject = f"order:{a.args['order_id'].upper()}"
        return self.evidence.add_tool_result("ledger", subject, {a.kind: value}, int(self.now()))[0]

    # ── finishing, and speaking without being asked ─────────────────────────

    def _finish_if_heard(self, t: _Turn) -> None:
        if not t.written or (t.sent_ms and self._heard.played_ms(t.id) < t.sent_ms) or self._live is not t:
            return
        if t.sent_ms:
            self.history.append(Message("agent", self._heard.heard_text(t.id)))
        self._live = None
        _stop(self._overlap_task)
        self._machine.agent_stopped()
        self._emit("agent.done", turn_id=t.id)
        self._say_news()

    def _say_news(self) -> None:
        if self._news and self.idle:
            self._say_alone(self._news.pop(0))

    def _say_alone(self, text: str) -> None:
        t = self._new_turn()
        t.committed.set()
        self._live = t

        async def go() -> None:
            await self._say_fixed(t, text)
            t.written = True
            self._finish_if_heard(t)
        t.task = asyncio.ensure_future(go())

    # ── small helpers ───────────────────────────────────────────────────────

    def _new_turn(self, e: TurnEvent | None = None) -> _Turn:
        self._turns += 1
        return _Turn(f"t{self._turns}", e.speech_ms if e else 0, e.audio if e else b"")

    def _drop_draft(self) -> None:
        _stop(self._pause_task)
        if self._draft:
            _stop(self._draft.task)
            self._draft = None

    def _emit(self, kind: str, **fields: Any) -> None:
        self._send(protocol.event(kind, self.now(), **fields))

    def _publish(self, t: _Turn, do: Callable[[], None]) -> None:
        """Do it now if the turn is official, otherwise when it becomes so (or never)."""
        do() if t.committed.is_set() else t.later.append(do)

    def _tell(self, t: _Turn, kind: str, **fields: Any) -> None:
        self._publish(t, lambda: self._emit(kind, **fields))


def _stop(task: asyncio.Task[None] | None) -> None:
    if task and not task.done():
        task.cancel()


async def _each(parts: Any) -> AsyncIterator[Any]:
    if hasattr(parts, "__aiter__"):
        async for p in parts:
            yield p
    else:
        for p in parts:
            yield p
