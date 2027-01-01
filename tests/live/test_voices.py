"""The voice: pieces, rates, stored lines, and what happens when it fails."""

import httpx
import numpy as np
import pytest

from src.control.providers import ProviderError
from src.live.voices import HostedVoice, StoredLines, Voices, breaths


def test_long_sentences_are_voiced_in_breaths_so_the_first_sound_comes_early():
    assert breaths("The payment of 149 dollars went through, but the order still shows as unpaid.") == [
        "The payment of 149 dollars went through,", "but the order still shows as unpaid."]


def test_an_order_number_is_never_split():
    assert breaths("I found order A, 8, 1, and it is on its way to you now.") == ["I found order A, 8, 1, and it is on its way to you now."]


class Tone:
    def __init__(self, fail_after=None):
        self.fail_after, self.calls = fail_after, 0

    async def stream(self, text):
        self.calls += 1
        for i in range(3):
            if i == self.fail_after:
                raise ProviderError("unavailable", "tone")
            yield bytes(480)


async def all_of(voice, text="Hello."):
    return [p async for p in voice.stream(text)]


async def test_a_voice_that_fails_before_the_first_sound_is_replaced():
    assert len(await all_of(Voices([Tone(fail_after=0), Tone()]))) == 3


async def test_a_voice_that_fails_in_the_middle_is_not_replaced():
    """Starting again in another voice would repeat half a sentence."""
    spare = Tone()
    with pytest.raises(ProviderError):
        await all_of(Voices([Tone(fail_after=1), spare]))
    assert spare.calls == 0


async def test_fixed_lines_are_voiced_once_and_then_read_from_disk(tmp_path):
    tone = Tone()
    stored = StoredLines(tone, tmp_path, "heart", ["Hello."])
    first = b"".join(await all_of(stored))
    assert b"".join(await all_of(StoredLines(tone, tmp_path, "heart", ["Hello."]))) == first and tone.calls == 1


async def test_a_sentence_about_a_customer_is_never_written_to_disk(tmp_path):
    await all_of(StoredLines(Tone(), tmp_path, "heart", ["Hello."]), "Your order A81 is late.")
    assert not list(tmp_path.iterdir())


async def test_hosted_sound_at_another_rate_arrives_at_24_khz():
    second = (np.sin(np.arange(44100) * .05) * 9000).astype("<i2").tobytes()
    reply = httpx.Response(200, content=second, headers={"content-type": "audio/pcm;rate=44100;channels=1"})
    v = HostedVoice("http://x", "k", "m", "v", client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: reply)))
    assert abs(len(b"".join(await all_of(v))) / 2 - 24000) < 30


async def test_hosted_refusal_is_an_error():
    v = HostedVoice("http://x", "k", "m", "v", client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(402, text="no credit"))))
    with pytest.raises(ProviderError):
        await all_of(v)
