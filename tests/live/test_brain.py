"""The language model's side: what it is shown, and how its stream is read."""

import json

import httpx
import pytest

from src.control.evidence import Fact
from src.control.providers import AllProvidersFailed, ProviderError
from src.control.session import Call, Message, Say, View
from src.live.brain import ChatModel, conversation, mind


def fact(i, subject, field, value, source="get_order"):
    return Fact(f"f{i}", subject, field, value, source, 0, None, True)


def test_looked_up_facts_reach_the_model_as_the_result_of_its_own_tool_call():
    view = View([Message("caller", "Where is B207?")], [fact(1, "order:B207", "status", "in_transit"), fact(2, "order:B207", "arrives_on", "2027-01-03")])
    *_, asked, result = conversation(view, "RULES")
    assert json.loads(asked["tool_calls"][0]["function"]["arguments"]) == {"order_id": "B207"}
    assert asked["tool_calls"][0]["id"] == result["tool_call_id"]
    assert json.loads(result["content"]) == {"status": "in_transit", "arrives_on": "2027-01-03"}


def test_a_lookup_that_found_nothing_is_shown_as_an_error_and_not_hidden():
    view = View([Message("caller", "Z9?")], [], [Fact("f1", "order:Z9", "lookup_failed", "not found", "get_order", 0, None, False)])
    assert json.loads(conversation(view, "")[-1]["content"]) == {"error": "not found"}


def test_what_the_account_already_says_is_not_shown_as_a_tool_call():
    view = View([Message("caller", "Hi")], [fact(1, "order:A81", "order_id", "A81", source="account")])
    assert [m["role"] for m in conversation(view, "")] == ["system", "user"]


def test_a_note_is_marked_as_not_coming_from_the_caller():
    told = conversation(View([Message("note", "The caller did not hear: x")], []), "")[-1]
    assert told["role"] == "user" and told["content"].startswith("(Note from the phone system")


def sse(*chunks, status=200):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return lambda request: httpx.Response(status, text=body)


def delta(**d):
    return {"choices": [{"delta": d, "finish_reason": None}]}


async def read(handler, **kw):
    m = ChatModel("test", "http://x/v1", "k", "m", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)), **kw)
    return [p async for p in m(View([Message("caller", "Hi")], []))]


async def test_words_are_passed_on_as_they_come():
    assert await read(sse(delta(content="Hel"), delta(content="lo."))) == [Say("Hel"), Say("lo.")]


async def test_a_tool_call_split_over_many_pieces_is_put_together():
    one = {"index": 0, "function": {"name": "get_order", "arguments": '{"order'}}
    two = {"index": 0, "function": {"arguments": '_id":"A81"}'}}
    assert await read(sse(delta(tool_calls=[one]), delta(tool_calls=[two]))) == [Call("get_order", {"order_id": "A81"})]


async def test_reasoning_is_never_spoken():
    assert await read(sse(delta(reasoning="The user wants"), delta(content="Hi."))) == [Say("Hi.")]


@pytest.mark.parametrize("status,kind", [(429, "rate_limited"), (500, "unavailable"), (401, "refused")])
async def test_a_refusal_is_an_error_and_never_a_sentence(status, kind):
    with pytest.raises(ProviderError) as e:
        await read(sse(status=status))
    assert e.value.kind == kind


async def test_broken_arguments_are_an_error():
    with pytest.raises(ProviderError):
        await read(sse(delta(tool_calls=[{"index": 0, "function": {"name": "get_order", "arguments": '{"order'}}])))


def test_choosing_the_local_model_never_sends_a_call_to_the_cloud():
    keys = {"groq": "k", "openrouter": "k"}
    assert [name for name, _ in mind("ollama", keys, "RULES")._providers] == ["ollama"]
    assert len(mind("groq-gpt-oss-20b", keys, "RULES")._providers) > 1


async def test_without_any_usable_model_the_chain_says_so():
    with pytest.raises(AllProvidersFailed):
        [p async for p in mind("groq-gpt-oss-20b", {}, "RULES").stream(View([], []))]


# ── two models: a quick one, and a stronger one for what is hard ───────────

def view(*history):
    from src.control.session import Message, View
    return View([Message(*h) for h in history], [], [])


@pytest.mark.parametrize("hard,history", [
    (False, [("caller", "Where is my lamp?")]),
    (False, [("note", 'You wrote "x". It was not said, because no tool result shows it.'), ("caller", "Where is my lamp?")]),
    (True, [("caller", "Where is my lamp?"), ("note", 'You wrote "x". It was not said, because no tool result shows it.')]),
    (True, [("caller", "When does my lamp arrive, and why do my headphones still say unpaid?")]),
    (True, [("caller", "Can I still send it back? And would I have to pay for that?")]),
])
def test_what_counts_as_hard(hard, history):
    from src.live.brain import is_hard
    assert is_hard(view(*history)) is hard


async def test_the_stronger_model_gets_the_hard_ones_and_its_failure_is_covered():
    from src.control.providers import ProviderError
    from src.live.brain import two_minds
    asked = []

    async def quick(v):
        asked.append("quick")
        yield "q"

    async def strong(v):
        asked.append("strong")
        raise ProviderError("rate_limited", "strong")
        yield
    both = two_minds(quick, strong)
    assert [x async for x in both(view(("caller", "Hello.")))] == ["q"] and asked == ["quick"]
    assert [x async for x in both(view(("caller", "Where is it? And why is it late?")))] == ["q"] and asked[1:] == ["strong", "quick"]
