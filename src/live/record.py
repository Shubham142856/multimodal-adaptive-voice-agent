"""What is kept of a call: its events, both voices, and when each piece was heard.

A recording lives in memory and is gone when the server stops. Writing calls to disk needs a
reason, a time limit and, in most countries, a sentence to the caller. That is your decision.
"""

from __future__ import annotations

import base64
import struct
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .shop import money

HEAR, SPEAK = 16000, 24000                     # samples per second: the caller, the agent
EDGES = np.geomspace(110, 7200, 15)            # fourteen bands of sound, evenly spaced to the ear


def bands(pcm: np.ndarray, rate: int) -> np.ndarray:
    """Loudness and fourteen bands of a moment of sound, each from 0 to 1. studio/picture.js does the same in the page."""
    if len(pcm) < 64 or not pcm.any():
        return np.zeros(15)
    x = pcm.astype("float64") / 32768
    power = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1024)) ** 2 / (len(x) * .375)
    at = np.fft.rfftfreq(1024, 1 / rate)
    each = [power[(at >= a) & (at < b)].sum() for a, b in zip(EDGES, EDGES[1:])]
    level = np.clip((10 * np.log10(np.array(each) / 512 + 1e-10) + 62 + np.arange(14) * 1.1) / 40, 0, 1) ** 1.4
    loud = np.clip((10 * np.log10((x ** 2).mean() + 1e-10) + 47) / 33, 0, 1) ** 1.5
    return np.concatenate([[loud], level])


@dataclass
class Track:
    """Sound that arrives in pieces. Where pieces are missing there is silence, so it stays in step with the clock."""

    rate: int
    start: float = 0
    pcm: bytearray = field(default_factory=bytearray)

    @property
    def ms(self) -> float:
        return len(self.pcm) / (2 * self.rate) * 1000

    def add(self, pcm: bytes, now: float) -> None:
        began = now - len(pcm) / (2 * self.rate) * 1000
        if not self.pcm:
            self.start = began
        elif (gap := began - self.start - self.ms) > 400:
            self.pcm += bytes(round(gap * self.rate / 1000) * 2)
        self.pcm += pcm


class Tape:
    def __init__(self, sound: bool = True) -> None:
        self.log: list[dict[str, Any]] = []
        self.plays: list[dict[str, Any]] = []
        self.mic = Track(HEAR)
        self._sound = sound
        self._clips: dict[str, tuple[str, bytearray]] = {}          # clause -> its turn and its sound
        self._length: dict[str, float] = {}
        self._played: dict[str, float] = {}
        self._people: dict[str, Track] = {}

    # ── while the call runs ─────────────────────────────────────────────────

    def event(self, e: dict[str, Any]) -> None:
        if e["type"] != "caller.partial":
            self.log.append(e)

    def caller(self, pcm: bytes, now: float) -> None:
        if self._sound:
            self.mic.add(pcm, now)

    def agent(self, clause_id: str, turn_id: str, pcm: bytes) -> None:
        self._length[clause_id] = self._length.get(clause_id, 0) + len(pcm) / 48
        clip = self._clips.setdefault(clause_id, (turn_id, bytearray()))[1]
        if self._sound:
            clip += pcm

    def person(self, clause_id: str, pcm: bytes, now: float) -> None:
        if self._sound:
            self._people.setdefault(clause_id, Track(HEAR)).add(pcm, now)

    def played(self, turn_id: str, played_ms: float, now: float) -> None:
        """The page reports how much of an answer it has played. This works out which sentence that was, and when."""
        before, passed = self._played.get(turn_id, 0), 0.0
        start = now - (played_ms - before)
        for cid, (turn, _) in self._clips.items():
            if turn != turn_id:
                continue
            a, b = max(before, passed), min(played_ms, passed + self._length[cid])
            if b > a:
                last = self.plays[-1] if self.plays else None
                if last and last["clause_id"] == cid and abs(last["t"] + last["ms"] - start) < 70:
                    last["ms"] += b - a
                else:
                    self.plays.append({"type": "play", "clause_id": cid, "off": a - passed, "t": start, "ms": b - a})
                start += b - a
            passed += self._length[cid]
        self._played[turn_id] = max(before, played_ms)

    # ── afterwards ──────────────────────────────────────────────────────────

    def timeline(self) -> list[dict[str, Any]]:
        people = [{"type": "play", "clause_id": c, "off": 0, "t": t.start, "ms": t.ms} for c, t in self._people.items()]
        return sorted([*self.log, *self.plays, *people], key=lambda e: e["t"])

    def data(self) -> dict[str, Any]:
        clips = {c: _wav(pcm, SPEAK) for c, (_, pcm) in self._clips.items() if pcm}
        clips |= {c: _wav(t.pcm, HEAR) for c, t in self._people.items()}
        return {"log": self.timeline(), "clips": clips,
                "caller": {"from": self.mic.start, "audio": _wav(self.mic.pcm, HEAR) if self.mic.pcm else ""}}

    @property
    def size(self) -> int:
        return len(self.mic.pcm) + sum(len(p) for _, p in self._clips.values()) + sum(len(t.pcm) for t in self._people.values())

    @property
    def ms(self) -> float:
        return max([self.mic.start + self.mic.ms, *(e["t"] + e.get("ms", 0) for e in self.timeline())], default=0)

    def print(self, columns: int = 160) -> str:
        """The call at a glance. Each column: who spoke (0 nobody, 1 caller, 2 the other side), loudness, fourteen bands."""
        mic = np.frombuffer(bytes(self.mic.pcm), "<i2")
        said = {c: (np.frombuffer(bytes(p), "<i2"), SPEAK) for c, (_, p) in self._clips.items()}
        said |= {c: (np.frombuffer(bytes(t.pcm), "<i2"), HEAR) for c, t in self._people.items()}
        plays, out, step = [e for e in self.timeline() if e["type"] == "play"], np.zeros((columns, 16), "u1"), self.ms / columns

        def moment(x: np.ndarray, rate: int, at: float) -> np.ndarray:
            i = round(at * rate / 1000)
            return bands(x[i:i + rate // 25], rate) if i >= 0 else np.zeros(15)

        for c in range(columns):
            best = (np.zeros(15), 0)
            for t in np.linspace(c * step, (c + 1) * step, 4)[:3]:
                found = [(moment(mic, HEAR, t - self.mic.start), 1)]
                found += [(moment(*said[p["clause_id"]], p["off"] + t - p["t"]), 2) for p in plays if p["t"] <= t < p["t"] + p["ms"]]
                best = max([best, *found], key=lambda f: f[0][0])
            if best[0][0] > .06:
                out[c, 0], out[c, 1:] = best[1], np.round(best[0] * 255)
        return base64.b64encode(out.tobytes()).decode()


def _wav(pcm: bytes | bytearray, rate: int) -> str:
    head = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    return base64.b64encode(head + b"data" + struct.pack("<I", len(pcm)) + pcm).decode()


def deeds(log: list[dict[str, Any]]) -> list[str]:
    """What the assistant did, in words, from the record and not from what it said about itself."""
    out = []
    paid_in = {f["subject"]: f["value"] for e in log if e["type"] == "tool.finished" for f in e["facts"] if f["field"] == "currency"}
    for e in log:
        kind = e["type"]
        if kind == "tool.finished" and e["tool"] == "get_order" and e["ok"]:
            out.append("Looked up order " + e["facts"][0]["subject"].removeprefix("order:"))
        elif kind == "approval.requested":
            out.append("Asked for a refund of " + money(e["args"]["amount"], paid_in.get(f"order:{e['args']['order_id']}", "USD")))
        elif kind == "action.state":
            out.append({"succeeded": "The refund was paid", "refused": "The refund was declined"}
                       .get(e["state"], "The refund is not confirmed yet"))
        elif kind == "person.joined":
            out.append("Handed the call to a colleague")
    return list(dict.fromkeys(out))


class Shelf:
    """The last few calls."""

    def __init__(self, most: int = 12, room: int = 150_000_000) -> None:
        self.most, self._room = most, room
        self._calls: OrderedDict[str, tuple[Tape, dict[str, Any]]] = OrderedDict()

    def keep(self, id: str, tape: Tape, about: dict[str, Any]) -> None:
        self._calls[id] = (tape, {"id": id, **about})
        while self._calls and (len(self._calls) > self.most or
                               (len(self._calls) > 1 and sum(t.size for t, _ in self._calls.values()) > self._room)):
            self._calls.popitem(last=False)

    def list(self) -> list[dict[str, Any]]:
        return [about for _, about in reversed(self._calls.values())]

    def get(self, id: str) -> dict[str, Any] | None:
        found = self._calls.get(id)
        return {**found[1], **found[0].data()} if found else None
