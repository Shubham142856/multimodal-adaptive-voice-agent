"""Known results from statistics, so that a mistake in the formula cannot hide."""
import random

import pytest

from src.maths.bounds import Sequential, interval, paired_p, rate_upper, trials_needed, upper_rate


def test_no_failure_in_30_still_allows_almost_ten_percent():
    assert upper_rate(0, 30) == pytest.approx(1 - 0.05 ** (1 / 30), abs=1e-9)
    assert 0.095 < upper_rate(0, 30) < 0.096


def test_exact_interval_matches_published_values():
    lo, hi = interval(10, 100)                    # Clopper and Pearson, 95%
    assert lo == pytest.approx(0.0490, abs=1e-3) and hi == pytest.approx(0.1762, abs=1e-3)
    assert interval(0, 10)[0] == 0 and interval(10, 10)[1] == 1


def test_one_percent_needs_299_clean_trials():
    assert trials_needed(0.01) == 299 and upper_rate(0, 299) <= 0.01 < upper_rate(0, 298)


def test_a_paired_comparison_counts_only_the_cases_that_differ():
    assert paired_p(0, 6) == pytest.approx(2 / 64) and paired_p(3, 3) == 1 and paired_p(0, 0) == 1


def test_a_sequential_test_stops_early_and_keeps_its_error_rates():
    rng, wrong, used = random.Random(3), 0, []
    for _ in range(400):                          # a good system: 2% failures, where 10% would be unacceptable
        t = Sequential(good=0.02, bad=0.10)
        while t.verdict is None:
            t.add(rng.random() >= 0.02)
        wrong, used = wrong + (t.verdict == "bad"), [*used, t.n]
    assert wrong / 400 <= 0.08 and sum(used) / 400 < 120
    t = Sequential(good=0.02, bad=0.10)
    while t.verdict is None:
        t.add(False)
    assert t.verdict == "bad" and t.n <= 3


def test_few_calls_give_a_careful_rate():
    assert rate_upper(0, 1.0) == pytest.approx(2.9957, abs=1e-3)          # the rule of three
    assert rate_upper(100, 10) > 10 and rate_upper(1000, 100) < 10.6
