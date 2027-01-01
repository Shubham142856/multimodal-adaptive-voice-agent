"""The voice: text in, 24 kHz sound out, in pieces, as early as possible."""

from __future__ import annotations

import asyncio
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, AsyncIterator, Iterable, Sequence

import httpx
import numpy as np

from src.control.providers import ProviderError

RATE = 24000
_pool = ThreadPoolExecutor(1, thread_name_prefix="voice")


def breaths(text: str, first: int = 24, rest: int = 12) -> list[str]:
    """Cut where a speaker would breathe. Never inside an order number that is being spelled."""
    out, start = [], 0
    for m in re.finditer(r"(\w+)[,;:]\s+", text):
        if len(m[1]) > 1 and m.end() - start >= first and len(text) - m.end() >= rest:
            out.append(text[start:m.end()].strip())
            start = m.end()
    return [*out, text[start:]]


class KokoroVoice:
    """Kokoro 82M on this computer."""

    def __init__(self, model: str | Path, voices: str | Path, voice: str = "af_heart", threads: int = 2) -> None:
        import onnxruntime as rt
        from kokoro_onnx import Kokoro
        so = rt.SessionOptions()
        so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
        self._k = Kokoro.from_session(rt.InferenceSession(str(model), so, providers=["CPUExecutionProvider"]), str(voices))
        self._voice = voice

    def _say(self, text: str) -> bytes:
        sound, _ = self._k.create(text, voice=self._voice, speed=1.05, lang="en-us")
        return (np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes()

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        loop, parts = asyncio.get_running_loop(), breaths(text)
        for i, part in enumerate(parts):
            yield await loop.run_in_executor(_pool, self._say, part) + bytes(RATE // 10 * 2 if i < len(parts) - 1 else 0)


class HostedVoice:
    """Any voice behind an OpenAI-style /audio/speech address that can stream raw samples."""

    def __init__(self, base_url: str, key: str, model: str, voice: str | None, client: httpx.AsyncClient | None = None) -> None:
        self._url, self._head = base_url.rstrip("/") + "/audio/speech", {"Authorization": f"Bearer {key}"}
        self._body = {"model": model, "response_format": "pcm", **({"voice": voice} if voice else {})}
        self._name, self._client = model, client or httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5))

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        try:
            async with self._client.stream("POST", self._url, headers=self._head, json={**self._body, "input": text}) as r:
                if r.status_code != 200:
                    raise ProviderError("rate_limited" if r.status_code == 429 else "refused", self._name,
                                        f"{r.status_code} {(await r.aread())[:200].decode('utf-8', 'replace')}")
                rate = re.search(r"rate=(\d+)", r.headers.get("content-type", ""))
                async for piece in _prepare(r.aiter_bytes(), int(rate[1]) if rate else RATE):
                    yield piece
        except httpx.HTTPError as e:
            raise ProviderError("unavailable", self._name, repr(e)) from e


async def _prepare(chunks: AsyncIterator[bytes], rate: int) -> AsyncIterator[bytes]:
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
    """The chosen voice, then its stand-ins. Once a sentence has started, it is not started again in another voice."""

    def __init__(self, voices: Sequence[Any]) -> None:
        self._all = list(voices)

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        problem: Exception | None = None
        for v in self._all:
            began = False
            try:
                async for piece in v.stream(text):
                    began = True
                    yield piece
                return
            except Exception as e:
                if began:
                    raise
                problem = e
        raise problem or ProviderError("unavailable", "voice", "no voice")


class StoredLines:
    """Lines that are the same in every call are voiced once. Sentences about a customer never touch the disk."""

    def __init__(self, voice: Any, folder: Path, name: str, lines: Iterable[str]) -> None:
        self._voice, self._folder, self._name, self._lines = voice, Path(folder), name, set(lines)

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
        self._folder.mkdir(parents=True, exist_ok=True)
        f.write_bytes(whole)

    async def prepare(self) -> None:
        for text in sorted(self._lines):
            async for _ in self.stream(text):
                pass
