"""Waiting that is learned from calls."""
import random

from src.live.patience import Patience


def test_without_calls_it_follows_the_start_values(tmp_path):
    p = Patience(tmp_path / "p.json")
    assert p.wait(0.95) < 400 < p.wait(0.3) <= 1800


def test_callers_who_think_longer_are_given_more_time_and_it_is_remembered(tmp_path):
    rng, p = random.Random(1), Patience(tmp_path / "p.json")
    before = p.wait(0.5)
    p.learn([(0.4, rng.lognormvariate(7.0, 0.4), False) for _ in range(200)] + [(0.9, 300, True) for _ in range(200)])
    assert p.wait(0.5) > before + 100
    assert Patience(tmp_path / "p.json").wait(0.5) == p.wait(0.5)


def test_scores_are_corrected_only_when_there_is_enough_to_learn_from(tmp_path):
    rng, p = random.Random(2), Patience(None)
    few = [(0.9, 500, rng.random() < 0.5) for _ in range(40)]
    p.learn(few)
    assert p.finished(0.9) == 0.9
    p.learn([(s, 500.0, rng.random() < s / 2) for s in (rng.random() for _ in range(1500))])           # twice as sure as it should be
    assert 0.35 < p.finished(0.9) < 0.6


def test_a_damaged_file_does_not_stop_a_call(tmp_path):
    (tmp_path / "p.json").write_text("{")
    assert Patience(tmp_path / "p.json").wait(None) > 0
