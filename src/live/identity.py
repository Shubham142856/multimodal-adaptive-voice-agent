"""Who is calling?

Two proofs are accepted. A signed link: the shop's own pages, where the customer is signed in already, open the call with an
address that only the shop can make. Or a code: the shop sends six digits to the address it has for an order, and the caller
reads them out. Three tries at a million codes leave a guesser a chance of three in a million, and the number of codes per
order is limited, so that nobody's phone is flooded.

A name or an order number is not a proof. Both stand on every parcel.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Callable

from src.maths.identify import spelled

TRIES, LASTS_S, PER_HOUR = 3, 600, 3


class Links:
    """token = base64url({"c": customer, "x": valid until}) + "." + hex(HMAC-SHA256(key, first part)). Any language makes that in five lines."""

    def __init__(self, key: str, clock: Callable[[], float] = time.time) -> None:
        if key and len(key) < 32:
            raise ValueError("LIVE_LINK_KEY needs at least 32 characters.")
        self._key, self._clock = key.encode(), clock

    def _mark(self, body: str) -> str:
        return hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()

    def sign(self, customer: str, minutes: float = 15) -> str:
        body = base64.urlsafe_b64encode(json.dumps({"c": customer, "x": int(self._clock() + minutes * 60)}).encode()).decode().rstrip("=")
        return f"{body}.{self._mark(body)}"

    def read(self, token: str) -> str | None:
        body, _, mark = token.partition(".")
        if not self._key or not hmac.compare_digest(self._mark(body).encode(), mark.encode()):
            return None
        try:
            said = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            return said["c"] if isinstance(said["c"], str) and said["c"] and self._clock() < said["x"] else None
        except (ValueError, KeyError, TypeError):
            return None


@dataclass
class _Code:
    mark: bytes
    until: float
    customer: str = ""
    left: int = TRIES


class Codes:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock, self._salt = clock, secrets.token_bytes(16)
        self._open: dict[str, _Code] = {}
        self._sent: dict[str, list[float]] = {}

    def _mark(self, code: str) -> bytes:
        return hmac.new(self._salt, code.encode(), hashlib.sha256).digest()

    def new(self, call: str, order_id: str) -> str:
        """A new code for this call, or "" when this order has had enough of them."""
        now = self._clock()
        self._sent = {o: kept for o, ts in self._sent.items() if (kept := [t for t in ts if now - t < 3600])}
        if len(self._sent.get(order_id, [])) >= PER_HOUR:
            return ""
        self._sent.setdefault(order_id, []).append(now)
        code = f"{secrets.randbelow(10 ** 6):06d}"
        self._open[call] = _Code(self._mark(code), now + LASTS_S)
        return code

    def belongs(self, call: str, customer: str) -> None:
        """The shop has sent the code to this customer. Until then it opens nothing, and nobody is told."""
        if call in self._open:
            self._open[call].customer = customer

    def waits(self, call: str) -> bool:
        return call in self._open

    def check(self, call: str, code: str) -> str | None:
        c = self._open.get(call)
        if c is None:
            return None
        c.left -= 1
        right = hmac.compare_digest(c.mark, self._mark(code)) and self._clock() < c.until and bool(c.customer)
        if right or c.left <= 0 or self._clock() >= c.until:
            del self._open[call]
        return c.customer if right else None

    def forget(self, call: str) -> None:
        self._open.pop(call, None)


def six_digits(text: str) -> str:
    """The code in a sentence, or "" when there are not exactly six digits in a row."""
    for run in re.split(r"[^\w\s,-]+|\b(?:and|is|it's|code|the)\b", text.lower()):
        if len(d := spelled(run)) == 6:
            return d
    return ""
