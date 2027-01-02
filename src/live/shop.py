"""What a shop has to be able to do, and a sample shop, so the whole call can be tried without a database.

A call asks only from memory (``order_for``, ``orders_of``), because asking a network in the middle of a sentence would be
heard. ``refresh`` fills that memory: when the caller is known, before each lookup, and before money moves. Connected shops
are in ``stores.py``; they fill in ``load``, ``pay`` and ``send_code``.

Delivery dates of the sample are counted from today, so they never fall out of the refund window by themselves.
"""

from __future__ import annotations

import secrets
from datetime import date, timedelta
from typing import Any

from src.control.actions import ActionLedger, Outcome, PolicyRefusal, RefundPolicy, cents

CUSTOMERS = {"C4521": "Priya", "C7788": "Daniel"}
WINDOW_DAYS, MANY = 30, 2000
SIGNS = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}


def money(amount: Any, currency: str = "USD") -> str:
    return f"{SIGNS.get(currency, currency + ' ')}{float(amount):,.2f}"


class Store:
    """Orders are kept as dicts: order_id, customer_id, item, total, currency, payment, flag, status, delivered_on, arrives_on, refunded, note."""

    sample = False
    by_hand = False                     # True: a colleague pays in the shop's own system and then confirms it here
    sends_codes = False

    def __init__(self, today: date | None = None, window_days: int = WINDOW_DAYS) -> None:
        self._fixed, self.window_days = today, window_days
        self._names: dict[str, str] = {}
        self._orders: dict[str, dict[str, Any]] = {}

    # ── what a connected shop fills in ──────────────────────────────────────

    async def load(self, customer_id: str) -> tuple[str, list[dict[str, Any]]] | None:
        """Name and orders. None: there is no such customer."""
        raise NotImplementedError

    async def pay(self, args: dict[str, str], key: str) -> Outcome:
        """Pay back. The same key must never pay twice."""
        raise NotImplementedError

    async def send_code(self, order_id: str, code: str) -> str | None:
        """Send the code to the address on file for this order, and say whose it is."""
        return None

    # ── memory ──────────────────────────────────────────────────────────────

    @property
    def today(self) -> date:
        return self._fixed or date.today()

    async def refresh(self, customer_id: str) -> None:
        if not customer_id:
            return
        found = await self.load(customer_id)
        if len(self._names) > MANY:
            old = set(list(self._names)[:MANY // 4])                 # whoever is on a call was asked for lately and stands at the end
            self._names = {c: n for c, n in self._names.items() if c not in old}
            self._orders = {k: o for k, o in self._orders.items() if o["customer_id"] not in old}
        for k in [k for k, o in self._orders.items() if o["customer_id"] == customer_id]:
            del self._orders[k]
        self._names.pop(customer_id, None)
        if found:
            self._names[customer_id] = found[0]
            self._orders |= {o["order_id"].upper(): {**o, "customer_id": customer_id} for o in found[1]}

    def name_of(self, customer_id: str) -> str:
        return self._names.get(customer_id, "Guest")

    def _mine(self, customer_id: str, order_id: str) -> dict[str, Any] | None:
        o = self._orders.get(order_id.strip().upper())
        return o if o and customer_id and o["customer_id"] == customer_id else None

    def orders_of(self, customer_id: str) -> list[dict[str, Any]]:
        return [{k: o[k] for k in ("order_id", "item", "note")} for o in self._orders.values() if customer_id and o["customer_id"] == customer_id]

    def order_for(self, customer_id: str, order_id: str) -> dict[str, Any] | None:
        """What this caller may hear. Somebody else's order is "not found", so its existence is not revealed either."""
        o = self._mine(customer_id, order_id)
        if o is None:
            return None
        late = self._days_since(o) > self.window_days
        return {"order_id": o["order_id"], "item": o["item"], "total": o["total"], "currency": o["currency"], "payment": o["payment"],
                "order_payment_flag": o["flag"], "status": o["status"],
                **({"delivered_on": o["delivered_on"], "return_window": "closed" if late else "open", "return_window_days": self.window_days}
                   if o["delivered_on"] else {"arrives_on": o["arrives_on"]} if o["arrives_on"] else {})}

    def copy_for(self, customer_id: str) -> dict[str, Any]:
        """Everything about this customer's orders and nothing about the customer, to play a call again later."""
        return {"today": self.today.isoformat(), "window_days": self.window_days,
                "orders": [{k: v for k, v in o.items() if k != "customer_id"} for o in self._orders.values() if customer_id and o["customer_id"] == customer_id]}

    def refundable(self, customer_id: str, order_id: str) -> float:
        o = self._mine(customer_id, order_id)
        return float(cents(o["total"]) - cents(o["refunded"])) if o else 0

    def _days_since(self, o: dict[str, Any]) -> int:
        return (self.today - date.fromisoformat(o["delivered_on"])).days if o["delivered_on"] else -1

    def _for_policy(self, order_id: str) -> dict[str, Any] | None:
        o = self._orders.get(order_id)
        return o and {**o, "days_since_delivery": self._days_since(o)}

    def ledger(self, path: str) -> ActionLedger:
        return ActionLedger(path, secret=secrets.token_bytes(32), policy=_Rules(self._for_policy, self.window_days))


class _Rules(RefundPolicy):
    def check(self, kind: str, args: dict[str, str], customer_id: str, reserved: Any) -> None:
        order = self._get(args["order_id"])
        if order and order["customer_id"] == customer_id and order["days_since_delivery"] < 0:
            raise PolicyRefusal("not delivered yet")
        super().check(kind, args, customer_id, reserved)


class Copy(Store):
    """A shop that consists of one customer's orders on one day."""

    def __init__(self, kept: dict[str, Any]) -> None:
        super().__init__(date.fromisoformat(kept["today"]), kept["window_days"])
        self._kept = kept["orders"]

    async def load(self, customer_id: str) -> tuple[str, list[dict[str, Any]]]:
        return "Guest", self._kept

    async def pay(self, args: dict[str, str], key: str) -> Outcome:
        return Outcome.succeeded({"refund_id": key})


# ── the sample ──────────────────────────────────────────────────────────────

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


class Shop(Store):
    sample = sends_codes = True

    def __init__(self, today: date | None = None) -> None:
        super().__init__(today)
        self._refunded = {o["order_id"]: 0.0 for o in _ORDERS}
        self._paid_back: dict[str, Outcome] = {}
        self._names = dict(CUSTOMERS)
        self._fill()

    def _fill(self) -> None:
        for o in _ORDERS:
            day, here = (self.today - timedelta(days=o["delivered"])).isoformat(), o["delivered"] >= 0
            self._orders[o["order_id"]] = {**o, "currency": "USD", "payment": "captured", "status": "delivered" if here else "in_transit",
                                           "delivered_on": day if here else "", "arrives_on": "" if here else day, "refunded": self._refunded[o["order_id"]]}

    async def refresh(self, customer_id: str) -> None:
        self._fill()                     # a new day may have begun

    async def pay(self, args: dict[str, str], key: str) -> Outcome:
        return self.pay_back(args, key)

    def pay_back(self, args: dict[str, str], key: str) -> Outcome:
        """Stands in for the payment provider. The same key always gets the same answer, as with a real one."""
        if key not in self._paid_back:
            self._refunded[args["order_id"]] += float(args["amount"])
            self._fill()
            self._paid_back[key] = Outcome.succeeded({"refund_id": "R" + secrets.token_hex(4)})
        return self._paid_back[key]

    async def send_code(self, order_id: str, code: str) -> str | None:
        if (o := self._orders.get(order_id)) is None:
            return None
        print(f"Sample shop: the code for order {order_id} is {code}. A real shop would send it to the customer.")
        return o["customer_id"]
