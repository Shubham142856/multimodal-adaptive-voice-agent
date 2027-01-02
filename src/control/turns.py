"""Who has the floor? A deterministic turn machine.

Two signals come in: a speech probability per frame (from a VAD) and, when a
pause begins, a score for "that sentence sounded finished" (from a turn model).
Decisions come out. There is no clock and no thread in here: time is counted in
frames, so a test or a replayed recording always gives the same answer.

Three rules shape it:

1. A turn ends once. Ending it clears the state that could end it again.
2. Overlap is reversible first and final second. Playback is held within
   ``overlap_ms``, then either released ("mm-hmm") or cancelled ("stop").
3. The turn model may shorten or lengthen the wait, never remove it. If it is
   missing or wrong, ``default_silence_ms`` and ``max_silence_ms`` still apply.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Callable


class Kind(str, Enum):
    SPEECH_STARTED = "speech_started"
    PAUSED = "paused"                      # safe to start a private draft
    RESUMED = "resumed"                    # throw that draft away
    TURN_ENDED = "turn_ended"              # answer now
    HOLD_PLAYBACK = "hold_playback"        # stop the agent's audio, keep its place
    RELEASE_PLAYBACK = "release_playback"  # carry on from that place
    INTERRUPTED = "interrupted"            # drop the rest of the agent's audio


@dataclass(frozen=True)
class Frame:
    t_ms: int
    pcm: bytes
    speech_prob: float


@dataclass(frozen=True)
class TurnEvent:
    kind: Kind
    t_ms: int
    audio: bytes = b""
    speech_ms: int = 0
    silence_ms: int = 0
    completion: float | None = None


@dataclass(frozen=True)
class TurnConfig:
    """Starting points, not truths. Fit them on your own recorded calls."""

    frame_ms: int = 30
    start_prob: float = 0.5
    stay_prob: float = 0.35        # lower than start_prob, so quiet syllables do not split a word
    preroll_ms: int = 300
    min_speech_ms: int = 90
    pause_ms: int = 180
    min_silence_ms: int = 240
    default_silence_ms: int = 700
    max_silence_ms: int = 1600
    overlap_ms: int = 120
    overlap_release_ms: int = 300
    interrupt_ms: int = 600
    wait: Callable[[float | None], float] | None = None     # from the turn model's score to the silence needed; replaces the three above


_ACKS = {
    "mm", "mmhmm", "mhm", "hmm", "hm", "uhhuh", "aha", "ah", "oh", "right", "sure",
    "haan", "ji", "accha", "achha", "theek", "hai", "great", "fine", "cool", "nice", "perfect", "thanks", "gotit", "isee", "thankyou",
    "makessense",
}
_PHRASES = ("uh huh", "mm hmm", "got it", "i see", "thank you", "makes sense")
_WANTS_THE_FLOOR = {"stop", "wait", "no", "nope", "hello", "hey", "actually", "sorry", "but", "excuse", "pause", "hold", "ruko", "nahi", "suno"}
_ACK_OR_ANSWER = {"yeah", "yes", "yep", "ok", "okay", "haan", "ji", "sure", "right", "theek", "hai"}


def is_backchannel(text: str, asking: bool = False) -> bool:
    """True for "mm-hmm" and friends. After a question, "yes" is an answer, not a nod."""
    text = re.sub(r"[^\w\s]", "", text.lower().replace("-", " ").replace("mm hm ", "mm hmm "))
    for p in _PHRASES:
        text = re.sub(rf"\b{p}\b", p.replace(" ", ""), text)
    words = text.split()
    allowed = (_ACKS - _ACK_OR_ANSWER) if asking else (_ACKS | _ACK_OR_ANSWER)
    return bool(words) and all(w in allowed for w in words)


def takes_the_floor(text: str, asking: bool = False) -> bool:
    """Is this clearly meant to stop the agent? One unknown word is not: recognisers mishear short sounds.
    Two words are, and so is a single one that asks for the floor or answers a question."""
    words = re.sub(r"[^\w\s]", "", text.lower()).split()
    return bool(words) and not is_backchannel(text, asking) and (asking or len(words) > 1 or words[0] in _WANTS_THE_FLOOR)


class _State(Enum):
    IDLE = 0
    SPEAKING = 1
    OVERLAP = 2


class TurnMachine:
    def __init__(self, config: TurnConfig | None = None) -> None:
        self.cfg = config or TurnConfig()
        c = self.cfg
        # The onset frames sit in the same buffer, so they are added on top of the pre-roll.
        self._recent: deque[Frame] = deque(maxlen=(c.preroll_ms + max(c.min_speech_ms, c.overlap_ms)) // c.frame_ms)
        self._agent = False
        self._asking = False
        self._reset()

    # ── what the rest of the system tells the machine ───────────────────────

    def agent_started(self, asking: bool = False) -> None:
        self._agent, self._asking = True, asking

    def agent_stopped(self) -> None:
        self._agent = self._asking = False
        if self._state is _State.OVERLAP:
            self._state = _State.SPEAKING

    def set_completion(self, p: float | None) -> None:
        """Turn-model score for the current pause. Any later speech clears it."""
        self._completion = None if p is None else min(1.0, max(0.0, p))

    def set_overlap_text(self, text: str) -> None:
        """Latest partial transcript of what was said over the agent."""
        self._overlap_text = text

    @property
    def caller_active(self) -> bool:
        return self._state is not _State.IDLE

    def current_audio(self) -> bytes:
        return b"".join(self._audio)

    # ── frames in, decisions out ────────────────────────────────────────────

    def push(self, f: Frame) -> list[TurnEvent]:
        c = self.cfg
        speech = f.speech_prob >= (c.stay_prob if self._onset or self._state is not _State.IDLE else c.start_prob)
        if speech:
            if self._silence:
                self._gap, self._gap_score = self._silence, self._completion
            self._silence = 0
            self._completion = None
        else:
            self._silence += c.frame_ms

        if self._state is _State.IDLE:
            return self._idle(f, speech)
        self._audio.append(f.pcm)
        self._speech += c.frame_ms if speech else 0
        if self._state is _State.OVERLAP:
            return self._overlap(f, speech)
        return self._speaking(f, speech)

    def _idle(self, f: Frame, speech: bool) -> list[TurnEvent]:
        c = self.cfg
        self._recent.append(f)
        self._onset = self._onset + c.frame_ms if speech else 0
        if self._onset < (c.overlap_ms if self._agent else c.min_speech_ms):
            return []
        keep = (c.preroll_ms + self._onset) // c.frame_ms
        self._audio = [x.pcm for x in list(self._recent)[-keep:]]
        self._speech = self._onset
        self._recent.clear()
        if self._agent:
            self._state = _State.OVERLAP
            return [TurnEvent(Kind.HOLD_PLAYBACK, f.t_ms)]
        self._state = _State.SPEAKING
        return [TurnEvent(Kind.SPEECH_STARTED, f.t_ms)]

    def _overlap(self, f: Frame, speech: bool) -> list[TurnEvent]:
        c, text = self.cfg, self._overlap_text
        nod = is_backchannel(text, self._asking)
        if takes_the_floor(text, self._asking) or self._speech >= c.interrupt_ms * (2 if nod else 1):
            self._state = _State.SPEAKING
            self._agent = self._asking = False
            return [TurnEvent(Kind.INTERRUPTED, f.t_ms, speech_ms=self._speech)]
        if self._silence >= c.overlap_release_ms:
            ev = TurnEvent(Kind.RELEASE_PLAYBACK, f.t_ms, speech_ms=self._speech)
            self._reset()
            return [ev]
        return []

    def _speaking(self, f: Frame, speech: bool) -> list[TurnEvent]:
        c = self.cfg
        if speech:
            if self._paused:
                self._paused = False
                return [TurnEvent(Kind.RESUMED, f.t_ms, silence_ms=self._gap, completion=self._gap_score)]
            return []
        out = []
        if not self._paused and self._silence >= c.pause_ms:
            self._paused = True
            out.append(TurnEvent(Kind.PAUSED, f.t_ms, b"".join(self._audio), self._speech, self._silence))
        if self._silence >= self.required_silence_ms():
            out.append(TurnEvent(Kind.TURN_ENDED, f.t_ms, b"".join(self._audio), self._speech,
                                 self._silence, self._completion))
            self._reset()
        return out

    def required_silence_ms(self) -> float:
        c = self.cfg
        if c.wait is not None:
            return c.wait(self._completion)
        if self._completion is None:
            return c.default_silence_ms
        return c.max_silence_ms - (c.max_silence_ms - c.min_silence_ms) * self._completion

    def _reset(self) -> None:
        self._state = _State.IDLE
        self._audio: list[bytes] = []
        self._onset = self._speech = self._silence = 0
        self._paused = False
        self._completion: float | None = None
        self._gap, self._gap_score = 0, None       # the pause that has just ended
        self._overlap_text = ""
