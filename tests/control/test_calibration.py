"""Scores that mean something: 0.8 should be right about 80% of the time."""

import random

import pytest
from src.control.calibration import (Logistic, conformal_threshold, ece, isotonic, smallest_n)


def overconfident(n, seed):
    rng = random.Random(seed)
    xs, ys = [], []
    for _ in range(n):
        raw = rng.random()
        xs.append(raw)
        ys.append(1 if rng.random() < 0.25 + 0.5 * raw else 0)
    return xs, ys


def test_ece_is_zero_for_a_perfect_forecaster_and_large_for_a_bluffer():
    assert ece([1.0, 1.0, 0.0], [1, 1, 0]) == 0
    assert ece([0.99] * 10, [0] * 10) == pytest.approx(0.99)


def test_logistic_calibration_lowers_error_on_data_it_has_not_seen():
    xs, ys = overconfident(800, 1)
    tx, ty = overconfident(800, 2)
    m = Logistic.fit([[x] for x in xs], ys)
    assert ece([m.predict([x]) for x in tx], ty) < 0.6 * ece(tx, ty)


def test_logistic_learns_which_signal_matters():
    rng = random.Random(3)
    rows = [[rng.random(), rng.random()] for _ in range(600)]
    ys = [1 if rng.random() < r[0] else 0 for r in rows]
    m = Logistic.fit(rows, ys)
    assert m.weights[0] > 3 * abs(m.weights[1])


def test_isotonic_never_ranks_a_lower_score_above_a_higher_one():
    xs, ys = overconfident(300, 4)
    f = isotonic(xs, ys)
    out = [f(i / 50) for i in range(51)]
    assert out == sorted(out)


def test_threshold_keeps_the_rate_of_wrong_actions_at_or_below_the_target():
    """Average over many draws, because the guarantee is an average."""
    alpha, rates = 0.10, []
    for seed in range(60):
        xs, ys = overconfident(400, seed)
        t = conformal_threshold(xs, ys, alpha)
        tx, ty = overconfident(400, 10_000 + seed)
        rates.append(sum(1 for x, y in zip(tx, ty) if x >= t and not y) / len(tx))
    assert sum(rates) / len(rates) <= alpha + 0.01


def test_threshold_acts_as_often_as_the_target_allows():
    xs, ys = overconfident(400, 7)
    assert conformal_threshold(xs, ys, 0.30) < conformal_threshold(xs, ys, 0.05)


def test_too_little_data_gives_no_threshold_instead_of_a_made_up_one():
    assert conformal_threshold([0.9] * 24, [1] * 24, alpha=0.01) is None
    assert smallest_n(0.01) == 99
    assert smallest_n(0.05) == 19
