"""The screen shows "$149.99 for A81". The voice needs something it cannot misread."""

import pytest
from src.control.speakable import speakable


@pytest.mark.parametrize("written, spoken", [
    ("$149.99", "149 dollars and 99 cents"),
    ("$20", "20 dollars"),
    ("$1.00", "1 dollar"),
    ("$0.50", "50 cents"),
    ("₹1,49,999.00", "149999 rupees"),
    ("₹1,500.50", "1500 rupees and 50 paise"),
    ("Returns are open for 30 days.", "Returns are open for 30 days."),
    ("It arrived on 2026-09-05.", "It arrived on September 5."),
    ("20% off", "20 percent off"),
])
def test_values_are_written_out(written, spoken):
    assert speakable(written) == spoken


def test_order_numbers_are_spelled():
    assert speakable("I found order A81.") == "I found order A, 8, 1."
    assert speakable("Order B207 is here.") == "Order B, 2, 0, 7 is here."


def test_ordinary_words_and_numbers_are_left_alone():
    for text in ("We open at 9 tomorrow.", "I have 2 orders here.", "Order is a nice word."):
        assert speakable(text) == text
