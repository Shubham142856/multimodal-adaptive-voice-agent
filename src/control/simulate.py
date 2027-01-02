"""A whole call without a microphone, a model or a minute of waiting.

The event loop below has its own clock: when nothing is ready to run, it jumps
to the next timer. Thirty seconds of conversation take a few milliseconds and
produce the same events every time, which is what makes interruptions testable.

The recogniser, turn model, language model, voice, client and bank are stand-ins.
Their delays are parameters, so a trace from here shows how delays add up. It is
not a measurement of any real model.
"""

from __future__ import annotations

import asyncio
import math
import selectors
from dataclasses import dataclass, field
from typing import Any, Callable

from .actions import ActionLedger, Outcome, RefundPolicy
from .gate import CommitmentGate
from .session import BYTES_PER_MS, Session, Tool, View
from .turns import Frame, TurnConfig, TurnMachine


class VirtualLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self._virtual = 0.0
        real = selectors.DefaultSelector()

        class Jump:
            def __getattr__(_, name: str) -> Any:
                return getattr(real, name)

            def select(_, timeout: float | None = None) -> Any:
                if timeout is None:
                    raise RuntimeError("the simulation is waiting for something that will never happen")
                self._virtual += max(0.0, timeout)
                return real.select(0)
        super().__init__(Jump())  # type: ignore[arg-type]

    def time(self) -> float:
        return self._virtual


@dataclass(frozen=True)
class Line:
    """Something the caller says. Without a cue it starts once the agent has finished."""

    text: str
    ms: int
    after_ms: int | None = None          # this long after the caller's previous line ended
    over_agent_ms: int | None = None     # this long after the agent's reply started playing
    speech: list[bool] | None = None     # which 30 ms frames contain a voice; default: all of them


@dataclass
class Scene:
    orders: dict[str, dict[str, Any]]
    customer_id: str
    brain: Callable[[View], Any]
    lines: list[Line]
    speculate: bool = True
    approve_after_ms: int | None = None
    approver: str = "staff"
    approve: bool = True
    stt_ms: int = 150
    turn_model_ms: int = 40
    first_token_ms: int = 450
    tool_ms: int = 120
    gap_ms: int = 600
    draft_from: float = 0.0
    partial_every_ms: int | None = None
    anticipate: Callable[[str], list[Any]] = lambda text: []
    bridge_after_ms: int | None = None
    dead_end: str = ""
    must_know: str = ""
    settle_ms: int = 0
    notices: dict[str, Any] = field(default_factory=dict)
    playback_short_ms: int = 0           # how much less the client reports than it was sent
    voice_pieces: int = 1                # a clip arrives in this many pieces, 200 ms apart
    typed: list[tuple[int, str]] = field(default_factory=list)         # (when, what)
    announce: list[tuple[int, str]] = field(default_factory=list)
    later: list[tuple[int, Callable[[Session], None]]] = field(default_factory=list)       # what a colleague does, and when
    voice: Callable[[str], tuple[int, int]] = lambda text: (len(text) * 60, 250)     # (duration, time to first audio)


@dataclass
class Result:
    events: list[dict[str, Any]] = field(default_factory=list)
    bank: dict[str, str] = field(default_factory=dict)
    spoken: list[dict[str, Any]] = field(default_factory=list)      # when each caller line really started
    transcribed_overlaps: int = 0
    session: Session = None  # type: ignore[assignment]


def run(scene: Scene, limit_s: float = 300) -> Result:
    loop = VirtualLoop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(asyncio.wait_for(_play(scene), limit_s))
    finally:
        asyncio.set_event_loop(None)
        loop.close()


async def _play(sc: Scene) -> Result:
    res, step, clip_of = Result(), 30, {i + 1: line for i, line in enumerate(sc.lines)}

    def words(audio: bytes) -> str:
        out = []
        for i, line in clip_of.items():
            share = min(1.0, audio.count(bytes([i])) * step / line.ms)
            w = line.text.split()
            out += w[:math.ceil(len(w) * share)] if share else []
        return " ".join(out)

    class Stt:
        async def transcribe(self, audio: bytes) -> str:
            res.transcribed_overlaps += session.overlapping
            await asyncio.sleep(sc.stt_ms / 1000)
            return words(audio)

    class TurnModel:
        async def completion(self, audio: bytes) -> float:
            await asyncio.sleep(sc.turn_model_ms / 1000)
            return 0.95 if words(audio).endswith((".", "?", "!")) else 0.1

    class Voice:
        async def stream(self, text: str) -> Any:
            duration, first = sc.voice(text)
            await asyncio.sleep(first / 1000)
            for i in range(sc.voice_pieces):
                if i:
                    await asyncio.sleep(0.2)
                yield bytes(BYTES_PER_MS * (duration * (i + 1) // sc.voice_pieces - duration * i // sc.voice_pieces))

    async def brain(view: View) -> Any:
        await asyncio.sleep(sc.first_token_ms / 1000)
        for part in sc.brain(view):
            yield part

    async def get_order(args: dict[str, Any]) -> dict[str, Any] | None:
        await asyncio.sleep(sc.tool_ms / 1000)
        return sc.orders.get(str(args["order_id"]).upper())

    def refund(args: dict[str, str], key: str) -> Outcome:
        res.bank[key] = args["amount"]
        return Outcome.succeeded({"refund_id": "R1"})

    loop = asyncio.get_running_loop()
    ledger = ActionLedger(":memory:", secret=b"simulation", policy=RefundPolicy(sc.orders.get, 30), clock=loop.time)
    player = _Player()

    def send(e: dict[str, Any]) -> None:
        res.events.append(e)
        player.on_event(e)
        if e["type"] == "approval.requested" and sc.approve_after_ms is not None:
            player.waiting += 1

            def decide() -> None:
                player.waiting -= 1
                session.on_decision(e["action_id"], sc.approve, sc.approver)
            loop.call_later(sc.approve_after_ms / 1000, decide)

    session = res.session = Session(
        customer_id=sc.customer_id, machine=TurnMachine(TurnConfig(frame_ms=step)), transcriber=Stt(),
        turn_model=TurnModel(), brain=brain, voice=Voice(), gate=CommitmentGate(), ledger=ledger, send=send,
        tools={"get_order": Tool(get_order, lambda a: f"order:{str(a['order_id']).upper()}")},
        actions={"request_refund": ("refund", refund)}, speculate=sc.speculate, draft_from=sc.draft_from,
        partial_every_ms=sc.partial_every_ms, anticipate=sc.anticipate, bridge_after_ms=sc.bridge_after_ms, dead_end=sc.dead_end, settle_ms=sc.settle_ms, notices=sc.notices, must_know=sc.must_know)
    player.report = lambda turn, ms: session.on_playback(turn, max(0, ms - sc.playback_short_ms))
    session.start()
    for when, text in sc.typed:
        loop.call_later(when / 1000, session.on_text, text)
    for when, text in sc.announce:
        loop.call_later(when / 1000, session.announce, text)
    for when, do in sc.later:
        loop.call_later(when / 1000, do, session)

    queue, current, left, quiet, ended_at, now = list(sc.lines), 0, 0, 0, 0.0, 0.0
    while quiet < 2000 or now < max((w for w, _ in [*sc.typed, *sc.announce, *sc.later]), default=0) + 200:
        now = session.now()
        if not left and queue:
            n = queue[0]
            due = (now - ended_at >= n.after_ms if n.after_ms is not None else
                   current > 0 and player.reply_ms >= n.over_agent_ms if n.over_agent_ms is not None else
                   session.idle and quiet >= sc.gap_ms)
            if due:
                queue.pop(0)
                current, left = current + 1, n.ms
                player.reply_ms = 0
                res.spoken.append({"line": current - 1, "t": round(now), "ms": n.ms, "text": n.text})
        talking = left > 0
        voiced = talking
        if talking and (mask := sc.lines[current - 1].speech) is not None:
            at = (sc.lines[current - 1].ms - left) // step
            voiced = at < len(mask) and mask[at]
        session.on_frame(Frame(round(now), bytes([current if talking else 0]), 0.95 if voiced else 0.02))
        if talking:
            left = max(0, left - step)
            ended_at = now + step
        busy = talking or not session.idle or player.waiting > 0
        quiet = 0 if busy else quiet + step
        player.tick(step)
        await asyncio.sleep(step / 1000)
    ledger.close()
    return res


class _Player:
    """The caller's phone: plays clips in order, pauses, drops, and reports progress."""

    def __init__(self) -> None:
        self.turn, self.sent, self.played, self.held, self.waiting, self.reply_ms = "", 0, 0, False, 0, 0
        self.report: Callable[[str, int], None] = lambda turn, ms: None

    def on_event(self, e: dict[str, Any]) -> None:
        kind = e["type"]
        if kind == "agent.audio":
            if e["turn_id"] != self.turn:
                self.turn, self.sent, self.played, self.held = e["turn_id"], 0, 0, False
            self.sent += e["duration_ms"]
            self.clip = e["duration_ms"]
        elif kind == "agent.audio_end":
            self.sent += e["duration_ms"] - self.clip
        elif kind in ("agent.hold", "agent.release"):
            self.held = kind == "agent.hold"
        elif kind == "agent.cancel":
            self.sent = self.played
            self.held = False

    def tick(self, ms: int) -> None:
        if self.held or self.played >= self.sent:
            return
        step = min(ms, self.sent - self.played)
        self.played += step
        self.reply_ms += step
        self.report(self.turn, self.played)
