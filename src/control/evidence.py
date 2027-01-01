"""Facts the agent is allowed to repeat, each with a source and an expiry.

Only a successful tool result makes a trusted fact. A failed lookup is recorded,
because "I looked and found nothing" is worth knowing, but it supports no claim.
What the caller says is recorded as theirs: useful for asking, not for asserting.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class Fact:
    id: str
    subject: str          # "order:A81"
    field: str            # "total"
    value: Any
    source: str           # the tool that returned it
    at_ms: int
    ttl_ms: int | None
    trusted: bool

    def fresh(self, now_ms: int) -> bool:
        return self.ttl_ms is None or now_ms - self.at_ms <= self.ttl_ms


class EvidenceSet:
    def __init__(self) -> None:
        self._facts: dict[str, Fact] = {}
        self.about: str | None = None          # what the conversation is about when a sentence names nothing
        self._current: dict[tuple[str, str], str] = {}   # newest trusted fact per subject and field

    def add_tool_result(self, tool: str, subject: str, data: dict[str, Any], now_ms: int,
                        ttl_ms: int | None = None) -> list[Fact]:
        self.about = subject
        return [self._add(subject, k, v, tool, now_ms, ttl_ms, True) for k, v in data.items()]

    def know(self, subject: str, sentences: Iterable[str]) -> None:
        """What the owner wrote down. It may be repeated as it stands, and never changes what "it" means."""
        for i, s in enumerate(sentences, 1):
            self._add(subject, f"known_{i}", s, "account", 0, None, True)

    def add_tool_failure(self, tool: str, subject: str, reason: str, now_ms: int) -> Fact:
        return self._add(subject, "lookup_failed", reason, tool, now_ms, None, False)

    def add_caller_statement(self, subject: str, field: str, value: Any, now_ms: int) -> Fact:
        return self._add(subject, field, value, "caller", now_ms, None, False)

    def mention(self, text: str) -> None:
        """Somebody named an order we know: from now on "it" means that one."""
        known = {s for s, _ in self._current}
        for m in re.finditer(r"\b[A-Za-z]{1,5}-?\d[\w-]*", text):
            if (s := f"order:{m[0].upper()}") in known:
                self.about = s

    def get(self, fact_id: str) -> Fact:
        return self._facts[fact_id]

    def trusted(self, subjects: Iterable[str] | None = None) -> list[Fact]:
        """Newest trusted fact for each subject and field, stale ones included."""
        wanted = set(subjects) if subjects else None
        return [self._facts[i] for (s, _), i in self._current.items() if wanted is None or s in wanted]

    def all(self) -> list[Fact]:
        return list(self._facts.values())

    def _add(self, subject: str, field: str, value: Any, source: str, now: int,
             ttl: int | None, trusted: bool) -> Fact:
        f = Fact(f"f{len(self._facts) + 1}", subject, field, value, source, now, ttl, trusted)
        self._facts[f.id] = f
        if trusted:
            self._current[(subject, field)] = f.id
        return f
