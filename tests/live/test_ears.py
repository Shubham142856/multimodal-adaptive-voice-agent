"""Cutting the microphone into frames, and choosing who listens."""

import numpy as np
import pytest

from src.live.ears import Frames, Listeners, tidy


def test_network_packets_of_any_size_become_frames_of_one_size():
    f = Frames(512)
    out = [*f.push(b"\0" * 1000), *f.push(b"\0" * 1000), *f.push(b"\0" * 100)]
    assert [len(x) for x in out] == [1024, 1024]


@pytest.mark.parametrize("heard,meant", [
    ("I paid for order A 81.", "I paid for order A81."), ("order a81", "order A81"), ("Order B two zero seven", "Order B207"),
    ("order E fourteen", "order E14"), ("it is a 20 minute call", "it is a 20 minute call"), ("Order A eighty-one, please", "Order A81, please"),
    ("order number b-207", "order number B207"), ("I order a lot", "I order a lot"),
    ("I paid for order a 81, but it says unpaid.", "I paid for order A81, but it says unpaid."), ("order a 81 is late", "order A81 is late"),
    ("where is order a 81", "where is order A81"), ("I want to order a 20 dollar lamp", "I want to order a 20 dollar lamp"), ("order B two hundred seven", "order B207"),
])
def test_order_numbers_are_written_the_way_the_shop_writes_them(heard, meant):
    assert tidy(heard) == meant


class Says:
    def __init__(self, text=None):
        self.text, self.calls = text, 0

    async def transcribe(self, audio):
        self.calls += 1
        if self.text is None:
            raise RuntimeError("down")
        return self.text


async def test_when_one_recogniser_fails_the_next_one_listens():
    first, second = Says(), Says("hello")
    assert await Listeners([first, second]).transcribe(loud(900)) == "hello"


async def test_silence_is_not_sent_to_a_recogniser():
    """Recognisers invent words for silence ("Thank you.")."""
    only = Says("Thank you.")
    assert await Listeners([only]).transcribe(np.zeros(16000, "<i2").tobytes()) == ""
    assert only.calls == 0


def loud(ms):
    return (np.sin(np.arange(16 * ms) * .2) * 8000).astype("<i2").tobytes()


async def test_speech_is_sent():
    only = Says("hello")
    assert await Listeners([only]).transcribe(loud(900)) == "hello"
