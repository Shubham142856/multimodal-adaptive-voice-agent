"""How many colleagues, how many lines: Erlang's formulas, in use since 1917.

Load is measured in erlang: calls per hour times hours per call. Five erlang is
five people talking all the time. Five colleagues are still not enough for that,
because calls come at random and not one after the other.

Assumed: calls arrive independently, lengths vary a lot, nobody hangs up while
waiting. The last one makes the answer careful: real callers give up, so real
queues are a little shorter.
"""

from __future__ import annotations

import math


def all_busy(lines: int, load: float) -> float:
    """Share of calls that find every line taken and are turned away (Erlang B)."""
    b = 1.0
    for n in range(1, lines + 1):
        b = load * b / (n + load * b)
    return b


def must_wait(people: int, load: float) -> float:
    """Share of callers who have to wait for a person (Erlang C)."""
    if people <= load:
        return 1.0
    b = all_busy(people, load)
    return b / (1 - load / people * (1 - b))


def within(people: int, load: float, call_s: float, seconds: float) -> float:
    """Share of callers who reach a person within ``seconds``."""
    if people <= load:
        return 0.0
    return 1 - must_wait(people, load) * math.exp(-(people - load) * seconds / call_s)


def people_needed(calls_per_hour: float, minutes_each: float, answer_within_s: float = 20, share: float = 0.8) -> int:
    load = calls_per_hour * minutes_each / 60
    if load <= 0:
        return 0
    n = math.floor(load) + 1
    while within(n, load, minutes_each * 60, answer_within_s) < share:
        n += 1
    return n


def lines_needed(calls_per_hour: float, minutes_each: float, lost: float = 0.01) -> int:
    load, n = calls_per_hour * minutes_each / 60, 0
    while all_busy(n, load) > lost:
        n += 1
    return n
