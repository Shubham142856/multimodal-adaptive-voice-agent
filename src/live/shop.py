"""A sample shop, so the whole call can be tried without a database.

Replace this file to connect a real shop. The rest only needs ``order_for`` (what
may this caller know?), ``ledger`` (which refunds are allowed?) and ``pay_back``.

Delivery dates are counted from today, so the samples never fall out of the
refund window by themselves.
"""

from __future__ import annotations

import re
import secrets
from datetime import date, timedelta
from typing import Any

from src.control.actions import ActionLedger, Outcome, PolicyRefusal, RefundPolicy

CUSTOMERS = {"C4521": "Priya", "C7788": "Daniel"}
WINDOW_DAYS = 30

# delivered: days ago; a negative number is a delivery still to come
_ORDERS = (
    dict(order_id="A81", customer_id="C4521", item="Wireless headphones", total=149.99, delivered=6, flag="unpaid",
         note="Headphones. Your payment went through, but the order says unpaid."),
    dict(order_id="B207", customer_id="C4521", item="Desk lamp", total=39.50, delivered=-2, flag="paid",
         note="Desk lamp. On its way to you."),
    dict(order_id="E14", customer_id="C4521", item="Kettle", total=54.00, delivered=58, flag="paid",
         note="Kettle. Delivered too long ago for a refund."),
    dict(order_id="D33", customer_id="C7788", item="Backpack", total=82.00, delivered=3, flag="paid", note="Somebody else's order."),
)


class Shop:
    def __init__(self, today: date | None = None) -> None:
        self._fixed = today
        self._orders = {o["order_id"]: dict(o) for o in _ORDERS}
        self._refunded = {k: 0.0 for k in self._orders}
        self._paid_back: dict[str, Outcome] = {}

    @property
    def today(self) -> date:
        return self._fixed or date.today()

    def orders_of(self, customer_id: str) -> list[dict[str, Any]]:
        return [{k: o[k] for k in ("order_id", "item", "note")} for o in self._orders.values() if o["customer_id"] == customer_id]

    def mentioned(self, customer_id: str, text: str) -> list[str]:
        """The caller's own orders that these words name, by number or by what was bought."""
        words = set(re.findall(r"[a-z0-9]+", text.lower()))
        return [o["order_id"] for o in self._orders.values() if o["customer_id"] == customer_id
                and {o["order_id"].lower(), o["item"].split()[-1].lower()} & words]

    def order_for(self, customer_id: str, order_id: str) -> dict[str, Any] | None:
        """What this caller may hear. Somebody else's order is "not found", so its existence is not revealed either."""
        o = self._orders.get(order_id.strip().upper())
        if o is None or o["customer_id"] != customer_id:
            return None
        day = (self.today - timedelta(days=o["delivered"])).isoformat()
        arrived = o["delivered"] >= 0
        return {"order_id": o["order_id"], "item": o["item"], "total": o["total"], "currency": "USD", "payment": "captured",
                "order_payment_flag": o["flag"], "status": "delivered" if arrived else "in_transit",
                ("delivered_on" if arrived else "arrives_on"): day,
                **({"return_window": "open" if o["delivered"] <= WINDOW_DAYS else "closed", "return_window_days": WINDOW_DAYS}
                   if arrived else {})}

    def _for_policy(self, order_id: str) -> dict[str, Any] | None:
        o = self._orders.get(order_id)
        return o and {**o, "refunded": self._refunded[order_id], "days_since_delivery": o["delivered"]}

    def ledger(self, path: str) -> ActionLedger:
        return ActionLedger(path, secret=secrets.token_bytes(32), policy=_Rules(self._for_policy, WINDOW_DAYS))

    def pay_back(self, args: dict[str, str], key: str) -> Outcome:
        """Stands in for the payment provider. The same key always gets the same answer, as with a real one."""
        if key not in self._paid_back:
            self._refunded[args["order_id"]] += float(args["amount"])
            self._paid_back[key] = Outcome.succeeded({"refund_id": "R" + secrets.token_hex(4)})
        return self._paid_back[key]


class _Rules(RefundPolicy):
    def check(self, kind: str, args: dict[str, str], customer_id: str, reserved: Any) -> None:
        order = self._get(args["order_id"])
        if order and order["customer_id"] == customer_id and order["days_since_delivery"] < 0:
            raise PolicyRefusal("not delivered yet")
        super().check(kind, args, customer_id, reserved)
