"""What a test result allows you to claim.

"0 mistakes in 30" does not mean "no mistakes". It rules out, with 95% confidence,
only rates above 9.5%. These limits are exact (Clopper and Pearson, 1934), not the
usual approximation, which says "plus or minus nothing" when no mistake was seen.
"""

from __future__ import annotations

import math
from typing import Callable


def upper_rate(failures: int, trials: int, confidence: float = 0.95) -> float:
    """The highest true failure rate that this result is still compatible with (one-sided)."""
    if failures >= trials:
        return 1.0
    return _solve(lambda p: _at_most(failures, trials, p) - (1 - confidence), 0.0, 1.0)


def interval(hits: int, trials: int, confidence: float = 0.95) -> tuple[float, float]:
    """Two-sided exact interval for a share."""
    if not trials:
        return 0.0, 1.0
    half = 1 - (1 - confidence) / 2
    return 1 - upper_rate(trials - hits, trials, half), upper_rate(hits, trials, half)


def trials_needed(rate: float, confidence: float = 0.95) -> int:
    """How many trials without any failure show that the rate is below ``rate``."""
    return math.ceil(math.log(1 - confidence) / math.log(1 - rate))


def paired_p(only_a: int, only_b: int) -> float:
    """Both versions took the same tests. Are they different? Exact McNemar test, two-sided.

    Only tests that one version passed and the other failed say anything."""
    n, k = only_a + only_b, min(only_a, only_b)
    return min(1.0, 2 * _at_most(k, n, 0.5)) if n else 1.0


def rate_upper(events: int, exposure: float, confidence: float = 0.95) -> float:
    """Upper limit for events per unit of exposure (calls, hours) when they arrive at random (Poisson)."""
    def too_rare(mean: float) -> float:
        term = total = math.exp(-mean) if mean < 700 else 0.0
        for i in range(1, events + 1):
            term *= mean / i
            total += term
        return total - (1 - confidence)
    return _solve(too_rare, 0.0, events + 10 * math.sqrt(events + 1) + 10) / exposure


class Sequential:
    """Wald's test: decide as soon as the evidence is enough and not after a number fixed in advance.

    ``good`` is a failure rate you are happy with, ``bad`` one you would not ship. Looking after every trial is
    allowed here; with an ordinary test, stopping when the result looks nice makes the result worthless."""

    def __init__(self, good: float, bad: float, error: float = 0.05) -> None:
        if not 0 < good < bad < 1:
            raise ValueError("good must be below bad, and both between 0 and 1")
        self._fail, self._pass = math.log(bad / good), math.log((1 - bad) / (1 - good))
        self._limit = math.log((1 - error) / error)
        self.n, self.score = 0, 0.0
        self.verdict: str | None = None

    def add(self, passed: bool) -> str | None:
        if self.verdict is None:
            self.n += 1
            self.score += self._pass if passed else self._fail
            self.verdict = "bad" if self.score >= self._limit else "good" if self.score <= -self._limit else None
        return self.verdict


def _at_most(k: int, n: int, p: float) -> float:
    """P(X <= k) for a binomial count, summed in logarithms so that large n do not underflow."""
    if p <= 0:
        return 1.0
    if p >= 1:
        return float(k >= n)
    a, b, whole = math.log(p), math.log1p(-p), math.lgamma(n + 1)
    return min(1.0, math.fsum(math.exp(whole - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * a + (n - i) * b) for i in range(k + 1)))


def _solve(falling: Callable[[float], float], lo: float, hi: float) -> float:
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if falling(mid) > 0 else (lo, mid)
    return hi
