"""The smallest shop service that Mava can talk to: four answers, here from the two tables next to this file.

    SHOP_TOKEN=... uvicorn examples.shop.service:app --port 8200
    LIVE_SHOP=http://127.0.0.1:8200 LIVE_SHOP_TOKEN=... LIVE_LINK_KEY=... python -m src.live

In your shop, read from your own database, call your payment provider with the key, and send the code by email or SMS.
"""

import csv
import hmac
import os
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, Header, HTTPException

HERE = Path(__file__).parent
TOKEN = os.environ.get("SHOP_TOKEN", "")


def signed_in(authorization: str = Header("")) -> None:
    if not TOKEN or not hmac.compare_digest(authorization.encode(), f"Bearer {TOKEN}".encode()):
        raise HTTPException(401)


app = FastAPI(dependencies=[Depends(signed_in)])
names = {r["customer_id"]: r["name"] for r in csv.DictReader((HERE / "customers.csv").open(encoding="utf-8"))}
orders = {r["order_id"]: {**r, "refunded": float(r["refunded"] or 0)} for r in csv.DictReader((HERE / "orders.csv").open(encoding="utf-8"))}
answered: dict[str, dict[str, Any]] = {}             # in a real shop: a table, so that a restart does not forget it


@app.get("/customers/{id}")
def customer(id: str) -> dict[str, Any]:
    if id not in names:
        raise HTTPException(404)
    return {"customer_id": id, "name": names[id], "orders": [o for o in orders.values() if o["customer_id"] == id]}


@app.post("/refunds")
def refund(wish: dict[str, str] = Body(), idempotency_key: str = Header()) -> dict[str, Any]:
    """Mava asks again with the same key when it got no answer. The same key always gets the same answer and never pays twice."""
    if idempotency_key not in answered:
        order, amount = orders.get(wish["order_id"]), float(wish["amount"])
        if order is None or not 0 < amount <= float(order["total"]) - order["refunded"]:
            answered[idempotency_key] = {"status": "failed", "reason": "more than what was paid"}
        else:
            order["refunded"] += amount                     # here: your payment provider, with idempotency_key as its key
            answered[idempotency_key] = {"status": "succeeded", "refund_id": f"refund-{len(answered) + 1}"}
    return answered[idempotency_key]


@app.post("/codes")
def code(wish: dict[str, str] = Body()) -> dict[str, str]:
    if (order := orders.get(wish["order_id"])) is None:
        raise HTTPException(404)
    print(f"To customer {order['customer_id']}: your code is {wish['code']}. Only read it to somebody you called yourself.")
    return {"customer_id": order["customer_id"]}
