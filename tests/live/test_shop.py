"""The sample shop: whose order is it, and what may happen to it."""

from datetime import date

import pytest

from src.control.actions import PolicyRefusal
from src.live.shop import Shop

TODAY = date(2027, 1, 1)


def test_an_order_is_found_only_by_its_owner():
    shop = Shop(TODAY)
    assert shop.order_for("C4521", "a81")["item"] == "Wireless headphones"
    assert shop.order_for("C4521", "D33") is None and shop.order_for("C7788", "D33")


def test_orders_are_recognised_by_number_or_by_what_was_bought():
    shop = Shop(TODAY)
    assert shop.mentioned("C4521", "I paid for order A81.") == ["A81"]
    assert shop.mentioned("C4521", "Where are my headphones, and the lamp?") == ["A81", "B207"]
    assert shop.mentioned("C4521", "my backpack D33") == [] and shop.mentioned("C4521", "Hi there") == []


def test_dates_are_relative_so_the_sample_never_goes_stale():
    assert Shop(TODAY).order_for("C4521", "A81")["delivered_on"] == "2026-12-26"
    assert Shop(date(2027, 6, 1)).order_for("C4521", "A81")["return_window"] == "open"


def test_what_the_agent_is_told_contains_no_internal_fields():
    assert not {"customer_id", "refunded", "days_since_delivery"} & set(Shop(TODAY).order_for("C4521", "A81"))


@pytest.mark.parametrize("order,why", [("E14", "window"), ("D33", "owner"), ("B207", "not delivered"), ("Z9", "unknown")])
def test_refunds_that_the_rules_forbid(order, why, tmp_path):
    shop = Shop(TODAY)
    with pytest.raises(PolicyRefusal, match=why):
        shop.ledger(str(tmp_path / "l.db")).propose("refund", {"order_id": order, "amount": "1.00"}, "C4521", "t1")


def test_a_refund_moves_the_money_once(tmp_path):
    shop = Shop(TODAY)
    ledger = shop.ledger(str(tmp_path / "l.db"))
    a = ledger.propose("refund", {"order_id": "A81", "amount": "149.99"}, "C4521", "t1")
    ledger.execute(a.id, ledger.approve(a.id, "staff"), shop.pay_back)
    assert shop.pay_back({"order_id": "A81", "amount": "149.99"}, ledger.key(a.id)).detail == ledger.get(a.id).detail
    with pytest.raises(PolicyRefusal):
        ledger.propose("refund", {"order_id": "A81", "amount": "149.99"}, "C4521", "t2")
