"""The physics between a mouth and a recogniser.

Used in two ways: to make test calls as bad as real ones (a fan, a big room, a
telephone), and to measure a real line (how loud, how noisy, how much echo).

Sound is a float array between -1 and 1 unless it says "pcm" (16 bit) or "mu-law".
Levels are in decibels: 20 dB is ten times the pressure, 0 dB is the loudest possible.
"""

from __future__ import annotations

import math

import numpy as np

_EPS = 1e-12


def level_db(x: np.ndarray) -> float:
    power = float(np.mean(np.square(x, dtype="float64"))) if len(x) else 0.0
    return max(-120.0, 10 * math.log10(power + _EPS))


# ── making a line worse ──────────────────────────────────────────────────

def noise(kind: str, n: int, seed: int = 0, rate: int = 16000) -> np.ndarray:
    """``hiss``: every frequency alike. ``fan``: mostly below 300 Hz, with the hum of the blades. ``street``: low, and it swells."""
    rng = np.random.default_rng(seed)
    white = rng.normal(0, 1, n)
    if kind == "hiss":
        out = white
    elif kind in ("fan", "street"):
        f = np.fft.rfftfreq(n, 1 / rate)
        edge = 90 if kind == "fan" else 250
        out = np.fft.irfft(np.fft.rfft(white) / (1 + (f / edge) ** 2), n)
        t = np.arange(n) / rate
        out /= np.std(out) + _EPS
        if kind == "fan":
            out += sum(0.5 / k * np.sin(2 * np.pi * 47 * k * t + k) for k in (1, 2, 3))
        else:
            out *= 1 + 0.7 * np.sin(2 * np.pi * 0.35 * t + rng.uniform(0, 6))
    else:
        raise ValueError(f"no such noise: {kind}")
    return (out / (np.sqrt(np.mean(out ** 2)) + _EPS)).astype("float32")


def add_noise(x: np.ndarray, n: np.ndarray, snr: float, speech_only: bool = False) -> np.ndarray:
    """``snr`` decibels between voice and noise. ``speech_only``: measure the voice without its pauses."""
    voice = _powers(x, 480)
    wanted = 10 * math.log10(float(voice[voice > voice.max() * 0.01].mean()) + _EPS) if speech_only else level_db(x)
    return (x + n * 10 ** ((wanted - snr - level_db(n)) / 20)).astype("float32")


def room(x: np.ndarray, rate: int, seconds: float, direct_db: float = 3, seed: int = 0) -> np.ndarray:
    """A room in which a sound needs ``seconds`` to fall by 60 dB (Sabine's reverberation time)."""
    t = np.arange(int(rate * seconds * 1.2)) / rate
    tail = np.random.default_rng(seed).normal(0, 1, len(t)) * 10 ** (-3 * t / seconds)
    tail[0] = 0
    tail *= 10 ** (-direct_db / 20) / math.sqrt(float(np.sum(tail ** 2)) + _EPS)
    tail[0] = 1
    size = len(x) + len(tail)
    return np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(tail, size), size)[:len(x)].astype("float32")


def phone_line(x: np.ndarray, rate: int = 16000) -> np.ndarray:
    """300 to 3400 Hz, 8000 samples a second, 8 bits in mu-law: what is left of a voice after a telephone network."""
    f = np.fft.rfftfreq(len(x), 1 / rate)
    gain = 1 / np.sqrt((1 + (300 / np.maximum(f, 1)) ** 4) * (1 + (f / 3400) ** 16))
    narrow = resample(np.fft.irfft(np.fft.rfft(x) * gain, len(x)), rate, 8000)
    back = np.frombuffer(mulaw_decode(mulaw_encode(to_pcm(narrow))), "<i2").astype("float32") / 32768
    return _fit(resample(back, 8000, rate), len(x))


def high_pass(x: np.ndarray, rate: int, hz: float) -> np.ndarray:
    """Takes out rumble below the voice (second order)."""
    f = np.fft.rfftfreq(len(x), 1 / rate)
    return np.fft.irfft(np.fft.rfft(x) / np.sqrt(1 + (hz / np.maximum(f, 1e-3)) ** 4), len(x)).astype("float32")


# ── measuring a line ─────────────────────────────────────────────────────

def snr_db(x: np.ndarray, rate: int) -> float:
    """Distance between the voice and the background, from the loud and the quiet moments of the same recording."""
    p = np.sort(_powers(x, int(rate * 0.03)))
    if len(p) < 10:
        return 0.0
    quiet = float(np.median(p[:max(3, len(p) // 5)]))
    loud = float(np.median(p[p >= max(np.quantile(p, 0.95) * 0.25, quiet * 1.2)])) if p[-1] > quiet * 1.2 else quiet
    return min(60.0, 10 * math.log10(max(loud - quiet, _EPS) / (quiet + _EPS)))


def echo_delay(said: np.ndarray, heard: np.ndarray, rate: int, most_ms: int = 1000) -> tuple[float, float]:
    """After how many milliseconds the agent's own voice comes back, and how alike it is (0 to 1)."""
    a, b = said - np.mean(said), heard - np.mean(heard)
    size = len(a) + len(b)
    lags = np.fft.irfft(np.fft.rfft(b, size) * np.conj(np.fft.rfft(a, size)), size)[:int(rate * most_ms / 1000) + 1]
    at = int(np.argmax(np.abs(lags)))
    return at * 1000 / rate, float(abs(lags[at]) / (np.linalg.norm(a) * np.linalg.norm(b) + _EPS))


# ── telephone formats ────────────────────────────────────────────────────

def to_pcm(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def mulaw_encode(pcm: bytes) -> bytes:
    """ITU-T G.711: 16 bit to 8, with fine steps where sound is quiet."""
    x = np.frombuffer(pcm, "<i2").astype("int32")
    sign = np.where(x < 0, 0x80, 0)
    mag = np.minimum(np.abs(x), 32635) + 0x84
    exp = np.floor(np.log2(mag)).astype("int32") - 7
    return (~(sign | exp << 4 | mag >> exp + 3 & 0x0F) & 0xFF).astype("uint8").tobytes()


_U = ~np.arange(256) & 0xFF
_MULAW = np.where(_U & 0x80, -1, 1) * ((((_U & 0x0F) << 3) + 0x84 << (_U >> 4 & 7)) - 0x84)


def mulaw_decode(data: bytes) -> bytes:
    return _MULAW[np.frombuffer(data, "uint8")].astype("<i2").tobytes()


class Resampler:
    """Changes the number of samples per second of a running stream, piece by piece, without clicks between pieces.

    Every new sample is a weighted sum of the old ones around it (a windowed sinc). The low-pass is part of the
    weights, so going down does not fold high sounds into the audible range."""

    ZEROS = 16

    def __init__(self, a: int, b: int) -> None:
        g = math.gcd(a, b)
        self._up, self._down = b // g, a // g
        cut = min(1.0, b / a) * 0.95
        self._half = math.ceil(self.ZEROS / cut)
        k = np.arange(-self._half, self._half + 1)
        rows = []
        for phase in range(self._up):
            t = k - phase / self._up
            w = np.where(np.abs(t) < self._half + 1, np.cos(np.pi * t / (2 * (self._half + 1))) ** 2, 0)
            row = np.sinc(t * cut) * cut * w
            rows.append(row / row.sum())
        self._weights = np.array(rows)
        self._seen = np.zeros(self._half)             # input from index self._from on; starts with silence
        self._from, self._next = -self._half, 0

    def push(self, x: np.ndarray, last: bool = False) -> np.ndarray:
        end = self._from + len(self._seen) + len(x)
        self._seen = np.concatenate([self._seen, x, np.zeros(self._half if last else 0)])
        # output n sits at input position n * down / up
        stop = math.ceil(end * self._up / self._down) if last else max(self._next, ((end - self._half) * self._up - 1) // self._down + 1)
        n = np.arange(self._next, stop)
        if not len(n):
            return np.zeros(0, "float32")
        at, phase = n * self._down // self._up, n * self._down % self._up
        rows = self._seen[(at - self._from)[:, None] + np.arange(-self._half, self._half + 1)]
        out = np.einsum("ij,ij->i", rows, self._weights[phase])
        self._next = stop
        keep = stop * self._down // self._up - self._half
        self._seen, self._from = self._seen[keep - self._from:], keep
        return out.astype("float32")


def resample(x: np.ndarray, a: int, b: int) -> np.ndarray:
    return x.astype("float32") if a == b else Resampler(a, b).push(x, last=True)


def _powers(x: np.ndarray, size: int) -> np.ndarray:
    n = len(x) // size
    return np.mean(x[:n * size].reshape(n, size).astype("float64") ** 2, axis=1) + _EPS


def _fit(x: np.ndarray, n: int) -> np.ndarray:
    return x[:n] if len(x) >= n else np.pad(x, (0, n - len(x)))
