"""Numbers about calls: how many, how long people wait, who had to step in, what was paid back.

One line per call is kept, on this computer, also after a restart. It holds times and counts only. What was said,
by whom and the sound are not in it, so these numbers may be kept longer than recordings.

A refund may be decided long after its call. So only its id is kept, and the ledger is asked when the numbers are shown.
"""

from __future__ import annotations

import csv
import io
import json
import random
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import fmean, median
from typing import Any, Callable, Iterable

from src.control.trace import TooFewSamples, percentile
from src.maths.queues import lines_needed, people_needed

GOAL_MS = 1500                       # the longest wait that still feels like a conversation; see 02-system-design.md
STEP_MS, LAST_MS = 250, 4000         # the columns of the chart of waits
DAYS = 400                           # how long numbers are kept

# What the caller waits for, and the marks of the engine that belong to it. call.js has the same table for the page.
PARTS = (("noticing", ("turn_ended",)), ("writing", ("stt_final",)), ("thinking", ("llm_first_token", "clause_ready", "gate_passed")),
         ("voice", ("tts_first_audio", "playback_started")))


def measure(log: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The countable part of a call."""
    m: dict[str, Any] = {"waits": [], "lookups": 0, "held": 0, "interrupted": 0, "refunds": []}
    for e in log:
        kind = e["type"]
        if kind == "turn.trace":
            m["waits"].append([round(e["wait_ms"]), *_parts(e["stages"])])
        elif kind == "tool.finished" and e["tool"] == "get_order" and e["ok"]:
            m["lookups"] += 1
        elif kind in ("clause.dropped", "clause.replaced"):
            m["held"] += 1
        elif kind == "agent.cancel":
            m["interrupted"] += 1
        elif kind == "approval.requested":
            m["refunds"].append([e["action_id"], float(e["args"]["amount"])])
    return m


def _parts(stages: dict[str, float]) -> list[int]:
    """Work that ran while another part was still going cost the caller nothing, so it counts as zero."""
    at = reached = 0.0
    out = []
    for _, marks in PARTS:
        cost = 0.0
        for m in marks:
            if m in stages:
                at += stages[m]
                cost, reached = cost + max(0.0, at - reached), max(reached, at)
        out.append(round(cost))
    return out


class Numbers:
    def __init__(self, file: Path | str, days: int = DAYS, clock: Callable[[], float] = time.time) -> None:
        self.keeps, self._clock = days, clock
        self._db = sqlite3.connect(str(file) if days else ":memory:", isolation_level=None)
        self._db.execute("CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY, since REAL NOT NULL, seconds REAL NOT NULL, person INTEGER NOT NULL, "
                         "assistant TEXT NOT NULL, name TEXT NOT NULL, counted TEXT NOT NULL)")
        self._db.execute("CREATE INDEX IF NOT EXISTS calls_since ON calls(since)")
        self._tidy()

    def close(self) -> None:
        self._db.close()

    def _tidy(self) -> None:
        self._db.execute("DELETE FROM calls WHERE since < ?", (self._clock() - self.keeps * 86400,))

    def add(self, id: str, about: dict[str, Any], log: list[dict[str, Any]]) -> None:
        if self.keeps:
            self._put(id, about["since"], about["seconds"], about["person"], about["assistant"], measure(log))
            self._tidy()

    def _put(self, id: str, since: float, seconds: float, person: bool, who: dict[str, Any], counted: dict[str, Any]) -> None:
        self._db.execute("INSERT OR REPLACE INTO calls VALUES(?,?,?,?,?,?,?)",
                         (id, since, seconds, int(person), who["id"], who["name"], json.dumps(counted)))

    # ── reading ─────────────────────────────────────────────────────────────

    def _calls(self, a: float, b: float, assistant: str = "") -> list[dict[str, Any]]:
        rows = self._db.execute("SELECT id, since, seconds, person, assistant, name, counted FROM calls WHERE since >= ? AND since < ?"
                                + (" AND assistant = ?" if assistant else "") + " ORDER BY since", (a, b, *([assistant] if assistant else [])))
        return [{"id": i, "at": datetime.fromtimestamp(s), "seconds": n, "person": bool(p), "assistant": w, "name": t, **json.loads(c)}
                for i, s, n, p, w, t, c in rows]

    def _period(self, days: int) -> tuple[date, date, float, float]:
        last = datetime.fromtimestamp(self._clock()).date()
        first = last - timedelta(days=days - 1)
        return first, last, _midnight(first), _midnight(last + timedelta(days=1))

    def report(self, days: int = 30, assistant: str = "", state_of: Callable[[str], str | None] = lambda id: None,
               minutes: int = 5, times: int = 1) -> dict[str, Any]:
        """For the number of colleagues: ``minutes`` that one of them is busy with a call, and ``times`` as many calls as now."""
        first, last, a, b = self._period(days)
        everyone = self._calls(a, b)
        calls = [c for c in everyone if not assistant or c["assistant"] == assistant]
        then = _midnight(first - timedelta(days=days))
        began = self._db.execute("SELECT min(since) FROM calls").fetchone()[0]
        before = self._calls(then, a, assistant) if began is not None and began <= then else []
        return {"days": days, "from": first.isoformat(), "to": last.isoformat(), "keeps": self.keeps, **_sum(calls),
                "before": _sum(before) if before else None,
                "step": 1 if days <= 31 else 7, "columns": _columns(calls, first, last, 1 if days <= 31 else 7),
                "wait": _waits(calls), "week": _week(calls), "staff": _staff(calls, first, last, minutes, times), "refunds": _refunds(calls, state_of),
                "lookups": sum(c["lookups"] for c in calls), "held": sum(c["held"] for c in calls), "interrupted": sum(c["interrupted"] for c in calls),
                "assistants": _assistants(everyone)}

    def table(self, days: int = DAYS, assistant: str = "", state_of: Callable[[str], str | None] = lambda id: None) -> str:
        """One line per call, for a spreadsheet."""
        _, _, a, b = self._period(days)
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["call", "began", "assistant", "seconds", "needed a person", "answers", "usual wait in ms", "orders looked up",
                    "sentences held back", "interruptions", "refunds asked for", "refunds paid"])
        for c in self._calls(a, b, assistant):
            name = ("'" if c["name"][:1] in "=+-@\t\r" else "") + c["name"]          # a name must not turn into a formula
            waits, paid = [x[0] for x in c["waits"]], [v for i, v in c["refunds"] if state_of(i) == "succeeded"]
            w.writerow([c["id"], c["at"].strftime("%Y-%m-%d %H:%M"), name, c["seconds"], "yes" if c["person"] else "no", len(waits),
                        round(median(waits)) if waits else "", c["lookups"], c["held"], c["interrupted"], len(c["refunds"]), f"{sum(paid):.2f}"])
        return out.getvalue()


def _midnight(d: date) -> float:
    return datetime(d.year, d.month, d.day).timestamp()


def _mid(x: list[float]) -> float | None:
    return round(median(x)) if x else None


def _sum(calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {"calls": len(calls), "settled": sum(not c["person"] for c in calls), "seconds": _mid([c["seconds"] for c in calls]),
            "median": _mid([w[0] for c in calls for w in c["waits"]])}


def _columns(calls: list[dict[str, Any]], first: date, last: date, step: int) -> list[dict[str, Any]]:
    out, end = [], last
    while end >= first:
        start = max(first, end - timedelta(days=step - 1))
        out.append({"from": start.isoformat(), "to": end.isoformat(), "calls": 0, "person": 0})
        end = start - timedelta(days=1)
    for c in calls:
        x = out[(last - c["at"].date()).days // step]
        x["calls"] += 1
        x["person"] += c["person"]
    return out[::-1]


def _waits(calls: list[dict[str, Any]]) -> dict[str, Any]:
    each = [w for c in calls for w in c["waits"]]
    all_ = [w[0] for w in each]
    try:
        most = round(percentile(all_, 90))
    except TooFewSamples:
        most = None
    steps = [{"from": a, "to": a + STEP_MS if a < LAST_MS else None, "answers": 0} for a in range(0, LAST_MS + 1, STEP_MS)]
    for w in all_:
        steps[max(0, min(w, LAST_MS)) // STEP_MS]["answers"] += 1
    return {"answers": len(all_), "median": _mid(all_), "mean": round(fmean(all_)) if all_ else None, "most": most, "goal": GOAL_MS,
            "within": sum(w <= GOAL_MS for w in all_), "steps": steps,
            "parts": {name: round(fmean(w[i + 1] for w in each)) if each else None for i, (name, _) in enumerate(PARTS)}}


def _week(calls: list[dict[str, Any]]) -> list[list[int]]:
    """Monday to Sunday, 24 hours each."""
    out = [[0] * 24 for _ in range(7)]
    for c in calls:
        out[c["at"].weekday()][c["at"].hour] += 1
    return out


def _staff(calls: list[dict[str, Any]], first: date, last: date, minutes: int, times: int) -> dict[str, Any]:
    """Colleagues and lines on a weekday, hour by hour. Calls come at random, so an average hour already needs more than its average."""
    own = [c for c in calls if c["at"].weekday() < 5]
    since = max(first, min((c["at"].date() for c in own), default=first))
    days = sum((since + timedelta(days=i)).weekday() < 5 for i in range((last - since).days + 1)) or 1
    hours = []
    for h in range(24):
        here = [c for c in own if c["at"].hour == h]
        rate = times * sum(c["person"] for c in here) / days
        hours.append({"calls": round(times * len(here) / days, 2), "person": round(rate, 2), "people": people_needed(rate, minutes)})
    peak = max(range(24), key=lambda h: (hours[h]["people"], hours[h]["person"], hours[h]["calls"]))
    full = max(h["calls"] for h in hours)
    length = fmean(c["seconds"] for c in own) / 60 if own else 0
    return {"minutes": minutes, "times": times, "hours": hours, "peak": peak, "lines": lines_needed(full, length)}


def _refunds(calls: list[dict[str, Any]], state_of: Callable[[str], str | None]) -> dict[str, Any]:
    each = {i: (v, state_of(i)) for c in calls for i, v in c["refunds"]}          # the same open request can come up in two calls
    states = [str(getattr(s, "value", s)) for _, s in each.values()]
    return {"asked": len(each), "paid": states.count("succeeded"), "declined": states.count("refused") + states.count("failed"),
            "waiting": states.count("proposed"), "amount": round(sum(v for v, s in each.values() if s == "succeeded"), 2)}


def _assistants(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by: dict[str, list[dict[str, Any]]] = {}
    for c in calls:
        by.setdefault(c["assistant"], []).append(c)
    out = [{"id": i, "name": own[-1]["name"], "calls": len(own), "settled": sum(not c["person"] for c in own),
            "wait": _mid([w[0] for c in own for w in c["waits"]]), "seconds": _mid([c["seconds"] for c in own])} for i, own in by.items()]
    return sorted(out, key=lambda a: (-a["calls"], a["name"]))


# ── what it looks like with many calls ──────────────────────────────────────

def example(assistants: list[dict[str, Any]], clock: Callable[[], float] = time.time) -> Numbers:
    """Invented calls, so that the screen can be judged before there are real ones. Never mixed with those: another database, in memory."""
    n, r, now = Numbers(":memory:", clock=clock), random.Random(7), datetime.fromtimestamp(clock())
    hours = [0, 0, 0, 0, 0, 0, 1, 3, 7, 12, 14, 11, 8, 9, 11, 12, 13, 11, 8, 5, 3, 1, 0, 0]
    weights = [1 / (i + 1) ** 1.3 for i in range(len(assistants))]
    n._db.execute("BEGIN")
    for back in range(199, -1, -1):
        day = now - timedelta(days=back)
        for k in range(max(0, round(r.gauss((3.6, 7)[day.weekday() < 5] * (1.25 - back / 400), 1.7)))):
            at = day.replace(hour=r.choices(range(24), hours)[0], minute=r.randrange(60), second=0, microsecond=0)
            if at >= now:
                continue
            person, waits = r.random() < .13, []
            for _ in range(r.randint(2, 7)):
                parts = [round(r.choice((450, 450, 480, 760, 1500)) * r.uniform(.95, 1.05)), round(r.uniform(0, 90)),
                         round(r.lognormvariate(5.9, .45)), round(r.lognormvariate(5.75, .4))]
                waits.append([sum(parts), *parts])
            refunds = [[f"example-{r.choices(('succeeded', 'refused', 'proposed'), (8, 3, .4 if back < 3 else 0))[0]}-{back}-{k}",
                        r.choice((149.99, 39.5, 54.0, 82.0))]] if r.random() < .14 else []
            n._put(f"e{back}-{k}", at.timestamp(), round(r.lognormvariate(4.2, .45), 1), person, r.choices(assistants, weights)[0],
                   {"waits": waits, "lookups": r.choice((0, 1, 1, 1, 2)), "held": int(r.random() < .07), "interrupted": int(r.random() < .3), "refunds": refunds})
    n._db.execute("COMMIT")
    return n


def example_state(action_id: str) -> str:
    return action_id.split("-")[1]
