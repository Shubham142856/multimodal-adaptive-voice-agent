"""The language model as the session sees it: a conversation in, words and tool calls out.

Every provider here speaks the same chat-completions dialect, so Groq, OpenRouter
and Ollama differ only in address, model name and a few extra fields.

A provider that fails raises. It never returns an apology as if it were an answer.
If you choose the model on your own computer, nothing is sent anywhere else, also
not as a fallback.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

import httpx

from src.control.providers import AllProvidersFailed, FallbackChain, ProviderError
from src.control.session import Call, Say, View

SPEECH = """You are {me}, the voice assistant of {business}, on a phone call with {name}.

How you speak: like a calm, competent person on the phone. Put the answer in the first sentence. One or two short \
sentences, then stop. If a result confirms one thing the caller said and contradicts another, say both. One question \
at a time, and only if you need the answer. No lists, no markdown, no emoji. Do not repeat yourself and do not \
describe feelings. The caller's words come from speech recognition and can contain mistakes."""

ORDERS = """What you may say about orders: only what the tool results show. Use their numbers and dates exactly, written like "$149.99" and \
"3 January". Say "the payment went through" for captured, "the order still shows as unpaid" for a flag that says \
unpaid, "it is in transit" and "it was delivered on ...". Call get_order before saying anything about an order, \
without announcing it. {refunds}

{name}'s orders: {orders}. If it is unclear which one is meant, ask."""

STRANGER = """You do not know yet who is calling, so you know nothing about any order. A name is not enough. If the caller wants \
something about an order, {proof}"""
NEED_NUMBER = "To look at an order, I need its order number first."
BY_CODE = f"""say exactly this: {NEED_NUMBER} When you have it, call send_code with it, without announcing it: the store sends a code \
to the customer, and the phone system checks it. Never ask for a password, an address or card details."""
FROM_ACCOUNT = "To talk about an order, please open this call from your account in the store."
BY_LINK = f"""say exactly this: {FROM_ACCOUNT} If they cannot do that, ask whether a colleague should help."""

KNOWN = """What you know about {business}. When one of these sentences answers the question, say that sentence in the same \
words, with its condition, and add nothing to it:
{known}"""

ALWAYS = """If you do not have the answer, say you don't have that information and ask whether a colleague should help. Never \
promise a time, a fix, a fee or a gift. Call get_person, without announcing it, only when the caller has asked for a \
person or said yes to your offer of a colleague. A new question is not a yes: answer it."""

HINDI = """The caller speaks Hindi, Hinglish or English. Understand all three, but always write in English: the phone system says your \
words in Hindi. It can only do that with plain short sentences that state one fact from a result, or ask one usual question, \
without remarks of your own. Write the name of an item exactly as the results do. \
When the caller only says okay or thank you, do not repeat anything: ask whether there is anything else."""

REFUNDS = """If a caller wants money back, call request_refund; that only asks a colleague. Then say the refund is \
waiting for a colleague to approve it. Say it has gone through only if the result says succeeded. If the result is \
refused, say the refund request was declined and give the reason from the result."""
NO_REFUNDS = "You cannot arrange refunds. If a caller wants money back, call get_person."

TOOLS = [
    {"type": "function", "function": {
        "name": "get_order", "description": "Everything the store knows about one of this caller's orders.",
        "parameters": {"type": "object", "properties": {"order_id": {"type": "string", "description": "for example A81"}},
                       "required": ["order_id"]}}},
    {"type": "function", "function": {
        "name": "request_refund",
        "description": "Ask a colleague to approve a full refund. Only after the caller clearly asked for their money back.",
        "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}},
    {"type": "function", "function": {
        "name": "send_code", "description": "Send a code to the customer to whom this order belongs, so that the caller can prove who they are.",
        "parameters": {"type": "object", "properties": {"order_id": {"type": "string", "description": "the order number that the caller said"}},
                       "required": ["order_id"]}}},
    {"type": "function", "function": {
        "name": "get_person", "description": "Tell a colleague that this caller wants to talk to a person.",
        "parameters": {"type": "object", "properties": {}}}},
]


def conversation(view: View, rules: str) -> list[dict[str, Any]]:
    """Facts are shown as the results of the model's own tool calls, which every model is trained to trust and use."""
    out: list[dict[str, Any]] = [{"role": "system", "content": rules}]
    for m in view.history:
        if m.role == "note":
            out.append({"role": "user", "content": f"(Note from the phone system, not from the caller: {m.text})"})
        else:
            out.append({"role": "user" if m.role == "caller" else "assistant", "content": m.text})
    results: dict[tuple[str, str], dict[str, Any]] = {}
    for f in view.facts:
        if f.source not in ("account", "line"):            # known from the start, or about the sound of a number
            results.setdefault((f.source, f.subject), {})[f.field] = f.value
    for f in view.failures:
        results.setdefault((f.source, f.subject), {})["error"] = f.value
    for i, ((source, subject), data) in enumerate(results.items()):
        name = "request_refund" if source == "ledger" else source
        out.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"call_{i}", "type": "function", "function": {
            "name": name, "arguments": json.dumps({"order_id": subject.removeprefix("order:")})}}]})
        out.append({"role": "tool", "tool_call_id": f"call_{i}", "content": json.dumps(data, default=str)})
    return out


_WHY = re.compile(r"\b(?:why|how come|what if|explain|difference)\b", re.I)


def is_hard(view: View) -> bool:
    """Worth half a second more: the quick model has just failed, or the caller asked several things at once."""
    last = view.history[-1] if view.history else None
    if last and last.role == "note" and last.text.startswith("You wrote "):
        return True
    said = next((m.text for m in reversed(view.history) if m.role == "caller"), "")
    return said.count("?") > 1 or bool(_WHY.search(said)) and len(said.split()) > 9 or len(said.split()) > 30


def two_minds(quick: Callable[[View], AsyncIterator[Any]], strong: Callable[[View], AsyncIterator[Any]]) -> Callable[[View], AsyncIterator[Any]]:
    """The gate is the referee: what it refuses goes to the stronger model. If that one does not answer, the quick one does."""
    async def ask(view: View) -> AsyncIterator[Any]:
        if is_hard(view):
            begun = False
            try:
                async for part in strong(view):
                    begun = True
                    yield part
                return
            except (ProviderError, AllProvidersFailed):
                if begun:
                    raise
        async for part in quick(view):
            yield part
    return ask


_KIND = {429: "rate_limited", 408: "timeout", 400: "refused", 401: "refused", 402: "refused", 403: "refused", 404: "refused"}


class ChatModel:
    def __init__(self, name: str, base_url: str, key: str, model: str, extra: dict[str, Any] | None = None,
                 rules: str = "", client: httpx.AsyncClient | None = None, tools: list[dict[str, Any]] | None = None) -> None:
        self.name, self._url, self._rules = name, base_url.rstrip("/") + "/chat/completions", rules
        self._head = {"Authorization": f"Bearer {key}"}
        self._body = {"model": model, "tools": TOOLS if tools is None else tools, "stream": True, "temperature": 0.3, "max_tokens": 400, **(extra or {})}
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30, connect=5))

    async def __call__(self, view: View) -> AsyncIterator[Say | Call]:
        calls: dict[int, list[str]] = {}
        try:
            async with self._client.stream("POST", self._url, headers=self._head,
                                           json={**self._body, "messages": conversation(view, self._rules)}) as r:
                if r.status_code != 200:
                    detail = (await r.aread())[:200].decode("utf-8", "replace")
                    raise ProviderError(_KIND.get(r.status_code, "unavailable"), self.name, f"{r.status_code} {detail}")
                async for line in r.aiter_lines():
                    if not line.startswith("data:") or line.endswith("[DONE]"):
                        continue
                    part = json.loads(line[5:])
                    if part.get("error"):
                        raise ProviderError("bad_response", self.name, str(part["error"])[:200])
                    for choice in part.get("choices") or []:
                        d = choice.get("delta") or {}
                        if d.get("content"):
                            yield Say(d["content"])
                        for t in d.get("tool_calls") or []:
                            piece = calls.setdefault(t.get("index") or 0, ["", ""])
                            piece[0] += t["function"].get("name") or ""
                            piece[1] += t["function"].get("arguments") or ""
        except httpx.TimeoutException as e:
            raise ProviderError("timeout", self.name) from e
        except (httpx.HTTPError, json.JSONDecodeError) as e:
            raise ProviderError("unavailable", self.name, repr(e)) from e
        for name, raw in calls.values():
            try:
                args = json.loads(raw or "{}")
            except json.JSONDecodeError as e:
                raise ProviderError("bad_response", self.name, f"arguments {raw!r}") from e
            yield Call(name, args)


@dataclass(frozen=True)
class Mind:
    id: str
    label: str
    where: str                 # groq | openrouter | here
    model: str
    extra: dict[str, Any] = field(default_factory=dict)


URL = {"groq": "https://api.groq.com/openai/v1", "openrouter": "https://openrouter.ai/api/v1"}
_QUICK = {"reasoning": {"enabled": False}, "provider": {"sort": "latency"}}

# In the order in which they stand in for each other. Measured in docs/blueprint/07-status.md.
MINDS = (
    Mind("groq-gpt-oss-20b", "GPT-OSS 20B on Groq", "groq", "openai/gpt-oss-20b", {"reasoning_effort": "low"}),
    Mind("groq-gpt-oss-120b", "GPT-OSS 120B on Groq", "groq", "openai/gpt-oss-120b", {"reasoning_effort": "low"}),
    Mind("groq-qwen", "Qwen 3.8 27B on Groq", "groq", "qwen/qwen3.8-27b", {"reasoning_effort": "none"}),
    Mind("router-deepseek", "DeepSeek V4.1 Flash on OpenRouter", "openrouter", "deepseek/deepseek-v4.1-flash-1214", _QUICK),
    Mind("router-free", "Nemotron 3.5 on OpenRouter, free", "openrouter", "nvidia/nemotron-3.5-lightning:free",
         {"reasoning": {"enabled": False}}),
)


STRONGER = {"groq-gpt-oss-20b": "groq-gpt-oss-120b"}        # who takes over what is hard


def mind(choice: str, keys: dict[str, str], rules: str, ollama: tuple[str, str] = ("http://localhost:11434", "llama3.2:1b"),
         client: httpx.AsyncClient | None = None, tools: list[dict[str, Any]] | None = None) -> FallbackChain:
    """The chosen model, then the other hosted ones. The model on this computer stands alone."""
    if choice == "ollama":
        here = ChatModel("ollama", ollama[0].rstrip("/") + "/v1", "ollama", ollama[1], rules=rules, client=client, tools=tools)
        return FallbackChain([("ollama", here)], first_token_s=60, stall_s=30)
    usable = sorted((m for m in MINDS if keys.get(m.where)), key=lambda m: m.id != choice)
    return FallbackChain([(m.id, ChatModel(m.id, URL[m.where], keys[m.where], m.model, m.extra, rules, client, tools))
                          for m in usable], first_token_s=4.0)


def thinker(choice: str, keys: dict[str, str], rules: str, **how: Any) -> Callable[[View], AsyncIterator[Any]]:
    """What a call thinks with: the chosen model, and for what is hard a stronger one, if there is one."""
    quick = mind(choice, keys, rules, **how).stream
    other = STRONGER.get(choice)
    return two_minds(quick, mind(other, keys, rules, **how).stream) if other else quick
