"""The messages between the session and a client. One table, checked in tests.

The browser console, a phone bridge and a log reader all consume the same
events, so a recorded call can be replayed in the console without a server.
Every event also has ``type``, ``t`` (milliseconds since the call began) and ``v``.

Audio itself travels as binary frames next to these messages; ``agent.audio``
announces a clip and says which clause it belongs to.
"""

from __future__ import annotations

from typing import Any

VERSION = 1

# type -> required fields
TO_CLIENT: dict[str, tuple[str, ...]] = {
    "session.started": ("customer_id",),
    "caller.speaking": (),                                  # speech detected
    "caller.paused": (),                                    # might be finished; a private draft may start
    "caller.resumed": (),                                   # was not finished; the draft is gone
    "caller.final": ("turn_id", "text"),
    "tool.started": ("turn_id", "call_id", "tool", "args"),
    "tool.finished": ("turn_id", "call_id", "tool", "ok", "facts"),
    "clause.held": ("turn_id", "clause_id", "text"),        # drafted, not checked yet
    "clause.cleared": ("turn_id", "clause_id", "text", "claims"),
    "clause.replaced": ("turn_id", "clause_id", "draft", "text", "reason"),
    "agent.audio": ("turn_id", "clause_id", "text", "duration_ms"),
    "agent.hold": (),                                       # stop playing, keep your place
    "agent.release": (),                                    # carry on from there
    "agent.cancel": ("turn_id", "heard"),                   # drop what has not been played
    "agent.done": ("turn_id",),
    "approval.requested": ("action_id", "action", "args"),
    "approval.decided": ("action_id", "approved", "approver"),
    "action.state": ("action_id", "state"),
    "turn.trace": ("turn_id", "wait_ms", "stages"),
    "degraded": ("turn_id", "reason"),
}

FROM_CLIENT: dict[str, tuple[str, ...]] = {
    "playback": ("turn_id", "played_ms"),                   # every 100 ms and when it stops
    "approval.decide": ("action_id", "approve"),            # only from a signed-in staff session
    "session.end": (),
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
