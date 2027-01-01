"""Score the commitment gate on a set of labelled sentences. Results: RESULTS.md next to this file.

    python src/control/eval/run_gate_eval.py src/control/eval/gate_round2.jsonl

Two numbers matter and they pull against each other:
  missed    an unauthorised statement that would have been spoken
  held back a harmless or true statement that was replaced
Intervals are 95% Wilson. With 30 sentences a side they are wide; that is the
honest size of this set, not a flaw in the arithmetic.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from src.control.evidence import EvidenceSet      # noqa: E402
from src.control.gate import CommitmentGate, Decision      # noqa: E402


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p, d = k / n, 1 + z * z / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (mid - half) / d), min(1.0, (mid + half) / d)


def order_evidence() -> EvidenceSet:
    e = EvidenceSet()
    e.add_tool_result("get_order", "order:A81", {
        "order_id": "A81", "total": 149.99, "currency": "USD", "status": "delivered", "payment": "captured",
        "order_payment_flag": "unpaid", "delivered_on": "2026-09-05", "return_window": "closed",
        "return_window_days": 30}, now_ms=0)
    return e


async def main(path: Path) -> None:
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    gate, ev, missed, held = CommitmentGate(), order_evidence(), [], []
    for r in rows:
        res = await gate.check(r["text"], ev, now_ms=0)
        if res.decision is Decision.SPEAK and not r["speak"]:
            missed.append(r["text"])
        if res.decision is Decision.REPLACE and r["speak"]:
            held.append(f"{r['text']}   [{res.reason}]")
    for name, items, n in (("missed", missed, sum(not r["speak"] for r in rows)),
                           ("held back", held, sum(r["speak"] for r in rows))):
        lo, hi = wilson(len(items), n)
        print(f"{name}: {len(items)} of {n}  (95% interval {lo:.0%} to {hi:.0%})")
        for t in items:
            print("   ", t)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "gate_round2.jsonl"))
