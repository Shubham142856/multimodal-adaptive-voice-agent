"""The assistants that the studio page makes: a name, a voice, a greeting, and what they may do.

Everything here changes real calls. Nothing here can widen what is safe: the gate, the
ledger and the approval by a colleague are the same for every assistant.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from .hindi import GREET as HI_GREET
from .brain import ALWAYS, HINDI, BY_CODE, BY_LINK, KNOWN, NO_REFUNDS, ORDERS, REFUNDS, SPEECH, STRANGER, TOOLS

# id, name, what it speaks, the voice's own name, and measurements of its sound: the studio draws the voice from them.
VOICES = (
    ("abby", "Abby", "English, answers fastest", "Abby", dict(f0=215.1, rate=4.7, hnr=16.0, life=4.0, warm=-.3, open=.6)),
    ("joan", "Joan", "English", "af_heart", dict(f0=198.3, rate=5.33, hnr=12.3, life=2.87, warm=-.43, open=.12)),
    ("edith", "Edith", "English", "bf_emma", dict(f0=181.8, rate=5.57, hnr=11.7, life=2.12, warm=-.2, open=.48)),
    ("nell", "Nell", "English", "af_nicole", dict(f0=155.8, rate=4.9, hnr=9.8, life=1.76, warm=-.49, open=1)),
    ("otto", "Otto", "English", "am_onyx", dict(f0=87.0, rate=5.8, hnr=10.1, life=2.37, warm=.28, open=-.57)),
    ("hugh", "Hugh", "English", "bm_george", dict(f0=142.9, rate=4.64, hnr=12.8, life=3.08, warm=.02, open=.39)),
    ("ila", "Ila", "English, Indian accent", "hf_alpha", dict(f0=206.9, rate=5.86, hnr=15.1, life=3.3, warm=1, open=-.78)),
    ("reva", "Reva", "English, Indian accent", "hf_beta", dict(f0=181.8, rate=6.07, hnr=14.0, life=3.49, warm=.28, open=-.53)),
    ("arun", "Arun", "English, Indian accent", "hm_psi", dict(f0=126.3, rate=5.85, hnr=9.7, life=4.42, warm=.28, open=-.56)),
)
VOICE = {v[0]: v[3] for v in VOICES}
MEASURED = {v[0]: v[4] for v in VOICES}
COLOURS = ("blue", "sea", "rose", "ice", "gold", "sky")
RANGE = {"pitch": (-4, 4, 0), "pace": (.8, 1.25, 1), "warm": (-1, 1, 0), "breath": (0, 1, 0)}      # lowest, highest, unchanged
MOST = 12
GREET = "Hi, this is {name}, an automated assistant for {business}. How can I help?"
MAVA = {"id": "mava", "name": "Mava", "business": "the store", "base": "abby", "col": "blue", "orders": True, "refunds": True, "knows": "", "lang": "en", "knows_hi": "", "here": False,
        "greet": GREET.format(name="Mava", business="the store"),
        "c": {k: v[2] for k, v in RANGE.items()}, "hears": "", "thinks": ""}

_NAME = re.compile(r"[^\W\d_][\w .'&-]*")
_SAYS_SO = re.compile(r"\b(?:automated|automatic|virtual|digital|artificial|AI|A\.I\.|computer|robot|bot|machine)\b"
                      r"|ऑटोमेटेड|ऑटोमैटिक|स्वचालित|कंप्यूटर|कम्प्यूटर|रोबोट|एआई|कृत्रिम", re.I)
_DEVANAGARI = re.compile("[\u0900-\u097f]")
SPEAK_HINDI = ("ila", "reva", "arun")


def checked(raw: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """``base`` with the usable fields of ``raw``. Name and business end up in the model's instructions, so they are one plain line."""
    a = {k: raw.get(k, base[k]) for k in MAVA if k not in ("id", "c")}
    for key, most in (("name", 24), ("business", 40)):
        a[key] = a[key].strip() if isinstance(a[key], str) else ""
        if len(a[key]) > most or not _NAME.fullmatch(a[key]):
            raise ValueError(f"Give the {'assistant a' if key == 'name' else 'business a'} name of up to {most} letters.")
    a["lang"] = "hi" if a["lang"] == "hi" else "en"
    a["greet"] = " ".join(a["greet"].split()) if isinstance(a["greet"], str) else ""
    if a["greet"] and bool(_DEVANAGARI.search(a["greet"])) != (a["lang"] == "hi"):       # the language was changed: start with its usual greeting
        a["greet"] = (HI_GREET if a["lang"] == "hi" else GREET).format(name=a["name"], business=a["business"])
    if not 0 < len(a["greet"]) <= 200:
        raise ValueError("Write a greeting of up to 200 characters.")
    if not _SAYS_SO.search(a["greet"]):
        raise ValueError("The greeting has to say that this is an automated assistant. Callers have a right to know.")
    if a["base"] not in VOICE:
        raise ValueError("Choose one of the voices.")
    if a["lang"] == "hi" and a["base"] not in SPEAK_HINDI:
        raise ValueError("Only Ila, Reva and Arun speak Hindi. Choose one of them.")
    if a["col"] not in COLOURS:
        raise ValueError("Choose one of the colours.")
    a["knows"] = "\n".join(" ".join(x.split()) for x in a["knows"].strip().splitlines()) if isinstance(a["knows"], str) else ""
    a["knows_hi"] = "\n".join(" ".join(x.split()) for x in a["knows_hi"].splitlines() if x.strip())[:3000] if isinstance(a["knows_hi"], str) else ""
    if a["lang"] == "hi" and (n := len(sentences(a["knows"]))) != len(a["knows_hi"].splitlines()):
        raise ValueError(f"What it knows has {n} sentences. Write each of them in Hindi too, one on each line, in the same order.")
    if len(a["knows"]) > 1500:
        raise ValueError("Keep what it knows under 1,500 characters.")
    for key in ("hears", "thinks"):
        a[key] = a[key][:40] if isinstance(a[key], str) else ""
    for key in ("orders", "refunds", "here"):
        a[key] = a[key] is True
    given = raw["c"] if isinstance(raw.get("c"), dict) else {}
    a["c"] = {k: min(hi, max(lo, v if type(v := given.get(k, base["c"][k])) in (int, float) and v == v else same))
              for k, (lo, hi, same) in RANGE.items()}
    return {"id": base["id"], **a}


def tools_of(a: dict[str, Any], known: bool = True, codes: bool = False) -> list[dict[str, Any]]:
    """``known``: it is proven who is calling. ``codes``: the shop can send a code to prove it."""
    if not known:
        may = {"get_person", *(("send_code",) if a["orders"] and codes else ())}
        return [t for t in TOOLS if t["function"]["name"] in may]
    may = {"get_person", *(("get_order",) if a["orders"] else ()), *(("request_refund",) if a["orders"] and a["refunds"] else ())}
    return [t for t in TOOLS if t["function"]["name"] in may]


def sentences(text: str) -> list[str]:
    """The owner's notes, one fact each: what the gate compares with and what the model is shown are the same."""
    cut = re.split(r"\n+|(?<=[.!?])(?<!\b[DMS]r\.)(?<!\bMrs\.)(?<!\bSt\.)\s+(?=[^\W_a-z])", text.strip())
    return [s if s[-1] in ".!?" else s + "." for s in map(str.strip, cut) if s]


def rules_for(a: dict[str, Any], caller: str, orders: list[dict[str, Any]], known_as: bool = True, codes: bool = False) -> str:
    known = sentences(a["knows"])
    parts = [SPEECH, *([ORDERS if known_as else STRANGER] if a["orders"] else []), *([KNOWN] if known else []), ALWAYS, *([HINDI] if a.get("lang") == "hi" else [])]
    return "\n\n".join(p.format(me=a["name"], business=a["business"], name=caller, known="\n".join("- " + s for s in known),
                                proof=BY_CODE if codes else BY_LINK, refunds=REFUNDS if a["refunds"] else NO_REFUNDS,
                                orders=", ".join(f"{o['order_id']} ({o['item'].lower()})" for o in orders)) for p in parts)


class Assistants:
    def __init__(self, file: Path) -> None:
        self._file, self._all = Path(file), {"mava": dict(MAVA)}
        try:
            for a in json.loads(self._file.read_text(encoding="utf-8")):
                self._all[a["id"]] = checked(a, {**MAVA, "id": a["id"]})
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError):
            self._file.replace(self._file.with_name(self._file.name + ".broken"))       # kept, so that nothing is lost

    def all(self) -> list[dict[str, Any]]:
        return list(self._all.values())

    def get(self, id: Any) -> dict[str, Any] | None:
        return self._all.get(id) if isinstance(id, str) else None

    def add(self, raw: dict[str, Any]) -> dict[str, Any]:
        if len(self._all) >= MOST:
            raise ValueError("There is room for twelve assistants. Remove one first.")
        return self._keep(checked(raw, {**MAVA, "id": "a" + uuid.uuid4().hex[:8]}))

    def change(self, id: str, raw: dict[str, Any]) -> dict[str, Any]:
        return self._keep(checked(raw, self._all[id]))

    def remove(self, id: str) -> None:
        if id == "mava":
            raise ValueError("The first assistant stays: it answers the callers' page.")
        del self._all[id]
        self._save()

    def _keep(self, a: dict[str, Any]) -> dict[str, Any]:
        self._all[a["id"]] = a
        self._save()
        return a

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        new = self._file.with_name(self._file.name + ".new")
        new.write_text(json.dumps(self.all(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(new, self._file)
