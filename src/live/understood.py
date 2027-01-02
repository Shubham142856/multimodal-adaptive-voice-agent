"""From what was heard to what was meant, before the model is asked.

A recogniser on a noisy line writes "E81" for "A81". The model cannot repair that: it does not know what sounds alike, and
it must not guess. Here the caller's own orders are compared with what was heard (``src.maths.identify``). Three things can
come of it: the order is looked up at once, the model is told to ask one short question, or it is told that this number
belongs to nobody on the line.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Sequence

from src.control.session import Call, Message
from src.maths.identify import heard_ids, identify, spoken_ids

from .ears import tidy


def _look_up(order: str) -> Call:
    return Call("get_order", {"order_id": order})


def understood(text: str, orders: Sequence[dict[str, Any]], about: str | None,
               bent: Callable[[str, str], None] = lambda heard, order: None) -> list[Call | Message]:
    """``about``: the order that was talked about last. It is three times as likely as another one.
    ``bent``: is told which number was heard for which order."""
    mine = {o["order_id"].upper(): o["item"] for o in orders}
    if not mine:
        return []
    prior = {i: 3.0 if i == about else 1.0 for i in mine}
    found: list[str] = []
    notes: list[Message] = []
    written = heard_ids(tidy(text))
    spoken = spoken_ids(text)
    for ways in [(w,) for w in written if not any(w in x for x in spoken)] + spoken:
        heard = ways[0]
        if exact := next((w for w in ways if w in mine), None):
            found.append(exact)
            continue
        m = identify(ways, list(mine), prior)
        if m.sure and m.order:
            found.append(m.order)
            bent(heard, m.order)
            notes.append(Message("note", f"The line is not clear. \"{heard}\" was order {m.order}, the {mine[m.order].lower()}. "
                                         f"Answer about order {m.order} and never say \"{heard}\"."))
        elif m.ask:
            what = " or ".join(f"the {mine[o].lower()}, order {o}" for o in m.ask)
            notes.append(Message("note", f"The line is not clear. \"{heard}\" could be {what}. Ask only " + ("which one is meant." if len(m.ask) > 1 else "whether that is the one.")))
        else:
            notes.append(Message("note", f"None of this caller's orders sounds like \"{heard}\". Say that you can't find an order {heard} "
                                         "under their name, and ask for the number again or for what they bought."))
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    found += [i for i, item in mine.items() if item.split()[-1].lower() in words or item.split()[-1].lower().rstrip("s") in words]
    return [*(_look_up(i) for i in dict.fromkeys(found)), *notes]
