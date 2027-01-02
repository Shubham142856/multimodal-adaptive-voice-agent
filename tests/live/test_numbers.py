"""What is counted about calls, and what is deliberately not kept."""

from datetime import datetime, timedelta

import pytest

from src.live.numbers import Numbers, example, example_state, measure

NOW = datetime(2027, 3, 18, 15, 0)                 # a Thursday
MAVA = {"id": "mava", "name": "Mava"}
ASHA = {"id": "asha", "name": "Asha"}


def trace(wait, *stages):
    names = ("turn_ended", "stt_final", "llm_first_token", "clause_ready", "gate_passed", "tts_first_audio", "playback_started")
    return {"type": "turn.trace", "t": 0, "turn_id": "t", "wait_ms": wait, "stages": dict(zip(names, stages))}


def call(numbers, id, when=NOW, log=(), person=False, seconds=60.0, who=MAVA):
    numbers.add(id, {"since": when.timestamp(), "seconds": seconds, "person": person, "assistant": who}, list(log))


@pytest.fixture
def numbers(tmp_path):
    n = Numbers(tmp_path / "numbers.sqlite3", clock=lambda: NOW.timestamp())
    yield n
    n.close()


def test_the_parts_of_a_wait_add_up_to_the_wait():
    assert measure([trace(1000, 400, 100, 200, 50, 0, 200, 50)])["waits"] == [[1000, 400, 100, 250, 250]]


def test_work_done_while_the_caller_was_still_talking_costs_nothing():
    """The recogniser was finished before the end of the turn was certain, so writing down took no extra time."""
    assert measure([trace(1622, 768, -277, 444, 180, 1, 400, 106)])["waits"] == [[1622, 768, 0, 348, 506]]


def test_it_counts_what_happened_in_a_call():
    m = measure([
        {"type": "tool.finished", "tool": "get_order", "ok": True}, {"type": "tool.finished", "tool": "get_order", "ok": False},
        {"type": "clause.dropped"}, {"type": "clause.replaced"}, {"type": "agent.cancel"},
        {"type": "approval.requested", "action_id": "a1", "args": {"amount": "149.99", "order_id": "A81"}}])
    assert (m["lookups"], m["held"], m["interrupted"], m["refunds"]) == (1, 2, 1, [["a1", 149.99]])


def test_no_words_and_no_name_are_written_to_disk(tmp_path):
    n = Numbers(tmp_path / "n.sqlite3", clock=lambda: NOW.timestamp())
    n.add("c1", {"since": NOW.timestamp(), "seconds": 9, "person": False, "assistant": MAVA, "name": "Priya", "last": "my secret"},
          [{"type": "caller.final", "text": "my secret"}, {"type": "clause.dropped", "draft": "another secret"}])
    n.close()
    raw = (tmp_path / "n.sqlite3").read_bytes()
    assert b"Mava" in raw and b"Priya" not in raw and b"secret" not in raw


def test_a_period_ends_today_and_has_a_column_for_every_day(numbers):
    call(numbers, "today")
    call(numbers, "first day", NOW - timedelta(days=6, hours=14))
    call(numbers, "too old", NOW - timedelta(days=7))
    r = numbers.report(days=7)
    assert r["calls"] == 2 and [d["calls"] for d in r["columns"]] == [1, 0, 0, 0, 0, 0, 1]
    assert r["columns"][-1]["from"] == "2027-03-18"


def test_a_long_period_is_shown_in_weeks(numbers):
    call(numbers, "x")
    r = numbers.report(days=91)
    assert r["step"] == 7 and len(r["columns"]) == 13 and r["columns"][-1] == {"from": "2027-03-12", "to": "2027-03-18", "calls": 1, "person": 0}


def test_settled_means_that_nobody_had_to_step_in(numbers):
    call(numbers, "a")
    call(numbers, "b", person=True)
    r = numbers.report()
    assert (r["calls"], r["settled"], r["columns"][-1]["person"]) == (2, 1, 1)


def test_it_compares_only_with_a_period_it_has_seen_completely(numbers):
    call(numbers, "now")
    call(numbers, "last week", NOW - timedelta(days=9))
    assert numbers.report(days=7)["before"] is None            # the record began in the middle of that week
    call(numbers, "long ago", NOW - timedelta(days=20))
    assert numbers.report(days=7)["before"]["calls"] == 1


def test_waits(numbers):
    call(numbers, "a", log=[trace(w, w) for w in (800, 1000, 3000)])
    w = numbers.report()["wait"]
    assert (w["answers"], w["median"], w["most"]) == (3, 1000, None), "nine of ten cannot be told from three answers"
    call(numbers, "b", log=[trace(1200, 1200)] * 7)
    w = numbers.report()["wait"]
    assert w["most"] == pytest.approx(1380) and w["within"] == 9 and w["goal"] == 1500


def test_waits_are_counted_in_steps_and_the_last_step_is_open(numbers):
    call(numbers, "a", log=[trace(w, w) for w in (100, 260, 499, 9000)])
    steps = numbers.report()["wait"]["steps"]
    assert steps[0] == {"from": 0, "to": 250, "answers": 1} and steps[1]["answers"] == 2
    assert steps[-1] == {"from": 4000, "to": None, "answers": 1} and sum(s["answers"] for s in steps) == 4


def test_the_mean_parts_add_up_to_the_mean_wait(numbers):
    call(numbers, "a", log=[trace(1000, 400, 100, 200, 50, 0, 200, 50), trace(600, 300, 0, 100, 0, 0, 200, 0)])
    w = numbers.report()["wait"]
    assert w["mean"] == 800 and sum(w["parts"].values()) == pytest.approx(800) and w["parts"]["noticing"] == 350


def test_the_hours_are_those_of_the_clock_on_the_wall(numbers):
    call(numbers, "a")
    call(numbers, "b", NOW - timedelta(days=3, hours=6))         # Monday, 9 o'clock
    w = numbers.report()["week"]
    assert w[3][15] == 1 and w[0][9] == 1 and sum(map(sum, w)) == 2


def test_refunds_are_counted_as_the_ledger_knows_them_now(numbers):
    """A colleague may decide after the call. The ledger is asked when the numbers are shown, not when they are kept."""
    ask = lambda i, v: {"type": "approval.requested", "action_id": i, "args": {"amount": v}}
    call(numbers, "a", log=[ask("a1", "149.99"), ask("a2", "10"), ask("a3", "5"), ask("gone", "1")])
    r = numbers.report(state_of={"a1": "succeeded", "a2": "refused", "a3": "proposed"}.get)["refunds"]
    assert r == {"asked": 4, "paid": 1, "declined": 1, "waiting": 1, "amount": 149.99}


def test_one_assistant_can_be_looked_at_alone(numbers):
    call(numbers, "a", log=[trace(900, 900)])
    call(numbers, "b", who=ASHA, person=True)
    r = numbers.report(assistant="asha")
    assert r["calls"] == 1 and r["settled"] == 0 and r["wait"]["answers"] == 0
    assert {a["id"] for a in r["assistants"]} == {"asha", "mava"}, "the choice of assistants does not depend on the choice made"
    everyone = {a["id"]: a for a in numbers.report()["assistants"]}
    assert everyone["mava"] == {"id": "mava", "name": "Mava", "calls": 1, "settled": 1, "wait": 900, "seconds": 60}
    assert everyone["asha"]["wait"] is None and everyone["asha"]["settled"] == 0


def test_numbers_survive_a_restart_and_the_oldest_are_deleted(tmp_path):
    day = lambda d: lambda: (NOW + timedelta(days=d)).timestamp()
    n = Numbers(tmp_path / "n.sqlite3", days=30, clock=day(0))
    call(n, "a")
    n.close()
    n = Numbers(tmp_path / "n.sqlite3", days=30, clock=day(20))
    assert n.report(days=30)["calls"] == 1
    n.close()
    n = Numbers(tmp_path / "n.sqlite3", days=30, clock=day(40))
    assert n.report(days=90)["calls"] == 0
    n.close()


def test_keeping_no_numbers_means_none(tmp_path):
    n = Numbers(tmp_path / "n.sqlite3", days=0, clock=lambda: NOW.timestamp())
    call(n, "a")
    assert n.report()["calls"] == 0 and n.report()["keeps"] == 0 and not (tmp_path / "n.sqlite3").exists()


def test_the_table_has_a_line_per_call_and_is_safe_to_open_in_a_spreadsheet(numbers):
    call(numbers, "a", log=[trace(1500, 1500)], who={"id": "x", "name": "=HYPERLINK(1)"})
    head, line = numbers.table().strip().splitlines()
    assert head.startswith("call,began,assistant,seconds,needed a person,answers,usual wait in ms")
    assert line.startswith("a,2027-03-18 15:00,'=HYPERLINK(1),60.0,no,1,1500")


def test_the_example_says_what_it_is_and_is_the_same_every_time():
    a, b = example([MAVA, ASHA], clock=lambda: NOW.timestamp()), example([MAVA, ASHA], clock=lambda: NOW.timestamp())
    assert a.report(days=30)["calls"] > 50 and a.report(days=30) == b.report(days=30)
    assert a.report(days=30)["before"] and a.report(days=30, state_of=example_state)["refunds"]["paid"] > 0


def test_how_many_colleagues_a_weekday_needs_hour_by_hour():
    now = datetime(2027, 1, 29, 18)                                          # a Friday; four full weeks before it
    n = Numbers(":memory:", clock=lambda: now.timestamp())
    for d in range(28):
        at = datetime(2027, 1, 2) + timedelta(days=d)
        for i in range(30 if at.weekday() < 5 else 0):
            n._put(f"{d}-{i}", at.replace(hour=10, minute=i).timestamp(), 120, i < 12, {"id": "mava", "name": "Mava"}, {"waits": [], "lookups": 0, "held": 0, "interrupted": 0, "refunds": []})
    s = n.report(days=28, minutes=5)["staff"]
    assert s["hours"][10] == {"calls": 30.0, "person": 12.0, "people": 3}        # one erlang: one person would never catch up, two are late too often
    assert s["hours"][11]["people"] == 0 and s["peak"] == 10 and s["minutes"] == 5
    assert s["lines"] == 5                                                # also one erlang, and at most 1 in 100 finds them all taken
    assert n.report(days=28, minutes=10)["staff"]["hours"][10]["people"] == 4


def test_five_times_the_calls_do_not_need_five_times_the_colleagues():
    """The reason to calculate at all: a larger team shares the load better."""
    n = Numbers(":memory:", clock=lambda: datetime(2027, 1, 29, 18).timestamp())
    for d in range(28):
        at = datetime(2027, 1, 2) + timedelta(days=d)
        for i in range(12 if at.weekday() < 5 else 0):
            n._put(f"{d}-{i}", at.replace(hour=10, minute=i).timestamp(), 120, True, MAVA, {"waits": [], "lookups": 0, "held": 0, "interrupted": 0, "refunds": []})
    s = n.report(days=28, minutes=5, times=5)["staff"]
    assert s["hours"][10]["person"] == 60 and s["times"] == 5 and s["hours"][10]["people"] == 8 and s["peak"] == 10        # one erlang needs 3, five need 8: with seven, 0.324 of them wait
