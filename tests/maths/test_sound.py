"""The physics between a mouth and a recogniser."""
import numpy as np
import pytest

from src.maths.sound import (add_noise, echo_delay, high_pass, level_db, mulaw_decode, mulaw_encode, noise, phone_line, resample, room, snr_db)

RATE = 16000


def tone(hz, seconds=1.0, rate=RATE, amp=0.3):
    return (amp * np.sin(2 * np.pi * hz * np.arange(int(rate * seconds)) / rate)).astype("float32")


def test_level_of_a_sine():
    assert level_db(tone(440, amp=1.0)) == pytest.approx(-3.01, abs=0.05) and level_db(np.zeros(100)) == -120


def test_noise_is_added_at_the_wanted_distance():
    x = tone(300)
    for want in (0, 10, 20):
        n = add_noise(x, noise("fan", len(x), seed=1), want) - x
        assert level_db(x) - level_db(n) == pytest.approx(want, abs=0.1)


def test_a_fan_is_low_and_hiss_is_not():
    def low(kind):
        s = np.abs(np.fft.rfft(noise(kind, RATE, seed=2))) ** 2
        return s[:300].sum() / s.sum()
    assert low("fan") > 0.8 > 0.2 > low("hiss")


def test_the_phone_line_cuts_what_a_phone_cuts():
    keep = level_db(phone_line(tone(1000))) - level_db(tone(1000))
    assert abs(keep) < 1
    assert level_db(phone_line(tone(80))) < level_db(tone(80)) - 15
    assert level_db(phone_line(tone(6000))) < level_db(tone(6000)) - 20


def test_mulaw_matches_the_standard():
    assert mulaw_encode(np.array([0, -1, 32767, -32768], "<i2").tobytes()) == bytes([0xFF, 0x7F, 0x80, 0x00])
    x = (tone(500, amp=0.5) * 32767).astype("<i2")
    back = np.frombuffer(mulaw_decode(mulaw_encode(x.tobytes())), "<i2").astype(float)
    assert 10 * np.log10(np.mean(x.astype(float) ** 2) / np.mean((x - back) ** 2)) > 35


@pytest.mark.parametrize("a,b", [(8000, 16000), (16000, 8000), (24000, 8000)])
def test_resampling_keeps_the_tone_and_makes_no_new_ones(a, b):
    y = resample(tone(1000, rate=a), a, b)
    s = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    assert len(y) == b and abs(int(s.argmax()) - 1000) <= 1
    assert s[s < s.max() * 0.5].max() < s.max() * 0.51 and (s[1100:] ** 2).sum() < 1e-3 * (s ** 2).sum()


def test_echo_is_found_at_its_delay():
    rng = np.random.default_rng(0)
    said = rng.normal(0, 0.1, RATE * 2).astype("float32")
    heard = np.concatenate([np.zeros(2000, "float32"), said * 0.3])[:len(said)] + rng.normal(0, 0.01, len(said))
    ms, strength = echo_delay(said, heard, RATE)
    assert ms == pytest.approx(125, abs=1) and strength > 0.5
    assert echo_delay(said, rng.normal(0, 0.1, len(said)), RATE)[1] < 0.1


def test_a_room_rings_for_as_long_as_it_should():
    click = np.zeros(RATE, "float32"); click[0] = 1
    y = room(click, RATE, seconds=0.5, seed=3)[1:]           # without the direct sound
    e = np.cumsum((y ** 2)[::-1])[::-1]                    # Schroeder's backward integration
    t5, t25 = (np.argmax(10 * np.log10(e / e[0] + 1e-12) < -d) / RATE for d in (5, 25))
    assert (t25 - t5) * 3 == pytest.approx(0.5, rel=0.15)


def test_distance_between_speech_and_background_is_estimated():
    gaps = np.concatenate([tone(300, 0.4), np.zeros(RATE // 2, "float32")] * 3)
    for want in (5, 15, 25):
        assert snr_db(add_noise(gaps, noise("hiss", len(gaps), seed=4), want, speech_only=True), RATE) == pytest.approx(want, abs=2)


def test_rumble_is_removed_and_the_voice_stays():
    assert level_db(high_pass(tone(50), RATE, 120)) < level_db(tone(50)) - 12
    assert abs(level_db(high_pass(tone(400), RATE, 120)) - level_db(tone(400))) < 0.5


def test_a_stream_in_pieces_sounds_like_the_whole():
    from src.maths.sound import Resampler
    x = np.random.default_rng(5).normal(0, 0.1, 8000).astype("float32")
    r, out, i = Resampler(8000, 16000), [], 0
    for n in [160] * 49 + [160]:
        out.append(r.push(x[i:i + n], last=i + n == len(x)))
        i += n
    assert np.allclose(np.concatenate(out), resample(x, 8000, 16000), atol=1e-6)
