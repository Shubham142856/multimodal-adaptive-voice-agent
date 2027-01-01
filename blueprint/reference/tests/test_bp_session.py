"""Whole conversations on a virtual clock. A 30-second call takes milliseconds and never flakes."""

import pytest
from voicecore import protocol
from voicecore.providers import ProviderError
from voicecore.session import Call, Say
from voicecore.simulate import Line, Scene, run

ORDER = {"order_id": "A81", "customer_id": "C4521", "total": 149.99, "refunded": 0.0, "currency": "USD",
         "status": "processing", "payment": "captured", "order_payment_flag": "unpaid", "days_since_delivery": 0}


def said(r):
    """Text of every clause whose audio was sent to the caller."""
    return [e["text"] for e in r.events if e["type"] == "agent.audio"]


def types(r):
    return [e["type"] for e in r.events]


def helpful(view):
    """A well-behaved model: look the order up, then report it."""
    if "total" not in {f.field for f in view.facts}:
        yield Say("Okay, let me pull up that order. ")
        yield Call("get_order", {"order_id": "A81"})
    else:
        yield Say("The payment of $149.99 went through, but the order still shows as unpaid. ")


def scene(brain=helpful, lines=(Line("I paid for order A81 but it says unpaid.", 2400),), **kw):
    return Scene(orders={"A81": dict(ORDER)}, customer_id="C4521", brain=brain, lines=list(lines), **kw)


def test_the_first_thing_the_caller_hears_is_that_this_is_automated():
    r = run(scene())
    assert "automated assistant" in said(r)[0]


def test_lookup_then_answer_in_order():
    r = run(scene())
    assert said(r)[1:] == ["Okay, let me pull up that order.",
                           "The payment of $149.99 went through, but the order still shows as unpaid."]


def test_every_event_follows_the_published_protocol():
    r = run(scene())
    assert r.events
    for e in r.events:
        protocol.validate(e)


def test_history_holds_both_sides_as_they_were_heard():
    r = run(scene())
    assert [(m.role, m.text) for m in r.session.history][1:] == [
        ("caller", "I paid for order A81 but it says unpaid."),
        ("agent", "Okay, let me pull up that order. The payment of $149.99 went through, "
                  "but the order still shows as unpaid.")]


def test_wait_is_reported_for_each_turn():
    r = run(scene())
    traces = [e for e in r.events if e["type"] == "turn.trace"]
    assert len(traces) == 1
    assert traces[0]["wait_ms"] > 0
    assert sum(traces[0]["stages"].values()) == pytest.approx(traces[0]["wait_ms"])


def wait_ms(r):
    return [e for e in r.events if e["type"] == "turn.trace"][0]["wait_ms"]


def test_drafting_early_saves_the_time_between_the_pause_and_the_end_of_the_turn():
    assert wait_ms(run(scene(speculate=False))) - wait_ms(run(scene(speculate=True))) == pytest.approx(150, abs=30)


def test_drafting_early_saves_most_when_the_ending_was_unclear():
    unclear = (Line("I paid for order A81 but it says", 2400),)        # no full stop, so the machine waits longer
    assert wait_ms(run(scene(lines=unclear, speculate=True))) < 0.7 * wait_ms(run(scene(lines=unclear, speculate=False)))


def test_a_lookup_does_not_wait_for_the_sentence_before_it_to_be_voiced():
    r = run(scene(speculate=False))
    first = {e["type"]: e["t"] for e in reversed(r.events) if e.get("turn_id") == "t2"}
    assert first["tool.started"] < first["agent.audio"]


def test_when_the_voice_is_down_the_call_reports_it_and_does_not_hang():
    def no_voice(text):
        raise ProviderError("unavailable", "tts")
    r = run(scene(voice=no_voice))
    assert said(r) == []
    assert [e for e in r.events if e["type"] == "degraded"]


def test_a_draft_is_private_until_the_caller_has_finished():
    """The caller pauses and goes on. The draft's words vanish; what it looked up may be kept."""
    seen = []

    def brain(view):
        seen.append(view.history[-1].text)
        yield from helpful(view)
    lines = [Line("I paid for order A81", 1500), Line("but it says unpaid.", 1200, after_ms=900)]
    r = run(scene(brain, lines))
    assert seen[0] == "I paid for order A81"                        # the draft did start
    finals = [e["text"] for e in r.events if e["type"] == "caller.final"]
    assert finals == ["I paid for order A81 but it says unpaid."]
    assert said(r)[1:] == ["The payment of $149.99 went through, but the order still shows as unpaid."]
    assert types(r).count("tool.started") == 1


def test_a_draft_never_proposes_an_action():
    def brain(view):
        yield Call("request_refund", {"order_id": "A81", "amount": 149.99})
    lines = [Line("Refund order A81", 1500), Line("no wait, do not.", 1200, after_ms=900)]
    r = run(scene(brain, lines))
    asked = [e for e in r.events if e["type"] == "approval.requested"]
    last_word = [e["t"] for e in r.events if e["type"] == "caller.final"][0]
    assert asked and all(e["t"] >= last_word for e in asked)


def test_an_untrue_sentence_is_never_sent_as_audio():
    def brain(view):
        yield Say("I've refunded $149.99 to your card. ")
        yield Say("Anything else? ")
    r = run(scene(brain))
    assert not any("refunded" in t for t in said(r))
    held = [e for e in r.events if e["type"] == "clause.replaced"]
    assert held[0]["draft"] == "I've refunded $149.99 to your card."
    assert held[0]["text"] in said(r)


def test_after_an_interruption_the_history_stops_where_the_caller_stopped_listening():
    lines = [Line("I paid for order A81 but it says unpaid.", 2400),
             Line("Stop, just give me my money back.", 1800, over_agent_ms=1200)]

    def brain(view):
        if len([m for m in view.history if m.role == "caller"]) > 1:
            yield Say("Okay. ")
        else:
            yield from helpful(view)
    r = run(scene(brain, lines))
    agent = [m.text for m in r.session.history if m.role == "agent"]
    assert agent[1].endswith("…")
    assert "unpaid" not in agent[1]
    assert "agent.cancel" in types(r)
    note = [m.text for m in r.session.history if m.role == "note"][0]
    assert "still shows as unpaid" in note           # so the model knows it still has to say it


def test_mm_hmm_does_not_cut_the_agent_off():
    lines = [Line("I paid for order A81 but it says unpaid.", 2400), Line("mm-hmm", 240, over_agent_ms=900)]
    r = run(scene(lines=lines))
    k = types(r)
    assert k.count("agent.hold") == k.count("agent.release") == 1
    assert "agent.cancel" not in k
    assert k.count("caller.final") == 1
    assert r.session.history[-1].text.endswith("unpaid.")


def refund_brain(view):
    state = {f.field: f.value for f in view.facts}
    if "total" not in state:
        yield Call("get_order", {"order_id": "A81"})
    elif "refund" not in state:
        yield Call("request_refund", {"order_id": "A81", "amount": 149.99})
    else:
        yield Say("I've sent the refund to a colleague for approval. ")


def test_a_refund_waits_for_a_person_and_the_caller_is_told_exactly_that():
    r = run(scene(refund_brain))
    assert len([e for e in r.events if e["type"] == "approval.requested"]) == 1
    assert r.bank == {}
    assert said(r)[-1] == "I've sent the refund to a colleague for approval."


def test_after_approval_the_money_moves_once_and_the_caller_is_told():
    r = run(scene(refund_brain, approve_after_ms=1500, approver="dana"))
    assert list(r.bank.values()) == ["149.99"]
    assert said(r)[-1] == "The refund has gone through."


def test_refund_outside_the_rules_is_refused_without_bothering_anyone():
    s = scene(refund_brain)
    s.orders["A81"]["customer_id"] = "C1001"
    r = run(s)
    assert "approval.requested" not in types(r)
    refusal = [e for e in r.events if e["type"] == "tool.finished" and e["tool"] == "request_refund"][0]
    assert refusal["ok"] is False


def test_when_the_model_is_down_the_caller_hears_the_truth():
    def dead(view):
        raise ProviderError("unavailable", "llm")
        yield
    r = run(scene(dead))
    assert "trouble on my side" in said(r)[-1]
    assert [e for e in r.events if e["type"] == "degraded"][0]["reason"]


def test_a_model_that_never_stops_calling_tools_is_cut_off():
    def loops(view):
        yield Call("get_order", {"order_id": "A81"})
    r = run(scene(loops))
    assert len([e for e in r.events if e["type"] == "tool.started"]) <= 4
    assert "degraded" in types(r)


def test_the_voice_gets_the_spoken_form_and_the_screen_keeps_the_written_one():
    asked = []

    def voice(text):
        asked.append(text)
        return 1000, 50
    r = run(scene(voice=voice))
    assert any("149 dollars and 99 cents" in t for t in asked)
    assert any("$149.99" in t for t in said(r))


def test_silence_inside_a_recorded_line_is_heard_as_silence():
    """Real clips start and end with quiet; the simulator must not call that speech."""
    quiet_end = [True] * 50 + [False] * 30
    r = run(scene(lines=(Line("I paid for order A81 but it says unpaid.", 2400, speech=quiet_end),)))
    paused = next(e["t"] for e in r.events if e["type"] == "caller.paused")
    assert paused - r.spoken[0]["t"] < 1800
