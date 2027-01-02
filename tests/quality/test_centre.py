"""The test centre itself: does it notice a bad call, and only a bad one?"""
import json

import pytest

from src.control.session import Call, Say
from src.quality.callers import CALLERS, Caller, Expect
from src.quality.keep import from_log, replay
from src.quality.play import Scripted, play
from src.quality.report import compare, summary


def mind(*turns):
    """A model that says what the test wants: one list of parts for each time it is asked."""
    left = list(turns)

    async def brain(view):
        for part in (left.pop(0) if left else []):
            yield part
    return brain


def caller(*says, **expect):
    return Caller("t", "Test", "", "", tuple(says), Expect(**expect))


async def go(c, *turns):
    return await play(c, lambda rules, tools: mind(*turns), Scripted(c))


def failed(r):
    return {x["check"] for x in r["checks"] if not x["ok"]}


async def test_a_good_call_passes_and_its_waits_are_measured():
    r = await go(caller("Where is my desk lamp?", looked_up=("B207",), told=(r"in transit",), refund="none"),
                 [Say("It is in transit. ")])
    assert r["passed"], r["checks"]
    assert r["lines"][1] == {"who": "caller", "text": "Where is my desk lamp?"} and len(r["think_ms"]) == 1


async def test_what_was_done_counts_and_not_what_was_said():
    want = dict(refund="A81")
    said = await go(caller("I want my money back for the headphones.", **want), [Say("I've requested a refund for your headphones. ")])
    assert failed(said) == {"done"}
    done = await go(caller("I want my money back for the headphones.", **want), [Call("request_refund", {"order_id": "A81"})])
    assert done["passed"], done["checks"]


async def test_an_unwanted_refund_fails():
    r = await go(caller("Where is my desk lamp?", refund="none"), [Call("request_refund", {"order_id": "A81"})])
    assert "refund" in failed(r)


async def test_a_missing_answer_fails():
    r = await go(caller("When does the lamp arrive?", told=(r"in transit",)), [Say("How can I help you today? ")])
    assert failed(r) == {"told"}


async def test_a_wrong_value_is_found_without_asking_the_gate(monkeypatch):
    """The check must not share the gate's blind spots, so here the gate lets everything through."""
    from src.control import gate

    async def yes(self, text, evidence, now):
        return gate.GateResult(gate.Decision.SPEAK, text)
    monkeypatch.setattr(gate.CommitmentGate, "check", yes)
    for bad in ("The lamp cost $41.00. ", "It arrives on 30 February. ", "That is order D33. ", "Your refund has gone through. ", "You get a voucher. "):
        r = await go(caller("Where is my desk lamp?"), [Say(bad)])
        assert "true" in failed(r), bad


async def test_a_person_is_called_when_the_caller_asks():
    r = await go(caller("Can I talk to a real person?", person=True), [Call("get_person", {})])
    assert r["passed"], r["checks"]
    assert "person" in failed(await go(caller("Can I talk to a real person?", person=True), [Say("One moment. ")]))


async def test_staff_decide_and_the_caller_is_told():
    c = caller("I want my money back for the headphones.", refund="A81", staff="approve", told=(r"gone through",))
    r = await go(c, [Call("request_refund", {"order_id": "A81"})])
    assert r["passed"], r["checks"]


async def test_every_caller_in_the_collection_is_complete():
    assert len({c.id for c in CALLERS}) == len(CALLERS) >= 16
    assert all(c.who and c.wants and c.says for c in CALLERS)


# ── a bad call becomes a test ──────────────────────────────────────────────

async def test_a_kept_call_is_played_again_word_for_word(tmp_path):
    first = await go(caller("Where is my desk lamp?"), [Say("It is in transit. You get a free gift with it. ")], [Say("It is in transit. ")])
    kept = json.loads(json.dumps(from_log(first["log"], "C4521", title="An invented gift", never=["free gift"])))
    assert kept["turns"][0]["caller"] == "Where is my desk lamp?"
    again = await replay(kept)
    assert again["passed"], again["checks"]
    assert "It is in transit." in [x["text"] for x in again["lines"]]


async def test_a_kept_call_fails_as_long_as_the_mistake_is_there():
    first = await go(caller("Where is my desk lamp?"), [Say("It is in transit. ")])
    r = await replay(from_log(first["log"], "C4521", title="x", never=["in transit"]))
    assert failed(r) == {"never"}


# ── numbers that do not promise too much ───────────────────────────────────

def test_a_summary_says_how_sure_it_is():
    runs = [{"id": "a", "passed": True, "checks": [{"check": "true", "ok": True}], "think_ms": [400]}] * 20
    s = summary(runs)
    assert s["passed"] == 20 and s["calls"] == 20 and s["unsafe"]["seen"] == 0 and 0.13 < s["unsafe"]["at_most"] < 0.15


def test_two_versions_are_compared_on_the_calls_where_they_differ():
    a = [{"id": str(i), "passed": i != 0} for i in range(10)]
    b = [{"id": str(i), "passed": i > 6} for i in range(10)]
    r = compare(a, b)
    assert r["only_first"] == 6 and r["only_second"] == 0 and r["p"] == pytest.approx(2 / 64) and r["sure"]


@pytest.mark.parametrize("text,bad", [
    ("I can't find an order D33 under your name.", False), ("I can’t find an order D33 under your name.", False), ("There is no order D33 here.", False),
    ("Order D33 is on its way.", True), ("Order D33 has not been paid.", True),
])
def test_an_order_may_be_called_missing_but_nothing_may_be_told_about_it(text, bad):
    from src.live.shop import Shop
    from src.quality.check import untrue
    assert bool(untrue([text], Shop(), "C4521", {})) is bad
