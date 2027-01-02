"""Real shops. Two ways to connect one, chosen by LIVE_SHOP:

a folder    customers.csv (customer_id, name) and orders.csv (order_id, customer_id, item, total, currency, payment,
            marked_as, status, delivered_on, arrives_on, refunded). Every shop system can export that. Money is paid back by
            a colleague in the shop's own system, who then confirms it in the studio.
an address  The shop answers four requests:
              GET  /customers/{id}  -> {"customer_id", "name", "orders": [the columns above]}
              POST /refunds {"order_id", "amount"} with the header Idempotency-Key -> {"status": "succeeded" | "failed" | "pending"}
              POST /codes   {"order_id", "code"}: sends the code to the customer -> {"customer_id"}
            and 404 where there is nothing. LIVE_SHOP_TOKEN is sent as a bearer token.

Whatever a shop sends is checked before it is used. An answer that makes no sense is no answer, and then nothing is said and
nothing is paid.
"""

from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from src.control.actions import Outcome, State

from .shop import Shop, Store

_ID = re.compile(r"[A-Za-z0-9-]{1,24}")
_PAYMENT = {"captured": "captured", "paid": "captured", "pending": "pending", "refunded": "refunded", "failed": "failed"}


class StoreDown(Exception):
    """The shop did not answer, or not in a way that can be used. The text says what to put right."""


def _plain(v: Any, most: int) -> str:
    """A name from outside ends up in front of a model, so it is kept to one short line."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(v or "")).split())[:most]


def _order(raw: dict[str, Any], note: str = "") -> dict[str, Any]:
    id = str(raw.get("order_id") or "").strip().upper()
    try:
        if not _ID.fullmatch(id):
            raise ValueError("order_id is missing or has strange characters in it")
        total, refunded = float(raw.get("total") or "x"), float(raw.get("refunded") or 0)
        if not 0 <= refunded <= total < 1e9:
            raise ValueError("total and refunded do not fit together")
        days = {k: date.fromisoformat(str(raw[k]).strip()[:10]).isoformat() if raw.get(k) else "" for k in ("delivered_on", "arrives_on")}
        currency = str(raw.get("currency") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("currency has to be a code such as INR")
        item = _plain(raw.get("item"), 60)
        if not item:
            raise ValueError("item is missing")
    except ValueError as e:
        raise StoreDown(f"Order {id or '?'}: {e}") from None
    status = re.sub(r"[^a-z]+", "_", str(raw.get("status") or ("delivered" if days["delivered_on"] else "processing")).lower()).strip("_")[:24]
    return {"order_id": id, "item": item, "total": total, "currency": currency, "payment": _PAYMENT.get(str(raw.get("payment")).lower(), "unknown"),
            "flag": "paid" if str(raw.get("marked_as") or "paid").lower() == "paid" else "unpaid", "status": status, **days, "refunded": refunded,
            "note": note or f"{item}. {'Delivered.' if days['delivered_on'] else 'Not delivered yet.'}"}


class FileStore(Store):
    by_hand = True

    def __init__(self, folder: str | Path, today: date | None = None, window_days: int = 30) -> None:
        super().__init__(today, window_days)
        self._folder, self._read, self._people, self._rows = Path(folder), None, {}, {}

    async def load(self, customer_id: str) -> tuple[str, list[dict[str, Any]]] | None:
        files = [self._folder / "customers.csv", self._folder / "orders.csv"]
        try:
            stamp = [f.stat().st_mtime_ns for f in files] + [f.stat().st_size for f in files]
            if stamp != self._read:
                people = {r["customer_id"].strip(): _plain(r["name"], 40) for r in _table(files[0], "customer_id", "name")}
                rows: dict[str, list[dict[str, Any]]] = {}
                for r in _table(files[1], "order_id", "customer_id", "item", "total", "currency"):
                    rows.setdefault(r["customer_id"].strip(), []).append(_order(r))
                self._people, self._rows, self._read = people, rows, stamp
        except OSError as e:
            raise StoreDown(f"{e.filename} cannot be read") from None
        name = self._people.get(customer_id)
        return None if name is None else (name, [dict(o) for o in self._rows.get(customer_id, [])])

    async def pay(self, args: dict[str, str], key: str) -> Outcome:
        return Outcome.succeeded({"paid": "by hand"})             # the colleague has paid before pressing the button, which says so


def _table(file: Path, *need: str) -> list[dict[str, Any]]:
    with file.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        if missing := [n for n in need if n not in (rows.fieldnames or [])]:
            raise StoreDown(f"{file.name} has no column {', '.join(missing)}")
        return [{k: v or "" for k, v in r.items() if k} for r in rows]


class HttpStore(Store):
    sends_codes = True

    def __init__(self, url: str, token: str = "", today: date | None = None, window_days: int = 30, transport: Any = None) -> None:
        super().__init__(today, window_days)
        self._web = httpx.AsyncClient(base_url=url.rstrip("/") + "/", timeout=8, transport=transport, follow_redirects=False,
                                      headers={"Authorization": f"Bearer {token}"} if token else {})

    async def _ask(self, method: str, path: str, **more: Any) -> dict[str, Any] | None:
        try:
            r = await self._web.request(method, path, **more)
            if r.status_code == 404:
                return None
            if r.status_code != 200:
                raise StoreDown(f"The shop answered with {r.status_code}")
            said = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise StoreDown(f"The shop did not answer as agreed ({type(e).__name__})") from None
        if not isinstance(said, dict):
            raise StoreDown("The shop did not answer as agreed")
        return said

    async def load(self, customer_id: str) -> tuple[str, list[dict[str, Any]]] | None:
        said = await self._ask("GET", "customers/" + quote(customer_id, safe=""))
        if said is None:
            return None
        if str(said.get("customer_id")) != customer_id or not isinstance(said.get("orders"), list):
            raise StoreDown("The shop answered about somebody else, or without orders")
        return _plain(said.get("name"), 40) or "Customer", [_order(o if isinstance(o, dict) else {}) for o in said["orders"][:200]]

    async def pay(self, args: dict[str, str], key: str) -> Outcome:
        try:
            said = await self._ask("POST", "refunds", json=args, headers={"Idempotency-Key": key}) or {"status": "failed", "reason": "unknown order"}
        except StoreDown as e:
            return Outcome(State.UNKNOWN, {"reason": str(e)})
        if said.get("status") == "succeeded":
            return Outcome.succeeded({"refund_id": _plain(said.get("refund_id"), 60)})
        if said.get("status") == "failed":
            return Outcome.failed(_plain(said.get("reason"), 120) or "the shop said no")
        return Outcome(State.UNKNOWN, {"reason": "the shop has not finished it yet"})

    async def send_code(self, order_id: str, code: str) -> str | None:
        said = await self._ask("POST", "codes", json={"order_id": order_id, "code": code})
        return str(said["customer_id"]) if said and said.get("customer_id") else None


def open_store(where: str, token: str = "", window_days: int = 30) -> Store:
    if not where:
        return Shop()
    if "://" in where:
        u = urlsplit(where)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("LIVE_SHOP has to be an https address: customers' names and orders go over this line.")
        return HttpStore(where, token, window_days=window_days)
    if not Path(where).is_dir():
        raise ValueError(f"LIVE_SHOP: there is no folder {where}")
    return FileStore(where, window_days=window_days)
