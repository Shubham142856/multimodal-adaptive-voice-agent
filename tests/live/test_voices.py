"""The voice: pieces, rates, stored lines, and what happens when it fails."""

import json

import httpx
import numpy as np
import pytest

from src.control.providers import ProviderError
from src.live.voices import HostedVoice, StoredLines, Voices, breaths, in_words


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


@pytest.mark.parametrize("written,spoken", [
    ("The payment of 149 dollars and 99 cents went through.", "The payment of one hundred forty nine dollars and ninety nine cents went through."),
    ("It was delivered on 3 January.", "It was delivered on the third of January."),
    ("It arrives on 21 March.", "It arrives on the twenty first of March."),
    ("September 30", "the thirtieth of September"),
    ("Order B, 2, 0, 7, is here.", "Order B, two, zero, seven, is here."),
    ("12 percent of 20,005", "twelve percent of twenty thousand five"),
    ("No figures here.", "No figures here."),
])
def test_figures_as_words_for_voices_that_would_read_them_in_hindi(written, spoken):
    """Found by transcribing: hf_alpha read "$149.99" as "unchas ... ninyanabe", and the date wrong."""
    assert in_words(written) == spoken


def hosted(seen, seconds=1.0, voice="af_heart"):
    def answer(request):
        seen.append(json.loads(request.content))
        x = (np.sin(2 * np.pi * 200 * np.arange(int(24000 * seconds)) / 24000) * 9000).astype("<i2")
        return httpx.Response(200, content=x.tobytes(), headers={"content-type": "audio/pcm;rate=24000"})
    return HostedVoice("https://x.example", "k", "m", voice, client=httpx.AsyncClient(transport=httpx.MockTransport(answer)))


async def test_a_changed_pitch_keeps_the_length_and_a_changed_pace_keeps_the_pitch():
    """Higher by an octave: asked to speak half as fast, then played twice as fast."""
    seen = []
    v = hosted(seen).like("af_heart", pace=1, pitch=12)
    x = np.frombuffer(b"".join(await all_of(v)), "<i2").astype(float)
    assert seen[0]["speed"] == 0.5 and abs(len(x) - 12000) < 400              # the service would have sent twice as much
    crossings = np.sum(np.diff(np.signbit(x))) / 2 / (len(x) / 24000)
    assert 380 < crossings < 420
    seen.clear()
    await all_of(hosted(seen).like("af_heart", pace=1.2, pitch=0))
    assert seen[0]["speed"] == 1.2


async def test_a_hindi_voice_gets_words_and_an_english_one_gets_figures():
    seen = []
    await all_of(hosted(seen).like("hf_alpha"), "It costs 20 dollars.")
    await all_of(hosted(seen).like("bf_emma"), "It costs 20 dollars.")
    assert [s["input"] for s in seen] == ["It costs twenty dollars.", "It costs 20 dollars."]
    assert [s["voice"] for s in seen] == ["hf_alpha", "bf_emma"]
