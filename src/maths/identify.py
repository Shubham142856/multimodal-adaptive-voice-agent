"""Which order did the caller mean? The noisy-channel answer.

A recogniser writes down what it heard, not what was said: "E81" for "A81", "50"
for "15". Shannon's way round: for every order this caller really has, ask how
likely the line would turn it into what was heard, weigh it with how likely that
order was in the first place, and compare (Bayes).

    P(order | heard)  is proportional to  P(heard | order) * P(order)

"None of these" is always one of the candidates, so a number that belongs to
nobody here is not bent into one that does.

Whether to go on or to ask follows from costs, not from a threshold somebody liked:
asking costs one short question, going on with the wrong order costs
``wrong_costs`` times as much.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Mapping, Sequence

# Names of letters and digits that share their vowel or differ in one consonant. English as spoken on a phone.
_ALIKE = ("BCDEGPTVZ3", "A8HJK", "AE", "FSX", "MN", "IY59", "QUW2", "O0", "IL1", "SC6", "4F")
_SAME, _ALIKE_P, _OTHER, _GONE, _EXTRA = 0.90, 0.03, 0.002, 0.02, 0.01
_TEEN, _SWAP = 0.05, 0.003          # fifteen and fifty; 81 and 18
_STRANGER = 1 / 26                  # a letter nobody can predict; a digit is 1/10


@dataclass(frozen=True)
class Meant:
    order: str | None                # the most likely one, if any of them is
    p: float
    sure: bool                       # go on without asking
    ask: tuple[str, ...] = ()        # otherwise: read these out


def identify(heard: str | Sequence[str], orders: Sequence[str], prior: Mapping[str, float] | None = None,
             unknown: float = 0.05, wrong_costs: float = 20) -> Meant:
    """``heard``: one reading, or all readings of the same sounds ("E four ten" is E410 or E14).
    ``prior``: how likely each order is before listening (the one just talked about, the newest one)."""
    ways = [w for w in map(_clean, [heard] if isinstance(heard, str) else heard) if w]
    mine = list(dict.fromkeys(o.upper() for o in orders))
    if not ways or not mine:
        return Meant(None, 0.0, False)
    weight = {o: max(1e-6, (prior or {}).get(o, 1.0)) for o in mine}
    total = sum(weight.values())
    score = {o: (1 - unknown) * weight[o] / total * max(channel(w, _clean(o)) for w in ways) for o in mine}
    nobody = unknown
    for c in min(ways, key=len):
        nobody *= 0.1 if c.isdigit() else _STRANGER
    whole = nobody + sum(score.values())
    best = max(mine, key=score.__getitem__)
    p = score[best] / whole
    if nobody >= score[best]:
        return Meant(None, nobody / whole, False)
    if (1 - p) * wrong_costs <= 1:
        return Meant(best, p, True)
    near = sorted((o for o in mine if score[o] >= 0.2 * score[best]), key=lambda o: -score[o])
    return Meant(best if len(near) == 1 else None, p, False, tuple(near[:3]))


def channel(heard: str, said: str) -> float:
    """P(heard | said): the sum over all ways in which one can have become the other."""
    @lru_cache(None)
    def go(i: int, j: int) -> float:
        if i == len(heard) and j == len(said):
            return 1.0
        p = 0.0
        if i < len(heard) and j < len(said):
            p += _swap_p(said[j], heard[i]) * go(i + 1, j + 1)
        if j < len(said):
            p += _GONE * go(i, j + 1)
        if i < len(heard):
            p += _EXTRA * go(i + 1, j) * (0.1 if heard[i].isdigit() else _STRANGER)
        two, real = heard[i:i + 2], said[j:j + 2]
        if len(two) == len(real) == 2 and two != real and (two + real).isdigit():
            if _sounds_teen(two, real):
                p += _TEEN * go(i + 2, j + 2)
            elif two == real[::-1]:
                p += _SWAP * go(i + 2, j + 2)
        return p
    return go(0, 0)


def _swap_p(said: str, heard: str) -> float:
    if said == heard:
        return _SAME
    return _ALIKE_P if any(said in g and heard in g for g in _ALIKE) else _OTHER


def _sounds_teen(a: str, b: str) -> bool:
    """13 and 30, 14 and 40 ... 19 and 90."""
    for x, y in ((a, b), (b, a)):
        if x[0] == "1" and y[1] == "0" and x[1] == y[0] and x[1] in "3456789":
            return True
    return False


_JOINED = re.compile(r"(?<![\w.,$£€₹])([A-Za-z]{1,3})-?(\d{2,6})(?![\w%]|[.,]\d)")
_AFTER = re.compile(r"\b(?:order|reference|ref|parcel)\s*(?:number|no\.?|id)?\s*(?:is\s+|was\s+)?[:#]?\s*"
                    r"((?:[A-Za-z][\s.-]{1,2})?[A-Za-z]{0,2}-?\d(?:[\s-]?\d){1,5})(?![\w%]|[.,]\d)", re.I)


def heard_ids(text: str) -> list[str]:
    """Everything in a sentence that can only be an order number, in the order it was said."""
    found = [(m.start(1), _clean(m[1])) for m in _AFTER.finditer(text)]
    taken = [(m.start(1), m.end(1)) for m in _AFTER.finditer(text)]
    found += [(m.start(), _clean(m[0])) for m in _JOINED.finditer(text) if not any(a <= m.start() < b for a, b in taken)]
    return list(dict.fromkeys(x for _, x in sorted(found)))


def _clean(x: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", x.upper())


# ── numbers that come as words ──────────────────────────────────────────────
# A telephone takes away everything above 3400 Hz, and with it the difference between "B" and "be". Recognisers then write
# words: "order at eighty one", "B two zero seven", "E four ten". So words are read by their sound.

_LETTERS = {w: letter for letter, words in {
    "A": "a ay hey eh at hay", "B": "b be bee being", "C": "c see sea", "D": "d dee", "E": "e he ee eat each", "F": "f eff ef", "G": "g gee",
    "H": "h aitch", "I": "i eye", "J": "j jay", "K": "k kay", "L": "l el ell", "M": "m em", "N": "n en", "O": "o oh owe", "P": "p pee pea",
    "Q": "q cue queue", "R": "r are our", "S": "s ess as", "T": "t tea tee", "U": "u you", "V": "v vee we", "X": "x ex", "Y": "y why", "Z": "z zee zed",
}.items() for w in words.split()}
_ONLY_LETTERS = frozenset("b c d e f g h j k l m n p q r s t u v x y z bee dee gee jay kay zee zed aitch".split())
_DIGITS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                           "seventeen eighteen nineteen".split())}
_DIGITS |= {w: str(i * 10) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_SOUNDS = {"oh": "0", "o": "0", "to": "2", "too": "2", "for": "4", "won": "1", "ate": "8"}         # only inside a number
_TEEN_WORDS = frozenset("teen ten tim team tin".split())
_CONTEXT = frozenset("order auto number numbers reference ref parcel about".split())
_UNITS = frozenset("""dollar dollars rupee rupees euro euros pound pounds cent cents percent day days week weeks month months year years hour hours
    minute minutes second seconds time times people person street road avenue am pm o'clock items pieces of or st nd rd th january february march april
    may june july august september october november december""".split())


def spoken_ids(text: str) -> list[tuple[str, ...]]:
    """All readings of everything that sounds like an order number and is not written as one."""
    words = re.findall(r"[a-z]+(?:'[a-z]+)?|\d+", text.lower())
    out, i = [], 0
    while i < len(words):
        if words[i] not in _DIGITS and not words[i].isdigit():
            i += 1
            continue
        start = i
        while i < len(words) and (words[i] in _DIGITS or words[i].isdigit() or i > start and words[i] in _SOUNDS or words[i] in _TEEN_WORDS and i > start):
            i += 1
        run, before = words[start:i], words[:start]
        if before and before[-1] == "for" and len(before) > 1 and before[-2] in _ONLY_LETTERS:
            run, before = ["for", *run], before[:-1]
        if i < len(words) and words[i] in _UNITS:
            continue
        last = before[-1] if before else ""
        told = any(w in _CONTEXT for w in before[-4:])
        letter = _LETTERS.get(last, "") if last in _ONLY_LETTERS or told else ""
        if not letter and last in _LETTERS and not told or not letter and not told:
            continue
        if ways := [w for w in _readings(run) if 2 <= len(w) <= 6]:
            out.append(tuple(letter + w for w in ways))
    for m in re.finditer(r"\b([b-z]|a(?= for))[ -](?:for|four) (?:tim|team|teen|tin)\b", text, re.I):          # no number word is left in it
        out.append((m[1].upper() + "14",))
    return out


def _readings(run: list[str]) -> list[str]:
    """Digit by digit ("two zero seven"), in tens ("eighty one"), and with a "teen" that was heard as "ten"."""
    def tens(ws: list[str]) -> str:
        got, k = "", 0
        while k < len(ws):
            d = _DIGITS.get(ws[k]) or _SOUNDS.get(ws[k]) or (ws[k] if ws[k].isdigit() else "")
            if len(d) == 2 and d[1] == "0" and ws[k] in _DIGITS and d != "10" and k + 1 < len(ws) and len(n := _DIGITS.get(ws[k + 1], "")) == 1 and n != "0":
                d, k = d[0] + n, k + 1
            got, k = got + d, k + 1
        return got
    ways = [tens(run)]
    if len(run) > 1 and run[-1] in _TEEN_WORDS and len(unit := _DIGITS.get(run[-2]) or _SOUNDS.get(run[-2], "")) == 1:
        ways.append(tens(run[:-2]) + "1" + unit)
    return list(dict.fromkeys(ways))


def spelled(text: str) -> str:
    """The digits in a run of spoken numbers: "four eighty two, nine ten" is 482910, "double eight" is 88."""
    words, run = re.findall(r"[a-z]+|\d+", text.lower()), []
    for i, w in enumerate(words):
        times = {"double": 2, "triple": 3}.get(words[i - 1] if i else "", 1)
        if w in _DIGITS or w.isdigit() or run and w in ("oh", "o"):
            run += [w] * times
        elif w not in ("double", "triple") and run:
            break
    return _readings(run)[0] if run else ""
