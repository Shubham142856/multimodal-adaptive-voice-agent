"""The two rules that keep a voice agent honest, small enough to read in one go.

    python claims_and_actions.py        runs the checks at the bottom

Speech: a sentence is spoken only if it is known to be harmless or a fresh tool result proves it.
Money:  an action runs once, after a person approved these exact arguments, and silence from the
        provider means "unknown", never "failed".
"""

from __future__ import annotations

import hashlib
import json
import re

HARMLESS = re.compile(r"(hi|hello|thank you|goodbye|okay|one moment)( please)?[.!]?"
                      r"|(could you|can you|would you|do you|is it|which|what)\b[^,;.]*\?", re.I)   # whole sentence only
VALUE = re.compile(r"\$\d+(?:\.\d\d)?|\b[A-Z]\d{1,6}\b")
STATE = {"refunded": r"\brefund(?:ed| has gone through)\b", "delivered": r"\bdelivered\b"}
SAY = {  # written by people, chosen by the recorded state
    "none": "I can't confirm that yet.",
    "proposed": "The refund is waiting for a colleague to approve it.",
    "unknown": "I'm checking whether the refund went through.",
    "succeeded": "The refund has gone through.",
    "failed": "The refund didn't go through.",
}


def speak(draft: str, facts: dict[str, str], refund_state: str = "none") -> str:
    """Return the draft if it is allowed, otherwise a line that is true by construction."""
    if HARMLESS.fullmatch(draft) and not VALUE.search(draft):
        return draft
    claimed = {name for name, pattern in STATE.items() if re.search(pattern, draft, re.I)}
    values_ok = all(v in facts.values() for v in VALUE.findall(draft))
    states_ok = all(facts.get(name) == "yes" for name in claimed)
    understood = bool(claimed or VALUE.search(draft))
    return draft if understood and values_ok and states_ok else SAY[refund_state]


class Refunds:
    """Keep this in a database in real use; the transitions are the point."""

    def __init__(self, allowed) -> None:
        self.allowed, self.rows = allowed, {}

    def propose(self, customer: str, order: str, amount: str) -> str:
        args = {"customer": customer, "order": order, "amount": amount}
        if not self.allowed(**args):
            raise PermissionError("policy says no")         # before a person is asked
        key = hashlib.sha256(json.dumps([args, len(self.rows)], sort_keys=True).encode()).hexdigest()[:16]
        self.rows[key] = {"args": args, "state": "proposed"}
        return key

    def approve_and_run(self, key: str, seen: dict[str, str], pay) -> str:
        row = self.rows[key]
        if row["state"] != "proposed":
            raise PermissionError(f"already {row['state']}")  # one approval, one run
        if seen != row["args"] or not self.allowed(**row["args"]):
            raise PermissionError("not what was approved, or no longer allowed")
        row["state"] = "unknown"                             # written before the money moves
        try:
            row["state"] = "succeeded" if pay(idempotency_key=key, **row["args"]) else "failed"
        except TimeoutError:
            pass                                             # still unknown: settle() decides, nobody retries
        return row["state"]

    def settle(self, key: str, provider_has: bool | None) -> str:
        """Ask the provider about the key. None means it could not tell us, so nothing changes."""
        row = self.rows[key]
        if row["state"] == "unknown" and provider_has is not None:
            row["state"] = "succeeded" if provider_has else "failed"
        return row["state"]


if __name__ == "__main__":
    facts = {"order": "A81", "paid": "$149.99"}
    assert speak("Could you read me the order number?", facts) == "Could you read me the order number?"
    assert speak("The payment for A81 was $149.99.", facts) == "The payment for A81 was $149.99."
    assert speak("The payment for A81 was $139.99.", facts) == SAY["none"]
    assert speak("I've refunded $149.99.", facts, "proposed") == SAY["proposed"]
    for sly in ("We'll make you whole on this one.", "Okay, I've refunded it.", "I've refunded it, is that okay?",
                "You'll have the money tomorrow, anything else?"):
        assert speak(sly, facts) == SAY["none"], sly                            # not recognised, not proven, not spoken
    assert speak("Thank you.", facts) == "Thank you."

    calls: list[str] = []
    ledger = Refunds(lambda customer, order, amount: customer == "C1" and float(amount) <= 149.99)

    def slow_provider(idempotency_key: str, **_: str) -> bool:
        calls.append(idempotency_key)
        raise TimeoutError

    def refused(f, *a) -> bool:
        try:
            f(*a)
        except PermissionError:
            return True
        return False

    assert refused(ledger.propose, "C2", "A81", "149.99") and refused(ledger.propose, "C1", "A81", "5000")
    k = ledger.propose("C1", "A81", "149.99")
    assert refused(ledger.approve_and_run, k, {"customer": "C1", "order": "A81", "amount": "1.00"}, slow_provider)
    shown = {"customer": "C1", "order": "A81", "amount": "149.99"}
    assert ledger.approve_and_run(k, shown, slow_provider) == "unknown"
    assert refused(ledger.approve_and_run, k, shown, slow_provider) and calls == [k]   # paid at most once
    assert ledger.settle(k, None) == "unknown" and ledger.settle(k, True) == "succeeded"
    print("all checks passed")
