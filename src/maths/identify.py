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


def identify(heard: str, orders: Sequence[str], prior: Mapping[str, float] | None = None,
             unknown: float = 0.05, wrong_costs: float = 20) -> Meant:
    """``prior``: how likely each order is before listening (the one just talked about, the newest one)."""
    said = _clean(heard)
    mine = list(dict.fromkeys(o.upper() for o in orders))
    if not said or not mine:
        return Meant(None, 0.0, False)
    weight = {o: max(1e-6, (prior or {}).get(o, 1.0)) for o in mine}
    total = sum(weight.values())
    score = {o: (1 - unknown) * weight[o] / total * channel(said, _clean(o)) for o in mine}
    nobody = unknown
    for c in said:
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
