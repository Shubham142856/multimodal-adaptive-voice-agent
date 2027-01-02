"""The voice: text in, 24 kHz sound out, in pieces, as early as possible."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Iterable, Sequence

import httpx
import numpy as np

from src.control.providers import ProviderError

from .hindi import breaths as hindi_breaths

RATE = 24000
_pool = ThreadPoolExecutor(max(1, (os.cpu_count() or 4) // 4), thread_name_prefix="voice")      # each uses two threads; the rest is for hearing


# The voice on this computer, measured with two threads: a fixed part, and a part that grows with the length of the sound.
_FIXED_MS, _PER_MS = 210, 0.42
_length = lambda text: 336 + 43 * len(text)                       # of the sound, from the letters
_BREATH_MS = 100


def _plan(parts: list[str]) -> tuple[float, float]:
    """Milliseconds until the first sound, and of silence inside the sentence because a piece was not ready."""
    ready = end = first = holes = 0.0
    for i, part in enumerate(parts):
        ready += _FIXED_MS + _PER_MS * _length(part)
        if i == 0:
            first = end = ready
        else:
            holes += max(0, ready - end - _BREATH_MS)
            end = max(end + _BREATH_MS, ready)
        end += _length(part)
    return first, holes


def holes(parts: list[str]) -> float:
    return _plan(parts)[1]


def breaths(text: str, first: int = 24, rest: int = 12) -> list[str]:
    """Cut where a speaker would breathe, so that the first sound comes early. Never inside an order number that is being spelled.

    After a comma and before "and" is a good place, before "on the fifth" a possible one. Of all sets of places, the one is taken
    whose first piece is ready soonest, without a hole before the next. At a cut a comma is added, so that the voice stays up
    and does not sound finished."""
    good = [m.end() for m in re.finditer(r"(\w+)(?:[,;:]\s+|\s+(?=(?:and|but|or|so|because)\s))", text) if len(m[1]) > 1 and m[1] not in ("hundred", "thousand", "million")]
    possible = [m.end() for m in re.finditer(r"\b(?!(?:is|are|was|were|be|been|it|not|only|and|or|but)\b)\w{3,}\s+(?=(?:on|by|for|from|until|within) (?:the|\d))", text)]
    ends = [m.end() for m in re.finditer(r"\w{3,}[.!?]\s+", text) if m.end() >= rest]
    places = sorted({*ends, *(p for p in (*good, *possible) if p >= first and len(text) - p >= rest)})[:8]
    best, least = [text], float("inf")
    for choice in range(1 << len(places)):
        cuts = [0, *(p for i, p in enumerate(places) if choice >> i & 1), len(text)]
        parts = [text[a:b].strip() for a, b in zip(cuts, cuts[1:])]
        if any(len(x) < rest for x in parts):
            continue
        wait, hole = _plan(parts)
        if (cost := wait + 3 * hole + sum(20 if c in good or c in ends else 150 for c in cuts[1:-1])) < least:
            best, least = parts, cost
    return [x if x[-1] in ",;:.!?" or i == len(best) - 1 else x + "," for i, x in enumerate(best)]


_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
         "eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_ENDS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
_MONTH = "(January|February|March|April|May|June|July|August|September|October|November|December)"


def _words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10 - 2] + (" " + _ONES[n % 10] if n % 10 else "")
    size, name = (100, "hundred") if n < 1000 else (1000, "thousand") if n < 10**6 else (10**6, "million")
    return f"{_words(n // size)} {name}" + (" " + _words(n % size) if n % size else "")


def _nth(n: int) -> str:
    *front, last = _words(n).split()
    return " ".join([*front, _ENDS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")])


def in_words(text: str) -> str:
    """Figures written out. A voice made for another language reads "49" in that language, in the middle of an English sentence."""
    text = re.sub(rf"\b(\d{{1,2}}) {_MONTH}\b", lambda m: f"the {_nth(int(m[1]))} of {m[2]}", text)
    text = re.sub(rf"\b{_MONTH} (\d{{1,2}})\b(?!,? \d)", lambda m: f"the {_nth(int(m[2]))} of {m[1]}", text)
    return re.sub(r"\d{1,3}(?:,\d{3})+|\d+", lambda m: _words(int(m[0].replace(",", ""))) if len(m[0]) < 10
                  else " ".join(_ONES[int(d)] for d in m[0]), text)


class _Changeable:
    """Pitch and pace. Both are asked of the voice itself: to sound higher it speaks slower and is then played faster by the
    same factor. That works on a stream, leaves no seams and costs no time."""

    _voice: str | None
    _pace, _up = 1.0, 1.0

    def like(self, voice: str | None, pace: float = 1, pitch: float = 0) -> Any:
        v = copy.copy(self)
        v._voice, v._pace, v._up = voice, pace, 2 ** (pitch / 12)
        return v

    @property
    def _speed(self) -> float:
        return round(self._pace / self._up, 3)

    def _readable(self, text: str) -> str:
        return in_words(text) if re.match(r"h[fm]_", self._voice or "") else text


class KokoroVoice(_Changeable):
    """Kokoro 82M on this computer."""

    _hindi = False

    def __init__(self, model: str | Path, voices: str | Path, voice: str = "af_heart", threads: int = 2) -> None:
        import onnxruntime as rt
        from kokoro_onnx import Kokoro
        so = rt.SessionOptions()
        so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
        self._k = Kokoro.from_session(rt.InferenceSession(str(model), so, providers=["CPUExecutionProvider"]), str(voices))
        self._voice = voice

    def in_hindi(self) -> "KokoroVoice":
        v = copy.copy(self)
        v._hindi = True
        return v

    def _say(self, text: str) -> bytes:
        if self._hindi:                            # "(en)" before an English word and "(hi)" after it would be read aloud
            sounds = re.sub(r"\((?:[a-z]{2,3}(?:-[a-z]+)*)\)", "", self._k.tokenizer.phonemize(text.replace("।", "."), "hi"))
            sound, _ = self._k.create(sounds, voice=self._voice, speed=self._speed, is_phonemes=True)
        else:
            sound, _ = self._k.create(text, voice=self._voice, speed=1.05 * self._speed, lang="en-us")
        if self._up != 1:
            import soxr
            sound = soxr.resample(sound, RATE * self._up, RATE)
        return (np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes()

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        loop, parts = asyncio.get_running_loop(), hindi_breaths(text) if self._hindi else breaths(self._readable(text))
        for i, part in enumerate(parts):
            yield await loop.run_in_executor(_pool, self._say, part) + bytes(RATE // 10 * 2 if i < len(parts) - 1 else 0)


class HostedVoice(_Changeable):
    """Any voice behind an OpenAI-style /audio/speech address that can stream raw samples."""

    def __init__(self, base_url: str, key: str, model: str, voice: str | None, client: httpx.AsyncClient | None = None) -> None:
        self._url, self._head = base_url.rstrip("/") + "/audio/speech", {"Authorization": f"Bearer {key}"}
        self._body, self._voice = {"model": model, "response_format": "pcm"}, voice
        self._name, self._client = model, client or httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5))

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        body = {**self._body, **({"voice": self._voice} if self._voice else {}), **({"speed": self._speed} if self._speed != 1 else {}),
                "input": self._readable(text)}
        try:
            async with self._client.stream("POST", self._url, headers=self._head, json=body) as r:
                if r.status_code != 200:
                    raise ProviderError("rate_limited" if r.status_code == 429 else "refused", self._name,
                                        f"{r.status_code} {(await r.aread())[:200].decode('utf-8', 'replace')}")
                rate = re.search(r"rate=(\d+)", r.headers.get("content-type", ""))
                async for piece in _prepare(r.aiter_bytes(), (int(rate[1]) if rate else RATE) * self._up):
                    yield piece
        except httpx.HTTPError as e:
            raise ProviderError("unavailable", self._name, repr(e)) from e


async def _prepare(chunks: AsyncIterator[bytes], rate: float) -> AsyncIterator[bytes]:
    """Whole samples, our rate, and no silence before the first sound: the caller is waiting."""
    import soxr
    change = soxr.ResampleStream(rate, RATE, 1, dtype="int16") if rate != RATE else None
    rest, started, least = b"", False, RATE // 25 * 2

    def finish(data: bytes, last: bool) -> bytes:
        x = np.frombuffer(data, "<i2")
        return (change.resample_chunk(x, last=last) if change else x).astype("<i2").tobytes()

    ready = b""
    async for c in chunks:
        rest += c
        whole = len(rest) // 2 * 2
        ready, rest = ready + finish(rest[:whole], False), rest[whole:]
        if not started:
            loud = np.flatnonzero(np.abs(np.frombuffer(ready, "<i2").astype("int32")) > 260)
            if not len(loud):
                ready = ready[-least:]
                continue
            ready, started = ready[max(0, int(loud[0]) - RATE // 50) * 2:], True
        if len(ready) >= least:
            yield ready
            ready = b""
    ready += finish(b"", True)
    if ready and started:
        yield ready


class Voices:
    """The chosen voice, then its stand-ins. Once a sentence has started, it is not started again in another voice.

    A service that says no (no credit, too many requests) is left alone for a while: asking costs the caller time."""
    REST_S = {"refused": 300.0, "rate_limited": 20.0}

    def __init__(self, voices: Sequence[Any] | dict[str, Any], clock: Callable[[], float] = time.monotonic,
                 rests: dict[Any, float] | None = None, tell: Callable[[Any, Exception | None], None] = lambda name, problem: None) -> None:
        self._all = list(voices.items() if isinstance(voices, dict) else enumerate(voices))
        self._clock, self._rests, self._tell, self.as_chosen = clock, {} if rests is None else rests, tell, True

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        problem: Exception | None = None
        for i, (name, v) in enumerate(self._all):
            if self._clock() < self._rests.get(name, 0) and i < len(self._all) - 1:
                continue
            began = False
            try:
                async for piece in v.stream(text):
                    if not began:
                        began, self.as_chosen = True, i == 0
                        self._tell(name, None)
                    yield piece
                return
            except Exception as e:
                if began:
                    raise
                problem = e
                self._rests[name] = self._clock() + self.REST_S.get(getattr(e, "kind", ""), 0)
                self._tell(name, e)
        raise problem or ProviderError("unavailable", "voice", "no voice")


class StoredLines:
    """Lines that are the same in every call are voiced once. Sentences about a customer never touch the disk."""

    def __init__(self, voice: Any, folder: Path, name: str, lines: Iterable[str], most: int | None = None) -> None:
        """``most``: how many of them, from the first on, are voiced in advance. The others when they are first needed."""
        lines = list(lines)
        self._voice, self._folder, self._name, self._lines, self._first = voice, Path(folder), name, set(lines), lines[:most]

    def _file(self, text: str) -> Path:
        return self._folder / (hashlib.sha256(f"{self._name}|{text}".encode()).hexdigest()[:20] + ".pcm")

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        if text not in self._lines:
            async for piece in self._voice.stream(text):
                yield piece
            return
        f = self._file(text)
        if f.exists():
            yield f.read_bytes()
            return
        whole = b""
        async for piece in self._voice.stream(text):
            whole += piece
            yield piece
        if not getattr(self._voice, "as_chosen", True):
            return                                 # a stand-in spoke: next time the chosen voice gets its chance
        self._folder.mkdir(parents=True, exist_ok=True)
        f.write_bytes(whole)

    async def prepare(self) -> None:
        for text in dict.fromkeys(self._first):
            async for _ in self.stream(text):
                pass
