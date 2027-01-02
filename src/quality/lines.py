"""Do order numbers survive a bad line?

    python -m src.quality.lines --noise street --seed 3

Kokoro says sentences with order numbers, the sound goes through noise and a telephone line, and the local recogniser writes
down what is left. Counted is how often the right order is found, and how often a wrong one is. Orders, sentences and voices
are drawn by the seed, so a number that was used to improve the matching never has to be used to judge it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
from typing import Any

import numpy as np

from src.control.session import Call
from src.live.ears import tidy
from src.live.parts import Parts
from src.live.understood import understood
from src.maths.bounds import interval
from src.maths.sound import add_noise, noise, phone_line, resample, to_pcm

VOICES = ("af_heart", "af_bella", "af_nicole", "am_michael", "am_fenrir", "am_puck", "bf_emma", "bm_george", "bm_fable")
SAY = ("Has order {} been paid?", "Where is order {}?", "My order number is {}.", "I'm calling about {}.", "Can I send back order {}?",
       "What about order {}?", "It's order {}, I think.", "Hello, I need help with order {}.")
ITEMS = ("Scarf", "Toaster", "Rug", "Helmet", "Blender", "Jacket", "Tent", "Mirror")
LETTERS = "ABCDEFGHJKLMNPQRSTVWXYZ"


def draw(rng: random.Random, n: int = 3) -> list[dict[str, Any]]:
    """The orders of one caller. Shops with few digits make the hardest case."""
    ids: set[str] = set()
    while len(ids) < n:
        ids.add(rng.choice(LETTERS) + str(rng.choice([rng.randint(10, 99), rng.randint(100, 999)])))
    return [{"order_id": i, "item": x} for i, x in zip(sorted(ids), rng.sample(ITEMS, n))]


def as_said(order: str, rng: random.Random) -> str:
    """"B207" as "B 2 0 7", "A81" as "A 81" or "A 8 1"."""
    return f"{order[0]} " + (order[1:] if len(order) == 3 and rng.random() < 0.6 else " ".join(order[1:]))


async def measure(kind: str, levels: list[int], count: int, seed: int, threads: int) -> list[dict[str, Any]]:
    rng, parts = random.Random(seed), Parts(keys={}, cores=threads)
    ear, mouth = parts.line_up("hears", "parakeet")[0], parts._load("kokoro")
    clips = []
    for _ in range(count):
        orders = draw(rng)
        meant = rng.choice(orders)["order_id"]
        text = rng.choice(SAY).format(as_said(meant, rng))
        pcm = b"".join([x async for x in mouth.like(rng.choice(VOICES), 1, 1).stream(text)])
        clips.append((orders, meant, resample(np.frombuffer(pcm, "<i2").astype("float32") / 32768, 24000, 16000)))
    rows = []
    for db in levels:
        for i, (orders, meant, x) in enumerate(clips):
            y = phone_line(add_noise(x, noise(kind, len(x), seed * 100 + i), db, True), 16000)
            heard = await ear.transcribe(to_pcm(np.concatenate([np.zeros(4800), y, np.zeros(4800)])))
            found = understood(heard, orders, None)
            got = [c.args["order_id"] for c in found if isinstance(c, Call)]
            rows.append({"noise": kind, "db": db, "meant": meant, "orders": [o["order_id"] for o in orders], "heard": heard, "got": got,
                         "exact": meant in re.findall(r"\b[A-Z]\d+\b", tidy(heard)), "right": got == [meant], "wrong": bool(got) and got != [meant],
                         "asks": not got and len(found) > 0})
    return rows


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--noise", default="street", help="hiss, fan or street")
    a.add_argument("--db", type=int, nargs="+", default=[10, 3, -3], help="speech above noise, in decibels")
    a.add_argument("--count", type=int, default=24)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--threads", type=int, default=4)
    a.add_argument("--out")
    a.add_argument("-v", action="store_true")
    o = a.parse_args()
    rows = asyncio.run(measure(o.noise, o.db, o.count, o.seed, o.threads))
    for db in o.db:
        r = [x for x in rows if x["db"] == db]
        n, right, wrong = len(r), sum(x["right"] for x in r), sum(x["wrong"] for x in r)
        lo, hi = interval(right, n)
        print(f"phone, {o.noise}, {db:3d} dB: written exactly {sum(x['exact'] for x in r)}/{n}, right order {right}/{n} ({lo:.0%} to {hi:.0%}), "
              f"asks {sum(x['asks'] for x in r)}, wrong order {wrong}")
    if o.v:
        for x in rows:
            if not x["right"]:
                print(x["db"], x["meant"], x["orders"], repr(x["heard"]), x["got"], "asks" if x["asks"] else "")
    if o.out:
        with open(o.out, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)


if __name__ == "__main__":
    main()
