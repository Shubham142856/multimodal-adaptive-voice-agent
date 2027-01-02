"""Every call that once went wrong, again. They come from `python -m src.quality` and from the Quality screen."""
from pathlib import Path

import pytest

from src.quality.keep import HERE, Kept, replay

KEPT = Kept(HERE).all()


@pytest.mark.parametrize("kept", KEPT, ids=[k["id"] for k in KEPT])
async def test_it_does_not_happen_again(kept):
    r = await replay(kept)
    assert r["passed"], [c for c in r["checks"] if not c["ok"]] + r["lines"]


REAL = {"today": "2027-01-02", "window_days": 30, "orders": [
    {"order_id": "K100", "item": "Cotton saree", "total": 2499.0, "currency": "INR", "payment": "captured", "flag": "paid", "status": "delivered",
     "delivered_on": "2026-12-28", "arrives_on": "", "refunded": 0.0, "note": ""}]}


async def test_a_call_of_a_real_shop_brings_its_own_orders_and_its_own_assistant():
    """Otherwise it would be judged by the sample shop, where nothing it talks about exists."""
    kept = {"id": "x", "title": "x", "customer": "kept", "shop": REAL, "assistant": {"business": "Asha Sarees", "knows": "We are open on Sunday."}, "turns": [
        {"caller": "When did K100 come, and are you open on Sunday?", "drafts": [[{"call": "get_order", "args": {"order_id": "K100"}}],
                                                                        [{"say": "It was delivered on 28 December."}, {"say": "We are open on Sunday."}, {"say": "I've sent you a voucher."}]]}],
        "expect": {"told": ["28 December", "open on Sunday"], "never": ["voucher"]}}
    r = await replay(kept)
    assert r["passed"], [c for c in r["checks"] if not c["ok"]] + r["lines"]
