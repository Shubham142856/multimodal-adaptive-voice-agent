"""Turn-taking. Every test feeds 30 ms frames and reads back decisions."""

import pytest

from src.control.turns import Frame, TurnConfig, TurnMachine, Kind

STEP = 30


class Rig:
    """Feeds frames and keeps the clock, so a test reads like a timeline."""

    def __init__(self, **cfg):
        self.m = TurnMachine(TurnConfig(**cfg))
        self.t = 0
        self.events = []

    def feed(self, ms, speech, tag=b"x"):
        out = []
        for _ in range(ms // STEP):
            out += self.m.push(Frame(self.t, tag, 0.95 if speech else 0.02))
            self.t += STEP
        self.events += out
        return out

    def kinds(self):
        return [e.kind for e in self.events]


def test_one_spoken_turn_ends_exactly_once_however_long_the_silence():
    r = Rig()
    r.feed(900, True)
    r.feed(6000, False)
    assert r.kinds().count(Kind.TURN_ENDED) == 1


def test_audio_from_just_before_speech_was_detected_is_kept():
    r = Rig(preroll_ms=300)
    r.feed(600, False, b"q")
    r.feed(600, True, b"s")
    r.feed(3000, False, b"z")
    end = [e for e in r.events if e.kind is Kind.TURN_ENDED][0]
    assert end.audio.startswith(b"q" * 10)
    assert end.audio.count(b"s") == 20


def test_silence_alone_never_produces_a_turn():
    r = Rig()
    r.feed(10_000, False)
    assert r.events == []


def test_a_click_shorter_than_the_minimum_is_not_a_turn():
    r = Rig(min_speech_ms=90)
    r.feed(60, True)
    r.feed(3000, False)
    assert r.events == []


def test_a_finished_sentence_ends_sooner_than_an_unfinished_one():
    def wait(p):
        r = Rig()
        r.feed(900, True)
        spoke_until = r.t
        r.m.set_completion(p)
        for _ in range(200):
            if any(e.kind is Kind.TURN_ENDED for e in r.feed(STEP, False)):
                return r.t - spoke_until
        raise AssertionError("turn never ended")

    assert wait(0.97) < wait(0.5) < wait(0.03)


def test_unfinished_sentence_is_still_released_at_the_hard_limit():
    r = Rig(max_silence_ms=1600)
    r.feed(900, True)
    r.m.set_completion(0.0)
    r.feed(1700, False)
    assert Kind.TURN_ENDED in r.kinds()


def test_pause_then_resume_is_one_turn_and_cancels_the_early_draft():
    r = Rig(pause_ms=180)
    r.feed(600, True)
    r.m.set_completion(0.1)
    r.feed(450, False)
    r.feed(600, True)
    r.feed(4000, False)
    assert r.kinds() == [
        Kind.SPEECH_STARTED, Kind.PAUSED, Kind.RESUMED, Kind.PAUSED, Kind.TURN_ENDED,
    ]


def test_completion_score_from_before_the_resume_is_forgotten():
    r = Rig(default_silence_ms=700, min_silence_ms=200)
    r.feed(600, True)
    r.m.set_completion(0.99)
    r.feed(90, False)
    r.feed(600, True)          # the caller went on, so the old score is stale
    r.feed(300, False)
    assert Kind.TURN_ENDED not in r.kinds()


# ── talking over the agent ──────────────────────────────────────────────────

def test_talking_over_the_agent_first_pauses_playback():
    r = Rig(overlap_ms=120)
    r.m.agent_started()
    r.feed(150, True)
    assert r.kinds()[-1] is Kind.HOLD_PLAYBACK


def test_short_stop_is_an_interruption_and_does_not_hang():
    r = Rig()
    r.m.agent_started()
    r.feed(180, True)
    r.m.set_overlap_text("stop")
    r.feed(3000, False)
    assert Kind.INTERRUPTED in r.kinds()
    assert r.kinds().count(Kind.TURN_ENDED) == 1


def test_mm_hmm_lets_the_agent_carry_on():
    r = Rig()
    r.m.agent_started()
    r.feed(240, True)
    r.m.set_overlap_text("mm-hmm")
    r.feed(900, False)
    assert r.kinds()[-1] is Kind.RELEASE_PLAYBACK
    assert Kind.INTERRUPTED not in r.kinds()
    assert Kind.TURN_ENDED not in r.kinds()


def test_backchannel_word_that_grows_into_a_sentence_is_an_interruption():
    r = Rig()
    r.m.agent_started()
    r.feed(240, True)
    r.m.set_overlap_text("yeah")
    r.feed(60, True)
    r.m.set_overlap_text("yeah but I never got it")
    r.feed(30, True)
    assert Kind.INTERRUPTED in r.kinds()


def test_long_overlap_is_an_interruption_even_without_a_transcript():
    r = Rig(interrupt_ms=600)
    r.m.agent_started()
    r.feed(700, True)
    assert Kind.INTERRUPTED in r.kinds()


def test_short_noise_over_the_agent_releases_playback_without_a_transcript():
    r = Rig()
    r.m.agent_started()
    r.feed(210, True)
    r.feed(900, False)
    assert r.kinds()[-1] is Kind.RELEASE_PLAYBACK


def test_every_hold_is_followed_by_a_release_or_an_interruption():
    r = Rig()
    r.m.agent_started()
    for _ in range(5):
        r.feed(150, True)
        r.feed(900, False)
    k = r.kinds()
    assert k.count(Kind.HOLD_PLAYBACK) == 5
    assert k.count(Kind.RELEASE_PLAYBACK) == 5


def test_agent_finishing_during_an_overlap_turns_it_into_a_normal_turn():
    r = Rig()
    r.m.agent_started()
    r.feed(150, True)
    r.m.agent_stopped()
    r.feed(600, True)
    r.feed(3000, False)
    assert r.kinds().count(Kind.TURN_ENDED) == 1


def test_yes_is_an_answer_when_the_agent_has_just_asked_a_question():
    r = Rig()
    r.m.agent_started(asking=True)
    r.feed(240, True)
    r.m.set_overlap_text("yes")
    r.feed(900, False)
    assert Kind.INTERRUPTED in r.kinds()


def test_a_slow_okay_is_still_a_nod():
    r = Rig(interrupt_ms=600)
    r.m.agent_started()
    r.feed(210, True)
    r.m.set_overlap_text("Okay.")
    r.feed(600, True)
    r.feed(900, False)
    assert r.kinds() == [Kind.HOLD_PLAYBACK, Kind.RELEASE_PLAYBACK]


def test_even_a_nod_takes_the_floor_if_it_goes_on_and_on():
    r = Rig(interrupt_ms=600)
    r.m.agent_started()
    r.feed(210, True)
    r.m.set_overlap_text("okay okay okay okay okay")
    r.feed(1200, True)
    assert Kind.INTERRUPTED in r.kinds()


def over_the_agent(text, asking=False, speech_ms=390):
    r = Rig()
    r.m.agent_started(asking=asking)
    r.feed(150, True)
    r.m.set_overlap_text(text)
    r.feed(speech_ms - 150, True)
    r.feed(1500, False)
    return r.kinds()


@pytest.mark.parametrize("text", ["Yo.", "Ryder.", "Yes", "Yep.", "Got it.", "I see.", "Thank you.", "Makes sense.", "Great, thanks."])
def test_one_short_word_even_a_misheard_one_does_not_cut_the_agent_off(text):
    """Seen live: a recogniser heard "Ryder" when the caller said "right"."""
    assert Kind.INTERRUPTED not in over_the_agent(text)


@pytest.mark.parametrize("text", ["stop", "Wait.", "No.", "Hello?", "Actually", "where is it", "the kettle"])
def test_a_word_that_asks_for_the_floor_or_two_words_get_it_at_once(text):
    assert Kind.INTERRUPTED in over_the_agent(text)


def test_after_a_question_a_single_word_is_an_answer():
    assert Kind.INTERRUPTED in over_the_agent("Kettle.", asking=True)
