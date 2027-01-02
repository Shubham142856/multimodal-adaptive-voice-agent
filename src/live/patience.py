"""How long to let a caller pause, learned from calls.

Two things are learned, and nobody has to label anything for it. A pause after which the caller went on was not the end, one
after which they said nothing more was. That gives the length of pauses inside a sentence, and it shows how far the turn
model's score can be trusted: of all pauses it called 90% finished, how many were?

Kept are three numbers for each pause: score, length, finished or not. No words and no sound.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from src.control.calibration import Logistic
from src.maths.waiting import Pauses, Waiting

MOST, ENOUGH = 4000, 300            # pauses that are kept; pauses before the turn model's score is corrected
Seen = tuple[float | None, float, bool]


class Patience:
    def __init__(self, path: Path | None = None, lead_ms: float = 400) -> None:
        """``lead_ms``: what an answer takes at least until its first sound. In that time the caller can still go on, and
        nobody is interrupted. It is set low, because too low only means a little more silence."""
        self._path, self._lead, self._seen = path, lead_ms, []
        if path and path.exists():
            try:
                self._seen = [(None if s is None else float(s), float(ms), bool(end)) for s, ms, end in json.loads(path.read_text(encoding="utf-8"))]
            except (ValueError, TypeError):
                self._seen = []                      # worth less than a call
        self._fit()

    def learn(self, pauses: Iterable[Seen]) -> None:
        if new := list(pauses):
            self._seen = (self._seen + new)[-MOST:]
            self._fit()
            if self._path:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                part = self._path.with_suffix(".part")
                part.write_text(json.dumps(self._seen), encoding="utf-8")
                part.replace(self._path)

    def _fit(self) -> None:
        inside = Pauses.fit([ms for _, ms, end in self._seen if not end])
        # Never shorter than the start values by much: what is cut off early is seen least.
        self._waiting = Waiting(Pauses(min(1100, max(350, inside.median_ms)), min(1.0, max(0.35, inside.spread))), lead_ms=self._lead)
        rows = [(s, end) for s, _, end in self._seen if s is not None]
        self._trust = None
        if len(rows) >= ENOUGH and 20 <= sum(not end for _, end in rows) <= len(rows) - 20:
            self._trust = Logistic.fit([[s] for s, _ in rows], [int(end) for _, end in rows], ridge=1e-2)
        self._ms = lru_cache(maxsize=256)(lambda pct: self._waiting.ms(self.finished(pct / 100)))

    def finished(self, score: float) -> float:
        return score if self._trust is None else self._trust.predict([score])

    def wait(self, score: float | None) -> float:
        return self._waiting.ms(None) if score is None else self._ms(round(score * 100))

    def summary(self) -> dict[str, float | int | bool]:
        p = self._waiting.pauses
        return {"pauses": len(self._seen), "median_ms": round(p.median_ms), "spread": round(p.spread, 2), "corrected": self._trust is not None}
