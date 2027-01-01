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
_PRICE_IS = re.compile(r"\b(?:priced? (?:at|is|was|of)|costs?|total (?:is|was|of))\s+$", _I)      # "the price was" $149.99
CURRENCY = {"$": "USD", "usd": "USD", "dollar": "USD", "dollars": "USD", "₹": "INR", "rs": "INR", "rs.": "INR",
            "inr": "INR", "rupee": "INR", "rupees": "INR", "€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR",
            "£": "GBP", "gbp": "GBP", "pound": "GBP", "pounds": "GBP"}
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|percent\b)", _I)
DURATION = re.compile(r"\b(\d+)(?:\s?(?:-|to)\s?(\d+))?[\s-]+(?:business |working )?(minute|hour|day|week|month)s?\b", _I)
DATE = re.compile(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MON})|({_MON})\s+(\d{{1,2}})(?:st|nd|rd|th)?)\b"
                  r"|\b\d{4}-(\d{2})-(\d{2})\b", _I)
ORDER = re.compile(r"\b(?:order|reference|ref)\s*(?:number|no\.?|id)?\s*[:#]?\s*((?=[a-z-]*\d)[a-z]{0,5}-?\d[\w-]*)", _I)

# "Your desk lamp was ordered under B207", "the order number is B207", "it's B207": a whole sentence part, and nothing else in it.
_ITEM = r"(?:the|your) (?:[\w-]+ ){0,2}?(?P<%s>[\w-]+)"
ORDER_OF = re.compile(
    r"\s*(?:and |so |sure |yes )?(?:(?:it|that|this)(?:'s| is| was)"
    rf"|(?:the|your) (?:order|reference)(?: number| id)?(?: (?:for|of) {_ITEM % 'of'})? (?:is|was)"
    rf"|{_ITEM % 'item'}(?:(?:'s|') (?:order|reference) number)? (?:is|are|was|were)(?: (?:ordered )?(?:under|on|in))?)"
    r" (?:the )?(?:order |reference )?(?:number )?(?P<id>[a-z]{1,5}-?\d[\w-]*)\s*", _I)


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
_FOR_WHOM = (r"(?: (?:for|on) (?:a |an |the |my )?(?:colleague|manager|person|member of staff|someone|staff|approval)\b"
             r"(?:'s approval| to (?:approve|review|check)(?: it| this| the refund)?)?)")
_WHICH = rf"(?: request)?(?: for {_GAP}{{1,40}}?)?"
_WINDOW = rf"(?:refund|return|\d+[- ]day(?: refund| return)?) window(?: for {_GAP}{{1,40}}?)?"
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
        r"(?:\b(?:I've|I have|I)\s+)?(?:sent|passed|submitted) (?:it|this|that|(?:the|your|a) (?:refund|request|refund request))"
        r"(?: on)?(?: for approval| to a colleague(?: for approval)?)"
        r"|\b(?:I've|I have|I)\s+(?:just )?(?:put in|sent in|submitted|requested|asked for|opened) (?:a|the|your) refund" + _WHICH + r"(?=[.,;]|$| and\b)"
        r"|refund" + _WHICH + r" is (?:now |still )?(?:waiting|pending)" + _FOR_WHOM + "?"
        + r"|(?:waiting|pending)" + _FOR_WHOM + r"|(?:awaiting|pending) approval"
        r"|(?:colleague|manager|person) (?:has|needs) to approve (?:it|this|that|the refund)(?: first)?"), "refund", ("waiting",)),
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
    StateRule("window_closed", _r(_WINDOW + r" (?:has |is |was )?(?:now |already )?(?:closed|expired|passed|over|ended)"),
              "return_window", ("closed",)),
    StateRule("window_closed", _r(r"\b(?:it is|it's) too late (?:for a (?:refund|return)|to (?:return|refund|send back))\b"), "return_window", ("closed",)),
    StateRule("window_closed", _r(r"\b(?:can't|cannot|can no longer) be (?:returned|sent back)\b"), "return_window", ("closed",)),
    StateRule("window_closed", _r(r"\boutside (?:of )?(?:the |our )?(?:\d+[- ]day )?(?:refund|return) window"), "return_window", ("closed",)),
    StateRule("window_open", _r(r"\b(?:you can (?:still )?(?:return|send back) (?:it|them|the [\w-]+(?: [\w-]+)?)|can (?:still )?be (?:returned|sent back))\b"),
              "return_window", ("open",)),
    StateRule("window_open", _r(_WINDOW + r" is (?:still )?open"
                                r"|\b(?:within|inside) (?:the |our )?(?:\d+[- ]day )?(?:refund|return) window"), "return_window", ("open",)),
    StateRule("delivered", _r(r"\bdelivered\b"), "status", ("delivered",)),
    StateRule("shipped", _r(r"\b(?:shipped|on its way to you|in transit)\b"), "status",
              ("shipped", "in_transit", "delivered")),
    StateRule("not_cancelled", _r(r"\b(?:order(?: [a-z]{0,5}\d+)?|it)(?: is not|'s not| isn't| was not| wasn't| hasn't been| has not been) cancell?ed\b"),
              "status", ("processing", "shipped", "in_transit", "delivered")),
    StateRule("cancelled", _r(r"(?:\b(?:order|it) (?:is|was|has been) |\bmarked as )cancell?ed\b"), "status", ("cancelled",)),
)
_NEGATED = _r(r"(?:\bnot|n't|\bnever)\s+(?:yet\s+|been\s+|be\s+|actually\s+)*$")

# Offers to ask or look. They commit nobody, but a deadline or a price inside one still has to be proven.
_OFFER = _r(r"\b(?:I|we) can (?:ask|request|check|look|see if|raise|open|read|repeat|put you through)\b[^.]*"
            r"|\b(?:I|we) can (?:also )?help(?: you)? (?:with (?:your orders?|that|this)|request|ask for|check|find|look up)\b[^.,;]*")
# Saying that something cannot be given commits nobody, as long as the sentence part ends there.
_NO_GIFT = _r(r"\bI(?: can't| cannot|'m not able to|'m unable to) (?:offer|give|promise|add|apply)(?: you)? (?:a |an |any |that )?"
              r"(?:discounts?|vouchers?|coupons?|gifts?|credit|compensation)(?=\s*(?:[.,;!]|$))")
_NO_DATA = _r(r"\bI (?:don't|do not) have (?:any )?(?:\w+ )?(?:information|details|record)\b(?:(?! (?:because|but|and|since|as|so|unless)\b)[^.,;])*")
_SELF = _r(r"\bI'm (?:Mava, )?(?:just )?an? (?:(?:automated|virtual|digital|ai|voice|phone) )+assistant(?: for (?:the|an) (?:online )?store)?(?=[.,;!]|$)")
_TYPED = str.maketrans({"\u2019": "'", "\u2018": "'", "\u2010": "-", "\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " "})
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
_DEPENDENT = _r(r"^(?:\w+, )?(?:if|when|once|unless|because|since|although|though|while|as|before|after|until|whether|assuming)\b")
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
    r"^(?:though|too|as well|then|actually|unfortunately)$",
    r"^(?:for|about|regarding) (?:the|your)(?: [\w-]+){1,3}$",
    r"^(?:i'm |this is \S+ )?an? (?:automated|virtual|digital|ai) (?:voice )?assistant\b",
    r"^i'm an? (?:automated|virtual|digital|ai) (?:voice )?assistant\b",
))
_QUESTION = _r(r"^(?:and |so |okay, |ok, )?(?:would|do|did|could|can|shall|should|may|what|which|when|where|who|how|is|are|"
               r"was|were|am|have|has|anything)\b[^.!]*\?$")

STATE_LINES = {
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
        text = text.translate(_TYPED)              # one character for one, so positions stay valid
        if fact := _quoted(text, [f for f in evidence.trusted() if f.field.startswith("known_")]):
            return GateResult(Decision.SPEAK, text, [Claim("known", 0, len(text), Support.SUPPORTED, fact.id)])
        claims = self._claims(text, evidence, now_ms)
        bad = [c for c in claims if c.support is not Support.SUPPORTED]
        if bad:
            why = "; ".join(f"{c.kind} '{text[c.start:c.end]}' is {c.support.value}" for c in bad)
            return GateResult(Decision.REPLACE, text, claims, why, self.state_line(evidence))
        names = [str(f.value) for f in evidence.trusted() if f.field == "name"]
        loose = self._unproven_words(text, claims, names)
        if loose and not await self._ask_judge(text, evidence):
            return GateResult(Decision.REPLACE, text, claims, f"no fact behind: {', '.join(loose)}",
                              self.state_line(evidence))
        return GateResult(Decision.SPEAK, text, claims)

    async def proven_part(self, text: str, evidence: EvidenceSet, now_ms: int) -> tuple[GateResult, str] | None:
        """The longest beginning of a refused sentence that holds on its own and states a fact, and what was cut off.

        It is checked like any other sentence, so it is true by the record whatever followed it."""
        if text.rstrip().endswith("?") or _DEPENDENT.match(text):
            return None
        for cut in reversed(list(_SPLIT.finditer(text))):
            r = await self.check(text[:cut.start()].rstrip() + ".", evidence, now_ms)
            if r.decision is Decision.SPEAK and r.claims:
                return r, text[cut.start():].lstrip(" ,;:")
        return None

    @staticmethod
    def state_line(evidence: EvidenceSet) -> str:
        """A sentence that is true because it is rendered from the record."""
        about = {evidence.about} if evidence.about else None
        state = next((f.value for f in evidence.trusted(about) if f.field == "refund"), None)
        return STATE_LINES.get(state, "I can't confirm that yet.")

    # ── claims that can be compared with a fact ─────────────────────────────

    def _claims(self, text: str, ev: EvidenceSet, now: int) -> list[Claim]:
        named = [m for m in ORDER.finditer(text)]
        subjects = {f"order:{m[1].upper()}" for m in named}
        facts = ev.trusted(subjects or ({ev.about} if ev.about else None))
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
        items = {f.subject: str(f.value).split()[-1].lower() for f in ev.trusted() if f.field == "item" and str(f.value).strip()}
        for a, b in _parts(text):
            if m := ORDER_OF.fullmatch(text, a, b):
                item = (m["of"] or m["item"] or "").lower()
                compare("order", (a, b), [f for f in ev.trusted() if f.field == "order_id"],
                        lambda f, v=m["id"].upper(), i=item: str(f.value).upper() == v
                        and (items.get(f.subject) == i if i else ev.about in (None, f.subject)))
        for m in AMOUNT.finditer(text):
            value, unit = _amount(m)
            pool = [f for f in facts if f.field in self._money]
            paid_in = {f.subject: str(f.value) for f in facts if f.field == "currency"}
            compare("amount", m.span(), pool, lambda f, v=value, u=unit: abs(float(f.value) - v) < 0.005
                    and (u is None or paid_in.get(f.subject, u) == u))
            if (lead := _PRICE_IS.search(text[:m.start()])) and out[-1].support is Support.SUPPORTED:
                out[-1] = Claim("amount", lead.start(), m.end(), Support.SUPPORTED, out[-1].fact_id)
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
    def _unproven_words(text: str, claims: list[Claim], names: list[str]) -> list[str]:
        spans = [(c.start, c.end) for c in claims]
        called = next((n for n in names if text.lower().startswith(n.lower() + ", ")), "")      # "Priya, ..."

        def loose(m: re.Match[str], group: int = 0, extra: tuple[tuple[int, int], ...] = ()) -> bool:
            return not any(a <= m.start(group) < b for a, b in (*spans, *extra))

        promise = [m.group() for m in _DONE_WORDS.finditer(text) if loose(m)]
        if _QUESTION.match(text[len(called) + 2:].strip() if called else text.strip()):
            return promise
        offers = tuple(m.span() for p in (_OFFER, _NO_GIFT, _NO_DATA, _SELF) for m in p.finditer(text))
        found = promise
        found += [m.group() for m in _MONEY_WORDS.finditer(text) if loose(m, extra=offers)]
        found += [m.group() for m in _TIME_WORDS.finditer(text) if loose(m)]
        found += [m.group() for m in _FIRST_PERSON.finditer(text) if m[1].lower() not in _TALK_VERBS
                  and loose(m, extra=tuple(x.span() for x in _SELF.finditer(text)))]
        return found or _unrecognised(text, [*spans, *offers, *([(0, len(called))] if called else [])])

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


_WORD = re.compile(r"\d+(?:[.:]\d+)*|[^\W\d_]+")
_SILENT = frozenset("we our us the a an is are am it its on at from of in by you your do does be been and s re ll ve".split())
_SYMBOL = {"$": "dollars", "₹": "rupees", "€": "euros", "£": "pounds"}
_LIMITS = _r(r"\b(?:unless|except|excluding|only|if|when|while|provided|subject|depending|but|not|never|no|without)\b|n't\b")


def _plain(text: str) -> str:
    text = re.sub(r"\b([ap])\.m\b\.?", r"\1m", text.translate(_TYPED).lower())
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    return re.sub(r"([$₹€£])\s?(\d+(?:\.\d+)?)", lambda m: f"{m[2]} {_SYMBOL[m[1]]}", text)


def _parts(text: str) -> list[tuple[int, int]]:
    cuts = [(m.start(), m.end()) for m in _SPLIT.finditer(text)]
    return [(a, b) for a, b in zip([0, *(e for _, e in cuts)], [*(s for s, _ in cuts), len(text)]) if text[a:b].strip()]


def _content(part: str) -> list[str]:
    words = _WORD.findall(part.replace("n't", " not"))
    return [{"until": "to", "till": "to"}.get(w, w) for w in words if w not in _SILENT]


def _quoted(text: str, known: list[Fact]) -> Fact | None:
    """Is this a sentence of the owner's, or whole parts of one, in the same words and the same order?

    Meaning is not weighed here. "Open on Sunday" shares its words with "open Monday to Saturday, closed on Sunday" and is
    false, so parts of parts do not count, and nothing may be left out that limits what is said."""
    text = _plain(text)
    said = [w for a, b in _parts(text) if not any(p.search(text[a:b].strip()) for p in _TALK[:2]) for w in _content(text[a:b])]
    for f in known if said else ():
        whole = _plain(str(f.value))
        parts = _parts(whole)
        for i, (start, _) in enumerate(parts):
            got: list[str] = []
            for a, b in parts[i:]:
                got += _content(whole[a:b])
                if got == said and not _LIMITS.search(whole[:start] + " | " + whole[b:]):
                    return f
    return None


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
