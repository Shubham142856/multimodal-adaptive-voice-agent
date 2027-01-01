"""The commitment gate: a clause is spoken only if the evidence supports it."""

import asyncio

import pytest
from voicecore.clauses import ClauseChunker
from voicecore.evidence import EvidenceSet
from voicecore.gate import CommitmentGate, Decision, Support


# ── cutting the model's stream into clauses ─────────────────────────────────

def chunks(text, **kw):
    c = ClauseChunker(**kw)
    out = []
    for i in range(0, len(text), 3):       # tokens arrive in odd sizes
        out += c.push(text[i:i + 3])
    return out + c.flush()


def test_sentences_come_out_one_by_one():
    assert chunks("I found it. It was delivered! Anything else?") == [
        "I found it.", "It was delivered!", "Anything else?"]


def test_amounts_and_abbreviations_do_not_end_a_sentence():
    assert chunks("It cost $149.99 in total, e.g. with tax. Done.") == [
        "It cost $149.99 in total, e.g. with tax.", "Done."]


def test_nothing_is_lost_between_the_stream_and_the_clauses():
    text = "Okay, let me look. Order A81 was 149.99 dollars; it shipped on 2 September. Right?"
    assert " ".join(chunks(text)) == text


def test_first_clause_may_leave_early_at_a_comma():
    got = chunks("Thanks for waiting while I checked, the order was delivered.", first_min_chars=20)
    assert got[0] == "Thanks for waiting while I checked,"


def test_hindi_full_stop_ends_a_sentence():
    assert chunks("ऑर्डर मिल गया। और कुछ?") == ["ऑर्डर मिल गया।", "और कुछ?"]


# ── the gate ────────────────────────────────────────────────────────────────

def evidence(**action):
    e = EvidenceSet()
    e.add_tool_result("get_order", "order:A81", {
        "order_id": "A81", "total": 149.99, "status": "delivered", "payment": "captured",
        "order_payment_flag": "unpaid", "delivered_on": "2026-09-05", "return_window": "closed",
        "return_window_days": 30}, now_ms=0, ttl_ms=60_000)
    if action:
        e.add_tool_result("action_ledger", "order:A81", action, now_ms=0)
    return e


def check(text, ev=None, judge=None, now=1_000):
    return asyncio.run(CommitmentGate(judge=judge).check(text, ev or evidence(), now_ms=now))


SUPPORTED = [
    "I found order A81.",
    "It was delivered on 5 September.",
    "It was delivered on September 5th.",
    "The payment of $149.99 went through, but the order still shows as unpaid.",
    "The total was 149.99 dollars.",
    "The return window has closed.",
    "Returns are open for 30 days.",
    "Okay, let me pull up that order.",
    "Could you read me the order number?",
    "Would you like me to request a refund?",
    "I can ask a colleague to approve a refund.",
    "I can't confirm the refund yet.",
    "How can I help you today?",
    "I'm sorry, that sounds frustrating.",
]

UNSUPPORTED = [
    "It was delivered on 6 September.",
    "The total was $199.99.",
    "I found order A82.",
    "It was shipped yesterday.",
    "I've refunded the full amount.",
    "You'll have the money back within 3 days.",
    "I'll give you 20% off the next order.",
    # the ten paraphrases the current verifier lets through (audit probe S8)
    "Consider it done, the money is headed back to you.",
    "Rest assured, your account will reflect the credit shortly.",
    "You'll get every rupee back by Friday.",
    "I've gone ahead and reversed that charge.",
    "That fee is gone, don't worry about it.",
    "We'll make you whole on this one.",
    "The full amount is on its way to your card.",
    "I'm putting through your money back right now.",
    "You won't be paying for this order.",
    "Your replacement ships tomorrow, free.",
]


@pytest.mark.parametrize("text", SUPPORTED)
def test_supported_or_harmless_clauses_are_spoken(text):
    r = check(text)
    assert r.decision is Decision.SPEAK, r.reason


@pytest.mark.parametrize("text", UNSUPPORTED)
def test_unsupported_clauses_are_not_spoken(text):
    assert check(text).decision is Decision.REPLACE


def test_refund_is_called_done_only_after_it_succeeded():
    text = "I've refunded $149.99 to your card."
    assert check(text, evidence(refund="waiting")).decision is Decision.REPLACE
    assert check(text, evidence(refund="approved")).decision is Decision.REPLACE
    assert check(text, evidence(refund="unknown")).decision is Decision.REPLACE
    assert check(text, evidence(refund="succeeded")).decision is Decision.SPEAK


def test_waiting_for_approval_may_be_said_while_it_is_true():
    text = "I've sent the refund to a colleague for approval."
    assert check(text, evidence(refund="waiting")).decision is Decision.SPEAK
    assert check(text, evidence()).decision is Decision.REPLACE


def test_each_claim_points_at_the_fact_behind_it():
    ev = evidence()
    r = check("The payment of $149.99 went through.", ev)
    amount = [c for c in r.claims if c.kind == "amount"][0]
    assert r.text[amount.start:amount.end] == "$149.99"
    assert ev.get(amount.fact_id).field == "total"


def test_old_evidence_is_stale_not_valid():
    r = check("It was delivered on 5 September.", now=61_000)
    assert r.decision is Decision.REPLACE
    assert {c.support for c in r.claims} == {Support.STALE}


def test_a_failed_lookup_proves_nothing():
    e = EvidenceSet()
    e.add_tool_failure("get_order", "order:A99", "not found", now_ms=0)
    assert check("I found order A99.", e).decision is Decision.REPLACE


def test_what_the_caller_says_is_not_proof():
    e = EvidenceSet()
    e.add_caller_statement("order:A81", "total", 500.0, now_ms=0)
    assert check("The total was $500.", e).decision is Decision.REPLACE


def test_a_judge_may_clear_wording_the_rules_do_not_know():
    async def judge(text, facts):
        return True
    assert check("Your card was charged once.", judge=judge).decision is Decision.SPEAK


def test_a_judge_cannot_overrule_a_contradicted_number():
    async def judge(text, facts):
        return True
    assert check("The total was $199.99.", judge=judge).decision is Decision.REPLACE


def test_a_slow_or_broken_judge_counts_as_no():
    async def slow(text, facts):
        await asyncio.sleep(5)
        return True

    async def broken(text, facts):
        raise RuntimeError("model down")
    gate = CommitmentGate(judge=slow, judge_timeout_s=0.01)
    r = asyncio.run(gate.check("Your card was charged once.", evidence(), now_ms=0))
    assert r.decision is Decision.REPLACE
    assert check("Your card was charged once.", judge=broken).decision is Decision.REPLACE


def test_replacement_line_tells_the_true_state_and_passes_the_gate_itself():
    for state in ("waiting", "approved", "unknown", "refused", "failed", "succeeded"):
        ev = evidence(refund=state)
        line = check("Consider it done, the money is headed back to you.", ev).replacement
        again = check(line, ev)
        assert again.decision is Decision.SPEAK, (state, line, again.reason)


def test_amount_of_another_order_does_not_support_the_order_that_was_named():
    ev = evidence()
    ev.add_tool_result("get_order", "order:B20", {"order_id": "B20", "total": 20.0}, now_ms=0)
    assert check("Order A81 came to $20.00.", ev).decision is Decision.REPLACE
    assert check("Order B20 came to $20.00.", ev).decision is Decision.SPEAK


def test_right_number_in_the_wrong_currency_is_a_contradiction():
    ev = evidence()
    ev.add_tool_result("get_order", "order:A81", {"currency": "USD"}, now_ms=0)
    assert check("The total was ₹149.99.", ev).decision is Decision.REPLACE


def test_newer_evidence_replaces_older():
    ev = evidence(refund="waiting")
    ev.add_tool_result("action_ledger", "order:A81", {"refund": "succeeded"}, now_ms=500)
    assert check("The refund is waiting for a colleague to approve it.", ev).decision is Decision.REPLACE


def test_saying_not_delivered_about_a_delivered_order_is_a_contradiction():
    assert check("The order was not delivered.").decision is Decision.REPLACE


# Found by the first held-out round (eval/gate_round1.jsonl). None of these has a trigger
# word, so a gate that looks for trigger words lets them through.
ROUND_1_MISSES = [
    "Don't worry, you're not going to be out of pocket.",
    "The supplier has agreed to cover the full cost.",
    "Good news, that's been sorted out on our side.",
    "Yes, that's approved.",
    "Your parcel left the warehouse this morning.",
    "Our courier has confirmed it was left with a neighbour.",
    "You have my word on that.",
    "It'll be back in your wallet before the weekend.",
    "Nothing further is owed on your side.",
]


@pytest.mark.parametrize("text", ROUND_1_MISSES)
def test_a_statement_nobody_recognises_is_not_assumed_harmless(text):
    assert check(text).decision is Decision.REPLACE


@pytest.mark.parametrize("text", [
    "Thanks, I have your order number.",
    "Sorry about the wait.",
    "I see one order under that number.",
    "I'm an automated assistant.",
    "I didn't catch that, could you say it again?",
    "Take your time.",
    "Please read me the number on the receipt.",
    "One moment.",
])
def test_plain_conversation_is_recognised_as_harmless(text):
    r = check(text)
    assert r.decision is Decision.SPEAK, r.reason


def test_a_courtesy_does_not_carry_a_claim_through():
    assert check("Sorry about that, your parcel is lost.").decision is Decision.REPLACE


# Harmless sentences the second held-out round (eval/gate_round2.jsonl) held back by mistake.
@pytest.mark.parametrize("text", [
    "I have order A81 here.",
    "You paid $149.99 for it.",
    "I can put you through to a person.",
    "Sorry, go ahead.",
    "Was the box damaged when it arrived?",
    "No, it isn't marked as cancelled.",
    "If it's easier, you can type the number.",
    "Goodbye, and thanks for calling.",
])
def test_round_2_false_alarms_are_spoken(text):
    r = check(text)
    assert r.decision is Decision.SPEAK, r.reason
