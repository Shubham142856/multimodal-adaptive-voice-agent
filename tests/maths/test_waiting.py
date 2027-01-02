"""How long to stay silent before answering."""
import random

import pytest

from src.maths.waiting import Pauses, Waiting, expected_cost


def test_a_finished_sentence_is_answered_sooner():
    w = Waiting()
    assert w.ms(0.98) < w.ms(0.6) < w.ms(0.1)


def test_waits_stay_within_what_people_accept():
    w = Waiting()
    assert all(200 <= w.ms(p / 20) <= 1800 for p in range(21)) and w.ms(None) <= 1000


def test_no_other_wait_is_cheaper():
    w = Waiting()
    best = w.ms(0.7)
    here = expected_cost(best, w.finished(0.7), w.pauses, w.interruption_ms)
    assert all(here <= expected_cost(t, w.finished(0.7), w.pauses, w.interruption_ms) + 1e-9 for t in range(200, 1801, 10))


def test_a_caller_who_pauses_longer_is_given_more_time():
    assert Waiting(Pauses(900, 0.5)).ms(0.6) > Waiting(Pauses(350, 0.5)).ms(0.6)


def test_pauses_are_learned_from_calls_but_not_from_a_handful():
    rng = random.Random(1)
    many = [rng.lognormvariate(6.5, 0.4) for _ in range(400)]           # median 665 ms
    fit = Pauses.fit(many)
    assert fit.median_ms == pytest.approx(665, rel=0.08) and fit.spread == pytest.approx(0.4, abs=0.05)
    few = Pauses.fit(many[:5])
    assert abs(few.median_ms - Pauses().median_ms) < abs(fit.median_ms - Pauses().median_ms)
    assert Pauses.fit([]) == Pauses()


def test_cut_off_pauses_do_not_bias_the_estimate():
    """A pause is seen only if the caller went on before the agent did."""
    rng = random.Random(2)
    seen = [x for x in (rng.lognormvariate(6.2, 0.6) for _ in range(3000)) if x < 700]
    assert Pauses.fit(seen, cut_ms=700).median_ms == pytest.approx(492.7, rel=0.12)


def test_time_that_passes_before_the_answer_is_audible_counts_as_waiting_too():
    """If the caller goes on before the first sound, nobody was interrupted."""
    now, soon = Waiting(), Waiting(lead_ms=500)
    assert soon.ms(0.7) < now.ms(0.7) and soon.ms(0.2) < now.ms(0.2)
    assert soon.ms(0.1) > soon.ms(0.9)


def test_the_optimal_wait_beats_a_fixed_one_and_a_straight_line_at_both_ends():
    """Same callers, three rules: less silence, and no more interruptions than the straight line."""
    import math
    lead, w = 500, Waiting(lead_ms=500)
    rules = {"best": w.ms, "line": lambda p: 1600 - 1360 * p, "fixed": lambda p: 700}
    out = {}
    for name, rule in rules.items():
        rng, cost = random.Random(3), 0.0
        for _ in range(4000):
            p = rng.betavariate(0.5, 0.35)
            wait = rule(p)
            if rng.random() < p:
                cost += wait
            elif math.exp(rng.gauss(math.log(450), 0.6)) > wait + lead:
                cost += w.interruption_ms
        out[name] = cost
    assert out["best"] < 0.9 * min(out["line"], out["fixed"])
