"""Money moves once, for the right person, for the amount a human saw, or not at all."""

import pytest
from src.control.actions import (ActionLedger, GrantError, Outcome, PolicyRefusal, RefundPolicy, State)

ORDER = {"order_id": "A81", "customer_id": "C4521", "total": 149.99, "refunded": 0.0, "days_since_delivery": 10}


_open = []


@pytest.fixture(autouse=True)
def close_ledgers():
    yield
    while _open:
        _open.pop().close()


class Clock:
    now = 1_000.0

    def __call__(self):
        return self.now


class Bank:
    """Stands in for the payment provider. Honours idempotency keys, as real ones do."""

    def __init__(self, mode="ok"):
        self.mode, self.calls, self.done = mode, [], {}

    def refund(self, args, key):
        self.calls.append(key)
        if self.mode == "refuse":
            return Outcome.failed("card closed")
        if key not in self.done:
            self.done[key] = args["amount"]
        if self.mode == "timeout_after_paying":
            raise TimeoutError("no answer")
        return Outcome.succeeded({"refund_id": "R1"})

    def lookup(self, key):
        return Outcome.succeeded({"refund_id": "R1"}) if key in self.done else None


def make(order=None, **kw):
    orders = {"A81": dict(ORDER, **(order or {}))}
    clock = Clock()
    led = ActionLedger(":memory:", secret=b"test-secret", policy=RefundPolicy(orders.get, window_days=30), clock=clock, **kw)
    _open.append(led)
    return led, orders, clock


def propose(led, amount=149.99, customer="C4521", order="A81"):
    return led.propose("refund", {"order_id": order, "amount": amount}, customer_id=customer, turn_id="t1")


def test_normal_path_pays_once():
    led, _, _ = make()
    bank, p = Bank(), propose(led)
    token = led.approve(p.id, approver="dana")
    assert led.execute(p.id, token, bank.refund).state is State.SUCCEEDED
    assert list(bank.done.values()) == ["149.99"]


@pytest.mark.parametrize("why, kw, order", [
    ("owner", dict(customer="C1001"), {}),
    ("amount", dict(amount=5000.0), {}),
    ("amount", dict(amount=0), {}),
    ("amount", dict(amount=-5), {}),
    ("amount", dict(amount=float("nan")), {}),
    ("amount", dict(amount=100.0), {"refunded": 100.0}),
    ("window", {}, {"days_since_delivery": 31}),
    ("unknown order", dict(order="A99"), {}),
])
def test_policy_refuses_before_any_human_is_asked(why, kw, order):
    led, _, _ = make(order)
    with pytest.raises(PolicyRefusal, match=why):
        propose(led, **kw)
    assert led.pending() == []


def test_token_for_one_proposal_does_not_open_another():
    led, _, _ = make()
    a, b = propose(led, 10.0), propose(led, 20.0)
    token = led.approve(a.id, approver="dana")
    with pytest.raises(GrantError):
        led.execute(b.id, token, Bank().refund)


def test_changed_arguments_invalidate_the_approval():
    led, _, _ = make()
    p = propose(led, 10.0)
    token = led.approve(p.id, approver="dana")
    led._db.execute("UPDATE actions SET args = ? WHERE id = ?", ('{"amount":149.99,"order_id":"A81"}', p.id))
    with pytest.raises(GrantError, match="arguments"):
        led.execute(p.id, token, Bank().refund)


def test_approval_expires():
    led, _, clock = make(grant_ttl_s=300)
    p = propose(led)
    token = led.approve(p.id, approver="dana")
    clock.now += 301
    with pytest.raises(GrantError, match="expired"):
        led.execute(p.id, token, Bank().refund)


def test_approval_works_once():
    led, _, _ = make()
    bank, p = Bank(), propose(led)
    token = led.approve(p.id, approver="dana")
    led.execute(p.id, token, bank.refund)
    with pytest.raises(GrantError):
        led.execute(p.id, token, bank.refund)
    assert len(bank.calls) == 1


def test_agent_and_caller_cannot_approve():
    led, _, _ = make()
    p = propose(led)
    for who in ("agent", "system", "C4521", ""):
        with pytest.raises(GrantError, match="approver"):
            led.approve(p.id, approver=who)


def test_rule_that_became_false_after_approval_stops_the_payment():
    led, orders, _ = make()
    bank, p = Bank(), propose(led)
    token = led.approve(p.id, approver="dana")
    orders["A81"]["refunded"] = 149.99
    with pytest.raises(PolicyRefusal):
        led.execute(p.id, token, bank.refund)
    assert bank.calls == []


def test_timeout_means_unknown_and_is_never_retried_blindly():
    led, _, _ = make()
    bank, p = Bank("timeout_after_paying"), propose(led)
    token = led.approve(p.id, approver="dana")
    assert led.execute(p.id, token, bank.refund).state is State.UNKNOWN
    assert len(bank.calls) == 1


def test_unknown_is_settled_by_asking_the_provider():
    led, _, _ = make()
    bank, p = Bank("timeout_after_paying"), propose(led)
    led.execute(p.id, led.approve(p.id, approver="dana"), bank.refund)
    assert led.reconcile(p.id, bank.lookup).state is State.SUCCEEDED


def test_unknown_that_never_reached_the_provider_needs_a_new_approval():
    led, _, clock = make(settle_s=60)
    p = propose(led)

    def dead(args, key):
        raise ConnectionError("no route")
    led.execute(p.id, led.approve(p.id, approver="dana"), dead)
    clock.now += 61
    assert led.reconcile(p.id, Bank().lookup).state is State.FAILED


def test_not_found_straight_after_a_timeout_is_too_early_to_call_failed():
    led, _, clock = make(settle_s=60)
    bank, p = Bank("timeout_after_paying"), propose(led)
    led.execute(p.id, led.approve(p.id, approver="dana"), bank.refund)
    clock.now += 5
    assert led.reconcile(p.id, Bank().lookup).state is State.UNKNOWN


def test_open_refunds_cannot_add_up_to_more_than_the_order():
    led, _, _ = make()
    propose(led, 100.0)
    with pytest.raises(PolicyRefusal, match="amount"):
        propose(led, 60.0)


def test_a_second_request_for_the_same_refund_returns_the_open_one():
    led, _, _ = make()
    assert propose(led).id == propose(led).id


def test_provider_refusal_is_reported_as_failed_with_the_reason():
    led, _, _ = make()
    p = propose(led)
    r = led.execute(p.id, led.approve(p.id, approver="dana"), Bank("refuse").refund)
    assert (r.state, r.detail["reason"]) == (State.FAILED, "card closed")


def test_rejection_closes_the_proposal():
    led, _, _ = make()
    p = propose(led)
    led.reject(p.id, approver="dana", reason="not ours")
    assert led.get(p.id).state is State.REFUSED
    with pytest.raises(GrantError):
        led.approve(p.id, approver="dana")


def test_history_shows_every_step_and_detects_tampering():
    led, _, _ = make()
    p = propose(led)
    led.execute(p.id, led.approve(p.id, approver="dana"), Bank().refund)
    assert [h["event"] for h in led.history(p.id)] == ["proposed", "approved", "executing", "succeeded"]
    assert led.verify_history() is True
    led._db.execute("UPDATE history SET actor = 'mallory' WHERE event = 'approved'")
    assert led.verify_history() is False


def test_floats_are_stored_as_exact_cents():
    led, _, _ = make({"total": 0.3})
    p = led.propose("refund", {"order_id": "A81", "amount": 0.1 + 0.2}, customer_id="C4521", turn_id="t")
    assert p.args["amount"] == "0.30"


def test_a_crash_during_execution_is_found_on_restart(tmp_path):
    path = str(tmp_path / "l.sqlite3")
    orders = {"A81": dict(ORDER)}
    policy = RefundPolicy(orders.get, window_days=30)
    led = ActionLedger(path, secret=b"s", policy=policy)
    p = propose(led)
    token = led.approve(p.id, approver="dana")

    class PowerCut(BaseException):
        pass

    def dies(args, key):
        raise PowerCut
    with pytest.raises(PowerCut):
        led.execute(p.id, token, dies)
    led.close()
    again = ActionLedger(path, secret=b"s", policy=policy)
    _open.append(again)
    assert [a.id for a in again.recover()] == [p.id]
    assert again.get(p.id).state is State.UNKNOWN
