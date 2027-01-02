"""Actions that move money: propose, approve, execute once, settle what is unclear.

The path of one refund:

    proposed -> approved -> executing -> succeeded | failed | unknown
         \\-> refused            (unknown is settled by reconcile, never by retrying)

What each step protects against:

* Policy runs first and again just before execution, so nobody is asked to
  approve something forbidden, and an approval cannot outlive the facts.
* The approval token is bound to the exact arguments the human saw. Change one
  cent and it no longer fits. It expires and it works once.
* A timeout is not a failure. The money may have moved, so the state is
  ``unknown`` until the provider has been asked about that idempotency key.
* Every step is appended to a hash-linked history. That makes editing visible;
  keep a copy of the last hash elsewhere if the database owner is a threat too.

``approver`` must come from your authenticated staff session. This module checks
that it is not the agent or the customer; it cannot check who is typing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from typing import Any, Callable, Protocol


class State(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    EXECUTING = "executing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"
    REFUSED = "refused"


_OPEN = (State.PROPOSED, State.APPROVED, State.EXECUTING, State.UNKNOWN)
_NOT_STAFF = {"", "agent", "assistant", "system", "caller", "customer"}


class PolicyRefusal(Exception):
    """Refused by the rules. ``facts``: what may be told to the caller about the reason."""

    def __init__(self, why: str, **facts: Any) -> None:
        super().__init__(why)
        self.facts = facts


class GrantError(Exception):
    """The approval does not cover this execution."""


@dataclass(frozen=True)
class Outcome:
    state: State
    detail: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def succeeded(cls, detail: dict[str, Any]) -> "Outcome":
        return cls(State.SUCCEEDED, detail)

    @classmethod
    def failed(cls, reason: str) -> "Outcome":
        return cls(State.FAILED, {"reason": reason})


@dataclass(frozen=True)
class Action:
    id: str
    kind: str
    args: dict[str, str]
    customer_id: str
    turn_id: str
    state: State
    approver: str | None
    changed_at: float
    detail: dict[str, Any]


class Policy(Protocol):
    def check(self, kind: str, args: dict[str, str], customer_id: str, reserved: Decimal) -> None: ...


Execute = Callable[[dict[str, str], str], Outcome]           # (args, idempotency key)
Lookup = Callable[[str], "Outcome | None"]                   # None: the provider never saw that key


def cents(value: Any) -> Decimal:
    try:
        d = Decimal(str(value))
        if not d.is_finite():
            raise InvalidOperation
        return d.quantize(Decimal("0.01"), ROUND_HALF_UP)
    except InvalidOperation:
        raise PolicyRefusal(f"amount is not a number: {value!r}") from None


class RefundPolicy:
    """Ownership, amount, time window. Reads the order fresh on every call."""

    def __init__(self, get_order: Callable[[str], dict[str, Any] | None], window_days: int) -> None:
        self._get, self._window = get_order, window_days

    def check(self, kind: str, args: dict[str, str], customer_id: str, reserved: Decimal) -> None:
        order = self._get(args["order_id"])
        if order is None:
            raise PolicyRefusal("unknown order")
        if order["customer_id"] != customer_id:
            raise PolicyRefusal("owner: this order belongs to someone else")
        left = cents(order["total"]) - cents(order["refunded"]) - reserved
        if not Decimal(0) < Decimal(args["amount"]) <= left:
            raise PolicyRefusal(f"amount: {args['amount']} is outside 0.01 to {left}")
        if order["days_since_delivery"] > self._window:
            raise PolicyRefusal(f"window: more than {self._window} days since delivery", return_window="closed", return_window_days=self._window)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS actions(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, args TEXT NOT NULL, customer_id TEXT NOT NULL, turn_id TEXT NOT NULL,
  state TEXT NOT NULL, approver TEXT, grant_hash TEXT, expires_at REAL, changed_at REAL NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS history(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, action_id TEXT NOT NULL, event TEXT NOT NULL, actor TEXT NOT NULL,
  at REAL NOT NULL, data TEXT NOT NULL, hash TEXT NOT NULL);
"""


class ActionLedger:
    def __init__(self, path: str, secret: bytes, policy: Policy, clock: Callable[[], float] = time.time,
                 grant_ttl_s: float = 600, settle_s: float = 60) -> None:
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self._secret, self._policy, self._clock = secret, policy, clock
        self._ttl, self._settle = grant_ttl_s, settle_s

    def close(self) -> None:
        self._db.close()

    # ── propose ─────────────────────────────────────────────────────────────

    def propose(self, kind: str, args: dict[str, Any], customer_id: str, turn_id: str) -> Action:
        clean = {k: str(cents(v)) if k == "amount" else str(v) for k, v in args.items()}
        packed = _pack(clean)
        with self._tx():
            same = self._db.execute(
                f"SELECT id FROM actions WHERE kind=? AND args=? AND customer_id=? AND state IN ({_marks(_OPEN)})",
                (kind, packed, customer_id, *_OPEN)).fetchone()
            if same:
                return self.get(same["id"])
            self._policy.check(kind, clean, customer_id, self._reserved(kind, clean))
            aid = "act_" + secrets.token_hex(6)
            self._db.execute("INSERT INTO actions(id,kind,args,customer_id,turn_id,state,changed_at) VALUES(?,?,?,?,?,?,?)",
                             (aid, kind, packed, customer_id, turn_id, State.PROPOSED, self._clock()))
            self._log(aid, "proposed", "agent", clean)
        return self.get(aid)

    def pending(self, state: State = State.PROPOSED) -> list[Action]:
        rows = self._db.execute("SELECT id FROM actions WHERE state=? ORDER BY changed_at", (state,))
        return [self.get(r["id"]) for r in rows.fetchall()]

    # ── a human decides ─────────────────────────────────────────────────────

    def approve(self, action_id: str, approver: str) -> str:
        """Returns a one-time token for exactly these arguments."""
        a = self._decidable(action_id, approver)
        expires = self._clock() + self._ttl
        token = f"{secrets.token_urlsafe(18)}.{self._sign(a.id, _pack(a.args), approver, expires)}"
        with self._tx():
            self._move(a.id, State.PROPOSED, State.APPROVED, approver=approver, grant_hash=_sha(token), expires_at=expires)
            self._log(a.id, "approved", approver, a.args)
        return token

    def reject(self, action_id: str, approver: str, reason: str) -> None:
        a = self._decidable(action_id, approver)
        with self._tx():
            self._move(a.id, State.PROPOSED, State.REFUSED, approver=approver, detail=json.dumps({"reason": reason}))
            self._log(a.id, "refused", approver, {"reason": reason})

    def _decidable(self, action_id: str, approver: str) -> Action:
        a = self.get(action_id)
        if approver.strip().lower() in _NOT_STAFF or approver == a.customer_id:
            raise GrantError(f"approver must be a staff member, got {approver!r}")
        if a.state is not State.PROPOSED:
            raise GrantError(f"{a.id} is {a.state.value}, not waiting for a decision")
        return a

    # ── execute once ────────────────────────────────────────────────────────

    def execute(self, action_id: str, token: str, run: Execute) -> Action:
        args, key = self.begin(action_id, token)
        try:
            outcome = run(args, key)
        except Exception as e:           # no answer is not the same as "no"
            outcome = Outcome(State.UNKNOWN, {"reason": f"{type(e).__name__}: {e}"})
        return self.finish(action_id, outcome)

    def begin(self, action_id: str, token: str) -> tuple[dict[str, str], str]:
        """Checks everything and uses the approval up. Whoever gets the arguments and the key has to pay and then call ``finish``."""
        with self._tx():
            row = self._row(action_id)
            packed, state = row["args"], State(row["state"])
            if state is not State.APPROVED:
                raise GrantError(f"{action_id} is {state.value}; an approval works once")
            if not hmac.compare_digest(_sha(token), row["grant_hash"] or ""):
                raise GrantError("this token belongs to another action")
            good = self._sign(action_id, packed, row["approver"], row["expires_at"])
            if not hmac.compare_digest(token.rpartition(".")[2], good):
                raise GrantError("the arguments changed after approval")
            if self._clock() > row["expires_at"]:
                raise GrantError("the approval has expired")
            args = json.loads(packed)
            self._move(action_id, State.APPROVED, State.EXECUTING, grant_hash=None)
            self._log(action_id, "executing", "system", args)
        try:
            self._policy.check(row["kind"], args, row["customer_id"], self._reserved(row["kind"], args, action_id))
        except PolicyRefusal as e:
            self._finish(action_id, Outcome(State.REFUSED, {"reason": str(e)}))
            raise
        return args, self.key(action_id)

    def finish(self, action_id: str, outcome: Outcome) -> Action:
        return self._finish(action_id, outcome)

    def reconcile(self, action_id: str, lookup: Lookup) -> Action:
        """Settle an unknown result by asking the provider about the idempotency key."""
        a = self.get(action_id)
        if a.state is not State.UNKNOWN:
            return a
        found = lookup(self.key(action_id))
        if found is None and self._clock() - a.changed_at < self._settle:
            return a                     # the request may still be on its way
        return self._finish(action_id, found or Outcome.failed("the provider never received it"), State.UNKNOWN)

    def recover(self) -> list[Action]:
        """Call on start-up: whatever was executing when the process died is unknown."""
        ids = [r["id"] for r in self._db.execute("SELECT id FROM actions WHERE state=?", (State.EXECUTING,)).fetchall()]
        return [self._finish(i, Outcome(State.UNKNOWN, {"reason": "process stopped during execution"})) for i in ids]

    @staticmethod
    def key(action_id: str) -> str:
        return f"mava-{action_id}"

    # ── reading back ────────────────────────────────────────────────────────

    def get(self, action_id: str) -> Action:
        r = self._row(action_id)
        return Action(r["id"], r["kind"], json.loads(r["args"]), r["customer_id"], r["turn_id"], State(r["state"]),
                      r["approver"], r["changed_at"], json.loads(r["detail"]))

    def history(self, action_id: str | None = None) -> list[dict[str, Any]]:
        rows = self._db.execute("SELECT * FROM history ORDER BY seq").fetchall()
        return [dict(r) for r in rows if action_id in (None, r["action_id"])]

    def verify_history(self) -> bool:
        prev = ""
        for h in self.history():
            if h["hash"] != _link(prev, h["action_id"], h["event"], h["actor"], h["at"], h["data"]):
                return False
            prev = h["hash"]
        return True

    # ── internals ───────────────────────────────────────────────────────────

    @contextmanager
    def _tx(self):
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def _row(self, action_id: str) -> sqlite3.Row:
        row = self._db.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
        if row is None:
            raise KeyError(action_id)
        return row

    def _move(self, action_id: str, old: State, new: State, **cols: Any) -> None:
        sets = "".join(f", {c}=?" for c in cols)
        done = self._db.execute(f"UPDATE actions SET state=?, changed_at=?{sets} WHERE id=? AND state=?",
                                (new, self._clock(), *cols.values(), action_id, old))
        if done.rowcount != 1:
            raise GrantError(f"{action_id} changed state at the same moment")

    def _finish(self, action_id: str, outcome: Outcome, old: State = State.EXECUTING) -> Action:
        with self._tx():
            self._move(action_id, old, outcome.state, detail=json.dumps(outcome.detail))
            self._log(action_id, outcome.state.value, "system", outcome.detail)
        return self.get(action_id)

    def _reserved(self, kind: str, args: dict[str, str], skip: str = "") -> Decimal:
        rows = self._db.execute(f"SELECT id, args FROM actions WHERE kind=? AND state IN ({_marks(_OPEN)})", (kind, *_OPEN))
        others = [json.loads(r["args"]) for r in rows.fetchall() if r["id"] != skip]
        return sum((Decimal(o["amount"]) for o in others if o["order_id"] == args["order_id"]), Decimal(0))

    def _sign(self, action_id: str, packed: str, approver: str, expires: float) -> str:
        return hmac.new(self._secret, _pack([action_id, packed, approver, expires]).encode(), hashlib.sha256).hexdigest()

    def _log(self, action_id: str, event: str, actor: str, data: dict[str, Any]) -> None:
        last = self._db.execute("SELECT hash FROM history ORDER BY seq DESC LIMIT 1").fetchone()
        at, packed = self._clock(), _pack(data)
        self._db.execute("INSERT INTO history(action_id,event,actor,at,data,hash) VALUES(?,?,?,?,?,?)",
                         (action_id, event, actor, at, packed,
                          _link(last["hash"] if last else "", action_id, event, actor, at, packed)))


def _pack(x: Any) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"))


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _link(prev: str, *parts: Any) -> str:
    return _sha(_pack([prev, *parts]))


def _marks(items: tuple[Any, ...]) -> str:
    return ",".join("?" * len(items))
