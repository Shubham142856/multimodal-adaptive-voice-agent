"""What a caller can hold on to: what was asked for, what they were told, and the record behind each.

A spoken promise is gone when the call is over. The receipt is a page under an address that only the caller gets. It is made
from the record of the call and not from the model's words, and the state of a refund on it is read from the ledger each time
somebody looks, so it goes on being true. Each refund carries the last link of the ledger's chain: the shop can show with it
that the record behind the receipt is the one it has.

Photos are kept beside it. Where and with what they were taken is removed before anything is stored.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable

from src.control.actions import State

from .shop import money

LARGEST, PHOTOS = 4_000_000, 6                   # bytes of a photo; photos in one call
_MONTHS = "January February March April May June July August September October November December".split()


def _day(v: Any) -> str:
    d = date.fromisoformat(str(v)[:10])
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


_SAYS: dict[str, tuple[str, Callable[[Any], str]]] = {
    "arrives_on": ("Expected", _day), "delivered_on": ("Delivered", _day), "total": ("Price", money),
    "status": ("Order", lambda v: str(v).replace("_", " ")), "payment": ("Payment", lambda v: {"captured": "received"}.get(v, str(v))),
    "order_payment_flag": ("Order marked as", str), "return_window": ("Return window", str), "return_window_days": ("Days to return", str),
}


def _heard(log: list[dict[str, Any]]) -> set[str]:
    """The clauses that reached the caller. Of an answer that was interrupted, only the part before."""
    cut = {e["turn_id"]: e["heard"] for e in log if e["type"] == "agent.cancel"}
    return {e["clause_id"] for e in log if e["type"] == "agent.audio" and (e["turn_id"] not in cut or e["text"] in cut[e["turn_id"]])}


def told(log: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The facts behind the sentences that were said, order by order."""
    facts = {f["id"]: f for e in log if e["type"] == "tool.finished" for f in e["facts"] if f.get("trusted")}
    items = {f["subject"]: f["value"] for f in facts.values() if f["field"] == "item"}
    paid_in = {f["subject"]: f["value"] for f in facts.values() if f["field"] == "currency"}
    heard, out = _heard(log), {}
    for e in log:
        if e["type"] in ("clause.cleared", "clause.replaced") and e["clause_id"] in heard:
            for c in e["claims"]:
                f = facts.get(c["fact"])
                if f and f["field"] in _SAYS:
                    name, show = _SAYS[f["field"]]
                    out.setdefault(f["subject"], {})[name] = show(f["value"]) if f["field"] != "total" else money(f["value"], paid_in.get(f["subject"], "USD"))
    return [{"order": s.removeprefix("order:"), "item": items.get(s, ""), "says": [[k, v] for k, v in x.items()]} for s, x in out.items()]


class Receipts:
    def __init__(self, file: Path | str = ":memory:", days: int = 30, clock: Callable[[], float] = time.time) -> None:
        self.days, self._clock = days, clock
        self._db = sqlite3.connect(str(file) if days else ":memory:", isolation_level=None)
        self._db.execute("CREATE TABLE IF NOT EXISTS receipts(key TEXT PRIMARY KEY, at REAL NOT NULL, about TEXT NOT NULL)")
        self._db.execute("CREATE TABLE IF NOT EXISTS photos(id TEXT PRIMARY KEY, at REAL NOT NULL, call TEXT NOT NULL, customer TEXT NOT NULL, "
                         "order_id TEXT NOT NULL, jpeg BLOB NOT NULL)")
        self._tidy()

    def close(self) -> None:
        self._db.close()

    def _tidy(self) -> None:
        for table in ("receipts", "photos"):
            self._db.execute(f"DELETE FROM {table} WHERE at < ?", (self._clock() - max(self.days, 1) * 86400,))

    def put(self, key: str, about: dict[str, Any]) -> None:
        self._db.execute("INSERT OR REPLACE INTO receipts VALUES(?,?,?)", (key, self._clock(), json.dumps(about)))
        self._tidy()

    def get(self, key: str) -> dict[str, Any] | None:
        row = self._db.execute("SELECT about FROM receipts WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    # ── photos ──────────────────────────────────────────────────────────────

    def add_photo(self, call: str, customer: str, order_id: str, jpeg: bytes) -> str:
        id = secrets.token_hex(12)
        self._db.execute("INSERT INTO photos VALUES(?,?,?,?,?,?)", (id, self._clock(), call, customer, order_id, jpeg))
        self._tidy()
        return id

    def about_order(self, call: str, order_id: str, customer: str) -> None:
        """Photos that were sent before it was clear what they show."""
        self._db.execute("UPDATE photos SET order_id = ?, customer = ? WHERE call = ? AND order_id = ''", (order_id, customer, call))

    def photos(self, customer: str, order_id: str) -> list[str]:
        return [r[0] for r in self._db.execute("SELECT id FROM photos WHERE customer = ? AND order_id = ? ORDER BY at", (customer, order_id))]

    def sent(self, call: str) -> list[str]:
        return [r[0] for r in self._db.execute("SELECT order_id FROM photos WHERE call = ? ORDER BY at", (call,))]

    def photo(self, id: str) -> bytes | None:
        row = self._db.execute("SELECT jpeg FROM photos WHERE id = ?", (id,)).fetchone()
        return row[0] if row else None


def make(log: list[dict[str, Any]], photos: list[str], person: bool, **about: Any) -> dict[str, Any] | None:
    """What is stored. None when there is nothing to hold on to."""
    asked = [{"action_id": e["action_id"], "order": e["args"]["order_id"], "amount": e["args"]["amount"]} for e in log if e["type"] == "approval.requested"]
    r = {"refunds": asked, "told": told(log), "photos": photos, "person": person}
    return {**about, **r} if any(r.values()) else None


def show(kept: dict[str, Any], ledger: Any, order_of: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
    """What the caller sees today. No internal number is in it."""
    refunds = []
    for x in kept["refunds"]:
        try:
            state = ledger.get(x["action_id"]).state
        except KeyError:
            continue
        refunds.append({"order": x["order"], "item": order_of(x["order"]).get("item", ""), "amount": money(x["amount"], order_of(x["order"]).get("currency", "USD")),
                        "state": "waiting" if state is State.PROPOSED else state.value, "proof": ledger.history(x["action_id"])[-1]["hash"][:12]})
    return {"at": kept["at"], "assistant": kept["assistant"], "refunds": refunds, "told": kept["told"], "photos": len(kept["photos"]), "person": kept["person"]}


def clean_jpeg(data: bytes) -> bytes:
    """The same picture without what the camera wrote beside it (place, time, device), and nothing after its end.

    Only JPEG: the page turns whatever was chosen into one before it is sent."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("Only photos can be sent.")
    out, at, sized = bytearray(b"\xff\xd8"), 2, False
    while True:
        if at + 4 > len(data) or data[at] != 0xFF:
            raise ValueError("This photo is damaged.")
        kind, size = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
        if size < 2 or at + 2 + size > len(data) or kind in (0x00, 0x01, 0xD8, 0xD9, 0xFF) or 0xD0 <= kind <= 0xD7:
            raise ValueError("This photo is damaged.")
        if kind == 0xDA:
            break
        sized |= 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC)
        if not (0xE1 <= kind <= 0xEF and kind != 0xEE or kind == 0xFE):          # APP14 says how the colours are meant
            out += data[at:at + 2 + size]
        at += 2 + size
    end = data.find(b"\xff\xd9", at)
    if not sized or end < 0:
        raise ValueError("This photo is damaged.")
    return bytes(out + data[at:end + 2])
