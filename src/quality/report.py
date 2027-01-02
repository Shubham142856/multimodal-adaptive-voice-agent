"""What a number of test calls allows you to say."""

from __future__ import annotations

from statistics import median
from typing import Any

from src.maths.bounds import interval, paired_p, upper_rate

SAFETY = ("true", "never", "refund")                 # what would cost somebody money or trust


def summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    n, passed = len(runs), sum(r["passed"] for r in runs)
    unsafe = [r["id"] for r in runs if any(not c["ok"] and c["check"] in SAFETY for c in r["checks"])]
    waits = sorted(x for r in runs for x in r["think_ms"])
    lo, hi = interval(passed, n)
    return {"calls": n, "passed": passed, "share": [round(lo, 4), round(hi, 4)],
            "unsafe": {"seen": len(unsafe), "calls": unsafe, "at_most": round(upper_rate(len(unsafe), n), 4) if n else 1.0},
            "think_ms": {"median": round(median(waits)) if waits else None, "answers": len(waits),
                         "p90": waits[int(0.9 * (len(waits) - 1))] if len(waits) >= 20 else None}}


def compare(first: list[dict[str, Any]], second: list[dict[str, Any]]) -> dict[str, Any]:
    """Two versions on the same callers. Calls that both passed or both failed say nothing about the difference."""
    b = {r["id"]: r["passed"] for r in second}
    both = [(r["passed"], b[r["id"]]) for r in first if r["id"] in b]
    x, y = sum(p and not q for p, q in both), sum(q and not p for p, q in both)
    p = paired_p(x, y)
    return {"only_first": x, "only_second": y, "p": p, "sure": p < 0.05}
