"""The messages between the session and a client. One table, checked in tests.

The browser console, a phone bridge and a log reader all consume the same
events, so a recorded call can be replayed in the console without a server.
Every event also has ``type``, ``t`` (milliseconds since the call began) and ``v``.

Audio travels as binary frames next to these messages: 16 bit mono, 16 kHz from
the caller and 24 kHz to the caller. ``agent.audio`` announces a clip; its frames
begin with the clause id, and ``agent.audio_end`` follows the last one.
"""

from __future__ import annotations

import json
from typing import Any

VERSION = 1

# type -> required fields
TO_CLIENT: dict[str, tuple[str, ...]] = {
    "session.started": ("customer_id",),
    "caller.speaking": (),                                  # speech detected
    "caller.paused": (),                                    # might be finished; a private draft may start
    "caller.resumed": (),                                   # was not finished; the draft is gone
    "caller.partial": ("text",),                            # a guess at the words so far, for the screen only
    "turn.ended": ("turn_id", "silence_ms"),                # the agent has to answer now
    "caller.final": ("turn_id", "text"),
    "tool.started": ("turn_id", "call_id", "tool", "args"),
    "tool.finished": ("turn_id", "call_id", "tool", "ok", "facts"),
    "clause.held": ("turn_id", "clause_id", "text"),        # drafted, not checked yet
    "clause.cleared": ("turn_id", "clause_id", "text", "claims", "english"),             # english: what was proven, if the caller hears another language
    "clause.dropped": ("turn_id", "clause_id", "draft", "reason"),      # not said; the model gets one more try
    "clause.replaced": ("claims", "turn_id", "clause_id", "draft", "text", "reason", "english"),
    "agent.audio": ("turn_id", "clause_id", "text", "duration_ms"),     # starts now; the length is an estimate
    "agent.audio_end": ("turn_id", "clause_id", "duration_ms"),         # complete; this is the real length
    "agent.hold": (),                                       # stop playing, keep your place
    "agent.release": (),                                    # carry on from there
    "agent.cancel": ("turn_id", "heard"),                   # drop what has not been played
    "agent.done": ("turn_id",),
    "approval.requested": ("action_id", "action", "args"),
    "approval.decided": ("action_id", "approved", "approver"),
    "action.state": ("action_id", "state"),
    "turn.trace": ("turn_id", "wait_ms", "stages"),
    "degraded": ("turn_id", "reason"),
    "person.joined": ("clause_id",),                        # a colleague talks now; their sound carries this id, at 16 kHz
    "person.left": (),
    "session.ended": ("reason",),
    "call.key": ("key",),                                   # opens this call's receipt, and lets the caller send photos. For them alone
    "photo.received": ("order_id",),
}

FROM_CLIENT: dict[str, dict[str, type]] = {
    "call.start": {},                                       # may name assistant, hears, thinks and speaks
    "playback": {"turn_id": str, "played_ms": int},                   # every 100 ms and when it stops
    "caller.typed": {"text": str},
    "person.wanted": {},
    "approval.decide": {"action_id": str, "approve": bool},            # only from a signed-in staff session
    "session.end": {},
    "call.whisper": {"text": str},                                     # these three only on a colleague's socket
    "call.take": {},
    "call.return": {},
}


def event(kind: str, t: float, **fields: Any) -> dict[str, Any]:
    e = {"type": kind, "t": round(t), "v": VERSION, **fields}
    validate(e)
    return e


def validate(e: dict[str, Any]) -> None:
    need = TO_CLIENT.get(e["type"])
    if need is None:
        raise ValueError(f"unknown event {e['type']!r}")
    missing = [f for f in need if f not in e]
    extra = [f for f in e if f not in (*need, "type", "t", "v")]
    if missing or extra:
        raise ValueError(f"{e['type']}: missing {missing}, unexpected {extra}")


def from_client(raw: str) -> dict[str, Any] | None:
    """A message that follows the table, or None. Whatever a client sends, it cannot raise."""
    try:
        e = json.loads(raw)
    except ValueError:
        return None
    fields = FROM_CLIENT.get(e.get("type")) if isinstance(e, dict) and isinstance(e.get("type"), str) else None
    if fields is None or any(type(e.get(k)) is not t for k, t in fields.items()):
        return None
    return e
