"""Latency as the caller feels it, with nothing hidden."""

import pytest
from src.control.trace import TooFewSamples, TurnTrace, percentile


def test_wait_is_measured_from_the_callers_last_sound_to_the_first_audio_played():
    t = TurnTrace("t1")
    t.mark("speech_end", 1000)
    t.mark("turn_ended", 1300)
    t.mark("llm_first_token", 1700)
    t.mark("gate_passed", 1760)
    t.mark("tts_first_audio", 1950)
    t.mark("playback_started", 2010)
    assert t.wait_ms() == 1010
    assert t.stages() == {"turn_ended": 300, "llm_first_token": 400, "gate_passed": 60,
                          "tts_first_audio": 190, "playback_started": 60}
    assert sum(t.stages().values()) == t.wait_ms()


def test_missing_measurement_is_none_not_zero():
    t = TurnTrace("t1")
    t.mark("speech_end", 1000)
    assert t.wait_ms() is None


def test_only_the_first_time_counts_when_a_mark_repeats():
    t = TurnTrace("t1")
    t.mark("playback_started", 5)
    t.mark("playback_started", 9)
    assert t.marks["playback_started"] == 5


def test_unknown_mark_is_a_mistake():
    with pytest.raises(ValueError):
        TurnTrace("t").mark("playbck_started", 1)


def test_early_audio_shows_as_a_negative_stage_and_is_not_hidden():
    t = TurnTrace("t1")
    t.mark("speech_end", 1000)
    t.mark("playback_started", 900)     # spoke before the caller had finished
    assert t.wait_ms() == -100


def test_percentile_interpolates():
    assert percentile(list(range(1, 102)), 50) == 51


def test_p95_needs_enough_samples():
    with pytest.raises(TooFewSamples):
        percentile([1, 2, 3], 95)
