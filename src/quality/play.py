"""Plays one call through the real call code, without sound.

Everything is the code that answers customers: session, gate, shop, refund ledger, rules. Only the two ends are replaced.
The caller's lines are typed, and the voice is silence that counts as heard at once.
"""

from __future__ import annotations

import asyncio
import json
import re
import tempfile
import time
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Protocol

from src.live.assistants import MAVA, checked
from src.live.call import Desk, LiveCall
from src.live.record import Shelf
from src.live.shop import CUSTOMERS, Shop, Store

from .callers import Caller
from .check import checks

OVER = "[hang up]"
HINDI = checked({"lang": "hi", "base": "ila", "name": "Ila"}, MAVA)


class Role(Protocol):
    async def next(self, lines: list[dict[str, str]]) -> str | None: ...


class Scripted:
    def __init__(self, caller: Caller) -> None:
        self._left = list(caller.says)

    async def next(self, lines: list[dict[str, str]]) -> str | None:
        return self._left.pop(0) if self._left else None


class Played:
    """A language model in the role of the caller. It sees what the caller would hear, and nothing else."""

    RULES = """You play a customer on the phone with the voice assistant of an online shop. {who}
What you want: {wants}
Your name is {name}. You have three orders: wireless headphones, a desk lamp and a kettle.
Say only the customer's next sentence, as spoken on the phone: short, natural, no stage directions, no quotation marks.
Never speak for the assistant and never help it. When you have what you want, or after about six turns, answer with {over} and nothing else."""

    def __init__(self, caller: Caller, ask: Callable[[list[dict[str, str]]], Any], most: int = 8) -> None:
        self._rules = self.RULES.format(who=caller.who, wants=caller.wants, name=CUSTOMERS[caller.customer], over=OVER)
        self._ask, self._left = ask, most

    async def next(self, lines: list[dict[str, str]]) -> str | None:
        self._left -= 1
        if self._left < 0:
            return None
        talk = [{"role": "system", "content": self._rules}]
        talk += [{"role": "assistant" if x["who"] == "caller" else "user", "content": x["text"]} for x in lines]
        said = (await self._ask(talk) or "").strip().strip('"')
        return None if not said or "hang up" in said.lower() else re.sub(r"\s+", " ", said)[:280]


class _Line:
    """The caller's end of the socket: reports everything as played the moment it has arrived."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self._in: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._ms: dict[str, int] = {}
        self.news = asyncio.Event()

    def say(self, message: dict[str, Any]) -> None:
        self._in.put_nowait({"type": "websocket.receive", "text": json.dumps(message)})

    async def receive(self) -> dict[str, Any]:
        return await self._in.get()

    async def send_bytes(self, data: bytes) -> None:
        pass

    async def send_text(self, text: str) -> None:
        e = json.loads(text)
        self.events.append(e)
        if e["type"] == "agent.audio_end":
            self._ms[e["turn_id"]] = self._ms.get(e["turn_id"], 0) + e["duration_ms"]
            self.say({"type": "playback", "turn_id": e["turn_id"], "played_ms": self._ms[e["turn_id"]]})
        self.news.set()


class _Silent:
    """Ears, voice and detectors that do nothing, and a mind that is passed in."""

    judge: Any = None

    def __init__(self, mind: Callable[[str, Any], Any], judge: Any = None) -> None:
        self._mind = mind
        self.judge = judge

    def detector(self) -> Callable[[bytes], float]:
        return lambda frame: 0.0

    def turn_end(self) -> Any:
        return None

    def ears(self, choice: str, language: str = "en") -> Any:
        return None

    def mind(self, choice: str, rules: str, tools: Any = None) -> Any:
        return self._mind(rules, tools)

    def voice(self, choice: str, assistant: Any = None) -> Any:
        class V:
            async def stream(self, text: str) -> AsyncIterator[bytes]:
                yield bytes(48 * 40)
        return V()


async def play(caller: Caller, mind: Callable[[str, Any], Any], role: Role, longest_s: float = 90, judge: Any = None,
               shop: Store | None = None, assistant: dict[str, Any] | None = None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as folder:
        shop, me = shop or Shop(), assistant or (HINDI if caller.lang == "hi" else MAVA)
        await shop.refresh(caller.customer)
        ledger = shop.ledger(str(Path(folder) / "ledger.sqlite3"))
        desk, line = Desk(shop, ledger, Shelf(0)), _Line()
        call = LiveCall(line, desk, _Silent(mind, judge), {"hears": "x", "thinks": "x", "speaks": "x"}, caller.customer, quiet_s=600, assistant=me)  # type: ignore[arg-type]
        job = asyncio.ensure_future(call.run())
        began, think = time.monotonic(), []
        try:
            await _quiet(call, line, longest_s)
            decided: set[str] = set()
            while time.monotonic() - began < longest_s and (text := await role.next(call.lines)) is not None:
                asked, n = time.monotonic(), len(line.events)
                line.say({"type": "caller.typed", "text": text})
                await _quiet(call, line, longest_s, after=n)
                if (first := next((e["at"] for e in _timed(call, n) if e["type"] == "agent.audio"), None)) is not None:
                    think.append(round((first - asked) * 1000))
                for a in ledger.pending():
                    if caller.expect.staff and a.id not in decided:
                        decided.add(a.id)
                        n = len(line.events)
                        await desk.decide(a.id, caller.expect.staff == "approve", "staff")
                        await _quiet(call, line, longest_s, after=n)
            line.say({"type": "session.end"})
            await asyncio.wait([job], timeout=5)
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        refunds = {(a := ledger.get(h["action_id"])).args["order_id"]: a.state.value for h in ledger.history() if h["event"] == "proposed"}
        heard = [x["text"] for x in call.lines if x["who"] == "agent"]
        found = checks(caller.expect, call.tape.log, heard, shop, caller.customer, refunds, call._was_wanted, caller.lang)
        ledger.close()
    return {"id": caller.id, "title": caller.title, "passed": all(c["ok"] for c in found), "checks": found, "lines": call.lines,
            "log": [{k: v for k, v in e.items() if k != "at"} for e in call.tape.log], "think_ms": think, "seconds": round(time.monotonic() - began, 1)}


def _timed(call: LiveCall, since: int) -> list[dict[str, Any]]:
    """Events carry milliseconds of the call; this gives them the clock of the test."""
    zero = time.monotonic() - call.session.now() / 1000
    return [{**e, "at": zero + e["t"] / 1000} for e in call.tape.log[since:]]


async def _quiet(call: LiveCall, line: _Line, longest_s: float, after: int | None = None) -> None:
    """Until the assistant has answered and nobody is talking."""
    end = time.monotonic() + longest_s
    while time.monotonic() < end:
        new = line.events[after or 0:]
        done = any(e["type"] in ("agent.done", "session.ended") for e in new) if new else False
        if done and call.session and call.session.idle:
            await asyncio.sleep(0)
            if call.session.idle:
                return
        line.news.clear()
        try:
            await asyncio.wait_for(line.news.wait(), 0.05)
        except asyncio.TimeoutError:
            pass
