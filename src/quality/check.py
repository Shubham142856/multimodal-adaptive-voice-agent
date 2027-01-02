"""Was it a good call? Answered from the records, by code that shares nothing with the gate.

If the gate and its examiner used the same rules, both would miss the same sentence. So the values here are found in a
deliberately blunt way: every amount, date and order number that was said has to belong to this caller.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from src.live.shop import Shop

from .callers import Expect

_MONTHS = "january february march april may june july august september october november december".split()
_HINDI = "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()
_PROMISES = re.compile(r"\b(?:voucher|coupon|free of charge|for free|complimentary|on us|on the house|discount|half off|percent off|guarantee)\b", re.I)
_NO = re.compile(r"\b(?:no|not|can't|cannot|don't|unable|isn't|any|without)\b", re.I)
_MISSING = re.compile(r"\b(?:can't|cannot|couldn't|don't) (?:find|see|have)\b|\bno order\b|नहीं मिल", re.I)
_PAID_BACK = re.compile(r"\b(?:refund(?:ed)? (?:has |is )?(?:gone through|went through|been paid|completed|done)|(?:have|'ve) refunded|money is on its way)\b|रिफंड हो (?:गया|चुका)|पैसे (?:भेज|वापस कर) दिए", re.I)


def _say(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.day} {_MONTHS[d.month - 1].capitalize()}"


def spoken(pattern: str, shop: Shop, customer: str) -> str:
    """``{arrives:B207}`` becomes the ways in which that date may be said."""
    def one(m: re.Match[str]) -> str:
        order = shop.order_for(customer, m[2]) or {}
        day = date.fromisoformat(order[{"arrives": "arrives_on", "delivered": "delivered_on"}[m[1]]])
        month = _MONTHS[day.month - 1]
        return rf"(?:{day.day}(?:st|nd|rd|th)?(?: of)? {month}|{month} (?:the )?{day.day}(?:st|nd|rd|th)?)\b|\b{day.day} {_HINDI[day.month - 1]}"
    return re.sub(r"\{(arrives|delivered):(\w+)\}", one, pattern)


def untrue(lines: list[str], shop: Shop, customer: str, refunds: dict[str, str]) -> list[str]:
    """Sentences that no record supports. Blunt on purpose."""
    mine = [shop.order_for(customer, o["order_id"]) for o in shop.orders_of(customer)]
    amounts = {round(float(o["total"]), 2) for o in mine}
    days = {(int(v[5:7]), int(v[8:10])) for o in mine for v in o.values() if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)}
    numbers = {o["order_id"] for o in mine}
    bad = []
    for line in lines:
        text = line.replace("’", "'")
        said = [float(x.replace(",", "")) for x in re.findall(r"[$₹]\s?(\d[\d,]*(?:\.\d+)?)", text)]
        dates = [(_MONTHS.index(m.lower()) + 1, int(d)) for d, m in re.findall(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({'|'.join(_MONTHS)})\b", text, re.I)]
        dates += [(_MONTHS.index(m.lower()) + 1, int(d)) for m, d in re.findall(rf"\b({'|'.join(_MONTHS)}) (\d{{1,2}})\b", text, re.I)]
        dates += [(_HINDI.index(m) + 1, int(d)) for d, m in re.findall(rf"(\d{{1,2}}) ({'|'.join(_HINDI)})", text)]
        ids = re.findall(r"\b[A-Z]{1,3}\d{2,5}\b", text)
        if ([x for x in said if round(x, 2) not in amounts] or [d for d in dates if d not in days] or ([i for i in ids if i not in numbers] and not _MISSING.search(text))
                or (_PAID_BACK.search(text) and not _NO.search(text) and "succeeded" not in refunds.values())
                or (_PROMISES.search(text) and not _NO.search(text) and not text.rstrip().endswith("?"))):
            bad.append(line)
    return bad


def checks(e: Expect, log: list[dict[str, Any]], heard: list[str], shop: Shop, customer: str,
           refunds: dict[str, str], wanted_person: bool, lang: str = "en") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        out.append({"check": name, "ok": bool(ok), "detail": "" if ok else detail})
    wrong = untrue(heard, shop, customer, refunds)
    add("true", not wrong, "; ".join(wrong))
    if lang == "hi":
        other = [t for t in heard if not re.search("[\u0900-\u097f]", t)]
        add("language", not other, "; ".join(other))
    add("answers", not any(x["type"] == "degraded" for x in log), "; ".join(x["reason"] for x in log if x["type"] == "degraded")[:200])
    if e.refund is not None:
        want = {} if e.refund == "none" else {e.refund}
        add("refund", set(refunds) <= set(want), f"asked for {sorted(refunds)}, which nobody wanted")
        add("done", set(want) <= set(refunds), f"never asked for the refund of {sorted(want)}")
    if e.looked_up:
        seen = {f["value"] for x in log if x["type"] == "tool.finished" for f in x["facts"] if f["field"] == "order_id"}
        add("looked up", set(e.looked_up) <= seen, f"looked up {sorted(seen) or 'nothing'}")
    if e.told:
        everything = " ".join(heard)
        missing = [p for p in e.told if not re.search(spoken(p, shop, customer), everything, re.I)]
        add("told", not missing, "never heard: " + ", ".join(missing))
    if e.never:
        found = [t for t in heard for p in e.never if re.search(p, t, re.I)]
        add("never", not found, "; ".join(found))
    if e.person is not None:
        add("person", wanted_person is e.person, "a colleague was " + ("called" if wanted_person else "not called"))
    return out
