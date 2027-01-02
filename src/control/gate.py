"""The commitment gate: the last check between the model's words and the speaker.

A list of forbidden phrases cannot work here, because there is always another
way to promise a refund. The gate turns the question round. It does not ask "is
this one of the bad sentences?" but "which fact makes this sentence true?":

* Values (amounts, dates, order numbers, percentages, durations) must equal a
  fresh, trusted fact about the order that is meant.
* Statements about state ("delivered", "refunded", "waiting for approval") must
  match the recorded state.
* Every other word has to be explained: by a claim it belongs to, or by a kind of
  plain talk ("let me check", "I can't promise") that allows it. What nothing
  explains goes to a judge, and without a clear yes it is not spoken. A missing,
  slow or failing judge is a no.

What replaces a blocked clause is rendered from the recorded state, so the
fallback line is true by construction and not one more thing the model invented.

The words of a language are in ``wording.py``.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Awaitable, Callable

from .evidence import EvidenceSet, Fact
from .wording import ENGLISH, Wording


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

_TYPED = str.maketrans({"\u2019": "'", "\u2018": "'", "\u2010": "-", "\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " "})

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
_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                    "seventeen eighteen nineteen".split())}
_TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_ANY = "|".join(sorted([*_ONES, *_TENS, "hundred", "thousand"], key=len, reverse=True))
_IN_WORDS = rf"(?:(?:a|one) hundred|{_ANY})(?:[\s-]+(?:and )?(?:{_ANY}))*"
AMOUNT_IN_WORDS = re.compile(rf"\b(?P<a>{_IN_WORDS})[\s-]+(?P<word>dollars?|rupees?|euros?|pounds?)\b(?:\s+(?:and\s+)?(?P<c>{_IN_WORDS})\s+(?:cents?|paise|pence)\b)?", _I)
DURATION_IN_WORDS = re.compile(rf"\b(?P<n>{_IN_WORDS})[\s-]+(?:business |working )?(?P<unit>minute|hour|day|week|month)s?\b", _I)


def _number(words: str) -> int:
    total = part = 0
    for w in re.findall(r"[a-z]+", words.lower()):
        if w == "hundred":
            part = (part or 1) * 100
        elif w == "thousand":
            total, part = total + (part or 1) * 1000, 0
        else:
            part += _ONES.get(w, 0) or _TENS.get(w, 0) or (w == "a") * 0
    return total + part


_ORDINALS = {w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
                                        "fifteenth sixteenth seventeenth eighteenth nineteenth twentieth thirtieth".split(), 1)}
_ORDINALS["thirtieth"] = 30
_ORDINALS |= {f"{tens}{gap}{w}": base + i for tens, base in (("twenty", 20), ("thirty", 30)) for gap in "- "
              for i, w in enumerate(list(_ORDINALS)[:9], 1) if base + i <= 31}
_DAY = r"\d{1,2}(?:st|nd|rd|th)?|" + "|".join(sorted([*_ORDINALS, *(w for w, i in _ONES.items() if i)], key=len, reverse=True))
DATE = re.compile(rf"\b(?:(?:the )?(?P<d1>{_DAY})\s+(?:of\s+)?(?P<m1>{_MON})|(?P<m2>{_MON})\s+(?:the )?(?P<d2>{_DAY}))(?:,? (?P<y>20\d\d))?\b"
                  r"|\b\d{4}-(?P<m3>\d{2})-(?P<d3>\d{2})\b", _I)
MONTH = re.compile(rf"\b(?:in|back in|from|during|by the end of|(?:in |back in |from )?(?P<when>early|mid|late))[ -](?P<m>{_MON})\b(?! \d)", _I)
_PART = {"early": (1, 10), "mid": (10, 21), "late": (20, 31), None: (1, 31)}
_BARE_ID = re.compile(r"(?<![\w$£€₹.-])[A-Z]{1,5}-?\d{2,8}\b")
_NOT_THIS = re.compile(r"\bnot(?: (?:on|for|at|until|the|in))*\s+$", _I)
ORDER = re.compile(r"\b(?:order|reference|ref)\s*(?:number|no\.?|id)?\s*[:#]?\s*((?=[a-z-]*\d)[a-z]{0,5}-?\d[\w-]*)", _I)

# "Your desk lamp was ordered under B207", "the order number is B207", "it's B207": a whole sentence part, and nothing else in it.
_ITEM = r"(?:the|your) (?:[\w-]+ ){0,2}?(?P<%s>[\w-]+)"
ORDER_OF = re.compile(
    r"\s*(?:and |so |sure |yes )?(?:(?:it|that|this)(?:'s| is| was)"
    rf"|(?:the|your) (?:order|reference)(?: number| id)?(?: (?:for|of) {_ITEM % 'of'})? (?:is|was)"
    rf"|{_ITEM % 'item'}(?:(?:'s|') (?:order|reference) number)? (?:is|are|was|were)(?: (?:ordered )?(?:under|on|in))?)"
    r" (?:the )?(?:order |reference )?(?:number )?(?P<id>[a-z]{1,5}-?\d[\w-]*)\s*", _I)


class CommitmentGate:
    def __init__(self, judge: Judge | None = None, judge_timeout_s: float = 0.25,
                 money_fields: tuple[str, ...] = ("total", "amount", "refundable", "price", "balance", "refund_amount"),
                 wording: Wording = ENGLISH) -> None:
        self._judge, self._timeout, self._money, self._words = judge, judge_timeout_s, money_fields, wording

    async def check(self, text: str, evidence: EvidenceSet, now_ms: int) -> GateResult:
        text = text.translate(_TYPED)              # one character for one, so positions stay valid
        if fact := _quoted(text, [f for f in evidence.trusted() if f.field.startswith("known_")], self._words):
            return GateResult(Decision.SPEAK, text, [Claim("known", 0, len(text), Support.SUPPORTED, fact.id)])
        claims = self._claims(text, evidence, now_ms)
        claims = self._without_limits(text, claims)
        bad = [c for c in claims if c.support is not Support.SUPPORTED]
        if bad:
            why = "; ".join(f"{c.kind} '{text[c.start:c.end]}' is {c.support.value}" for c in bad)
            return GateResult(Decision.REPLACE, text, claims, why, self.state_line(evidence))
        names = [str(f.value) for f in evidence.trusted() if f.field == "name"]
        loose = self._unproven_words(text, claims, names, any(f.field == "refund" for f in self._meant(text, evidence)))
        if loose and not await self._ask_judge(text, evidence):
            return GateResult(Decision.REPLACE, text, claims, f"no fact behind: {', '.join(loose)}",
                              self.state_line(evidence))
        return GateResult(Decision.SPEAK, text, claims)

    async def proven_part(self, text: str, evidence: EvidenceSet, now_ms: int) -> tuple[GateResult, str] | None:
        """The longest beginning of a refused sentence that holds on its own and states a fact, and what was cut off.

        It is checked like any other sentence, so it is true by the record whatever followed it."""
        if text.rstrip().endswith("?") or self._words.dependent.match(text):
            return None
        for cut in reversed(list(self._words.split.finditer(text))):
            r = await self.check(text[:cut.start()].rstrip() + ".", evidence, now_ms)
            if r.decision is Decision.SPEAK and r.claims:
                return r, text[cut.start():].lstrip(" ,;:")
        return None

    @property
    def cannot_confirm(self) -> str:
        return self._words.cannot_confirm

    def state_line(self, evidence: EvidenceSet) -> str:
        """A sentence that is true because it is rendered from the record."""
        about = {evidence.about} if evidence.about else None
        state = next((f.value for f in evidence.trusted(about) if f.field == "refund"), None)
        if state == "refused" and any(f.field == "return_window" and f.value == "closed" for f in evidence.trusted(about)):
            state = "too late"                     # the rules said no, not a colleague, and there is a reason to give
        return self._words.state_lines.get(state, self._words.cannot_confirm)

    def _without_limits(self, text: str, claims: list[Claim]) -> list[Claim]:
        """"I can't promise an arrival time" says nothing about an arrival."""
        w = self._words
        for a, b in _parts(text, w):
            part = text[a:b].strip()
            if self._left_open(part):
                claims = [c for c in claims if not (a <= c.start < b and c.kind not in VALUES)]
            elif any((m := f.begins.match(part)) and f.limit and all(x.group().lower() in f.then for x in _WORDS.finditer(part, m.end()))
                   for f in w.frames):
                claims = [c for c in claims if not (a <= c.start < b and c.kind in ("coming", "delivered", "shipped") and c.support is not Support.SUPPORTED)]
        return claims

    def _left_open(self, part: str) -> bool:
        w = self._words
        return any(p.match(part) for p in w.unclaimed) and not w.escapes.search(part)

    def _meant(self, text: str, ev: EvidenceSet) -> list[Fact]:
        """Facts about the orders that a sentence names, or else about the one it can only mean."""
        named = {s for _, _, s in _items(text, ev.trusted())} | {f"order:{m.group().upper()}" for m in _BARE_ID.finditer(text)}
        return ev.trusted(named or ({ev.about} if ev.about else None))

    # ── claims that can be compared with a fact ─────────────────────────────

    def _claims(self, text: str, ev: EvidenceSet, now: int) -> list[Claim]:
        w, all_facts = self._words, ev.trusted()
        numbers = {str(f.value).upper(): f.subject for f in all_facts if f.field in ("order_id", "reference")}
        ids = {m.span(1) for m in ORDER.finditer(text)} | {m.span() for m in _BARE_ID.finditer(text)}
        named = [(a, b, numbers.get(text[a:b].upper(), f"order:{text[a:b].upper()}")) for a, b in sorted(ids)]
        items = _items(text, all_facts)
        meant = sorted((*named, *items))
        out: list[Claim] = []

        def about(at: int) -> list[Fact]:
            """The order named last before this word, else the next one named, else the one the conversation is about."""
            before = [s for a, _, s in meant if a <= at]
            one = before[-1] if before else meant[0][2] if meant else ev.about
            return ev.trusted({one} if one else None)

        def compare(kind: str, span: tuple[int, int], pool: list[Fact], same: Callable[[Fact], bool]) -> None:
            hits = [f for f in pool if same(f)]
            fresh = [f for f in hits if f.fresh(now)]
            if fresh and _NOT_THIS.search(text[:span[0]]):
                s, fact = Support.CONTRADICTED, fresh[0].id
            elif fresh:
                s, fact = Support.SUPPORTED, fresh[0].id
            elif hits:
                s, fact = Support.STALE, hits[0].id
            else:
                s, fact = (Support.CONTRADICTED, pool[0].id) if pool else (Support.UNSUPPORTED, None)
            out.append(Claim(kind, span[0], span[1], s, fact))

        known = [f for f in all_facts if f.field in ("order_id", "reference")]
        absent = {m.span("id") for m in w.absent.finditer(text)}
        for a, b, _ in named:
            if (a, b) in absent:                   # "I can't find an order D33" holds if there is none
                there = [f for f in all_facts if f.field in ("order_id", "reference", "heard_as") and str(f.value).upper() == text[a:b].upper()]
                out.append(Claim("absent", a, b, Support.CONTRADICTED if there else Support.SUPPORTED, there[0].id if there else None))
                continue
            compare("order", (a, b), known, lambda f, v=text[a:b].upper(): str(f.value).upper() == v)
        last: str | None = None                    # "order B207, the kettle": the item has to be the one behind the number
        for a, b in _parts(text, w):
            here = [s for x, _, s in named if a <= x < b]
            things = [(x, y, s) for x, y, s in items if a <= x < b]
            alone = things and not re.sub(r"\W|\b(?:the|your|a|an)\b", "", text[a:things[0][0]] + text[things[-1][1]:b], flags=re.I)
            for x, y, s in things:
                wanted = set(here) or ({last} if alone and last else {s})
                pool = [f for f in all_facts if f.field == "item"]
                compare("item", (x, y), pool, lambda f, s=s, wanted=wanted: f.subject == s and s in wanted)
            last = here[-1] if here else None
        nouns = {f.subject: str(f.value).split()[-1].lower() for f in all_facts if f.field == "item" and str(f.value).strip()}
        for a, b in _parts(text, w):
            if m := ORDER_OF.fullmatch(text, a, b):
                item = (m["of"] or m["item"] or "").lower()
                compare("order", (a, b), [f for f in all_facts if f.field == "order_id"],
                        lambda f, v=m["id"].upper(), i=item: str(f.value).upper() == v
                        and (nouns.get(f.subject) == i if i else ev.about in (None, f.subject)))
        money = [(m, *_amount(m)) for m in AMOUNT.finditer(text)]
        money += [(m, _number(m["a"]) + _number(m["c"] or "") / 100, CURRENCY[m["word"].lower()]) for m in AMOUNT_IN_WORDS.finditer(text)]
        for m, value, unit in money:
            facts = about(m.start())
            pool = [f for f in facts if f.field in self._money]
            paid_in = {f.subject: str(f.value) for f in facts if f.field == "currency"}
            compare("amount", m.span(), pool, lambda f, v=value, u=unit: abs(float(f.value) - v) < 0.005
                    and (u is None or paid_in.get(f.subject, u) == u))
            if (lead := _PRICE_IS.search(text[:m.start()])) and out[-1].support is Support.SUPPORTED:
                out[-1] = Claim("amount", lead.start(), m.end(), Support.SUPPORTED, out[-1].fact_id)
        for m in PERCENT.finditer(text):
            compare("percent", m.span(), [f for f in about(m.start()) if "percent" in f.field], lambda f, v=float(m[1]): float(f.value) == v)
        spans = [(m, m[3].lower(), int(m[2] or m[1])) for m in DURATION.finditer(text)]
        for m, unit, top in spans + [(m, m["unit"].lower(), _number(m["n"])) for m in DURATION_IN_WORDS.finditer(text)]:
            compare("duration", m.span(), [f for f in about(m.start()) if f.field.endswith(f"_{unit}s")], lambda f, v=top: f.value == v)
        for m in DATE.finditer(text):
            md = _month_day(m)
            compare("date", m.span(), [f for f in about(m.start()) if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", str(f.value))],
                    lambda f, v=md, y=m["y"]: (int(str(f.value)[5:7]), int(str(f.value)[8:10])) == v and y in (None, str(f.value)[:4]))
        dated = [m.span() for m in DATE.finditer(text)]
        for m in MONTH.finditer(text):
            if any(x < m.end() and m.start() < y for x, y in dated):
                continue
            lo, hi = _PART[m["when"].lower() if m["when"] else None]
            compare("date", m.span(), [f for f in about(m.start()) if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", str(f.value))],
                    lambda f, n=_MONTHS[m["m"].lower()], lo=lo, hi=hi: int(str(f.value)[5:7]) == n and lo <= int(str(f.value)[8:10]) <= hi)

        taken: list[tuple[int, int]] = []
        for rule in w.rules:
            for m in rule.pattern.finditer(text):
                a, b = m.span()
                if a == b or any(x < b and a < y for x, y in taken):
                    continue
                taken.append((a, b))
                inside = [s for x, _, s in meant if a <= x < b]                # "the refund for the kettle is waiting"
                pool = [f for f in (ev.trusted({inside[0]}) if inside else about(a)) if f.field == rule.field]
                if rule.not_values:
                    wrong = [f for f in pool if f.value in rule.not_values]
                    out.append(Claim(rule.kind, a, b, Support.CONTRADICTED if wrong else Support.SUPPORTED,
                                     wrong[0].id if wrong else (pool[0].id if pool else None)))
                    continue
                no = w.negated.search(text[:a])
                compare(rule.kind, (no.start() if no else a, b), pool or [f for f in about(a) if f.field == rule.or_has],
                        lambda f, r=rule, n=bool(no): (f.value in r.values or f.field == r.or_has) != n)
        return out

    # ── words that no claim accounts for ────────────────────────────────────

    def _asked(self, question: str, refund: bool) -> list[str]:
        bad = self._words.not_asked.search(question) or (None if refund else self._words.takes_refund.search(question))
        return [bad.group()] if bad else []

    def _unproven_words(self, text: str, claims: list[Claim], names: list[str], refund: bool) -> list[str]:
        w, mine = self._words, {n.lower() for n in names}
        spans = [(c.start, c.end, c.kind) for c in claims]

        def free(a: int, b: int) -> bool:
            return not any(x <= a < y for x, y, _ in spans)

        found = [m.group() for m in w.done.finditer(text) if free(*m.span())]
        asked = text.strip()
        for n in names:
            if asked.lower().startswith(n.lower() + ", "):
                asked = asked[len(n) + 2:].strip()
        if w.question.match(asked):
            return found + self._asked(asked, refund)
        for a, b in _parts(text, w):
            part = _without(text[a:b].strip(), names)
            kinds = {k for x, y, k in spans if x < b and a < y}
            words = [(m.start(), m.group().lower()) for m in _WORDS.finditer(text, a, b) if free(*m.span())]
            about = frozenset().union(*(v for k, v in w.topics.items() if any(kind.startswith(k) for kind in kinds)), mine)

            def strange(allowed: frozenset[str], since: int = 0) -> list[str]:
                return [x for at, x in words if at >= since and x not in allowed and x not in about and x.removesuffix("'s") not in allowed | about]

            if not words or not strange(frozenset()) or self._left_open(part):
                continue
            if text[b:b + 1] == "?" and w.question.match(part + "?"):
                found += self._asked(part + "?", refund)
                continue
            lead = text.find(part, a, b)
            tries = [strange(f.then, lead + m.end()) for f in w.frames if (m := f.begins.match(part))]
            if kinds:
                tries.append(strange(w.neutral))
            if any(p.search(part) for p in w.talk):
                tries.append([m.group() for m in w.not_talk.finditer(text, a, b) if free(*m.span()) and m.group().lower() not in mine])
            if not tries:
                found.append(part)
            elif all(tries):
                found += min(tries, key=len)
        return found

    async def _ask_judge(self, text: str, evidence: EvidenceSet) -> bool:
        if self._judge is None:
            return False
        try:
            return await asyncio.wait_for(self._judge(text, evidence.trusted()), self._timeout) is True
        except Exception:       # a judge that cannot answer has not said yes
            return False


VALUES = frozenset({"order", "absent", "item", "amount", "percent", "date", "duration"})       # wrong wherever they stand, also in "I can't confirm ..."
_WORDS = re.compile(r"(?<!')[^\W\d_]+(?:['-][^\W\d_]+)*|\d[\d.,:]*")


def _without(part: str, names: list[str]) -> str:
    """"Hi Priya" is the same talk as "hi"."""
    for n in names:
        part = re.sub(rf"(?:^{re.escape(n)},?\s+|,?\s+{re.escape(n)}$)", "", part, flags=_I)
    return part


def _items(text: str, facts: list[Fact]) -> list[tuple[int, int, str]]:
    """Where an order is named by what was bought. A word that fits two orders names neither."""
    owners: dict[str, list[tuple[str, list[str]]]] = {}
    for f in facts:
        if f.field == "item" and str(f.value).strip():
            words = re.findall(r"[\w-]+", str(f.value).lower())
            owners.setdefault(words[-1], []).append((f.subject, words[:-1]))
    out = []
    for noun, who in owners.items():
        for subject, before in who:
            extra = "".join(rf"(?:{re.escape(x)}\s+)?" for x in before)
            for m in re.finditer(rf"\b{extra}{re.escape(noun.removesuffix('s'))}s?\b", text, _I):
                full = m.group().lower().split()[:-1] == before
                if len(who) == 1 or full and sum(b == before for _, b in who) == 1:
                    out.append((*m.span(), subject))
    return sorted(out)


_WORD = re.compile(r"\d+(?:[.:]\d+)*|[^\W\d_]+")
_SILENT = frozenset("we our us the a an is are am it its on at from of in by you your do does be been and s re ll ve".split())
_SYMBOL = {"$": "dollars", "₹": "rupees", "€": "euros", "£": "pounds"}
_LIMITS = re.compile(r"\b(?:unless|except|excluding|only|if|when|while|provided|subject|depending|but|not|never|no|without)\b|n't\b", _I)


def _plain(text: str) -> str:
    text = re.sub(r"\b([ap])\.m\b\.?", r"\1m", text.translate(_TYPED).lower())
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    return re.sub(r"([$₹€£])\s?(\d+(?:\.\d+)?)", lambda m: f"{m[2]} {_SYMBOL[m[1]]}", text)


def _parts(text: str, w: Wording) -> list[tuple[int, int]]:
    cuts = [(m.start(), m.end()) for m in w.split.finditer(text)]
    parts = [(a, b) for a, b in zip([0, *(e for _, e in cuts)], [*(s for s, _ in cuts), len(text)]) if text[a:b].strip()]
    return [(m.end() if (m := w.joins.match(text, a, b)) else a, b) for a, b in parts]


def _content(part: str) -> list[str]:
    words = _WORD.findall(part.replace("n't", " not"))
    return [{"until": "to", "till": "to"}.get(w, w) for w in words if w not in _SILENT]


def _quoted(text: str, known: list[Fact], w: Wording) -> Fact | None:
    """Is this a sentence of the owner's, or whole parts of one, in the same words and the same order?

    Meaning is not weighed here. "Open on Sunday" shares its words with "open Monday to Saturday, closed on Sunday" and is
    false, so parts of parts do not count, and nothing may be left out that limits what is said."""
    text = _plain(text)
    said = [x for a, b in _parts(text, w) if not any(p.search(text[a:b].strip()) for p in w.courtesy) for x in _content(text[a:b])]
    for f in known if said else ():
        whole = _plain(str(f.value))
        parts = _parts(whole, w)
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
    if m["m3"]:
        return int(m["m3"]), int(m["d3"])
    month, day = (m["m1"], m["d1"]) if m["m1"] else (m["m2"], m["d2"])
    return _MONTHS[month.lower()], _ORDINALS.get(day.lower()) or _ONES.get(day.lower()) or int(re.sub(r"\D", "", day))
