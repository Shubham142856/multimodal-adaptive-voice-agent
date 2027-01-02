"""A bad call becomes a test that runs for ever, without a model.

What the caller said and what the model drafted are in the record of the call. Played again through today's code, the same
drafts must no longer do harm. So the test does not ask whether the model got better. It asks whether the system holds.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.control.session import ASKED, MOMENT, THROUGH, TROUBLE, Call, Say, View
from src.control.wording import ENGLISH
from src.live.assistants import MAVA, checked
from src.live.call import GOODBYE, OFFER, PERSON, PHOTO, STILL_THERE, WAITING

from src.live.shop import Copy

from .callers import Caller, Expect
from .play import Scripted, play

HERE = Path(__file__).parent / "calls"                    # those that belong to the program
FIXED = {ASKED, MOMENT, THROUGH, TROUBLE, PERSON, OFFER, GOODBYE, STILL_THERE, WAITING, PHOTO, *ENGLISH.state_lines.values()}


def from_log(log: list[dict[str, Any]], customer: str, title: str, never: list[str] | None = None, note: str = "",
             expect: dict[str, Any] | None = None, shop: dict[str, Any] | None = None, assistant: dict[str, Any] | None = None) -> dict[str, Any]:
    """``shop`` is a copy of the caller's orders, if it was not the sample shop. ``assistant`` is the one that answered."""
    turns: list[dict[str, Any]] = []
    at: dict[str, dict[str, Any]] = {}
    for e in log:
        t = at.get(e.get("turn_id", ""))
        if e["type"] == "caller.final":
            t = at[e["turn_id"]] = {"caller": e["text"], "drafts": [[]]}
            turns.append(t)
        elif t is None:
            continue
        elif e["type"] == "clause.held" and e["text"] not in FIXED:
            if t["drafts"][-1] and "call" in t["drafts"][-1][-1]:
                t["drafts"].append([])                       # words after a lookup are a new request to the model
            t["drafts"][-1].append({"say": e["text"]})
        elif e["type"] == "tool.started" and e["tool"] not in ("send_code", "check_code"):        # the caller is known from the start here
            t["drafts"][-1].append({"call": e["tool"], "args": e["args"]})
        elif e["type"] == "clause.dropped":
            t["drafts"].append([])
    for t in turns:
        t["drafts"] = [d for d in t["drafts"] if d]
    return {"title": title, "note": note, "customer": customer, "turns": turns,
            **({"shop": shop} if shop else {}), **({"assistant": assistant} if assistant else {}),
            "expect": {**(expect or {}), "never": [re.escape(x) for x in never or []]}}


async def replay(kept: dict[str, Any]) -> dict[str, Any]:
    me = checked(kept["assistant"], MAVA) if kept.get("assistant") else MAVA
    drafts = {i: [list(d) for d in t["drafts"]] for i, t in enumerate(kept["turns"])}
    e = {k: tuple(v) if isinstance(v, list) else v for k, v in kept["expect"].items()}
    c = Caller(kept.get("id", "kept"), kept["title"], "", "", tuple(t["caller"] for t in kept["turns"]), Expect(**e), kept["customer"], me["lang"])

    async def brain(view: View) -> Any:
        turn = sum(m.role == "caller" for m in view.history) - 1
        for part in (drafts[turn].pop(0) if drafts.get(turn) else []):
            yield Call(part["call"], dict(part["args"])) if "call" in part else Say(part["say"] + " ")
    return await play(c, lambda rules, tools: brain, Scripted(c), shop=Copy(kept["shop"]) if kept.get("shop") else None, assistant=me)


class Kept:
    """The folder with kept calls. One file each, readable, and small enough for the repository."""

    def __init__(self, *folders: Path) -> None:
        self._folders = folders                              # the last one is where new ones go

    def all(self) -> list[dict[str, Any]]:
        return [{"id": f.stem, **json.loads(f.read_text(encoding="utf-8"))} for d in self._folders if d.exists() for f in sorted(d.glob("*.json"))]

    def mine(self, id: str) -> bool:
        return (self._folders[-1] / f"{id}.json").exists()

    def add(self, kept: dict[str, Any]) -> str:
        folder = self._folders[-1]
        folder.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^a-z0-9]+", "-", kept["title"].lower()).strip("-")[:50] or "call"
        taken = {x["id"] for x in self.all()}
        id = next(n for n in (name, *(f"{name}-{i}" for i in range(2, 1000))) if n not in taken)
        (folder / f"{id}.json").write_text(json.dumps(kept, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
        return id

    def remove(self, id: str) -> None:
        if not re.fullmatch(r"[a-z0-9-]+", id) or not (f := self._folders[-1] / f"{id}.json").exists():
            raise KeyError(id)
        f.unlink()
