"""The record of what the caller actually heard.

Generating a sentence is not the same as saying it, and sending its audio is not
the same as the caller hearing it. When someone interrupts, the conversation
history has to contain the words that left the loudspeaker and no others;
otherwise the model believes it has already explained something it never said.

The client is the only witness: it reports how many milliseconds of an utterance
it has played, and this ledger turns that into text.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class SentClause:
    clause_id: str
    text: str
    duration_ms: int
    word_ends_ms: tuple[int, ...] | None = None


@dataclass
class _Utterance:
    clauses: list[SentClause] = field(default_factory=list)
    played_ms: int = 0

    @property
    def total_ms(self) -> int:
        return sum(c.duration_ms for c in self.clauses)


class HeardLedger:
    def __init__(self) -> None:
        self._u: dict[str, _Utterance] = {}

    def sent(self, utterance_id: str, clause_id: str, text: str, duration_ms: int,
             word_ends_ms: list[int] | None = None) -> None:
        ends = tuple(word_ends_ms) if word_ends_ms else None
        self._u.setdefault(utterance_id, _Utterance()).clauses.append(
            SentClause(clause_id, text, duration_ms, ends))

    def resize(self, utterance_id: str, clause_id: str, duration_ms: int) -> None:
        """A clip that is still being synthesised has an estimated length. This is the real one."""
        u = self._u[utterance_id]
        u.clauses = [replace(c, duration_ms=duration_ms) if c.clause_id == clause_id else c for c in u.clauses]

    def ack(self, utterance_id: str, played_ms: int) -> None:
        """Playback report from the client. Reports can arrive late or twice."""
        u = self._u[utterance_id]
        u.played_ms = max(u.played_ms, min(played_ms, u.total_ms))

    def played_ms(self, utterance_id: str) -> int:
        return self._u[utterance_id].played_ms

    def was_heard(self, utterance_id: str, clause_id: str) -> bool:
        return any(c.clause_id == clause_id and left <= 0 for c, left in self._walk(utterance_id))

    def unheard(self, utterance_id: str) -> list[SentClause]:
        return [c for c, left in self._walk(utterance_id) if left > 0]

    def heard_text(self, utterance_id: str) -> str:
        parts = []
        for c, left in self._walk(utterance_id):
            if left <= 0:
                parts.append(c.text)
                continue
            words = _whole_words(c, c.duration_ms - left)
            if words:
                parts.append(words.rstrip(".,;:!?") + "…")
            break
        return " ".join(parts)

    def _walk(self, utterance_id: str):
        """Yield each clause with the milliseconds of it that are still unplayed."""
        u = self._u[utterance_id]
        end = 0
        for c in u.clauses:
            end += c.duration_ms
            yield c, max(0, min(c.duration_ms, end - u.played_ms))


def _whole_words(c: SentClause, played_ms: int) -> str:
    """Words that finished playing. Rounds down: claiming too little is the safe error."""
    words = c.text.split()
    if c.word_ends_ms:
        return " ".join(w for w, end in zip(words, c.word_ends_ms) if end <= played_ms)
    budget = len(c.text) * played_ms / max(1, c.duration_ms)
    out = ""
    for w in words:
        nxt = f"{out} {w}".strip()
        if len(nxt) > budget:
            break
        out = nxt
    return out
