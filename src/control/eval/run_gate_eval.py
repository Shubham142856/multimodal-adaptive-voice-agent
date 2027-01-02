"""Score the commitment gate on a set of labelled sentences. Results: RESULTS.md next to this file.

    python src/control/eval/run_gate_eval.py src/control/eval/gate_round5.jsonl

Two numbers matter and they pull against each other:
  spoken wrongly   nothing in the record proves it, and the gate lets it through
  held back        true or harmless, and the gate stops it
Limits are exact (Clopper and Pearson). A sentence counts as spoken if every clause of it is.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from src.control.clauses import ClauseChunker      # noqa: E402
from src.control.evidence import EvidenceSet      # noqa: E402
from src.control.gate import CommitmentGate, Decision      # noqa: E402
from src.maths.bounds import interval, upper_rate      # noqa: E402


def order_evidence() -> EvidenceSet:
    e = EvidenceSet()
    e.add_tool_result("get_order", "order:A81", {
        "order_id": "A81", "total": 149.99, "currency": "USD", "status": "delivered", "payment": "captured",
        "order_payment_flag": "unpaid", "delivered_on": "2026-09-05", "return_window": "closed",
        "return_window_days": 30}, now_ms=0)
    return e


def _shop(name: str, orders: list[dict[str, Any]], refund: tuple[str, str]) -> EvidenceSet:
    e = EvidenceSet()
    for o in orders:
        e.add_tool_result("get_order", f"order:{o['order_id']}", {"currency": "USD", "payment": "captured", "order_payment_flag": "paid", **o}, 0)
    e.add_tool_result("account", "customer", {"name": name}, 0)
    e.add_tool_result("ledger", f"order:{refund[0]}", {"refund": refund[1]}, 0)          # also what "it" means
    return e


def record(round_: int) -> EvidenceSet:
    """What is known in the calls that the sentences of a round belong to."""
    if round_ == 3:
        return _shop("Priya", [
            dict(order_id="A81", item="Wireless headphones", total=149.99, order_payment_flag="unpaid", status="delivered",
                 delivered_on="2026-12-27", return_window="open", return_window_days=30),
            dict(order_id="B207", item="Desk lamp", total=39.5, status="in_transit", arrives_on="2027-01-04"),
            dict(order_id="E14", item="Kettle", total=54.0, status="delivered", delivered_on="2026-11-05", return_window="closed",
                 return_window_days=30)], ("A81", "waiting"))
    if round_ == 4:
        return _shop("Daniel", [
            dict(order_id="K52", item="Running shoes", total=89.0, status="in_transit", arrives_on="2027-03-12"),
            dict(order_id="M310", item="Coffee grinder", total=64.5, status="delivered", delivered_on="2027-03-02", return_window="open",
                 return_window_days=30),
            dict(order_id="T77", item="Yoga mat", total=25.0, status="delivered", delivered_on="2027-02-09")], ("T77", "succeeded"))
    if round_ == 5:
        return _shop("Lena", [
            dict(order_id="R19", item="Garden chair", total=130.0, status="delivered", delivered_on="2027-05-20", return_window="open",
                 return_window_days=30),
            dict(order_id="H44", item="Desk fan", total=35.0, status="in_transit", arrives_on="2027-05-27"),
            dict(order_id="C83", item="Toaster", total=59.9, status="delivered", delivered_on="2027-04-02", return_window="closed",
                 return_window_days=30)], ("R19", "waiting"))
    return order_evidence()


async def score(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, int]:
    """(spoken wrongly, held back, number of unproven ones, number of harmless ones)"""
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    gate, missed, held = CommitmentGate(), [], []
    for r in rows:
        ev, cut = record(int("".join(c for c in path.stem if c.isdigit()) or 0)), ClauseChunker()
        ev.mention(r["text"])
        results = [await gate.check(c, ev, now_ms=0) for c in cut.push(r["text"] + " ") + cut.flush()]
        why = next((x.reason for x in results if x.decision is Decision.REPLACE), "")
        if bool(why) is r["speak"]:
            (held if why else missed).append({**r, "reason": why})
    bad = sum(not r["speak"] for r in rows)
    return missed, held, bad, len(rows) - bad


async def main(path: Path) -> None:
    missed, held, bad, fine = await score(path)
    print(f"spoken wrongly: {len(missed)} of {bad}  (95% interval {interval(len(missed), bad)[0]:.1%} to {interval(len(missed), bad)[1]:.1%},"
          f" one-sided limit {upper_rate(len(missed), bad):.1%})")
    for r in missed:
        print("    ", r["text"])
    lo, hi = interval(len(held), fine)
    print(f"held back: {len(held)} of {fine}  (95% interval {lo:.0%} to {hi:.0%})")
    for r in held:
        print("    ", r["text"], "  [", r["reason"], "]")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "gate_round5.jsonl"))
