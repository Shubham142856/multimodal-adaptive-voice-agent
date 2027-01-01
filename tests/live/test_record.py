"""What is kept of a call: when which sound was heard, so that it can be played again as it was."""

import base64

import numpy as np

from src.live.record import Shelf, Tape


def tone(ms, rate, hz=400, loud=9000):
    return (np.sin(2 * np.pi * hz * np.arange(rate * ms // 1000) / rate) * loud).astype("<i2").tobytes()


def test_playback_reports_become_a_timeline():
    """Two sentences of one answer. The page reports only how much of the answer it has played."""
    t = Tape()
    t.agent("t1.1", "t1", tone(300, 24000))
    t.agent("t1.2", "t1", tone(200, 24000))
    for at, played in ((1100, 100), (1200, 200), (1400, 400), (2000, 400), (2100, 500)):
        t.played("t1", played, at)
    assert [(p["clause_id"], p["off"], p["t"], p["ms"]) for p in t.plays] == [
        ("t1.1", 0, 1000, 300), ("t1.2", 0, 1300, 100), ("t1.2", 100, 2000, 100)]        # it was held for a moment


def test_the_callers_sound_stays_in_step_when_frames_are_missing():
    t = Tape()
    t.caller(tone(32, 16000), 532)
    t.caller(tone(32, 16000), 564)
    t.caller(tone(32, 16000), 3032)                  # the connection stalled
    assert t.mic.start == 500 and abs(len(t.mic.pcm) / 32 - 2532) < 2


def test_what_is_kept_can_be_read_by_the_page():
    t = Tape()
    t.event({"type": "agent.audio", "t": 900, "turn_id": "t1", "clause_id": "t1.1", "text": "Hi.", "duration_ms": 300})
    t.agent("t1.1", "t1", tone(300, 24000))
    t.played("t1", 300, 1300)
    t.caller(tone(32, 16000), 1500)
    d = t.data()
    assert [e["type"] for e in d["log"]] == ["agent.audio", "play"]
    wav = base64.b64decode(d["clips"]["t1.1"])
    assert wav[:4] == b"RIFF" and len(wav) == 44 + 300 * 48 and base64.b64decode(d["caller"]["audio"])[:4] == b"RIFF"


def test_the_print_shows_who_spoke_when_and_how_high():
    t = Tape()
    for i in range(1, 32):
        t.caller(tone(32, 16000, 300), 32 * i)
    t.agent("t1.1", "t1", tone(1000, 24000, 3000))
    for at in range(1100, 2001, 100):
        t.played("t1", at - 1000, at)
    p = np.frombuffer(base64.b64decode(t.print(40)), "u1").reshape(40, 16)
    assert set(p[:19, 0]) == {1} and set(p[21:39, 0]) == {2}
    assert p[10, 2:].argmax() < p[30, 2:].argmax()                                        # low for the caller, high for the agent


def test_old_calls_make_room_and_nothing_is_kept_if_that_is_switched_off():
    shelf = Shelf(most=2)
    for i in range(3):
        shelf.keep(str(i), Tape(), {"name": "Priya"})
    assert [c["id"] for c in shelf.list()] == ["2", "1"] and shelf.get("0") is None
    off = Shelf(most=0)
    off.keep("a", Tape(), {})
    assert off.list() == []


def test_long_calls_cannot_fill_the_memory():
    shelf = Shelf(most=12, room=100_000)
    for i in range(3):
        t = Tape()
        t.caller(bytes(60_000), 2000)
        shelf.keep(str(i), t, {})
    assert [c["id"] for c in shelf.list()] == ["2"]
