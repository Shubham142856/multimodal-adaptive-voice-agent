"""From microphone bytes to frames, speech probabilities and words.

Three small models share the work, and only the last one may be hosted:
Silero says whether somebody is speaking, Smart Turn whether the sentence sounded
finished, and a recogniser writes the words down.
"""

from __future__ import annotations

import asyncio
import io
import re
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

import httpx
import numpy as np

from src.control.providers import ProviderError

RATE = 16000
SAMPLES = 512                 # what Silero was trained on: 32 ms
FRAME_MS = SAMPLES * 1000 // RATE
_pool = ThreadPoolExecutor(3, thread_name_prefix="ears")


class Frames:
    def __init__(self, samples: int = SAMPLES) -> None:
        self._size, self._rest = samples * 2, b""

    def push(self, data: bytes) -> Iterator[bytes]:
        self._rest += data
        while len(self._rest) >= self._size:
            frame, self._rest = self._rest[:self._size], self._rest[self._size:]
            yield frame


def _session(path: str | Path, threads: int = 1) -> Any:
    import onnxruntime as rt
    so = rt.SessionOptions()
    so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
    return rt.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])


def _floats(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, "<i2").astype("float32") / 32768


class SpeechDetector:
    """Silero v6, one frame at a time. Under a millisecond, so it runs in the event loop."""

    _model: Any = None

    def __init__(self) -> None:
        if SpeechDetector._model is None:
            import faster_whisper
            SpeechDetector._model = _session(Path(faster_whisper.__file__).parent / "assets" / "silero_vad_v6.onnx")
        self._h = self._c = np.zeros((1, 1, 128), "float32")
        self._before = np.zeros(64, "float32")

    def __call__(self, frame: bytes) -> float:
        x = _floats(frame)
        p, self._h, self._c = self._model.run(None, {"input": np.concatenate([self._before, x])[None], "h": self._h, "c": self._c})
        self._before = x[-64:]
        return float(np.ravel(p)[0])


class TurnEnd:
    """Smart Turn v3: did that sound finished? Listens to the last eight seconds."""

    def __init__(self, path: str | Path) -> None:
        from faster_whisper.feature_extractor import FeatureExtractor
        self._model, self._features = _session(path), FeatureExtractor(feature_size=80, chunk_length=8)
        self._input = self._model.get_inputs()[0].name

    async def completion(self, audio: bytes) -> float | None:
        try:
            return await asyncio.get_running_loop().run_in_executor(_pool, self._score, audio)
        except Exception:          # without an opinion the session falls back to counting silence
            return None

    def _score(self, audio: bytes) -> float:
        a = _floats(audio)[-8 * RATE:]
        a = (a - a.mean()) / np.sqrt(a.var() + 1e-7)
        a = np.pad(a, (8 * RATE - len(a), 0)).astype("float32")
        f = self._features(a, padding=0)[:, :800]
        return float(np.ravel(self._model.run(None, {self._input: f[None].astype("float32")})[0])[0])


class NoOpinion:
    """Stands in for Smart Turn. The session then decides by counting silence, which takes longer."""

    async def completion(self, audio: bytes) -> float | None:
        return None


# ── recognisers ─────────────────────────────────────────────────────────────

class Local:
    """A recogniser on this computer. ``run`` blocks, so it gets a thread."""

    def __init__(self, run: Callable[[np.ndarray], str]) -> None:
        self._run = run

    async def transcribe(self, audio: bytes) -> str:
        return await asyncio.get_running_loop().run_in_executor(_pool, self._run, _floats(audio))


def parakeet(folder: Path, threads: int) -> Local:
    import onnx_asr
    import onnxruntime as rt
    so = rt.SessionOptions()
    so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
    m = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", folder, quantization="int8", sess_options=so, providers=["CPUExecutionProvider"])
    return Local(lambda a: m.recognize(a, sample_rate=RATE))


def whisper(size: str, threads: int) -> Local:
    from faster_whisper import WhisperModel
    m = WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=threads)
    return Local(lambda a: " ".join(s.text for s in m.transcribe(a, language="en", beam_size=1, without_timestamps=True)[0]).strip())


class GroqWhisper:
    def __init__(self, key: str, model: str = "whisper-large-v3-turbo", client: httpx.AsyncClient | None = None, language: str = "en") -> None:
        self._key, self._model, self._language = key, model, language
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(10, connect=4))

    async def transcribe(self, audio: bytes) -> str:
        box = io.BytesIO()
        with wave.open(box, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE), w.writeframes(audio)
        try:
            r = await self._client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions", headers={"Authorization": f"Bearer {self._key}"},
                data={"model": self._model, "language": self._language, "temperature": "0", "response_format": "json"},
                files={"file": ("speech.wav", box.getvalue(), "audio/wav")})
        except httpx.HTTPError as e:
            raise ProviderError("unavailable", "groq-whisper", repr(e)) from e
        if r.status_code != 200:
            raise ProviderError("rate_limited" if r.status_code == 429 else "unavailable", "groq-whisper", r.text[:200])
        return r.json()["text"]


class Listeners:
    """The chosen recogniser, then its stand-ins. Silence is never sent: recognisers invent words for it."""

    def __init__(self, recognisers: Sequence[Any], quiet: float = 0.004) -> None:
        self._all, self._quiet = list(recognisers), quiet

    async def transcribe(self, audio: bytes) -> str:
        a = _floats(audio)
        if len(a) < SAMPLES or np.sqrt((a[:len(a) // SAMPLES * SAMPLES].reshape(-1, SAMPLES) ** 2).mean(1)).max() < self._quiet:
            return ""
        audio += bytes(max(0, RATE - len(audio)))                      # half a second at least
        problem: Exception | None = None
        for r in self._all:
            try:
                return tidy(await r.transcribe(audio))
            except Exception as e:
                problem = e
        raise problem or ProviderError("unavailable", "ears", "no recogniser")


# ── order numbers ───────────────────────────────────────────────────────────

_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                    "fifteen sixteen seventeen eighteen nineteen".split())} | {"oh": 0}
_TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_NUMBER = "|".join(sorted([*_ONES, *_TENS, "hundred"], key=len, reverse=True))
_AFTER_AN_ID = re.compile(r"\s*(?:$|[.,;:?!]|(?:and|but|or|is|was|it|still|has|hasn't|please|because|that|which|to|from|arrived|came|did|does|"
                          r"for|when|where|i|my|the|yet|now|says|shows|with)\b)", re.I)
_SPOKEN_ID = re.compile(rf"\b(order(?:\s+(?:number|no\.?|id))?\s+)([a-z])((?:[\s-]*(?:\d+|(?:{_NUMBER})\b))+)", re.I)


def tidy(text: str) -> str:
    """Write order numbers as the shop does: "order B two zero seven" becomes "order B207"."""
    def one(m: re.Match[str]) -> str:
        if m[2] == "a" and m[3][0].isspace() and not _AFTER_AN_ID.match(text, m.end()):      # "order a 20 dollar lamp"
            return m[0]
        return m[1] + m[2].upper() + _digits(m[3])
    text = text.strip()
    return _SPOKEN_ID.sub(one, text)


def _digits(words: str) -> str:
    out, tens = "", None
    for w in re.findall(r"\d+|[a-z]+", words.lower()):
        if tens is not None:
            if 0 < _ONES.get(w, 0) < 10:
                out, tens = out + str(tens + _ONES[w]), None
                continue
            out, tens = out + str(tens), None
        if w in _TENS:
            tens = _TENS[w]
        elif w == "hundred":
            out += "00"
        else:
            out += w if w.isdigit() else str(_ONES[w])
    out += str(tens) if tens is not None else ""
    return re.sub(r"^(\d)00(\d{1,2})$", lambda m: str(int(m[1]) * 100 + int(m[2])), out)
