"""How long to stay silent before answering: an optimal stopping problem.

The caller pauses. Either they have finished, and every millisecond of silence
is wasted, or they are thinking, and answering now talks over them. The turn
model gives the probability that they have finished; how long people pause in
the middle of a sentence follows a lognormal distribution. So waiting ``t`` costs

    P(finished) * t  +  P(not finished) * P(their pause is longer than t + lead) * C

where ``lead`` is what the answer needs until its first sound: a caller who goes
on in that time has not been interrupted. ``C`` is how many milliseconds of waiting one interruption is worth. The
best ``t`` is the one with the lowest cost. There is nothing else to tune.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence


@dataclass(frozen=True)
class Pauses:
    """How long callers pause inside a sentence. The start values are an assumption until calls replace them."""

    median_ms: float = 450
    spread: float = 0.6

    def longer_than(self, ms: float) -> float:
        return 1 - _phi((math.log(ms) - math.log(self.median_ms)) / self.spread)

    @classmethod
    def fit(cls, seen_ms: Sequence[float], cut_ms: float | None = None, before: "Pauses | None" = None,
            trust: float = 20) -> "Pauses":
        """Learn from pauses after which the caller went on.

        ``cut_ms``: the agent answers after this long, so longer pauses are never seen. Ignoring that would teach
        the agent that pauses are short, make it answer sooner, and hide even more of them.
        ``trust``: the start values count like this many observations, so five pauses do not change much."""
        before = before or cls()
        logs = [math.log(x) for x in seen_ms if x > 0 and (cut_ms is None or x < cut_ms)]
        if not logs:
            return before
        n, mean0 = len(logs), math.log(before.median_ms)
        m = sum(logs) / n
        v = sum((x - m) ** 2 for x in logs) / n
        mu, var = m, max(v, 1e-4)
        if cut_ms is not None:
            cut = math.log(cut_ms)
            for _ in range(2000):                  # moments of a normal distribution whose upper end is missing
                s = math.sqrt(var)
                a = (cut - mu) / s
                r = math.exp(-a * a / 2) / math.sqrt(2 * math.pi) / max(1e-9, _phi(a))
                new_mu = m + s * r
                new_var = min(1.5, max(1e-4, v / max(0.05, 1 - a * r - r * r)))
                done = abs(new_mu - mu) + abs(new_var - var) < 1e-7
                mu, var = min(new_mu, cut + 1), new_var
                if done:
                    break
        w = n / (n + trust)
        centre = w * mu + (1 - w) * mean0
        spread2 = w * (var + (mu - centre) ** 2) + (1 - w) * (before.spread ** 2 + (mean0 - centre) ** 2)
        return cls(math.exp(centre), math.sqrt(spread2))


def expected_cost(wait_ms: float, finished: float, pauses: Pauses, interruption_ms: float, lead_ms: float = 0) -> float:
    return finished * wait_ms + (1 - finished) * pauses.longer_than(wait_ms + lead_ms) * interruption_ms


@dataclass(frozen=True)
class Waiting:
    pauses: Pauses = field(default_factory=Pauses)
    interruption_ms: float = 2500        # one interruption is as bad as this much extra silence
    least_ms: int = 200
    most_ms: int = 1800
    lead_ms: float = 0                   # until an answer can be heard
    unknown: float = 0.65                # no score from the turn model: most pauses this long are the end

    def finished(self, score: float | None) -> float:
        """Never quite 0 or 1: a model that says 1.0 has been wrong before."""
        return self.unknown if score is None else min(0.98, max(0.02, score))

    def ms(self, score: float | None) -> int:
        q = self.finished(score)
        return min(range(self.least_ms, self.most_ms + 1, 10), key=lambda t: expected_cost(t, q, self.pauses, self.interruption_ms, self.lead_ms))


def _phi(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2))
