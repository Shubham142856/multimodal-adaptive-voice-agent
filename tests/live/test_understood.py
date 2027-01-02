"""What the line did to an order number, and what to do about it."""
import pytest

from src.control.session import Call, Message
from src.live.understood import understood

PRIYA = [{"order_id": "A81", "item": "Wireless headphones"}, {"order_id": "B207", "item": "Desk lamp"}, {"order_id": "E14", "item": "Kettle"}]


def calls(x):
    return [c.args["order_id"] for c in x if isinstance(c, Call)]


def notes(x):
    return " ".join(m.text for m in x if isinstance(m, Message))


@pytest.mark.parametrize("text,order", [
    ("Has order E81 been paid?", "A81"), ("Where is order V207?", "B207"), ("Order number a 81, please.", "A81"), ("What about B-207?", "B207"),
])
def test_a_number_that_the_line_bent_still_finds_its_order(text, order):
    x = understood(text, PRIYA, None)
    assert calls(x) == [order]


def test_the_model_is_told_when_a_number_was_repaired():
    assert "A81" in notes(understood("Has order E81 been paid?", PRIYA, None))
    assert notes(understood("Has order A81 been paid?", PRIYA, None)) == ""


def test_a_number_that_fits_two_orders_is_asked_about():
    two = [{"order_id": "B15", "item": "Scarf"}, {"order_id": "D15", "item": "Hat"}]
    x = understood("Where is order E15?", two, None)
    assert calls(x) == [] and "scarf" in notes(x) and "hat" in notes(x) and "ask" in notes(x).lower()


def test_somebody_elses_number_is_not_bent_into_one_of_the_callers():
    x = understood("What is in order D33?", PRIYA, None)
    assert calls(x) == [] and "D33" in notes(x)


def test_what_was_bought_is_enough():
    assert calls(understood("Where is my desk lamp, and the kettle?", PRIYA, None)) == ["B207", "E14"]
    assert understood("Hello there.", PRIYA, None) == []


def test_amounts_and_times_are_not_order_numbers():
    assert understood("I paid $149.99 on 3 January at 10 30.", PRIYA, None) == []


@pytest.mark.parametrize("text,order", [        # all of them written by a recogniser that listened to a phone line
    ("Has order at eighty one been paid?", "A81"), ("My order number is a eighty one.", "A81"), ("Has order a eighty one been paid?", "A81"),
    ("I'm calling about B two zero seven.", "B207"), ("Where is Auto Bee two Zero Seven?", "B207"), ("With order being two zero seven.", "B207"),
    ("What about order E four ten?", "E14"), ("What about order E for Tim?", "E14"), ("Can I return order E fourteen?", "E14"),
    ("I'm calling about B two oh seven.", "B207"), ("Has order at 81 been paid?", "A81"),
])
def test_numbers_that_come_as_words(text, order):
    assert calls(understood(text, PRIYA, None)) == [order]


@pytest.mark.parametrize("text", [
    "I have been waiting for fourteen days.", "It cost me fifty four dollars.", "I live at eighty one Main Street.", "Call me at ten thirty.",
    "I want two of them.", "I called you two or three times about it.", "It arrived on the fourteenth.", "We are four people.",
])
def test_other_numbers_are_left_alone(text):
    assert understood(text, PRIYA, None) == []


def test_a_bent_number_is_remembered_so_that_nobody_says_it_does_not_exist():
    bent = []
    understood("Has order E81 been paid?", PRIYA, None, lambda heard, order: bent.append((heard, order)))
    understood("Has order A81 been paid?", PRIYA, None, lambda heard, order: bent.append((heard, order)))
    assert bent == [("E81", "A81")]
