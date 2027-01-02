"""Which order did the caller mean, when the line was bad?"""
import pytest

from src.maths.identify import heard_ids, identify

MINE = ["A81", "B207", "E14"]


def test_a_clear_number_is_taken():
    r = identify("A81", MINE)
    assert r.order == "A81" and r.sure and r.p > 0.99


@pytest.mark.parametrize("heard,meant", [("E81", "A81"), ("D207", "B207"), ("P207", "B207"), ("881", "A81"), ("A8 1", "A81"), ("B2O7", "B207")])
def test_letters_that_sound_alike_are_understood(heard, meant):
    assert identify(heard, MINE).order == meant


def test_two_orders_that_sound_alike_lead_to_a_question():
    r = identify("E14", ["B14", "D14"])
    assert not r.sure and set(r.ask) == {"B14", "D14"}


def test_a_number_that_belongs_to_nobody_here_is_not_bent_into_one():
    r = identify("X999", MINE)
    assert r.order is None and not r.sure and r.ask == ()
    assert identify("D33", MINE).order is None


def test_swapped_digits_are_not_mixed_up():
    assert identify("A81", ["A81", "A18"]).sure
    assert identify("A80", ["A18", "B207"]).order == "A18"                # eighty, eighteen


def test_fifteen_and_fifty():
    r = identify("A50", ["A15", "B207"])
    assert r.order == "A15"


def test_an_expensive_mistake_needs_more_certainty():
    cheap, dear = identify("E81", ["A81", "B207"], wrong_costs=3), identify("E81", ["A81", "B207"], wrong_costs=2000)
    assert cheap.sure and not dear.sure and dear.ask == ("A81",)


def test_numbers_are_found_in_a_sentence():
    assert heard_ids("Hi, I paid for order E 81, but it says unpaid") == ["E81"]
    assert heard_ids("where is my order number 207") == ["207"]
    assert heard_ids("I paid 149.99 dollars on 3 May") == []
    assert heard_ids("my reference is B-207 please") == ["B207"]
