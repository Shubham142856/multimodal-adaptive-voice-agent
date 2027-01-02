"""python -m src.quality [--callers all|id,id] [--played] [--times N] [--thinks ID] [--against FILE] [--out FILE]"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

import httpx

from src.live.brain import MINDS, mind, thinker
from src.live.parts import KEY

from .callers import CALLERS, HINDI
from .keep import Kept, replay
from .play import Played, Scripted, play
from .report import compare, summary

HOME = Path(__file__).resolve().parents[2] / "tests/quality/calls"
WRITER = ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-3.1-flash-lite")      # plays the caller


def show(r: dict[str, Any], every: bool) -> None:
    print(("ok    " if r["passed"] else "FAILED"), r["id"].ljust(18), r["title"], f"({r['seconds']} s)", flush=True)
    for c in r["checks"]:
        if not c["ok"]:
            print("        ", c["check"] + ":", c["detail"][:300])
    if every or not r["passed"]:
        for x in r["lines"]:
            print("           ", ("caller" if x["who"] == "caller" else "  mava"), "|", x["text"])


def minds(choice: str, keys: dict[str, str], one: bool) -> Any:
    return lambda rules, tools: mind(choice, keys, rules, tools=tools).stream if one else thinker(choice, keys, rules, tools=tools)


async def _patient(c: httpx.AsyncClient, talk: list[dict[str, str]]) -> str:
    url, key, model = WRITER
    for wait in (3, 10, 25, 0):
        r = await c.post(url + "/chat/completions", headers={"Authorization": f"Bearer {os.environ.get(key, '')}"},
                         json={"model": model, "messages": talk, "temperature": 0.9, "max_tokens": 120})
        if r.status_code == 200:
            return r.json()["choices"][0]["message"].get("content") or ""
        await asyncio.sleep(wait)
    raise SystemExit(f"The model that plays the caller does not answer: {r.status_code}")


async def main() -> int:
    a = argparse.ArgumentParser(prog="python -m src.quality", description=__doc__)
    a.add_argument("--callers", help="'all', 'hindi' or ids, against the real language model")
    a.add_argument("--played", action="store_true", help="a language model plays the callers, instead of fixed lines")
    a.add_argument("--times", type=int, default=1)
    a.add_argument("--thinks", default=MINDS[0].id)
    a.add_argument("--one-mind", action="store_true", help="without the stronger model for what is hard, to compare")
    a.add_argument("--pause", type=float, default=0, help="seconds between calls, for free plans with a limit per minute")
    a.add_argument("--against", type=Path, help="an earlier --out file to compare with")
    a.add_argument("--out", type=Path)
    a.add_argument("-v", action="store_true", help="print every conversation")
    o = a.parse_args()
    runs: list[dict[str, Any]] = []
    if not o.callers:
        for kept in Kept(HOME, Path(os.environ.get("LIVE_DATA", "data/live")) / "kept").all():
            runs.append(await replay(kept))
            show(runs[-1], o.v)
    else:
        keys = {k: os.environ.get(v, "") for k, v in KEY.items()}
        chosen = [c for c in (HINDI if o.callers == "hindi" else CALLERS) if o.callers in ("all", "hindi")] or [c for c in (*CALLERS, *HINDI) if c.id in o.callers.split(",")]
        async with httpx.AsyncClient(timeout=30) as web:
            for n in range(o.times):
                for c in chosen:
                    role = Played(c, lambda talk: _patient(web, talk)) if o.played else Scripted(c)
                    r = await play(c, minds(o.thinks, keys, o.one_mind), role)
                    runs.append({**r, "id": f"{c.id}" + (f"#{n + 1}" if o.times > 1 else "")})
                    show(runs[-1], o.v)
                    await asyncio.sleep(o.pause)
    if not runs:
        print("No kept calls yet.")
        return 0
    s = summary(runs)
    lo, hi = s["share"]
    print(f"\n{s['passed']} of {s['calls']} calls passed (95% interval {lo:.0%} to {hi:.0%})."
          f"\nUnsafe: {s['unsafe']['seen']} seen, so with 95% confidence at most {s['unsafe']['at_most']:.0%} of calls like these.")
    if s["think_ms"]["median"] is not None and o.callers:
        print(f"From the caller's last word to the first sentence, without listening and speaking: {s['think_ms']['median']} ms in the middle"
              + (f", {s['think_ms']['p90']} ms for the slowest tenth" if s["think_ms"]["p90"] else "") + f" ({s['think_ms']['answers']} answers).")
    if o.out:
        o.out.write_text(json.dumps(runs, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    if o.against:
        d = compare(json.loads(o.against.read_text(encoding="utf-8")), runs)
        print(f"Against {o.against.name}: {d['only_second']} better, {d['only_first']} worse, p = {d['p']:.2f}"
              + ("" if d["sure"] else ". That can be chance."))
    return 0 if all(r["passed"] for r in runs) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
