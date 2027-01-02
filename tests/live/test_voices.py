"""The voice: pieces, rates, stored lines, and what happens when it fails."""

import asyncio
import json
import time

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


def test_a_sentence_without_a_comma_is_cut_before_and_or_but_and_keeps_its_tone_up():
    assert breaths("Your desk lamp is in transit and should arrive on 3 January.") == ["Your desk lamp is in transit,", "and should arrive on 3 January."]
    assert breaths("It is black and white.") == ["It is black and white."]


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


async def test_a_voice_that_was_refused_is_not_asked_again_for_every_sentence():
    """No credit left: the stand-in speaks, and the caller does not wait for a refusal each time."""
    asked = []

    class Broke:
        async def stream(self, text):
            asked.append(text)
            raise ProviderError("refused", "hosted", "402")
            yield b""
    now = [0.0]
    v = Voices([Broke(), Tone()], clock=lambda: now[0])
    for text in ("One.", "Two.", "Three."):
        assert await all_of(v, text)
    assert asked == ["One."]
    now[0] = 400
    assert await all_of(v, "Four.") and asked == ["One.", "Four."]            # the account may have been filled again


async def test_a_line_that_a_stand_in_spoke_is_not_kept_as_the_chosen_voice(tmp_path):
    """Otherwise one outage would leave the greeting in the wrong voice for good."""
    chosen = Tone(fail_after=0)
    for _ in range(2):
        assert await all_of(StoredLines(Voices([chosen, Tone()]), tmp_path, "abby", ["Hello."]))
    assert chosen.calls == 2 and not list(tmp_path.glob("*.pcm"))


async def test_calls_share_what_is_known_about_a_voice_and_somebody_is_told():
    told, rests, broke = [], {}, Tone()

    async def no(text):
        broke.calls += 1
        raise ProviderError("refused", "hosted", "402 no credit")
        yield b""
    broke.stream = no
    for _ in range(2):
        await all_of(Voices({"hosted": broke, "here": Tone()}, rests=rests, tell=lambda name, problem: told.append((name, str(problem or "")))))
    assert broke.calls == 1 and told == [("hosted", "hosted: refused 402 no credit"), ("here", ""), ("here", "")]


def test_a_sentence_without_a_comma_is_cut_before_a_date_or_a_thing():
    assert breaths("Order K, one hundred was delivered on the twenty-eighth of December.") == ["Order K, one hundred was delivered,", "on the twenty-eighth of December."]
    assert breaths("I've asked a colleague to approve the refund for the wireless headphones.")[-1] == "for the wireless headphones."
    assert breaths("Your steel bottle is on the way.") == ["Your steel bottle is on the way."]                  # "is, on the way" is no speech


def test_no_cut_tears_a_hole_into_a_sentence():
    """The next piece has to be ready before the one before it has been heard."""
    from src.live.voices import holes
    for text in ("Yes, and the payment for the noise cancelling wireless headphones that you bought last week went through without any trouble at all.",
                 "The payment for the wireless headphones went through, but the order still shows as unpaid, and a colleague has been asked to look at it on the fifth of January."):
        assert holes(breaths(text)) == 0, breaths(text)


def test_an_amount_is_never_split():
    t = "The cotton saree cost two thousand four hundred and ninety-nine rupees."
    assert breaths(t) == [t]


def test_a_short_sentence_goes_ahead_of_the_next():
    assert breaths("Thank you, Asha. What can I do for you?") == ["Thank you, Asha.", "What can I do for you?"]
