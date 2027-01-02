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
import inspect
import re
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Iterable, Iterator, Protocol

from . import protocol
from .actions import Action, ActionLedger, Execute, PolicyRefusal, State
from .clauses import ClauseChunker
from .evidence import EvidenceSet, Fact
from .gate import Claim, CommitmentGate, Decision
from .heard import HeardLedger
from .providers import ProviderError
from .speakable import speakable
from .trace import TurnTrace
from .turns import Frame, TurnEvent, TurnMachine

THROUGH = "I'm putting you through to a colleague now."
OPENING = "Hi, this is Mava, an automated assistant for the store. How can I help?"
TROUBLE = "I'm having trouble on my side. I can put you through to a person."
MOMENT = "One moment."
ROUNDING_MS = 30          # clips are counted in samples here and in clock time at the other end
ASKED = "I've asked a colleague to approve the refund. I'll tell you as soon as there's an answer."
BYTES_PER_MS = 48            # of the voice: 24 kHz, 16 bit, mono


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
    failures: list[Fact] = field(default_factory=list)      # lookups of this turn that found nothing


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
    def stream(self, text: str) -> AsyncIterator[bytes]: ...         # 16 bit mono at 24 kHz, in pieces of any size


Brain = Callable[[View], "AsyncIterator[Say | Call] | Iterator[Say | Call]"]


@dataclass
class _Turn:
    id: str
    speech_ms: int = 0
    audio: bytes = b""
    began: float = 0
    text: str | None = None                   # what the caller said, once known
    line: str | None = None                   # a fixed line the agent says unasked
    started: bool = False                     # the caller has been sent sound
    committed: asyncio.Event = field(default_factory=asyncio.Event)
    worth_drafting: asyncio.Event = field(default_factory=asyncio.Event)
    later: list[Callable[[], None]] = field(default_factory=list)     # what to publish once committed
    task: asyncio.Task[None] | None = None
    planned: dict[str, str] = field(default_factory=dict)             # clause id -> text cleared for speech
    heard: set[str] = field(default_factory=set)                     # the same in the language of the caller
    queue: asyncio.Queue[tuple[str, str] | None] = field(default_factory=asyncio.Queue)
    sent_ms: int = 0
    written: bool = False
    corrected: bool = False                   # the model already had its second chance
    trace: TurnTrace = field(init=False)

    def __post_init__(self) -> None:
        self.trace = TurnTrace(self.id)


class Session:
    MAX_ROUNDS = 4       # model -> tool -> model ... before giving up on this turn

    def __init__(self, *, customer_id: str, machine: TurnMachine, transcriber: Transcriber, turn_model: TurnModel,
                 brain: Brain, tools: dict[str, Tool], actions: dict[str, tuple[str, Execute]], voice: Voice,
                 gate: CommitmentGate, ledger: ActionLedger, send: Callable[[dict[str, Any]], None],
                 send_audio: Callable[[str, bytes], None] = lambda clause_id, pcm: None, speculate: bool = True,
                 draft_from: float = 0.0, partial_every_ms: int | None = None,
                 anticipate: Callable[[str], "list[Call | Message]"] = lambda text: [], bridge_after_ms: int | None = None,
                 notices: dict[str, tuple[Any, ...]] | None = None, opening: str = OPENING,
                 dead_end: str | Callable[[], str] = "", settle_ms: int = 0, tongue: Any = None, must_know: str = "") -> None:
        """draft_from: how finished a pause must sound (0 to 1) before a model call is spent on a draft.
        partial_every_ms: show the caller their words while they speak; costs one transcription each time.
        anticipate: lookups that the caller's words already call for. Done before the model is asked, they save a round trip.
        It may also return notes for the model about what was understood.
        tongue: says proven English in another language (``say(text, claims, evidence)``, None if it has no words for it),
            tells the model what to change (``advice(clause)``, empty for the usual advice) and
            writes out what the voice has to read (``spoken(text)``). Everything else here, the history too, stays English.
        must_know: said before the first answer if the caller talked over the opening, which is then not repeated.
        dead_end: what to offer when nothing of a reply could be said.
        settle_ms: an action is requested at the earliest this long after the caller's last sound. They may go on: "no, wait".
        bridge_after_ms: say "One moment." when nothing was ready this long after the caller finished.
        notices: harmless things the model may trigger, each with the line that is then true (call a colleague).
        A condition on the caller's words and the agent's last line may follow, with the line for when it does not hold."""
        self.customer_id = customer_id
        self.history: list[Message] = []
        self.evidence = EvidenceSet()
        self._machine, self._stt, self._turn_model, self._brain = machine, transcriber, turn_model, brain
        self._tools, self._actions, self._voice = tools, actions, voice
        self._gate, self._ledger, self._send, self._speculate = gate, ledger, send, speculate
        self._send_audio, self._draft_from, self._partial_every = send_audio, draft_from, partial_every_ms
        self._anticipate, self._bridge_after, self._notices = anticipate, bridge_after_ms, notices or {}
        self._opening, self._dead_end, self._settle = opening, dead_end, settle_ms
        self._must_know, self._owed = must_know, ""            # owed: not heard yet, to be said with the next answer
        self._tongue, self._spoken = tongue, tongue.spoken if tongue else speakable
        self.pauses: list[tuple[float | None, float, bool]] = []          # score, length, was it the end? To learn from
        self._heard = HeardLedger()
        self._loop = asyncio.get_running_loop()
        self._t0 = self._loop.time()
        self._turns = self._calls = 0
        self._draft: _Turn | None = None          # private, may vanish
        self._live: _Turn | None = None           # official, the agent has the floor
        self._pause_task: asyncio.Task[None] | None = None
        self._overlap_task: asyncio.Task[None] | None = None
        self._partial_task: asyncio.Task[None] | None = None
        self._carry = b""                         # said, but the caller went on before it was transcribed
        self._news: list[str] = []                # results that arrived while somebody was talking
        self.away = False                         # a colleague has the call; the agent only listens
        self._person, self._people = "", 0        # the id of their sound once they are on the line; how many came so far

    def now(self) -> float:
        return (self._loop.time() - self._t0) * 1000

    @property
    def idle(self) -> bool:
        return self._live is None and self._draft is None and not self._machine.caller_active

    # ── inputs ──────────────────────────────────────────────────────────────

    def start(self) -> None:
        self._emit("session.started", customer_id=self.customer_id)
        self._say_alone(self._opening)

    def note(self, text: str) -> None:
        """Something the model should know from now on."""
        self.history.append(Message("note", text))

    def announce(self, text: str) -> None:
        """Say a fixed line as soon as nobody is talking."""
        if not self.away:
            self._news.append(text)
            self._say_news()

    # ── a colleague in the call ─────────────────────────────────────────────

    def whisper(self, text: str) -> None:
        """A hint for the next answer. What comes of it goes through the gate like everything else."""
        self.history.append(Message("note", f"A colleague listening in asks you to do this in your next answer, without mentioning them: {text}"))

    def hand_over(self) -> None:
        """The agent announces the colleague and then keeps quiet. ``person.joined`` follows when that has been heard."""
        if not self.away:
            self._clear_floor()
            self._drop_draft()
            self.away, self._news = True, [THROUGH]
            self._say_news()

    def hand_back(self, line: str) -> None:
        if self.away:
            self._drop_draft()
            self.away = False
            if self._person:
                self._emit("person.left")
            self._person = ""
            self.history.append(Message("note", "A colleague has talked to the caller and has left the call again."))
            self._news = [line]
            self._say_news()

    def _person_joins(self, t: _Turn) -> None:
        if self.away and t.line == THROUGH and not self._person:
            self._people += 1
            self._person = f"person{self._people}"
            self._emit("person.joined", clause_id=self._person)

    def on_text(self, text: str) -> None:
        """Typed instead of spoken. The turn is over by definition."""
        self._clear_floor()
        self._drop_draft()
        t = self._live = self._new_turn()
        t.text = text
        self._commit(t, silence_ms=0)
        t.task = asyncio.ensure_future(self._reply(t))

    @property
    def saying_alone(self) -> bool:
        return self._live is not None and self._live.line is not None

    def end(self, reason: str) -> None:
        self._emit("session.ended", reason=reason)
        self.close()

    def close(self) -> None:
        for task in (self._pause_task, self._overlap_task, self._partial_task,
                     self._draft and self._draft.task, self._live and self._live.task):
            _stop(task)

    def on_frame(self, f: Frame) -> None:
        for e in self._machine.push(f):
            getattr(self, f"_on_{e.kind.value}")(e)

    def on_playback(self, turn_id: str, played_ms: int) -> None:
        t = self._live
        if t is None or t.id != turn_id or not t.started:
            return                                 # a late report about a cancelled reply
        if played_ms > 0 and "playback_started" not in t.trace.marks:
            t.trace.mark("playback_started", self.now())
            if (wait := t.trace.wait_ms()) is not None:
                self._emit("turn.trace", turn_id=t.id, wait_ms=wait, stages=t.trace.stages())
        self._heard.ack(t.id, played_ms)
        self._finish_if_heard(t)

    def on_decision(self, action_id: str, approve: bool, approver: str) -> None:
        """From a signed-in member of staff, never from the call itself.

        ``ActionLedger.execute`` blocks while the payment provider answers. A server
        pays by itself (``ActionLedger.begin`` and ``finish``) and reports with ``decided`` and ``settled``.
        """
        if not approve:
            self._ledger.reject(action_id, approver, "declined by staff")
            self.decided(action_id, False, approver)
        else:
            token = self._ledger.approve(action_id, approver)
            self.decided(action_id, True, approver)
            kind = self._ledger.get(action_id).kind
            run = next(ex for k, ex in self._actions.values() if k == kind)
            try:
                self._ledger.execute(action_id, token, run)
            except PolicyRefusal:
                pass                               # recorded as refused; the line below says so
        self.settled(action_id)

    def decided(self, action_id: str, approved: bool, approver: str) -> None:
        self._emit("approval.decided", action_id=action_id, approved=approved, approver=approver)

    def settled(self, action_id: str) -> None:
        """The record has changed: tell the caller what is true now."""
        a = self._ledger.get(action_id)
        self._note_action(a)
        self._emit("action.state", action_id=action_id, state=a.state.value)
        self.announce(self._gate.state_line(self.evidence))

    # ── decisions of the turn machine ───────────────────────────────────────

    def _on_speech_started(self, e: TurnEvent) -> None:
        self._clear_floor()
        self._emit("caller.speaking")
        self._show_words()

    def _on_paused(self, e: TurnEvent) -> None:
        self._emit("caller.paused")
        _stop(self._partial_task)                  # the draft transcribes the same words anyway
        self._draft = self._new_turn(e)
        self._pause_task = asyncio.ensure_future(self._judge_pause(self._draft, e.audio))
        if self._speculate:
            self._draft.task = asyncio.ensure_future(self._reply(self._draft))

    def _on_resumed(self, e: TurnEvent) -> None:
        self._emit("caller.resumed")
        self.pauses.append((e.completion, e.silence_ms, False))
        self._show_words()
        self._drop_draft()

    def _on_turn_ended(self, e: TurnEvent) -> None:
        self.pauses.append((e.completion, e.silence_ms, True))
        t = self._draft
        if t is None or t.speech_ms != e.speech_ms:
            self._drop_draft()
            t = self._new_turn(e)
        _stop(self._pause_task)
        _stop(self._partial_task)
        self._clear_floor()
        self._carry = b""
        self._draft, self._live = None, t
        self._commit(t, e.silence_ms)
        if t.task is None:
            t.task = asyncio.ensure_future(self._reply(t))

    def _commit(self, t: _Turn, silence_ms: int) -> None:
        t.trace.mark("speech_end", self.now() - silence_ms)
        t.trace.mark("turn_ended", self.now())
        self._emit("turn.ended", turn_id=t.id, silence_ms=silence_ms)
        for publish in t.later:
            publish()
        t.committed.set()
        t.worth_drafting.set()

    def _on_hold_playback(self, e: TurnEvent) -> None:
        self._emit("agent.hold")
        self._overlap_task = asyncio.ensure_future(self._listen_to_overlap())

    def _on_release_playback(self, e: TurnEvent) -> None:
        _stop(self._overlap_task)
        self._emit("agent.release")

    def _on_interrupted(self, e: TurnEvent) -> None:
        _stop(self._overlap_task)
        self._clear_floor()
        self._show_words()

    def _clear_floor(self) -> None:
        """The caller goes first. Whatever the agent was saying or preparing stops here."""
        t, self._live = self._live, None
        if t is None:
            return
        _stop(t.task)
        if not t.started:
            self._withdraw(t)
            return
        self._machine.agent_stopped()
        heard = self._heard.heard_text(t.id)
        missed = [x for cid, x in t.planned.items() if not self._heard.was_heard(t.id, cid)]
        if t.line == self._opening and missed or self._must_know in missed:
            self._owed = self._must_know
        if heard:
            self.history.append(Message("agent", heard))
        if missed:
            self.history.append(Message("note", "The caller did not hear all of: " + " ".join(missed)))
        self._emit("agent.cancel", turn_id=t.id, heard=heard)
        self._person_joins(t)

    def _withdraw(self, t: _Turn) -> None:
        """Nothing of this reply was audible yet, so the caller's next words belong to the same turn."""
        if t.line == self._opening:
            self._owed = self._must_know           # a greeting belongs to the beginning
            return
        if t.line is not None:
            self._news.insert(0, t.line)
            return
        if self.pauses and self.pauses[-1][2] and "speech_end" in t.trace.marks and t.audio:
            self.pauses[-1] = (self.pauses[-1][0], self.now() - t.trace.marks["speech_end"], False)       # it was not the end after all
        if t.text is None:
            self._carry = t.audio                  # not even transcribed: transcribe it with what follows
        self._emit("agent.cancel", turn_id=t.id, heard="")

    async def _judge_pause(self, t: _Turn, audio: bytes) -> None:
        score = await self._turn_model.completion(audio)
        self._machine.set_completion(score)
        if score is not None and score >= self._draft_from:
            t.worth_drafting.set()

    def _show_words(self) -> None:
        _stop(self._partial_task)
        if self._partial_every is not None:
            self._partial_task = asyncio.ensure_future(self._partials(self._partial_every))

    async def _partials(self, every_ms: int) -> None:
        shown, took = "", 0.0
        while True:
            await asyncio.sleep(max(every_ms, 2 * took) / 1000)      # never more than a third of the machine
            began = self.now()
            if (text := await self._stt.transcribe(self._carry + self._machine.current_audio())) and text != shown:
                shown = text
                self._emit("caller.partial", text=text)
            took = self.now() - began

    async def _listen_to_overlap(self) -> None:
        """Short partial transcripts decide between "mm-hmm" and "stop"."""
        while True:
            if text := await self._stt.transcribe(self._machine.current_audio()):
                self._machine.set_overlap_text(text)
            if self._partial_every is None:        # paid and limited per request
                return
            await asyncio.sleep(0.06)

    @property
    def overlapping(self) -> bool:
        """Is somebody talking while the agent speaks, and not yet sorted into "mm-hmm" or "stop"?"""
        return self._overlap_task is not None and not self._overlap_task.done()

    # ── one reply ───────────────────────────────────────────────────────────

    async def _reply(self, t: _Turn) -> None:
        try:
            await self._answer(t)
        except Exception as e:                     # silence on the line is the one thing we never want
            await t.committed.wait()
            self._emit("degraded", turn_id=t.id, reason=str(e) or repr(e))
            await self._say_fixed(t, TROUBLE)
        t.written = True
        await t.committed.wait()
        self._finish_if_heard(t)

    async def _answer(self, t: _Turn) -> None:
        text = t.text if t.text is not None else (await self._stt.transcribe(t.audio)).strip()
        t.trace.mark("stt_final", self.now())
        if text:
            def record() -> None:
                t.text = text
                self.history.append(Message("caller", text))
                self.evidence.mention(text)
            self._publish(t, record)
            self._tell(t, "caller.final", turn_id=t.id, text=text)
        elif not self._owes_answer():
            return                                 # a cough or a door: nobody asked anything
        if self.away:
            return                                 # written down for the record; the colleague answers
        notes, looked = [], []
        for x in self._anticipate(text):
            if isinstance(x, Message):
                notes.append(x)
                continue
            if x.tool in self._notices:            # nothing left to decide: the model is not asked
                await self._with_voice(t, self._call(t, x))
                return
            looked.append(x)
            if not self._known(x):
                await self._call(t, x)
        if len(looked) == 1:                       # the line may have bent the number, but this is the order that is meant
            about = self._tools[looked[0].tool].subject(looked[0].args).removeprefix("order:")
            self._publish(t, lambda: self.evidence.mention(about))
        if notes:
            self._publish(t, lambda: self.history.extend(notes))
        await t.worth_drafting.wait()
        history = self.history if t.committed.is_set() or not text else [*self.history, Message("caller", text), *notes]
        bridge = asyncio.ensure_future(self._bridge(t))
        try:
            await self._with_voice(t, self._write(t, history))
        finally:
            _stop(bridge)

    async def _bridge(self, t: _Turn) -> None:
        if self._bridge_after is None:
            return
        await t.committed.wait()
        await asyncio.sleep(self._bridge_after / 1000)
        if not t.planned:
            await self._speak(t, MOMENT, fixed=True)

    def _known(self, c: Call) -> bool:
        subject = self._tools[c.tool].subject(c.args)
        return any(f.source == c.tool and f.subject == subject and f.fresh(int(self.now())) for f in self.evidence.trusted())

    def _owes_answer(self) -> bool:
        return next((m.role == "caller" for m in reversed(self.history) if m.role != "note"), False)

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
                if self._owed and t.line is None:
                    await self._speak(t, self._owed, fixed=True)
                    self._publish(t, lambda: setattr(self, "_owed", ""))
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
            clause_id, text, heard = item
            ms = 0.0
            try:
                async for pcm in self._voice.stream(self._spoken(heard)):
                    t.trace.mark("tts_first_audio", self.now())
                    await t.committed.wait()                         # private until here
                    if not ms:
                        self._first_sound(t, clause_id, text, heard, round(max(len(heard) * 60, len(pcm) / BYTES_PER_MS)))
                    self._send_audio(clause_id, pcm)
                    ms += len(pcm) / BYTES_PER_MS
                if not ms:
                    raise ProviderError("bad_response", "voice", "no sound")
            finally:
                if ms:
                    self._heard.resize(t.id, clause_id, round(ms))
                    t.sent_ms += round(ms)
            self._emit("agent.audio_end", turn_id=t.id, clause_id=clause_id, duration_ms=round(ms))

    def _first_sound(self, t: _Turn, clause_id: str, text: str, heard: str, estimate_ms: int) -> None:
        if not t.started:
            t.started = True
            self._machine.agent_started(asking=text.rstrip().endswith("?"))
        self._heard.sent(t.id, clause_id, text, estimate_ms)
        self._emit("agent.audio", turn_id=t.id, clause_id=clause_id, text=heard, duration_ms=estimate_ms)

    async def _write(self, t: _Turn, history: list[Message]) -> None:
        for _ in range(self.MAX_ROUNDS):
            if await self._round(t, history):
                said = {x for x in t.planned.values() if x != MOMENT}
                if self._dead_end and said == {self._gate.cannot_confirm}:
                    await self._speak(t, self._dead_end() if callable(self._dead_end) else self._dead_end, fixed=True)
                return
        raise ProviderError("bad_response", "model", f"still calling tools after {self.MAX_ROUNDS} rounds")

    async def _round(self, t: _Turn, history: list[Message]) -> bool:
        """One request to the model. True when the reply is complete."""
        chunker, called = ClauseChunker(), False
        facts = [f for f in self.evidence.trusted() if f.fresh(int(self.now()))]
        failures = [f for f in self.evidence.all() if f.field == "lookup_failed" and f.at_ms >= int(t.began)]

        async def say(clauses: list[str]) -> bool:
            for clause in clauses:
                if t.corrected and _same(clause, t.planned.values()):
                    continue                       # the new draft starts over, but the caller has already heard this
                again = not t.corrected
                if not (said := await self._speak(t, clause, retry=again)):
                    if again:                      # tell the model what was wrong with it, once
                        t.corrected = True
                        history.append(Message("note", self._tongue and self._tongue.advice(clause) or _NOT_SAID.format(clause)))
                    return False                   # the rest of this draft builds on something unproven
                history.append(Message("agent", said))
            return True

        async with aclosing(_each(self._brain(View(list(history), facts, failures)))) as parts:
            async for part in parts:
                t.trace.mark("llm_first_token", self.now())
                called = called or isinstance(part, Call)
                corrected = t.corrected
                if not await say(chunker.flush() if isinstance(part, Call) else chunker.push(part.text)):
                    return corrected
                if isinstance(part, Call) and await self._call(t, part):
                    return True
        corrected = t.corrected
        return not called if await say(chunker.flush()) else corrected

    async def _speak(self, t: _Turn, clause: str, fixed: bool = False, retry: bool = False) -> str:
        """Check a clause and queue it for the voice. Returns what will be said of it.

        Empty means that none of it holds. Then the model tries again, or the record speaks instead."""
        ids = {"turn_id": t.id, "clause_id": f"{t.id}.{len(t.planned) + 1 + t.corrected}"}
        t.trace.mark("clause_ready", self.now())
        self._tell(t, "clause.held", **ids, text=clause)
        text = said = heard = clause
        if fixed:
            heard, claims, _ = self._in_tongue(text, [])
            self._tell(t, "clause.cleared", **ids, text=heard, claims=claims, english=text if self._tongue else "")
        else:
            now = int(self.now())
            r = await self._gate.check(clause, self.evidence, now)
            rest = ""
            if r.decision is not Decision.SPEAK and (part := await self._gate.proven_part(clause, self.evidence, now)):
                proven, rest = part
                text = said = proven.text
            else:
                proven = r if r.decision is Decision.SPEAK else None
            heard, claims, reason = self._in_tongue(text, proven.claims) if proven else ("", [], r.reason)
            if heard and self._tongue and heard in t.heard:          # two English sentences can be one in the other language
                self._tell(t, "clause.dropped", **ids, draft=clause, reason="said already")
                return said
            if not heard and retry:
                self._tell(t, "clause.dropped", **ids, draft=clause, reason=reason)
                return ""
            if not heard:
                text, said = self._gate.state_line(self.evidence), ""
                heard, claims, _ = self._in_tongue(text, [])
                if self._tongue and heard in t.heard:
                    self._tell(t, "clause.dropped", **ids, draft=clause, reason=reason)
                    self._not_said(t, clause)
                    return ""
                self._tell(t, "clause.replaced", **ids, draft=clause, text=heard, reason=reason, claims=[], english=text if self._tongue else "")
                self._not_said(t, clause)
            elif rest:
                self._tell(t, "clause.replaced", **ids, draft=rest, text=heard, reason=r.reason, claims=claims, english=text if self._tongue else "")
                self._not_said(t, rest)
            else:
                self._tell(t, "clause.cleared", **ids, text=heard, claims=claims, english=text if self._tongue else "")
            self.evidence.mention(said)
        t.trace.mark("gate_passed", self.now())
        t.planned[ids["clause_id"]] = text
        t.heard.add(heard)
        t.queue.put_nowait((ids["clause_id"], text, heard))
        return said

    def _in_tongue(self, text: str, claims: list[Claim]) -> tuple[str, list[dict[str, Any]], str]:
        """What the caller hears, which words of it stand for which fact, and why nothing, if there are no words for it."""
        if not self._tongue:
            return text, _claims(claims), ""
        if (said := self._tongue.say(text, claims, self.evidence)) is None:
            return "", [], "no words for this in the caller's language"
        return said.text, _claims(said.claims), ""

    def _not_said(self, t: _Turn, text: str) -> None:
        self._publish(t, lambda: self.history.append(Message("note", f"Not said, unproven: {text}")))

    # ── tools and actions ───────────────────────────────────────────────────

    async def _call(self, t: _Turn, c: Call) -> bool:
        """True when this also answered the caller: a requested action is announced from the record."""
        if c.tool in self._actions or c.tool in self._notices:
            await t.committed.wait()                                 # a draft never asks for an action
            if t.audio and (left := self._settle - (self.now() - t.trace.marks["speech_end"])) > 0:
                await asyncio.sleep(left / 1000)
        if c.tool in self._notices:
            do, line, *only = self._notices[c.tool]                  # only: when it may be done, and what to say otherwise
            before = next((m.text for m in reversed(self.history) if m.role == "agent"), "")
            if only and not only[0](t.text or "", before):
                line = only[1]
            else:
                said = do(c.args)
                line = (await said if inspect.isawaitable(said) else said) or line
            await self._speak(t, line, fixed=True)
            return True
        self._calls += 1
        ids = {"turn_id": t.id, "call_id": f"call{self._calls}", "tool": c.tool}
        self._emit("tool.started", **ids, args=c.args)
        facts, ok, asked = self._propose(t, c) if c.tool in self._actions else await self._look_up(c)
        self._emit("tool.finished", **ids, ok=ok, facts=[
            {"id": f.id, "subject": f.subject, "field": f.field, "value": f.value, "trusted": f.trusted} for f in facts])
        if asked:
            self._emit("approval.requested", action_id=asked.id, action=asked.kind, args=asked.args)
            await self._speak(t, ASKED, fixed=True)
        return asked is not None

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
            return self.evidence.add_tool_result("ledger", subject, {kind: "refused", **getattr(e, "facts", {})}, int(self.now())), False, None
        return [self._note_action(a)], True, a if a.state is State.PROPOSED else None

    def _note_action(self, a: Action) -> Fact:
        value = "waiting" if a.state is State.PROPOSED else a.state.value
        subject = f"order:{a.args['order_id'].upper()}"
        return self.evidence.add_tool_result("ledger", subject, {a.kind: value}, int(self.now()))[0]

    # ── finishing, and speaking without being asked ─────────────────────────

    def _finish_if_heard(self, t: _Turn) -> None:
        if not t.written or (t.sent_ms and self._heard.played_ms(t.id) < t.sent_ms - ROUNDING_MS) or self._live is not t:
            return
        if t.sent_ms:
            self._heard.ack(t.id, t.sent_ms)
            self.history.append(Message("agent", self._heard.heard_text(t.id)))
        self._live = None
        _stop(self._overlap_task)
        self._machine.agent_stopped()
        self._emit("agent.done", turn_id=t.id)
        self._person_joins(t)
        self._say_news()

    def _say_news(self) -> None:
        if self._news and self.idle:
            self._say_alone(self._news.pop(0))

    def _say_alone(self, text: str) -> None:
        t = self._live = self._new_turn()
        t.line = text
        t.committed.set()

        async def go() -> None:
            await self._say_fixed(t, text)
            t.written = True
            self._finish_if_heard(t)
        t.task = asyncio.ensure_future(go())

    # ── small helpers ───────────────────────────────────────────────────────

    def _new_turn(self, e: TurnEvent | None = None) -> _Turn:
        self._turns += 1
        t = _Turn(f"t{self._turns}", e.speech_ms if e else 0, self._carry + e.audio if e else b"", began=self.now())
        if self._draft_from <= 0:
            t.worth_drafting.set()
        return t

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


_NOT_SAID = ('You wrote "{}". It was not said, because no tool result shows it. If something has to be done first, call the '
             "tool now. Otherwise answer in other words, using only what the tool results say.")


def _same(clause: str, said: Iterable[str]) -> bool:
    words = re.findall(r"[^\W_]+", clause.lower())
    return any(words == re.findall(r"[^\W_]+", s.lower()) for s in said)


def _claims(claims: list[Claim]) -> list[dict[str, Any]]:
    return [{"kind": c.kind, "start": c.start, "end": c.end, "fact": c.fact_id} for c in claims]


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
