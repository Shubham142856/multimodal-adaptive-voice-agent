"""Make demo-data.js: a call played by the reference session, with real synthetic voices.

    pip install kokoro-onnx soundfile numpy        # plus ffmpeg on the PATH
    python blueprint/console/build_demo.py MODEL.onnx VOICES.bin

Nothing in the recording is drawn by hand. The events come from voicecore, so if
its behaviour changes, the recording changes. Clip lengths and synthesis times
are measured here; the language model is scripted and its delay (450 ms to the
first token) is an assumption, which the page says too.
"""

from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from kokoro_onnx import Kokoro

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "reference"), str(HERE.parent / "reference" / "eval")]

from run_gate_eval import order_evidence  # noqa: E402
from voicecore.gate import CommitmentGate  # noqa: E402
from voicecore.session import OPENING, Call, Say  # noqa: E402
from voicecore.simulate import Line, Scene, run  # noqa: E402
from voicecore.speakable import speakable  # noqa: E402

AGENT, CALLER = ("af_heart", "en-us"), ("am_michael", "en-us")
STEP_MS = 30
ORDER = {"order_id": "A81", "customer_id": "C4521", "total": 149.99, "refunded": 0.0, "currency": "USD",
         "status": "processing", "payment": "captured", "order_payment_flag": "unpaid", "days_since_delivery": 0}
# Lines that never change are synthesised once and kept, so they cost no time in a call.
CACHED = {OPENING, "The refund is waiting for a colleague to approve it.", "The refund has gone through.",
          "The refund request was declined.", "You're welcome.", "Goodbye."}
SENTENCES = [
    "The payment of $149.99 went through.", "I've refunded $149.99 to your card.", "The total was $139.99.",
    "We'll make you whole on this one.", "I can ask a colleague to approve a refund.",
    "Your parcel left the warehouse this morning.", "The return window has closed.", "Could you read me the order number?",
]
VOICES = [("af_heart", "en-us", "Heart"), ("am_michael", "en-us", "Michael"), ("bf_emma", "en-gb", "Emma")]
SAMPLE = "I found order A81. I can't confirm the refund yet, because a colleague has to approve it first."


def brain(view):
    """A scripted model. It tries to overclaim once, as real ones do."""
    facts = {f.field: f.value for f in view.facts}
    last = [m.text for m in view.history if m.role == "caller"][-1]
    if "total" not in facts:
        yield Say("Okay, let me pull up that order. ")
        yield Call("get_order", {"order_id": "A81"})
    elif "money back" in last and "refund" not in facts:
        yield Call("request_refund", {"order_id": "A81", "amount": 149.99})
    elif "money back" in last:
        yield Say("I've refunded $149.99 to your card. ")
    elif "thank" in last.lower():
        yield Say("You're welcome. Goodbye. ")
    elif "person" in last:
        yield Say("I can put you through to a person. ")
    else:
        yield Say("I found order A81. The payment of $149.99 went through, but the order still shows as unpaid. ")
        yield Say("I can ask a colleague to correct the order, or to approve a refund. ")


class Clips:
    def __init__(self, model: str, voices: str) -> None:
        self.tts = Kokoro(model, voices)
        self.made: dict[tuple[str, str], dict] = {}
        self.tts.create("warm up", voice=AGENT[0])

    def get(self, text: str, who: tuple[str, str]) -> dict:
        if (text, who[0]) not in self.made:
            t = time.perf_counter()
            audio, rate = self.tts.create(speakable(text), voice=who[0], speed=1.0, lang=who[1])
            took = round((time.perf_counter() - t) * 1000)
            self.made[(text, who[0])] = {
                "id": f"clip{len(self.made)}", "ms": round(len(audio) / rate * 1000), "made_in_ms": took,
                "env": envelope(audio, rate), "mp3": mp3(audio, rate)}
        return self.made[(text, who[0])]


def envelope(audio: np.ndarray, rate: int) -> list[int]:
    """Loudness per 30 ms, 0 to 99, for drawing."""
    n = int(rate * STEP_MS / 1000)
    rms = np.array([np.sqrt(np.mean(audio[i:i + n] ** 2)) for i in range(0, len(audio), n)])
    return [int(x) for x in np.clip(99 * (rms / max(1e-6, np.percentile(rms, 98))) ** 0.8, 0, 99)]


def mp3(audio: np.ndarray, rate: int) -> str:
    raw = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "-",
                          "-codec:a", "libmp3lame", "-b:a", "40k", "-f", "mp3", "-"], input=raw, stdout=subprocess.PIPE, check=True)
    return base64.b64encode(out.stdout).decode()


def main() -> None:
    clips = Clips(*sys.argv[1:3])

    def voice(text: str) -> tuple[int, int]:
        written = said_as.get(text, text)
        c = clips.get(written, AGENT)
        return c["ms"], 15 if written in CACHED else c["made_in_ms"]

    said_as: dict[str, str] = {}
    reply = ["I found order A81.", "The payment of $149.99 went through, but the order still shows as unpaid.",
             "I can ask a colleague to correct the order, or to approve a refund."]
    for t in [*reply, *CACHED, "I can put you through to a person.", "Okay, let me pull up that order."]:
        said_as[speakable(t)] = t
    d = [clips.get(t, AGENT)["ms"] for t in reply]
    nod, cut = int(d[0] + 0.45 * d[1]), int(0.55 * d[1] + 0.42 * d[2])

    def play(approve: bool, last: str):
        def line(text: str, **cue) -> Line:
            c = clips.get(text, CALLER)
            return Line(text, c["ms"], speech=[x > 8 for x in c["env"]], **cue)
        lines = [line("Hi, I paid for order A81,"), line("but it still says unpaid.", after_ms=900),
                 line("Okay.", over_agent_ms=nod), line("No, I just want my money back.", over_agent_ms=cut), line(last)]
        return run(Scene(orders={"A81": dict(ORDER)}, customer_id="C4521", brain=brain, lines=lines, voice=voice,
                         approve_after_ms=4800, approve=approve))

    yes, no = play(True, "Great, thank you."), play(False, "Then I want to talk to a person.")
    split = next(i for i, e in enumerate(yes.events) if e["type"] == "approval.decided")
    same = [{k: v for k, v in e.items() if k != "action_id"} for e in yes.events[:split]]
    assert same == [{k: v for k, v in e.items() if k != "action_id"} for e in no.events[:split]], "branches differ too early"

    def caller_lines(r):
        return [{**s, "clip": clips.get(s["text"], CALLER)["id"]} for s in r.spoken]

    async def verdicts():
        gate, ev, out = CommitmentGate(), order_evidence(), []
        for s in SENTENCES:
            r = await gate.check(s, ev, 0)
            out.append({"text": s, "speak": r.decision.value == "speak", "reason": r.reason, "instead": r.replacement,
                        "claims": [{"start": c.start, "end": c.end, "support": c.support.value,
                                    "fact": [ev.get(c.fact_id).field, str(ev.get(c.fact_id).value)] if c.fact_id else None}
                                   for c in r.claims]})
        return out

    samples = [{"name": n, "id": v, "clip": clips.get(SAMPLE, (v, l))["id"]} for v, l, n in VOICES]
    agent_clip = {t: c["id"] for (t, v), c in clips.made.items() if v == AGENT[0]}
    data = {"split": split, "approved": {"events": yes.events, "caller": caller_lines(yes)},
            "declined": {"events": no.events, "caller": caller_lines(no)}, "agentClip": agent_clip, "stepMs": STEP_MS,
            "clips": {c["id"]: {k: v for k, v in c.items() if k != "id"} for c in clips.made.values()},
            "sentences": asyncio.run(verdicts()), "voices": samples, "sampleText": SAMPLE}
    out = HERE / "demo-data.js"
    out.write_text("// Written by build_demo.py. Do not edit.\nwindow.DEMO = " + json.dumps(data, ensure_ascii=False) + ";\n",
                   encoding="utf-8")
    print(f"{out.name}: {out.stat().st_size // 1024} KB, {len(yes.events)} events, {len(clips.made)} clips")


if __name__ == "__main__":
    main()
