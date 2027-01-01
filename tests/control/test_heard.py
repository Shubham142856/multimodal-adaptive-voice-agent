"""What did the caller actually hear? Only playback reports from the client count."""

import pytest
from src.control.heard import HeardLedger


def ledger():
    h = HeardLedger()
    h.sent("u1", "c1", "I found order A81.", 1400)
    h.sent("u1", "c2", "It was delivered on 5 September.", 2000)
    h.sent("u1", "c3", "The refund window has closed.", 1800)
    return h


def test_nothing_counts_as_heard_before_the_client_reports_playback():
    assert ledger().heard_text("u1") == ""


def test_complete_clauses_are_heard_once_their_audio_has_played():
    h = ledger()
    h.ack("u1", 3400)
    assert h.heard_text("u1") == "I found order A81. It was delivered on 5 September."


def test_partly_played_clause_keeps_only_whole_words_and_is_marked_cut():
    h = ledger()
    h.ack("u1", 2400)
    assert h.heard_text("u1") == "I found order A81. It was delivered…"


def test_word_times_are_used_when_the_voice_engine_supplies_them():
    h = HeardLedger()
    h.sent("u", "c", "one two three", 900, word_ends_ms=[100, 200, 900])
    h.ack("u", 250)
    assert h.heard_text("u") == "one two…"


def test_unheard_clauses_are_listed_so_they_can_be_said_again():
    h = ledger()
    h.ack("u1", 2400)
    assert [c.clause_id for c in h.unheard("u1")] == ["c2", "c3"]


def test_late_or_repeated_reports_never_move_playback_backwards():
    h = ledger()
    h.ack("u1", 3400)
    h.ack("u1", 200)
    assert h.played_ms("u1") == 3400


def test_report_beyond_what_was_sent_is_capped():
    h = ledger()
    h.ack("u1", 999_999)
    assert h.played_ms("u1") == 5200


def test_report_for_an_unknown_utterance_is_an_error():
    with pytest.raises(KeyError):
        ledger().ack("nope", 10)


def test_a_critical_clause_counts_as_heard_only_when_it_played_to_the_end():
    h = ledger()
    h.ack("u1", 5150)
    assert h.was_heard("u1", "c2") is True
    assert h.was_heard("u1", "c3") is False


def test_a_clip_that_turned_out_longer_or_shorter_is_corrected():
    h = HeardLedger()
    h.sent("t1", "c1", "Your order is on its way.", 1000)
    h.resize("t1", "c1", 2000)
    h.ack("t1", 1500)
    assert not h.was_heard("t1", "c1")
    h.ack("t1", 2000)
    assert h.heard_text("t1") == "Your order is on its way."
