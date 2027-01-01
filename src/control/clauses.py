"""Cut a stream of model tokens into clauses that can be checked and spoken.

Smaller pieces start playing sooner; whole claims are easier to verify. Cutting
at sentence ends satisfies both, and the first piece alone may leave at a comma,
because that is the one the caller is waiting for.
"""

from __future__ import annotations

import re

_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|mr|mrs|ms|dr|no|rs|st|vs|approx|dept)|\b[A-Z])\.$", re.I)
_END = re.compile(r"[.!?…।]+[\"')\]]*\s+")
_COMMA = re.compile(r"[,;:]\s+")


class ClauseChunker:
    def __init__(self, first_min_chars: int | None = None) -> None:
        self._buf = ""
        self._first_min = first_min_chars

    def push(self, text: str) -> list[str]:
        self._buf += text
        out = []
        while (cut := self._cut()) is not None:
            out.append(self._buf[:cut].strip())
            self._buf = self._buf[cut:]
            self._first_min = None
        return out

    def flush(self) -> list[str]:
        rest, self._buf = self._buf.strip(), ""
        return [rest] if rest else []

    def _cut(self) -> int | None:
        for m in _END.finditer(self._buf):
            if not _ABBREVIATION.search(self._buf[:m.end()].rstrip()):
                return m.end()
        if self._first_min is not None:
            for m in _COMMA.finditer(self._buf):
                if m.end() >= self._first_min:
                    return m.end()
        return None
