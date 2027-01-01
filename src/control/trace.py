"""One turn, timed from the caller's side.

The number that matters is how long the caller waits: from the last sound they
made to the first sound they hear. Everything else explains that number. A
measurement that was not taken is None; zero is a claim.
"""

from __future__ import annotations

import math
from typing import Sequence

MARKS = ("speech_end", "turn_ended", "stt_final", "llm_first_token", "clause_ready", "gate_passed",
         "tts_first_audio", "playback_started")


class TooFewSamples(ValueError):
    pass


class TurnTrace:
    def __init__(self, turn_id: str) -> None:
        self.turn_id = turn_id
        self.marks: dict[str, float] = {}

    def mark(self, name: str, at_ms: float) -> None:
        if name not in MARKS:
            raise ValueError(f"unknown mark {name!r}; known: {', '.join(MARKS)}")
        self.marks.setdefault(name, at_ms)

    def wait_ms(self) -> float | None:
        if "speech_end" not in self.marks or "playback_started" not in self.marks:
            return None
        return self.marks["playback_started"] - self.marks["speech_end"]

    def stages(self) -> dict[str, float]:
        """Time spent reaching each mark from the one before it. They add up to wait_ms()."""
        seen = [m for m in MARKS if m in self.marks]
        return {b: self.marks[b] - self.marks[a] for a, b in zip(seen, seen[1:])}


def percentile(values: Sequence[float], q: float) -> float:
    """Linear interpolation. Refuses a tail the sample is too small to show."""
    need = math.ceil(round(100 / (100 - q), 6))
    if len(values) < need:
        raise TooFewSamples(f"p{q:g} needs at least {need} turns, got {len(values)}")
    v = sorted(values)
    pos = (len(v) - 1) * q / 100
    lo = math.floor(pos)
    return v[lo] + (v[min(lo + 1, len(v) - 1)] - v[lo]) * (pos - lo)
