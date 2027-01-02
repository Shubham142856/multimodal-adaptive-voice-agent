"""Whole conversations on a virtual clock. A 30-second call takes milliseconds and never flakes."""

import pytest
from src.control import protocol
from src.control.providers import ProviderError
from src.control.session import ASKED, THROUGH, Call, Say
from src.control.simulate import Line, Scene, run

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
    assert said(r)[-1] == ASKED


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


# ── found while connecting real microphones, models and voices ─────────────

def test_words_added_while_the_agent_is_still_thinking_get_one_answer_to_both():
    seen = []

    def brain(view):
        seen.append([m.text for m in view.history if m.role == "caller"])
        yield Say("Okay. ")
    r = run(scene(brain=brain, speculate=False, first_token_ms=900,
                  lines=[Line("I paid for order A81.", 1500), Line("But it says unpaid.", 1200, after_ms=1000)]))
    assert seen[-1] == ["I paid for order A81.", "But it says unpaid."]
    assert said(r)[1:] == ["Okay."]                         # one answer, not two on top of each other


def test_words_said_before_transcription_finished_are_not_lost():
    r = run(scene(brain=lambda v: [Say("Okay. ")], speculate=False, stt_ms=800,
                  lines=[Line("I paid for order A81.", 1500), Line("But it says unpaid.", 1200, after_ms=800)]))
    assert [m.text for m in r.session.history if m.role == "caller"] == ["I paid for order A81. But it says unpaid."]


def test_a_cough_gets_no_answer():
    asked = []
    r = run(scene(brain=lambda v: asked.append(v) or [Say("Okay. ")], lines=[Line("", 300)]))
    assert not asked and len(said(r)) == 1
    assert r.session.idle


def test_a_cough_while_the_agent_thinks_does_not_cost_the_caller_the_answer():
    r = run(scene(brain=lambda v: [Say("Okay. ")], speculate=False, first_token_ms=900,
                  lines=[Line("I paid for order A81.", 1500), Line("", 300, after_ms=1000)]))
    assert said(r)[1:] == ["Okay."]


def test_the_end_of_the_callers_turn_is_announced_with_the_silence_that_ended_it():
    r = run(scene())
    ended = [e for e in r.events if e["type"] == "turn.ended"]
    assert len(ended) == 1 and 240 <= ended[0]["silence_ms"] <= 1600


def test_typed_words_are_answered_without_transcription():
    r = run(scene(brain=lambda v: [Say("Okay. ")], lines=[Line("Hello there.", 900)], typed=[(12000, "Where is my order?")]))
    assert [m.text for m in r.session.history if m.role == "caller"][-1] == "Where is my order?"
    assert said(r)[-1] == "Okay."


def test_typing_while_the_agent_speaks_interrupts_it():
    r = run(scene(brain=lambda v: [Say("Okay. ")], lines=[], typed=[(1000, "Stop.")]))
    assert types(r).index("agent.cancel") < types(r).index("caller.final")
    assert r.session.history[0].text.endswith("…")          # only what was heard of the greeting


def test_a_clip_can_start_playing_before_it_is_complete_and_its_length_is_corrected():
    r = run(scene(voice_pieces=4))
    first = next(i for i, e in enumerate(r.events) if e["type"] == "agent.audio")
    end = next(i for i, e in enumerate(r.events) if e["type"] == "agent.audio_end")
    assert r.events[end]["t"] - r.events[first]["t"] >= 500          # three more pieces at 200 ms each
    assert r.events[end]["duration_ms"] == len(r.events[first]["text"]) * 60
    assert types(r).count("agent.done") == 2                 # and the turn still ends when the last sound was heard


def test_a_model_call_is_only_spent_on_a_draft_when_the_pause_sounded_final():
    calls = []

    def brain(view):
        calls.append(1)
        yield Say("Okay. ")
    pausing = Line("I paid for order A81 but", 2400, speech=[True] * 40 + [False] * 12 + [True] * 28)
    run(scene(brain=brain, lines=[pausing], draft_from=0.5))
    assert len(calls) == 1                                   # the pause in the middle cost nothing


def test_the_model_is_told_when_a_lookup_found_nothing():
    seen = []

    def brain(view):
        seen.append([(f.subject, f.value) for f in view.failures])
        yield Say("I didn't find that order. ") if view.failures else Call("get_order", {"order_id": "Z9"})
    run(scene(brain=brain))
    assert seen[-1] == [("order:Z9", "not found")]


def test_a_line_can_be_announced_and_waits_for_its_turn():
    r = run(scene(announce=[(200, "I've told a colleague.")]))
    assert said(r)[1] == "I've told a colleague."
    assert types(r).index("agent.done") < [i for i, e in enumerate(r.events) if e["type"] == "agent.audio"][1]


def test_the_caller_sees_their_words_while_still_speaking():
    r = run(scene(lines=[Line("I paid for order A81 but it says unpaid.", 3000)], partial_every_ms=400))
    first = next(e["text"] for e in r.events if e["type"] == "caller.partial")
    assert "I paid for order A81 but it says unpaid.".startswith(first)
    assert types(r).index("caller.partial") < types(r).index("caller.final")


def named(text):
    return [Call("get_order", {"order_id": "A81"})] if "A81" in text else []


def test_an_order_the_caller_names_is_looked_up_before_the_model_is_asked():
    """Saves one round trip to the model, which is the largest single part of the wait."""
    views = []

    def brain(view):
        views.append(view)
        yield from helpful(view)
    early, late = run(scene(brain, anticipate=named)), run(scene())
    assert len(views) == 1 and {"total", "payment"} <= {f.field for f in views[0].facts}
    assert said(early)[1:] == ["The payment of $149.99 went through, but the order still shows as unpaid."]
    heard_at = [next(e["t"] for e in r.events if e["type"] == "agent.audio" and "payment" in e["text"]) for r in (early, late)]
    assert heard_at[0] < heard_at[1] - 400


def test_what_is_already_known_is_not_looked_up_again():
    r = run(scene(anticipate=named, lines=[Line("Where is A81?", 1200), Line("And A81 is paid?", 1200)]))
    assert types(r).count("tool.started") == 1


def test_a_long_wait_is_bridged_once_with_an_honest_line():
    r = run(scene(first_token_ms=3000, bridge_after_ms=1300, anticipate=named))
    assert said(r)[1:] == ["One moment.", "The payment of $149.99 went through, but the order still shows as unpaid."]


def test_a_quick_answer_needs_no_bridge():
    assert "One moment." not in said(run(scene(bridge_after_ms=1300)))


def test_a_caller_who_goes_on_talking_is_not_told_to_wait():
    r = run(scene(first_token_ms=3000, bridge_after_ms=1300, anticipate=named,
                  lines=[Line("I paid for order A81.", 1500), Line("It still says unpaid.", 1500, after_ms=1500)]))
    assert said(r).count("One moment.") == 1


def test_a_cough_is_not_told_to_wait():
    r = run(scene(lines=[Line("", 400)], bridge_after_ms=100))
    assert said(r) == [said(r)[0]]


def boastful(view):
    """Seen live: a model said it had requested the refund and had not."""
    if "refund" in {f.field for f in view.facts}:
        yield Say("The refund is waiting for a colleague to approve it. ")
    elif any(m.role == "note" and "was not said" in m.text for m in view.history):
        yield Call("request_refund", {"order_id": "A81", "amount": 149.99})
    else:
        yield Say("I've put in the refund request for A81. ")


def test_a_model_that_claims_what_it_did_not_do_gets_one_chance_to_do_it():
    r = run(scene(boastful, anticipate=named, lines=[Line("I want my money back for A81.", 1800)]))
    assert said(r)[1:] == [ASKED]
    dropped = [e for e in r.events if e["type"] == "clause.dropped"]
    assert [e["draft"] for e in dropped] == ["I've put in the refund request for A81."]
    assert "approval.requested" in types(r) and "clause.replaced" not in types(r)


def test_a_model_that_insists_is_replaced_by_the_record():
    r = run(scene(lambda view: [Say("Your refund has gone through. And I added a voucher. ")], anticipate=named))
    assert said(r)[1:] == ["I can't confirm that yet."]
    assert types(r).count("clause.dropped") == 1 and types(r).count("clause.replaced") == 1


def test_what_was_dropped_stays_private_until_the_turn_is_official():
    r = run(scene(boastful, anticipate=named, lines=[Line("I want my money back for A81.", 1800)]))
    order = [e["type"] for e in r.events]
    assert order.index("turn.ended") < order.index("clause.dropped")


def test_without_live_captions_an_overlap_is_transcribed_only_once():
    """A hosted recogniser is paid and limited per request."""
    counted = []
    for every in (None, 400):
        r = run(scene(lambda view: [Say("I see order A81 here, and I am looking at the payment for it right now, one moment please. ")],
                      lines=[Line("Hello?", 600), Line("Mm-hmm.", 500, over_agent_ms=900)], partial_every_ms=every, stt_ms=60))
        counted.append(r.transcribed_overlaps)
    assert counted[0] == 1 < counted[1]


def test_once_a_refund_is_requested_the_record_speaks_and_the_model_is_not_asked_again():
    asked = []

    def brain(view):
        asked.append(1)
        yield Call("request_refund", {"order_id": "A81", "amount": 149.99})
    r = run(scene(brain, anticipate=named, lines=[Line("I want my money back for A81.", 1800)], approve_after_ms=6000))
    assert said(r)[1:] == [ASKED,
                           "The refund has gone through."]
    assert len(asked) == 1


def test_something_harmless_is_done_and_announced_without_asking_the_model_again():
    told = []

    def brain(view):
        yield Call("get_person", {})
    r = run(scene(brain, lines=[Line("Can I talk to a person?", 1500)],
                  notices={"get_person": (lambda args: told.append(1), "I've told a colleague.")}))
    assert said(r)[1:] == ["I've told a colleague."] and told == [1]


def test_a_colleague_is_only_called_when_the_caller_wants_one():
    """Seen live: "Do you do root canals?" made the model call a person, without a word about not knowing."""
    told, asked = [], []

    def wanted(text, before):
        asked.append((text, before))
        return "person" in text

    r = run(scene(lambda view: [Call("get_person", {})], lines=[Line("Do you do root canals?", 1500)],
                  notices={"get_person": (lambda args: told.append(1), "I've told a colleague.", wanted, "I can't answer that myself. Should a colleague help you?")}))
    assert said(r)[1:] == ["I can't answer that myself. Should a colleague help you?"] and told == []
    assert asked == [("Do you do root canals?", said(r)[0])]


def test_a_few_milliseconds_lost_to_rounding_do_not_keep_the_floor():
    """Seen in a browser: clips of 1001.4 ms add up to one or two ms less than the server counted."""
    r = run(scene(playback_short_ms=12))
    assert types(r).count("agent.done") == 2
    assert r.session.history[-1].text.endswith("unpaid.")


def test_the_proven_part_of_a_sentence_is_said_and_the_rest_is_not():
    """Seen live: "delivered on 4 November and the window is closed, so it gets a voucher" has two true parts."""
    r = run(scene(lambda view: [Say("The payment went through and the order still shows as unpaid, so I've added a voucher. ")], anticipate=named))
    assert said(r)[1:] == ["The payment went through and the order still shows as unpaid."]
    e = next(e for e in r.events if e["type"] == "clause.replaced")
    assert e["draft"] == "so I've added a voucher." and [c["kind"] for c in e["claims"]] == ["payment_done", "unpaid"]
    assert r.session.history[-1].text.endswith("unpaid.") and "clause.dropped" not in types(r)


def test_the_second_try_does_not_repeat_what_the_caller_already_heard():
    """Seen live: the first sentence held, the second did not, and the new draft began with the first one again."""
    tries = []

    def brain(view):
        tries.append(1)
        yield Say("The payment went through. " + ("I've added a voucher. " if len(tries) == 1 else "Anything else? "))
    r = run(scene(brain, anticipate=named))
    assert said(r)[1:] == ["The payment went through.", "Anything else?"] and "clause.dropped" in types(r)


def test_courtesy_alone_is_not_worth_saving():
    r = run(scene(lambda view: [Say("I understand, and I've added a voucher. ")], anticipate=named))
    assert said(r)[1:] == ["I can't confirm that yet."]


# ── a colleague in the call ─────────────────────────────────────────────────

def test_a_whispered_hint_reaches_the_model_with_the_next_question_and_is_never_read_out():
    seen = []

    def brain(view):
        seen.append([m.text for m in view.history if m.role == "note"])
        yield Say("Okay. ")
    r = run(scene(brain, [Line("Hello there.", 900), Line("Can you help me?", 900)],
                  later=[(7700, lambda s: s.whisper("Ask for the order number"))]))
    assert not any("order number" in n for n in seen[0]) and any("Ask for the order number" in n for n in seen[-1])
    assert not any("order number" in text for text in said(r))


def test_a_colleague_who_takes_the_call_silences_the_agent_but_not_the_transcript():
    asked = []

    def brain(view):
        asked.append(view.history[-1].text)
        yield Say("Okay. ")
    r = run(scene(brain, [Line("Hello there.", 900), Line("Who is this?", 900, after_ms=6000)], later=[(7800, lambda s: s.hand_over())]))
    assert said(r)[-1] == THROUGH
    assert [e["text"] for e in r.events if e["type"] == "caller.final"][-1] == "Who is this?"
    assert "Who is this?" not in asked
    assert r.session.away


def test_while_a_colleague_talks_no_fixed_line_interrupts_them():
    r = run(scene(lambda v: iter([Say("Okay. ")]), [Line("Hello there.", 900)],
                  later=[(7800, lambda s: s.hand_over()), (12000, lambda s: s.announce("Are you still there?"))]))
    assert "Are you still there?" not in said(r)


def test_when_the_colleague_leaves_the_agent_knows_it_and_answers_again():
    notes = []

    def brain(view):
        notes.extend(m.text for m in view.history if m.role == "note")
        yield Say("Okay. ")
    r = run(scene(brain, [Line("Hello there.", 900), Line("One more thing.", 900, after_ms=7500)],
                  later=[(7800, lambda s: s.hand_over()), (11500, lambda s: s.hand_back("This is Mava again."))]))
    assert "This is Mava again." in said(r) and said(r)[-1] == "Okay."
    assert any("colleague" in n for n in notes) and not r.session.away


# ── dead ends, notes, and actions that wait for the end of a sentence ──────

def test_a_reply_of_which_nothing_holds_ends_with_an_offer():
    def brain(view):
        yield Say("You will get a voucher. ")
    r = run(scene(brain, dead_end="Would you like a colleague to help?"))
    assert said(r)[1:] == ["I can't confirm that yet.", "Would you like a colleague to help?"]


def test_a_reply_that_says_something_true_does_not():
    r = run(scene(dead_end="Would you like a colleague to help?"))
    assert "colleague" not in " ".join(said(r)[1:])


def test_what_was_understood_reaches_the_model_as_a_note():
    from src.control.session import Message
    seen = []

    def brain(view):
        seen.append([m.text for m in view.history if m.role == "note"])
        yield Say("Hello. ")
    run(scene(brain, anticipate=lambda text: [Message("note", "E81 is most likely A81.")]))
    assert seen[0] == ["E81 is most likely A81."]


def test_pauses_are_kept_to_learn_from():
    r = run(scene(lines=[Line("I paid for order A81", 1000), Line("but it says unpaid.", 1400, 1200)]))
    assert [(round(ms, -2), end) for _, ms, end in r.session.pauses][-1][1] is True
    assert any(not end for *_, end in r.session.pauses) or len(r.session.pauses) == 2


def test_what_was_understood_is_still_known_later_in_the_call():
    from src.control.session import Message
    seen = []

    def brain(view):
        seen.append([m.text for m in view.history if m.role == "note"])
        yield Say("Hello. ")
    run(scene(brain, lines=[Line("Has order E81 been paid?", 1500), Line("Thanks.", 500)],
              anticipate=lambda text: [Message("note", "E81 is most likely A81.")] if "E81" in text else []))
    assert seen[-1] == ["E81 is most likely A81."]


def test_a_plain_yes_to_a_colleague_does_not_need_the_model():
    asked, done = [], []

    def brain(view):
        asked.append(1)
        yield Say("Hello. ")
    r = run(scene(brain, lines=[Line("Yes, please.", 700)], anticipate=lambda text: [Call("get_person", {})],
                  notices={"get_person": (lambda args: done.append(1), "A colleague knows.", lambda text, before: True, "no")}))
    assert done == [1] and said(r)[1:] == ["A colleague knows."] and not asked


def test_a_refund_after_the_deadline_is_answered_with_the_deadline():
    def brain(view):
        if not any(f.field == "refund" for f in view.facts):
            yield Call("request_refund", {"order_id": "A81", "amount": 149.99})
        else:
            yield Say("You will get a voucher instead. ")
    sc = scene(brain, lines=[Line("Can I still send it back?", 1200)])
    sc.orders["A81"]["days_since_delivery"] = 58
    assert said(run(sc))[1:] == ["It's too late for a refund, because the return window has closed."]


KNOW = "I'm an automated assistant, and this call is recorded."


def test_a_greeting_that_was_talked_over_does_not_come_back_but_what_must_be_known_is_said():
    for how in ({"lines": (Line("I paid for order A81 but it says unpaid.", 2400, after_ms=900),)},                  # into the greeting
                {"typed": [(100, "I paid for order A81 but it says unpaid.")], "lines": ()}):                       # before it could be heard
        r = run(scene(must_know=KNOW, **how))
        assert said(r)[-3:] == [KNOW, "Okay, let me pull up that order.", "The payment of $149.99 went through, but the order still shows as unpaid."]
        assert len([t for t in said(r) if t.startswith("Hi")]) <= 1


def test_a_greeting_that_was_heard_says_all_there_is_to_know():
    assert KNOW not in said(run(scene(must_know=KNOW)))


def test_what_must_be_known_is_said_again_if_it_was_talked_over_too():
    r = run(scene(must_know=KNOW, lines=(Line("I paid for order A81 but it says unpaid.", 2400, after_ms=900), Line("Hello? Order A81, please, now.", 1500, over_agent_ms=300))))
    assert said(r).count(KNOW) == 2
