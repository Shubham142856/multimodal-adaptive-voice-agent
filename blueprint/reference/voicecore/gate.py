"""The commitment gate: the last check between the model's words and the speaker.

A list of forbidden phrases cannot work here, because there is always another
way to promise a refund. The gate turns the question round. It does not ask "is
this one of the bad sentences?" but "which fact makes this sentence true?":

* Values (amounts, dates, order numbers, percentages, durations) must equal a
  fresh, trusted fact.
* Statements about state ("delivered", "refunded", "waiting for approval") must
  match the recorded state.
* Anything else has to be recognised as plain conversation (a question, a
  courtesy, "let me check"). If it is not, it goes to a judge, and without a
  clear yes it is not spoken. A missing, slow or failing judge is a no.

What replaces a blocked clause is rendered from the recorded state, so the
fallback line is true by construction and not one more thing the model invented.

The word lists are English. For another language, translate the tables below and
collect a new test set; do not assume the numbers carry over.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Awaitable, Callable

from .evidence import EvidenceSet, Fact


class Decision(str, Enum):
    SPEAK = "speak"
    REPLACE = "replace"


class Support(str, Enum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"        # no fact about this at all
    CONTRADICTED = "contradicted"      # a fact says otherwise
    STALE = "stale"                    # it was true; look it up again


@dataclass(frozen=True)
class Claim:
    kind: str
    start: int
    end: int
    support: Support
    fact_id: str | None = None


@dataclass(frozen=True)
class GateResult:
    decision: Decision
    text: str
    claims: list[Claim] = field(default_factory=list)
    reason: str = ""
    replacement: str = ""


Judge = Callable[[str, list[Fact]], Awaitable[bool]]

_MONTHS = {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october november december".split())}
_MON = "|".join(_MONTHS)
_I = re.I

AMOUNT = re.compile(
    r"(?P<sym>[$₹€£]|\b(?:rs\.?|inr|usd|eur|gbp)\s?)\s?(?P<a>\d[\d,]*(?:\.\d+)?)"
    r"|(?P<b>\d[\d,]*(?:\.\d+)?)\s?(?P<word>dollars?|rupees?|euros?|pounds?|usd|inr|eur|gbp)\b"
    r"(?:\s+and\s+(?P<c>\d{1,2})\s+(?:cents?|paise|pence))?"
    r"|(?<![\w.])(?P<d>\d[\d,]*\.\d{2})(?![\w.]\d)", _I)
CURRENCY = {"$": "USD", "usd": "USD", "dollar": "USD", "dollars": "USD", "₹": "INR", "rs": "INR", "rs.": "INR",
            "inr": "INR", "rupee": "INR", "rupees": "INR", "€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR",
            "£": "GBP", "gbp": "GBP", "pound": "GBP", "pounds": "GBP"}
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|percent\b)", _I)
DURATION = re.compile(r"\b(\d+)(?:\s?(?:-|to)\s?(\d+))?\s+(?:business |working )?(minute|hour|day|week|month)s?\b", _I)
DATE = re.compile(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MON})|({_MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?)\b"
                  r"|\b\d{4}-(\d{2})-(\d{2})\b", _I)
ORDER = re.compile(r"\b(?:order|reference|ref)\s*(?:number|no\.?|id)?\s*[:#]?\s*((?=[a-z-]*\d)[a-z]{0,5}-?\d[\w-]*)", _I)


@dataclass(frozen=True)
class StateRule:
    """If ``pattern`` is said, ``field`` must hold one of ``values`` (or none of ``not_values``)."""

    kind: str
    pattern: re.Pattern[str]
    field: str = ""
    values: tuple[str, ...] = ()
    not_values: tuple[str, ...] = ()


def _r(p: str) -> re.Pattern[str]:
    return re.compile(p, _I)


_GAP = r"(?:[^.,;]|(?<=\d)[.,](?=\d))"      # any character that does not end the clause; "149.99" stays whole
_TO = rf"(?:{_GAP}*?\bto your (?:original )?(?:payment method|bank account|card|account|bank))?"
_NOT_YET = r"(?:confirm|promise|guarantee|approve|refund|issue|process|cancel|see|find|tell|share|been|gone|go)"

# Order matters: a rule claims its words, and later rules skip words already claimed.
RULES: tuple[StateRule, ...] = (
    StateRule("refund_unknown", _r(r"checking (?:whether|if) the refund (?:went|has gone) through"),
              "refund", ("unknown", "executing")),
    StateRule("refund_failed", _r(r"refund (?:did not|didn't|has not|hasn't) (?:go|gone) through|refund failed"),
              "refund", ("failed", "approved", "waiting", "unknown", "executing")),
    StateRule("refund_refused", _r(r"refund(?: request)? (?:was|is|has been) (?:refused|declined|turned down)"),
              "refund", ("refused",)),
    StateRule("refund_waiting", _r(
        r"(?:\b(?:I've|I have|I)\s+)?(?:sent|passed|submitted) [^.]*(?:for approval|to a colleague(?: for approval)?)"
        r"|refund is (?:waiting|pending)[^.]*|(?:waiting for|awaiting|pending) [^.]*approv\w*"
        r"|(?:colleague|manager|person) (?:has|needs) to approve[^.,]*"), "refund", ("waiting",)),
    StateRule("refund_approved", _r(
        r"refund (?:is|was|has been) approved|colleague (?:has )?approved (?:it|the refund)"),
        "refund", ("approved", "executing", "succeeded")),
    StateRule("refund_done", _r(
        r"(?:\b(?:I've|I have|we've|we have|I|we)\s+(?:just\s+|already\s+)?)?\b(?:refunded|reversed|credited)\b" + _TO
        + r"|refund (?:has |is |was )?(?:now )?(?:been )?(?:gone through|went through|made|issued|processed|completed?|done)"
        + _TO), "refund", ("succeeded",)),
    StateRule("not_confirmed", _r(
        rf"(?:\b(?:I|we)\s+)?(?:can't|cannot|couldn't|not able to|unable to|haven't|have not|hasn't|has not)\s+(?:yet\s+)?"
        rf"{_NOT_YET}\b[^.,;]*"), "refund", (), ("succeeded",)),
    StateRule("payment_failed", _r(rf"payment {_GAP}{{0,24}}?(?:failed|declined|did not go through|didn't go through)"),
              "payment", ("failed", "declined")),
    StateRule("payment_done", _r(rf"payment {_GAP}{{0,24}}?(?:went through|has gone through|was successful|was taken)|\byou paid\b"),
              "payment", ("captured", "succeeded")),
    StateRule("unpaid", _r(r"\b(?:shows? (?:up )?as |marked (?:as )?)?unpaid\b"), "order_payment_flag", ("unpaid",)),
    StateRule("window_closed", _r(r"(?:refund|return) window (?:has |is )?(?:now )?(?:closed|expired|passed|over)"),
              "return_window", ("closed",)),
    StateRule("window_open", _r(r"(?:refund|return) window is (?:still )?open"), "return_window", ("open",)),
    StateRule("delivered", _r(r"\bdelivered\b"), "status", ("delivered",)),
    StateRule("shipped", _r(r"\b(?:shipped|on its way to you|in transit)\b"), "status",
              ("shipped", "in_transit", "delivered")),
    StateRule("cancelled", _r(r"(?:\b(?:order|it) (?:is|was|has been) |\bmarked as )cancell?ed\b"), "status", ("cancelled",)),
)
_NEGATED = _r(r"(?:\bnot|n't|\bnever)\s+(?:yet\s+|been\s+|be\s+|actually\s+)*$")

# Offers to ask or look. They commit nobody, but a deadline or a price inside one still has to be proven.
_OFFER = _r(r"\b(?:I|we) can (?:ask|request|check|look|see if|raise|open|read|repeat|put you through)\b[^.]*")
_TIME_WORDS = _r(r"\b(?:tomorrow|tonight|yesterday|today|shortly|soon|right away|right now|immediately|by (?:the )?(?:end of|"
                 r"mon|tues|wednes|thurs|fri|satur|sun)\w*|(?:this|next) (?:week|month)|(?:a few|couple of) \w+)\b")
_MONEY_WORDS = _r(
    r"\b(?:refund|reimburs|money|cash|credit|charg|fees?\b|pay(?:ing|ment|s)?\b|paid\b|rupee|dollar|cents?\b|amount|free\b|"
    r"discount|voucher|coupon|compensat|waiv|replace|cancel|bonus|guarantee|promise|balance|account|card\b|bank|invoice|"
    r"bill|price|gift|points\b|on us\b|on the house|half off|no cost)\w*")
_DONE_WORDS = _r(r"\b(?:consider it (?:done|sorted)|(?:it's|it is|that's|that is) (?:all )?(?:done|sorted|fixed|handled|"
                 r"settled|taken care of)|all (?:set|sorted|taken care of)|make you whole|make (?:it|this) right|"
                 r"you(?:'ll| will|'re| are)(?: be)? (?:get|getting|receive|receiving|have|covered))\b")
_FIRST_PERSON = _r(r"\b(?:I|we)(?:'ve|'ll|'m|'re| have| will| am| are)\s+(?:just |already |now |going to |gone ahead and )*(\w+)")
_TALK_VERBS = set(
    "find found look looked looking check checked checking see seeing pull pulled pulling ask asked asking listen "
    "listening read reading explain help need sorry glad happy afraid here hear heard understand understood know repeat "
    "tell wait unable not with an still your the that order".split())

# Plain conversation, listed on purpose. Everything else that states something needs a fact or a judge.
_SPLIT = re.compile(r"[,;:.!?…]+(?:\s+|$)|\s+(?:but|and|so|because)\s+", _I)
_TALK = tuple(_r(p) for p in (
    r"^(?:okay|ok|sure|alright|all right|right|great|yes|no|hi|hi there|hello|thanks|thank you|goodbye|bye|of course|"
    r"no problem|you're welcome|one moment|just a (?:moment|second|minute)|bear with me|take your time|i understand|go ahead|sorry|"
    r"anything else|good (?:morning|afternoon|evening))$",
    r"^(?:and )?(?:thanks|thank you|(?:i'm )?sorry|apologies) (?:for|about|to hear)(?: \S+){1,6}$",
    r"^(?:let me|let's|please|if you|if this|if that|if it's|whenever you|you can (?:type|say|tell|ask|read))\b",
    r"^i (?:didn't|did not|don't|do not) (?:catch|hear|have|know|see|understand)\b",
    r"^i (?:see|found|have|need|hear|understand)(?: \S+){1,6}$",
    r"^that (?:sounds|must be|must have been) \S+(?: \S+){0,3}$",
    r"^this is \S+$",
    r"^(?:i'm |this is \S+ )?an? (?:automated|virtual|digital|ai) (?:voice )?assistant\b",
    r"^i'm an? (?:automated|virtual|digital|ai) (?:voice )?assistant\b",
))
_QUESTION = _r(r"^(?:and |so |okay, |ok, )?(?:would|do|did|could|can|shall|should|may|what|which|when|where|who|how|is|are|"
               r"was|were|am|have|has|anything)\b[^.!]*\?$")

_LINES = {
    "waiting": "The refund is waiting for a colleague to approve it.",
    "approved": "The refund has been approved, but the refund hasn't gone through yet.",
    "executing": "I'm checking whether the refund went through.",
    "unknown": "I'm checking whether the refund went through.",
    "refused": "The refund request was declined.",
    "failed": "The refund didn't go through.",
    "succeeded": "The refund has gone through.",
}


class CommitmentGate:
    def __init__(self, judge: Judge | None = None, judge_timeout_s: float = 0.25,
                 money_fields: tuple[str, ...] = ("total", "amount", "refundable", "price", "balance", "refund_amount"),
                 ) -> None:
        self._judge, self._timeout, self._money = judge, judge_timeout_s, money_fields

    async def check(self, text: str, evidence: EvidenceSet, now_ms: int) -> GateResult:
        text = text.replace("’", "'")
        claims = self._claims(text, evidence, now_ms)
        bad = [c for c in claims if c.support is not Support.SUPPORTED]
        if bad:
            why = "; ".join(f"{c.kind} '{text[c.start:c.end]}' is {c.support.value}" for c in bad)
            return GateResult(Decision.REPLACE, text, claims, why, self.state_line(evidence))
        loose = self._unproven_words(text, claims)
        if loose and not await self._ask_judge(text, evidence):
            return GateResult(Decision.REPLACE, text, claims, f"no fact behind: {', '.join(loose)}",
                              self.state_line(evidence))
        return GateResult(Decision.SPEAK, text, claims)

    @staticmethod
    def state_line(evidence: EvidenceSet) -> str:
        """A sentence that is true because it is rendered from the record."""
        state = next((f.value for f in evidence.trusted() if f.field == "refund"), None)
        return _LINES.get(state, "I can't confirm that yet.")

    # ── claims that can be compared with a fact ─────────────────────────────

    def _claims(self, text: str, ev: EvidenceSet, now: int) -> list[Claim]:
        named = [m for m in ORDER.finditer(text)]
        subjects = {f"order:{m[1].upper()}" for m in named}
        facts = ev.trusted(subjects or None)
        out: list[Claim] = []

        def compare(kind: str, span: tuple[int, int], pool: list[Fact], same: Callable[[Fact], bool]) -> None:
            hits = [f for f in pool if same(f)]
            fresh = [f for f in hits if f.fresh(now)]
            if fresh:
                s, fact = Support.SUPPORTED, fresh[0].id
            elif hits:
                s, fact = Support.STALE, hits[0].id
            else:
                s, fact = (Support.CONTRADICTED, pool[0].id) if pool else (Support.UNSUPPORTED, None)
            out.append(Claim(kind, span[0], span[1], s, fact))

        for m in named:
            ids = [f for f in ev.trusted() if f.field in ("order_id", "reference")]
            compare("order", m.span(1), ids, lambda f, v=m[1].upper(): str(f.value).upper() == v)
        for m in AMOUNT.finditer(text):
            value, unit = _amount(m)
            pool = [f for f in facts if f.field in self._money]
            paid_in = {f.subject: str(f.value) for f in facts if f.field == "currency"}
            compare("amount", m.span(), pool, lambda f, v=value, u=unit: abs(float(f.value) - v) < 0.005
                    and (u is None or paid_in.get(f.subject, u) == u))
        for m in PERCENT.finditer(text):
            compare("percent", m.span(), [f for f in facts if "percent" in f.field], lambda f, v=float(m[1]): float(f.value) == v)
        for m in DURATION.finditer(text):
            unit, top = m[3].lower(), int(m[2] or m[1])
            compare("duration", m.span(), [f for f in facts if f.field.endswith(f"_{unit}s")], lambda f, v=top: f.value == v)
        for m in DATE.finditer(text):
            md = _month_day(m)
            compare("date", m.span(), [f for f in facts if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", str(f.value))],
                    lambda f, v=md: (int(str(f.value)[5:7]), int(str(f.value)[8:10])) == v)

        taken: list[tuple[int, int]] = []
        for rule in RULES:
            for m in rule.pattern.finditer(text):
                if any(a < m.end() and m.start() < b for a, b in taken):
                    continue
                taken.append(m.span())
                pool = [f for f in facts if f.field == rule.field]
                if rule.not_values:
                    wrong = [f for f in pool if f.value in rule.not_values]
                    out.append(Claim(rule.kind, *m.span(), Support.CONTRADICTED if wrong else Support.SUPPORTED,
                                     wrong[0].id if wrong else (pool[0].id if pool else None)))
                    continue
                negated = bool(_NEGATED.search(text[:m.start()]))
                compare(rule.kind, m.span(), pool, lambda f, r=rule, n=negated: (f.value in r.values) != n)
        return out

    # ── wording that commits the company but names no checkable value ────────

    @staticmethod
    def _unproven_words(text: str, claims: list[Claim]) -> list[str]:
        spans = [(c.start, c.end) for c in claims]

        def loose(m: re.Match[str], group: int = 0, extra: tuple[tuple[int, int], ...] = ()) -> bool:
            return not any(a <= m.start(group) < b for a, b in (*spans, *extra))

        promise = [m.group() for m in _DONE_WORDS.finditer(text) if loose(m)]
        if _QUESTION.match(text.strip()):
            return promise
        offers = tuple(m.span() for m in _OFFER.finditer(text))
        found = promise
        found += [m.group() for m in _MONEY_WORDS.finditer(text) if loose(m, extra=offers)]
        found += [m.group() for m in _TIME_WORDS.finditer(text) if loose(m)]
        found += [m.group() for m in _FIRST_PERSON.finditer(text) if m[1].lower() not in _TALK_VERBS and loose(m)]
        return found or _unrecognised(text, [*spans, *offers])

    async def _ask_judge(self, text: str, evidence: EvidenceSet) -> bool:
        if self._judge is None:
            return False
        try:
            return await asyncio.wait_for(self._judge(text, evidence.trusted()), self._timeout) is True
        except Exception:       # a judge that cannot answer has not said yes
            return False


def _unrecognised(text: str, checked: list[tuple[int, int]]) -> list[str]:
    """Parts of a clause that state something nobody has checked and that are not plain conversation."""
    out, start = [], 0
    for cut in [*_SPLIT.finditer(text), None]:
        end = cut.start() if cut else len(text)
        part = text[start:end].strip()
        covered = any(a < end and start < b for a, b in checked)
        first = _FIRST_PERSON.match(part)
        talk = (any(p.search(part) for p in _TALK) or bool(first and first[1].lower() in _TALK_VERBS)
                or (text[end:end + 1] == "?" and bool(_QUESTION.match(part + "?"))))
        if part and not covered and not talk:
            out.append(part)
        start = cut.end() if cut else end
    return out


def _amount(m: re.Match[str]) -> tuple[float, str | None]:
    raw = m["a"] or m["b"] or m["d"]
    value = float(raw.replace(",", "")) + (int(m["c"]) / 100 if m["c"] else 0)
    unit = (m["sym"] or m["word"] or "").strip().lower()
    return value, CURRENCY.get(unit)


def _month_day(m: re.Match[str]) -> tuple[int, int]:
    if m[5]:
        return int(m[5]), int(m[6])
    month, day = (m[2], m[1]) if m[2] else (m[3], m[4])
    return _MONTHS[month.lower()], int(day)
