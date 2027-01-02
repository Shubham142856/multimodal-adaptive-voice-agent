"""What can listen, think and speak here, and how each of them is loaded.

"On this computer" is a promise: a local part has no hosted stand-in, so choosing
three local parts means that nothing of the call leaves the machine. A hosted
part may be replaced by another hosted one, and by a local one at the end.
"""

from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from typing import Any, Callable

import httpx

from src.control.evidence import EvidenceSet
from src.control.providers import FallbackChain

from . import fetch
from .assistants import MAVA, VOICE, sentences
from .brain import FROM_ACCOUNT, MINDS, NEED_NUMBER, mind, thinker
from .call import BACK, CODE_ENOUGH, CODE_SENT, CODE_SHORT, CODE_WRONG, GOODBYE, OFFER, PERSON, PHOTO, SHOP_DOWN, STILL_THERE, WAITING
from .ears import GroqWhisper, Listeners, NoOpinion, SpeechDetector, TurnEnd, parakeet, whisper
from .hindi import FIXED, Hindi
from .voices import HostedVoice, KokoroVoice, StoredLines, Voices

ROUTER = "https://openrouter.ai/api/v1"
FETCH = "Run python -m src.live.fetch"
KEY = {"groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}

# id, what the page calls it, where it runs, model, voice. The first that is ready is the default.
HEARS = (("parakeet", "Parakeet v3 on this computer", "here", "", ""),
         ("groq-whisper", "Whisper large v3 turbo on Groq", "groq", "whisper-large-v3-turbo", ""))
SPEAKS = (("router-inworld", "Inworld TTS 2 on OpenRouter", "openrouter", "inworld/inworld-tts-2-flash", "Abby"),
          ("router-kokoro", "Kokoro on OpenRouter", "openrouter", "hexgrad/kokoro-82m", "af_heart"),
          ("router-fish", "Fish S3 on OpenRouter, free", "openrouter", "fish-audio/s3-pro:free", ""),
          ("kokoro", "Kokoro on this computer", "here", "", "af_heart"))


def _own_voice(service: str, base: str) -> str | None:
    """The name of an assistant's voice at this service. Abby exists only at Inworld, and all others only in Kokoro."""
    if service == "router-inworld":
        return VOICE[base] if base == "abby" else None
    return ("af_heart" if base == "abby" else VOICE[base]) if service.endswith("kokoro") else None


class Parts:
    def __init__(self, models: Path = fetch.MODELS, keys: dict[str, str] | None = None, cores: int | None = None,
                 ollama: tuple[str, str] = ("http://localhost:11434", "llama3.2:1b"),
                 ollama_models: Callable[[], list[str]] | None = None, data: Path = Path("data/live")) -> None:
        self._models, self._keys, self._ollama, self._data = Path(models), keys or {}, ollama, data
        self._cores = cores or os.cpu_count() or 2
        self._threads = max(1, min(4, self._cores // 2 if self._cores > 2 else 2))
        self._ask_ollama = ollama_models or self._installed
        self._here = [m for m in self._ask_ollama()]
        self._loaded: dict[str, Any] = {}
        self._rests: dict[str, float] = {}
        self._silent: dict[str, Exception] = {}
        self._spoke = ""
        self._client: httpx.AsyncClient | None = None
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, data: Path) -> "Parts":
        env = os.environ.get
        return cls(keys={k: env(v, "") for k, v in KEY.items()}, data=data,
                   ollama=(env("OLLAMA_URL", "http://localhost:11434"), env("LIVE_OLLAMA_MODEL") or env("OLLAMA_MODEL") or "llama3.2:1b"))

    # ── what there is ───────────────────────────────────────────────────────

    def _installed(self) -> list[str]:
        try:
            return [m["name"] for m in httpx.get(self._ollama[0].rstrip("/") + "/api/tags", timeout=0.6).json()["models"]]
        except (httpx.HTTPError, ValueError, KeyError):
            return []

    def _missing(self, where: str, files: str = "") -> str:
        if where == "here":
            return "" if fetch.have(files, self._models) else FETCH
        return "" if self._keys.get(where) else f"Set {KEY[where]}"

    def setup(self) -> dict[str, Any]:
        def row(id: str, label: str, missing: str) -> dict[str, Any]:
            return {"id": id, "label": label, "ready": not missing, "missing": missing}
        model = self._ollama[1]
        there = any(m == model or m.split(":")[0] == model for m in self._here)
        hears = [row(i, l, self._missing(w, i)) for i, l, w, *_ in HEARS]
        thinks = [row(m.id, m.label, self._missing(m.where)) for m in MINDS]
        thinks.append(row("ollama", f"{model} on this computer", "" if there else f"Start Ollama and run: ollama pull {model}"))
        speaks = [row(i, l, self._missing(w, i)) for i, l, w, *_ in SPEAKS]
        pick = {k: next((o["id"] for o in v if o["ready"]), v[0]["id"])
                for k, v in (("hears", hears), ("thinks", thinks), ("speaks", speaks))}
        lacks = [f"can't {word}" for word, rows in (("think", thinks), ("speak", speaks)) if not any(o["ready"] for o in rows)]
        return {"hears": hears, "thinks": thinks, "speaks": speaks, "defaults": pick,
                "hindi": "" if self.hears_hindi() and fetch.have("kokoro", self._models) else f"Set {KEY['groq']} and run python -m src.live.fetch",
                "typing_only": not any(o["ready"] for o in hears),
                "cannot": f"Mava {' and '.join(lacks)} yet." if lacks else ""}

    def line_up(self, kind: str, choice: str) -> list[Any]:
        return [self._load(i) for i in self._stand_ins(kind, choice)]

    def _stand_ins(self, kind: str, choice: str) -> list[str]:
        """The chosen part first, then what may stand in for it."""
        table = HEARS if kind == "hears" else SPEAKS
        where = {i: w for i, _, w, *_ in table}
        ready = {o["id"] for o in self.setup()[kind] if o["ready"]}
        others = [] if where[choice] == "here" else sorted((i for i in where if i != choice and i in ready), key=lambda i: where[i] == "here")
        return [choice, *others]

    def _heard_of(self, voice: str, problem: Exception | None) -> None:
        """What became of a voice that was asked to speak."""
        if problem is None:
            self._silent.pop(voice, None)
            self._spoke = voice
        else:
            self._silent[voice] = problem

    def trouble(self) -> str:
        """For the owner: why calls sound different from what was chosen. Empty when they do not."""
        label, order = {i: l for i, l, *_ in SPEAKS}, [i for i, *_ in SPEAKS]
        first = next((v for v in order if v in self._silent), None)
        if first is None:
            return ""
        said = str(self._silent[first])
        why = ("has no credit left" if "refused 402" in said else "did not accept the key" if "refused 401" in said or "refused 403" in said
               else "gets too many requests" if "rate_limited" in said else "does not answer")
        return f"{label[first]} {why}" + (f", so {label[self._spoke]} speaks instead." if self._spoke and self._spoke != first else ".")

    def web(self) -> httpx.AsyncClient:
        """One client for everything hosted. Its connections stay open between answers."""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(20, connect=5),
                                             limits=httpx.Limits(max_keepalive_connections=20, keepalive_expiry=240))
        return self._client

    # ── loading, each part once ─────────────────────────────────────────────

    def _load(self, name: str) -> Any:
        with self._lock:
            if name not in self._loaded:
                self._loaded[name] = self._make(name)
            return self._loaded[name]

    def _make(self, name: str) -> Any:
        if name == "parakeet":
            return parakeet(self._models / "parakeet", self._threads)
        if name == "groq-whisper":
            return GroqWhisper(self._keys["groq"], HEARS[1][3], client=self.web())
        if name == "groq-whisper-hi":
            return GroqWhisper(self._keys["groq"], HEARS[1][3], client=self.web(), language="hi")
        if name == "turn":
            return TurnEnd(self._models / fetch.FILES["turn"][0].path)
        if name == "kokoro":
            return KokoroVoice(*(self._models / f.path for f in fetch.FILES["kokoro"]), threads=self._threads)
        model, voice = next((m, v) for i, _, _, m, v in SPEAKS if i == name)
        return HostedVoice(ROUTER, self._keys["openrouter"], model, voice or None, client=self.web())

    # ── what a call asks for ────────────────────────────────────────────────

    def detector(self) -> SpeechDetector:
        return SpeechDetector()

    def turn_end(self) -> Any:
        return self._load("turn") if fetch.have("turn", self._models) else NoOpinion()

    def ears(self, choice: str, language: str = "en") -> Listeners:
        if language == "hi":                       # Parakeet knows no Hindi, and the small Whisper that fits on this computer hears too much wrong
            return Listeners([self._load("groq-whisper-hi")] if self.hears_hindi() else [])
        return Listeners(self.line_up("hears", choice) if not self.setup()["typing_only"] else [])

    def hears_hindi(self) -> bool:
        return bool(self._keys.get("groq"))

    def partial_every_ms(self, choice: str) -> int | None:
        return 450 if choice == "parakeet" else None      # hosted recognisers are paid and limited per request

    def chain(self, choice: str, rules: str, tools: list[dict[str, Any]] | None = None) -> FallbackChain:
        # the model on this computer may take minutes to load, so it keeps its own, more patient client
        return mind(choice, self._keys, rules, self._ollama, None if choice == "ollama" else self.web(), tools)

    def mind(self, choice: str, rules: str, tools: list[dict[str, Any]] | None = None) -> Any:
        return thinker(choice, self._keys, rules, ollama=self._ollama, client=None if choice == "ollama" else self.web(), tools=tools)

    def speaks_for(self, a: dict[str, Any]) -> str:
        """What can speak with this assistant's voice. Kokoro runs hosted or here; here only if it was asked for or has to be."""
        if a.get("lang") == "hi":
            return "kokoro"                        # only here is it certain which language the voice reads
        if a["base"] == "abby" and self._keys.get("openrouter"):
            return "router-inworld"
        here = fetch.have("kokoro", self._models)
        return "kokoro" if here and (a["here"] or not self._keys.get("openrouter")) else "router-kokoro"

    def voice(self, choice: str, assistant: dict[str, Any] | None = None) -> StoredLines:
        from src.control.wording import ENGLISH
        from src.control.session import ASKED, MOMENT, THROUGH, TROUBLE
        a, name = assistant or MAVA, choice
        lines = [BACK.format(a["name"]), THROUGH, TROUBLE, MOMENT, ASKED, *ENGLISH.state_lines.values(), STILL_THERE, GOODBYE, PERSON, OFFER, WAITING, PHOTO]
        late = [NEED_NUMBER, FROM_ACCOUNT, CODE_SENT, CODE_WRONG, CODE_SHORT, CODE_ENOUGH, SHOP_DOWN]        # kept when they are first needed
        first = [a["greet"], *([a["must_know"]] if a.get("must_know") else [])]
        if a.get("lang") == "hi":
            hi, c = Hindi(), a["c"]
            heard = [*first, *a["knows_hi"].splitlines(), *FIXED, *(said.text for x in [*lines, *late] if (said := hi.say(x, [], EvidenceSet())))]
            voice = self._load("kokoro").like(VOICE[a["base"]], c["pace"], c["pitch"]).in_hindi()
            return StoredLines(Voices({"kokoro": voice}, rests=self._rests, tell=self._heard_of), self._data / "lines",
                               f"kokoro-hi|{VOICE[a['base']]}|{c['pace']}|{c['pitch']}", [hi.spoken(x) for x in heard], most=12)
        line_up = {i: self._load(i) for i in self._stand_ins("speaks", choice)}
        if own := _own_voice(choice, a["base"]):   # the page may choose another service; then that service's usual voice speaks
            c = a["c"]
            for i in line_up:
                if there := _own_voice(i, a["base"]):
                    line_up[i] = line_up[i].like(there, c["pace"], c["pitch"])
            name = f"{choice}|{own}|{c['pace']}|{c['pitch']}"
        return StoredLines(Voices(line_up, rests=self._rests, tell=self._heard_of), self._data / "lines", name,
                           [*first, *lines, *late, *sentences(a["knows"])], most=len(first) + len(lines))

    async def prepare(self, choice: dict[str, str]) -> None:
        """Load in a thread, so that other calls keep running."""
        def load() -> None:
            self.ears(choice["hears"]), self.turn_end(), self.voice(choice["speaks"])
        await asyncio.to_thread(load)

    async def warm_up(self) -> None:
        now = self.setup()
        if now["cannot"]:
            return
        await self.prepare(now["defaults"])
        if not now["typing_only"]:
            SpeechDetector()
            await asyncio.gather(*(r.transcribe(bytes(32000)) for r in self.line_up("hears", now["defaults"]["hears"])[:1]
                                   if not isinstance(r, GroqWhisper)))
        try:
            await self.voice(now["defaults"]["speaks"]).prepare()
        except Exception as e:               # a hosted voice may be out of reach; the call will say so itself
            print(f"The fixed lines could not be voiced in advance: {e}")
