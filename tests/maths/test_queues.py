"""How many people, how many lines."""
import pytest

from src.maths.queues import all_busy, must_wait, people_needed, lines_needed, within


def test_erlang_b_and_c_match_published_tables():
    assert all_busy(10, 5) == pytest.approx(0.0184, abs=1e-4)            # 5 erlang, 10 lines
    assert must_wait(10, 7) == pytest.approx(0.2217, abs=1e-3)
    assert must_wait(1, 0.5) == pytest.approx(0.5)                       # one person: the share of time they are busy


def test_too_few_people_means_everybody_waits():
    assert must_wait(2, 3) == 1 and within(2, 3, 300, 20) == 0


def test_staff_for_a_usual_call_centre():
    n = people_needed(calls_per_hour=100, minutes_each=3, answer_within_s=20, share=0.8)
    assert n == 8                                                        # 5 erlang
    assert within(n, 5, 180, 20) >= 0.8 > within(n - 1, 5, 180, 20)
    assert people_needed(0, 3) == 0


def test_lines_so_that_few_hear_a_busy_tone():
    n = lines_needed(calls_per_hour=60, minutes_each=2, lost=0.01)
    assert all_busy(n, 2) <= 0.01 < all_busy(n - 1, 2)
