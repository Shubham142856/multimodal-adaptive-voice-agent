"""Hindi: a sentence is built from proven facts, and what a caller says is read whatever script it comes in."""
import re

import pytest

from src.control.evidence import EvidenceSet
from src.control.gate import CommitmentGate
from src.live.hindi import NUMBERS, Hindi, in_words, readable, spoken

HI = Hindi()


def evidence(**more):
    ev = EvidenceSet()
    ev.add_tool_result("get_order", "order:K100", {"order_id": "K100", "item": "Cotton saree", "total": 2499.0, "currency": "INR", "payment": "captured",
                       "order_payment_flag": "unpaid", "status": "delivered", "delivered_on": "2026-12-28", "return_window": "open", "return_window_days": 30, **more}, 0)
    ev.add_tool_result("account", "customer", {"name": "Asha"}, 0)
    return ev


def transit():
    ev = EvidenceSet()
    ev.add_tool_result("get_order", "order:K215", {"order_id": "K215", "item": "Steel bottle", "total": 599.0, "currency": "INR", "payment": "captured",
                       "order_payment_flag": "paid", "status": "in_transit", "arrives_on": "2027-01-05"}, 0)
    return ev


async def hindi(text, ev):
    r = await CommitmentGate().check(text, ev, 1)
    assert r.decision == "speak", r.reason
    return HI.say(text, r.claims, ev)


@pytest.mark.parametrize("english,parts", [
    ("Your steel bottle is in transit and expected to arrive on 5 January.", ["Steel bottle वाला ऑर्डर", "रास्ते में है", "5 जनवरी"]),
    ("It costs ₹599.00.", ["₹599"]),
    ("The payment went through.", ["पेमेंट"]),
])
async def test_what_is_on_its_way(english, parts):
    said = await hindi(english, transit())
    assert all(p in said.text for p in parts) and "डिलीवर" not in said.text


async def test_what_has_arrived():
    said = await hindi("The cotton saree was delivered on 28 December, and the return window is open.", evidence())
    assert said.text == "Cotton saree वाला ऑर्डर 28 दिसंबर को डिलीवर हो गया था। रिटर्न का समय अभी बाकी है।"


async def test_the_claims_point_at_the_hindi_words():
    said = await hindi("The cotton saree was delivered on 28 December.", evidence())
    words = {c.kind: said.text[c.start:c.end] for c in said.claims}
    assert words["item"] == "Cotton saree" and words["date"] == "28 दिसंबर को डिलीवर हो गया था" and all(c.fact_id for c in said.claims)


async def test_the_record_speaks_and_not_the_english_sentence():
    """If a wrong sentence got past the gate one day, the Hindi would still be what the record says."""
    from src.control.gate import Claim, Support
    ev = transit()
    status = next(f for f in ev.trusted() if f.field == "status")
    said = HI.say("It was delivered yesterday.", [Claim("delivered", 7, 16, Support.SUPPORTED, status.id)], ev)
    assert "रास्ते में है" in said.text and "डिलीवर" not in said.text


@pytest.mark.parametrize("state,word", [("waiting", "मंज़ूरी"), ("refused", "मंज़ूर नहीं"), ("succeeded", "रिफंड हो गया है"), ("unknown", "चेक")])
def test_every_state_of_a_refund(state, word):
    from src.control.wording import ENGLISH
    assert word in HI.say(ENGLISH.state_lines[state], [], evidence()).text


def test_every_line_that_is_said_without_a_model_has_its_hindi():
    from src.control import session
    from src.control.wording import ENGLISH
    from src.live import brain, call
    lines = [*ENGLISH.state_lines.values(), ENGLISH.cannot_confirm, session.MOMENT, session.ASKED, session.THROUGH, session.TROUBLE, brain.NEED_NUMBER, brain.FROM_ACCOUNT, call.SIGNED_IN.format("Asha"), call.BACK.format("Mava"),
             *(v for k, v in vars(call).items() if k.isupper() and isinstance(v, str) and v.endswith((".", "?")) and "{" not in v)]
    lines += re.findall(r'"([^"]*(?:\.|\?))"', " ".join(re.findall(r"return (\"I need the order[^\n]*)", open(call.__file__).read())))
    assert len(lines) > 20
    missing = [x for x in lines if HI.say(x, [], EvidenceSet()) is None]
    assert not missing


@pytest.mark.parametrize("english", ["Would you like an orange?", "Our shop was founded by two sisters.", "You could try the blue one instead."])
def test_what_it_has_no_words_for_is_not_said(english):
    assert HI.say(english, [], evidence()) is None


def test_a_question_is_not_lost_behind_a_fact():
    said = HI.say("I don't have that information. Would you like a colleague to help?", [], evidence())
    assert said.text.endswith("?") and "जानकारी" in said.text


def test_the_numbers_are_a_hundred_different_words():
    assert len(NUMBERS) == len(set(NUMBERS)) == 100


@pytest.mark.parametrize("n,words", [(0, "शून्य"), (81, "इक्यासी"), (100, "एक सौ"), (215, "दो सौ पंद्रह"), (2499, "दो हज़ार चार सौ निन्यानवे"),
                                     (150000, "एक लाख पचास हज़ार"), (12000000, "एक करोड़ बीस लाख")])
def test_numbers_are_said_the_indian_way(n, words):
    assert in_words(n) == words


@pytest.mark.parametrize("text,said", [
    ("₹2,499.00", "दो हज़ार चार सौ निन्यानवे रुपये"), ("₹39.50", "उनतालीस रुपये पचास पैसे"), ("$149.99", "एक सौ उनचास डॉलर निन्यानवे सेंट"), ("₹1", "एक रुपया"),
    ("ऑर्डर K215", "ऑर्डर के दो एक पाँच"), ("28 दिसंबर", "अट्ठाईस दिसंबर"), ("30 दिन", "तीस दिन"),
])
def test_figures_are_written_out_for_the_voice(text, said):
    assert spoken(text) == said


@pytest.mark.parametrize("text,same", [
    ("ऑर्डर के दो एक पाँच", "ऑर्डर K215"), ("ए इक्यासी का क्या हुआ", "A81 का क्या हुआ"), ("ए 81", "A81"), ("K 215 कहाँ है", "K215 कहाँ है"),
    ("मेरा ऑर्डर बी दो सौ सात", "मेरा ऑर्डर B207"), ("चार आठ दो नौ एक शून्य", "482910"), ("आपके दो ऑर्डर", "आपके दो ऑर्डर"), ("साड़ी के दो रंग", "साड़ी के दो रंग"),
    ("मुझे रिफंड चाहिए", "मुझे रिफंड चाहिए"), ("where is A81", "where is A81"),
])
def test_an_order_number_is_read_as_people_say_it(text, same):
    assert readable(text) == same


@pytest.mark.parametrize("text", ["हाँ", "जी हाँ", "हां जी, करवा दीजिए", "ठीक है", "haan", "haan ji", "theek hai"])
def test_a_yes(text):
    from src.live.call import OFFER, agreed
    assert agreed(text, OFFER)


@pytest.mark.parametrize("text", ["नहीं", "जी नहीं", "nahin", "रहने दीजिए", "ठीक है, लेकिन पहले बताइए मेरा ऑर्डर कहाँ है"])
def test_not_a_yes(text):
    from src.live.call import OFFER, agreed
    assert not agreed(text, OFFER)


@pytest.mark.parametrize("text", ["मुझे किसी इंसान से बात करनी है", "मैनेजर से बात कराओ", "kisi insaan se baat karao"])
def test_asking_for_a_person(text):
    from src.live.call import wants_person
    assert wants_person(text, "")


@pytest.mark.parametrize("text", ["मैंने आपके मैनेजर से बात की थी", "मेरा ऑर्डर कहाँ है"])
def test_not_asking_for_a_person(text):
    from src.live.call import wants_person
    assert not wants_person(text, "")


# ── an assistant that speaks it ─────────────────────────────────────────────

from src.live.assistants import MAVA, checked, rules_for  # noqa: E402

ILA = {**MAVA, "id": "x", "name": "Ila", "base": "ila", "lang": "hi"}


def test_a_hindi_assistant_greets_in_hindi_and_says_what_it_is():
    a = checked({"lang": "hi", "name": "Ila", "base": "ila"}, MAVA)
    assert "ऑटोमेटेड" in a["greet"] and "Ila" in a["greet"]
    assert checked({"lang": "en", "greet": a["greet"]}, a)["greet"].startswith("Hi, this is Ila")
    with pytest.raises(ValueError, match="automated"):
        checked({"greet": "नमस्ते, मैं इला हूँ।"}, ILA)


def test_only_some_voices_speak_hindi():
    with pytest.raises(ValueError, match="Ila"):
        checked({"lang": "hi", "base": "otto"}, MAVA)


def test_what_it_knows_has_to_be_there_in_both_languages():
    knows = "We deliver in three days. Gift wrapping is free."
    with pytest.raises(ValueError, match="2"):
        checked({"knows": knows, "knows_hi": "डिलीवरी तीन दिन में होती है।"}, ILA)
    a = checked({"knows": knows, "knows_hi": "डिलीवरी तीन दिन में होती है।\nगिफ़्ट रैपिंग मुफ़्त है।"}, ILA)
    assert len(a["knows_hi"].splitlines()) == 2


def test_the_model_is_told_to_write_english():
    assert "always write in English" in rules_for(ILA, "Asha", []) and "always write in English" not in rules_for(MAVA, "Asha", [])


async def test_a_whole_answer_in_hindi(tmp_path):
    from src.control.session import Call, Say
    from src.live.server import Options, create_app
    from fastapi.testclient import TestClient
    from .test_server import HOME, FakeParts, call, until
    spoke, asked = [], []

    class Parts(FakeParts):
        def ears(self, choice, lang="en"):
            asked.append(lang)
            return super().ears(choice)

        def voice(self, choice, a=None):
            v = super().voice(choice, a)

            class Listening:
                async def stream(self, text):
                    spoke.append(text)
                    async for x in v.stream(text):
                        yield x
            return Listening()

        def mind(self, choice, rules, tools=None):
            async def brain(view):
                if not [f for f in view.facts if f.source == "get_order"]:
                    yield Call("get_order", {"order_id": "B207"})
                else:
                    yield Say("The desk lamp is in transit. It is a lovely lamp. We deliver in three days. ")
            return brain
    with TestClient(create_app(Parts(), Options(data=tmp_path)), base_url=HOME) as c:
        a = c.post("/api/assistants", json={"name": "Ila", "lang": "hi", "base": "ila", "knows": "We deliver in three days.", "knows_hi": "डिलीवरी 3 दिन में होती है।"},
                   headers={"origin": HOME}).json()
        with call(c) as ws:
            ws.send_json({"type": "call.start", "assistant": a["id"]})
            first = until(ws, "agent.audio")["text"]
            until(ws, "agent.done")
            ws.send_json({"type": "caller.typed", "text": "मेरा ऑर्डर बी दो सौ सात कहाँ है?"})
            seen = []
            until(ws, "agent.done", seen)
    heard = [e["text"] for e in seen if e["type"] == "agent.audio"]
    assert first.startswith("नमस्ते") and asked == ["hi"]
    assert heard[0] == "Desk lamp वाला ऑर्डर रास्ते में है।" and not any("lovely" in h for h in heard)
    assert all(re.search("[\u0900-\u097f]", h) for h in heard) and not any(re.search(r"\d", s) for s in spoke)
    cleared = next(e for e in seen if e["type"] == "clause.cleared" and e.get("claims"))
    assert cleared["english"] == "The desk lamp is in transit."


@pytest.mark.parametrize("english,hindi_says", [
    ("The cotton saree still shows as unpaid.", "Cotton saree वाले ऑर्डर में अभी भी अनपेड दिख रहा है।"),
    ("The cotton saree costs ₹2,499.00.", "Cotton saree वाले ऑर्डर की क़ीमत ₹2,499 है।"),
    ("The payment for the cotton saree went through.", "Cotton saree वाले ऑर्डर का पेमेंट हो गया है।"),
    ("The return window for the cotton saree is open.", "Cotton saree वाले ऑर्डर में रिटर्न का समय अभी बाकी है।"),
])
async def test_the_first_words_fit_what_follows(english, hindi_says):
    assert (await hindi(english, evidence())).text == hindi_says


@pytest.mark.parametrize("english", ["I can't confirm the voucher.", "I'm not able to confirm that voucher.", "Anything else I can help with?",
                                     "If you need anything else, just let me know.", "I can't promise a date."])
def test_more_harmless_phrases(english):
    assert HI.say(english, [], evidence())


@pytest.mark.parametrize("text", ["saree kharab nikli, paise wapas chahiye", "मुझे पैसे वापस चाहिए", "रिफंड कर दीजिए", "refund chahiye", "मेरा पैसा वापस करो", "paisa wapis kar do"])
def test_asking_for_the_money_back(text):
    from src.live.hindi import wants_money_back
    assert wants_money_back(text)


@pytest.mark.parametrize("text", ["रिफंड नहीं चाहिए", "मेरा रिफंड कब आएगा?", "क्या पैसे वापस मिल गए?", "refund ka kya hua", "paise wapas nahi chahiye", "मेरी साड़ी कहाँ है"])
def test_only_talking_about_money(text):
    from src.live.hindi import wants_money_back
    assert not wants_money_back(text)


def test_the_voice_breathes_where_a_speaker_would():
    from src.live.hindi import breaths
    parts = breaths("Cotton saree वाला ऑर्डर अट्ठाईस दिसंबर को डिलीवर हो गया था। पेमेंट हो गया है, लेकिन ऑर्डर में अभी भी अनपेड दिख रहा है।")
    assert parts[0] == "Cotton saree वाला ऑर्डर," and len(parts) == 4 and parts[3].startswith("लेकिन")
    assert breaths("रिफंड हो गया है।") == ["रिफंड हो गया है।"]


def test_lines_that_are_the_same_in_every_call_are_voiced_once(tmp_path):
    from src.live.hindi import FIXED
    from src.live.parts import Parts
    from src.live.voices import KokoroVoice
    p = Parts(models=tmp_path, keys={}, ollama_models=list, data=tmp_path)
    p._loaded["kokoro"] = object.__new__(KokoroVoice)
    lines = p.voice("kokoro", {**ILA, "knows": "We deliver in 3 days.", "knows_hi": "डिलीवरी 3 दिन में होती है।"})._lines
    assert "डिलीवरी तीन दिन में होती है।" in lines and "यह जानकारी मेरे पास नहीं है।" in lines and len(FIXED) > 40


async def test_a_refusal_that_names_the_order_and_says_why_once():
    ev = evidence(return_window="closed")
    ev.add_tool_result("ledger", "order:K100", {"refund": "refused"}, 0)
    said = await hindi("The refund request for the cotton saree was declined because the return window is closed.", ev)
    assert said.text == "Cotton saree वाला ऑर्डर: अब रिफंड नहीं हो सकता, क्योंकि रिटर्न का समय निकल चुका है।"
