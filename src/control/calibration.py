"""Turning scores into probabilities, and probabilities into a rule for acting.

Hand-picked weights and a 0.7 threshold look precise and mean nothing. Here the
weights come from labelled outcomes, and the threshold comes from a target you
can say out loud: "the agent acts on its own and is wrong in at most 5% of turns".

The threshold uses conformal risk control (Angelopoulos et al., 2022,
arXiv:2208.02814). The promise holds on average over calibration sets and only
while new calls resemble the calibration calls. Recalibrate when they drift.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from typing import Callable, Sequence


def ece(probs: Sequence[float], labels: Sequence[int], bins: int = 10) -> float:
    """Expected calibration error with equal-width bins."""
    groups: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for p, y in zip(probs, labels, strict=True):
        groups[min(bins - 1, int(p * bins))].append((p, y))
    return sum(abs(sum(p for p, _ in g) - sum(y for _, y in g)) for g in groups) / len(probs)


@dataclass(frozen=True)
class Logistic:
    """Combines several signals into one probability. Fitted, not guessed."""

    weights: tuple[float, ...]
    bias: float

    def predict(self, x: Sequence[float]) -> float:
        z = self.bias + sum(w * v for w, v in zip(self.weights, x, strict=True))
        return 1 / (1 + math.exp(-max(-35.0, min(35.0, z))))

    @classmethod
    def fit(cls, rows: Sequence[Sequence[float]], labels: Sequence[int], ridge: float = 1e-3,
            steps: int = 30) -> "Logistic":
        """Newton's method. The small ridge keeps it finite when classes separate perfectly."""
        xs = [[*r, 1.0] for r in rows]
        k = len(xs[0])
        beta = [0.0] * k
        for _ in range(steps):
            grad = [-ridge * b for b in beta]
            hess = [[ridge if i == j else 0.0 for j in range(k)] for i in range(k)]
            for x, y in zip(xs, labels, strict=True):
                p = 1 / (1 + math.exp(-max(-35.0, min(35.0, sum(b * v for b, v in zip(beta, x))))))
                w = p * (1 - p)
                for i in range(k):
                    grad[i] += (y - p) * x[i]
                    for j in range(k):
                        hess[i][j] += w * x[i] * x[j]
            step = _solve(hess, grad)
            beta = [b + s for b, s in zip(beta, step)]
            if max(map(abs, step)) < 1e-8:
                break
        return cls(tuple(beta[:-1]), beta[-1])


def isotonic(scores: Sequence[float], labels: Sequence[int]) -> Callable[[float], float]:
    """A step function that never decreases. Needs more data than Logistic, assumes less."""
    blocks: list[list[float]] = []         # [left edge, sum, count]
    for x, y in sorted(zip(scores, labels, strict=True)):
        blocks.append([x, y, 1])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] >= blocks[-1][1] / blocks[-1][2]:
            _, s, n = blocks.pop()
            blocks[-1][1] += s
            blocks[-1][2] += n
    edges, values = [b[0] for b in blocks], [b[1] / b[2] for b in blocks]
    return lambda x: values[max(0, bisect_right(edges, x) - 1)]


def smallest_n(alpha: float) -> int:
    """Fewest labelled examples with which a target of ``alpha`` can be met at all."""
    return math.ceil(round(1 / alpha, 9)) - 1


def conformal_threshold(scores: Sequence[float], correct: Sequence[int], alpha: float) -> float | None:
    """Lowest score at which acting keeps P(acted and wrong) <= alpha.

    None means there is too little data to promise anything; ask or hand over
    instead. ``math.inf`` means the data is enough and says: never act alone.
    """
    n = len(scores)
    if n < smallest_n(alpha):
        return None
    wrong = sorted(s for s, ok in zip(scores, correct, strict=True) if not ok)
    for t in sorted(set(scores)):
        errors = sum(1 for s in wrong if s >= t)
        if (errors + 1) / (n + 1) <= alpha + 1e-12:
            return t
    return math.inf


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with pivoting; the systems here have a handful of unknowns."""
    m = [[*row, v] for row, v in zip(a, b)]
    k = len(m)
    for i in range(k):
        pivot = max(range(i, k), key=lambda r: abs(m[r][i]))
        m[i], m[pivot] = m[pivot], m[i]
        for r in range(i + 1, k):
            f = m[r][i] / m[i][i]
            for c in range(i, k + 1):
                m[r][c] -= f * m[i][c]
    out = [0.0] * k
    for i in reversed(range(k)):
        out[i] = (m[i][k] - sum(m[i][j] * out[j] for j in range(i + 1, k))) / m[i][i]
    return out
