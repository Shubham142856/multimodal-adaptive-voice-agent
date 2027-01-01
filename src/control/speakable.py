"""From the written form to one the voice cannot misread.

The gate checks the written form, because that is what the evidence contains.
The voice then gets this rendering. Order matters: check first, then rewrite.

Order numbers are spelled with commas ("A, 8, 1") because that form survived
best when clips from two engines were transcribed back (11 of 12 correct, against
7 of 12 for "A 81", which one engine reads as "order at 81"). The test is in
docs/blueprint/03-research-and-model-choices.md; repeat it for your own voice.
"""

from __future__ import annotations

import re

_UNITS = {"$": ("dollar", "dollars", "cents"), "₹": ("rupee", "rupees", "paise"),
          "€": ("euro", "euros", "cents"), "£": ("pound", "pounds", "pence")}
_MONTHS = "January February March April May June July August September October November December".split()

_MONEY = re.compile(r"([$₹€£])\s?(\d[\d,]*)(?:\.(\d{2}))?(?!\d)")
_ISO_DATE = re.compile(r"\b\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
_ORDER_ID = re.compile(r"\b([Oo]rder (?:number )?|)([A-Z]{1,5}-?\d[\dA-Z]*)\b")


def speakable(text: str) -> str:
    text = _MONEY.sub(_money, text)
    text = _ISO_DATE.sub(lambda m: f"{_MONTHS[int(m[1]) - 1]} {int(m[2])}", text)
    text = re.sub(r"(\d)\s?%", r"\1 percent", text)
    return _ORDER_ID.sub(_number, text)


def _number(m: re.Match[str]) -> str:
    sure = m[1] or sum(c.isdigit() for c in m[2]) > 1          # "A4" and "USB3" on their own are words, "B207" is a number
    return m[1] + ", ".join(m[2].replace("-", "")) if sure else m[0]


def _money(m: re.Match[str]) -> str:
    one, many, small = _UNITS[m[1]]
    whole, part = int(m[2].replace(",", "")), int(m[3] or 0)
    if not whole and part:
        return f"{part} {small}"
    main = f"{whole} {one if whole == 1 else many}"
    return f"{main} and {part} {small}" if part else main
