"""Acoustic feature extractor for prosodic anomaly detection.

Computes per-turn features (fundamental frequency F0, RMS energy, speaking rate)
and compares them against a per-caller baseline to produce the acoustic
uncertainty component:

    U_acoustic = min(1.0,
        |F0_turn - mu_F0| / (2 * sigma_F0) +
        |RMS_turn - mu_RMS| / (2 * sigma_RMS)
    )

If the caller has fewer than ``MIN_BASELINE_TURNS`` turns, uncertainty defaults
to 0.5 (neutral) since we have insufficient data for anomaly detection.

Architecture ref: audio.architecture.md §Acoustic Analyzer
"""

import logging
import math
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

logger = logging.getLogger(__name__)

# Minimum turns before we trust the caller baseline statistics
MIN_BASELINE_TURNS: int = 3


@dataclass
class AcousticFeatures:
    """Per-turn acoustic feature snapshot."""
    f0_hz: float                        # Mean fundamental frequency (Hz); 0 = unvoiced
    rms_energy: float                   # Root-mean-square signal energy [0, 1]
    speaking_rate_syl_per_sec: float    # Estimated syllables per second
    voiced_fraction: float              # Fraction of voiced frames [0, 1]
    duration_s: float                   # Turn duration in seconds


@dataclass
class CallerAcousticBaseline:
    """Rolling Gaussian statistics for a single caller's acoustic profile."""
    f0_values: List[float] = field(default_factory=list)
    rms_values: List[float] = field(default_factory=list)
    rate_values: List[float] = field(default_factory=list)

    @property
    def n_turns(self) -> int:
        return len(self.f0_values)

    def update(self, features: AcousticFeatures) -> None:
        """Incorporate a new turn's features into the running baseline."""
        if features.f0_hz > 0:          # Only voiced turns update F0 baseline
            self.f0_values.append(features.f0_hz)
        self.rms_values.append(features.rms_energy)
        if features.speaking_rate_syl_per_sec > 0:
            self.rate_values.append(features.speaking_rate_syl_per_sec)

    def mean_std(self, values: List[float]) -> tuple[float, float]:
        """Return (mean, std) or (0, 1) if insufficient data."""
        if len(values) < 2:
            return 0.0, 1.0
        mu = sum(values) / len(values)
        variance = sum((v - mu) ** 2 for v in values) / len(values)
        return mu, math.sqrt(variance) or 1.0


class AcousticAnalyzer:
    """Extracts acoustic features from raw PCM audio and tracks per-caller baselines.

    Usage::

        analyzer = AcousticAnalyzer()
        features = analyzer.extract(pcm_bytes, sample_rate=16000)
        u_acoustic = analyzer.compute_uncertainty("caller_42", features)
        analyzer.update_baseline("caller_42", features)
    """

    def __init__(self) -> None:
        # caller_id → CallerAcousticBaseline
        self._baselines: dict[str, CallerAcousticBaseline] = {}

    # ── Feature Extraction ─────────────────────────────────────────────────

    def extract(self, pcm_bytes: bytes, sample_rate: int = 16000) -> AcousticFeatures:
        """Extract acoustic features from raw 16-bit PCM bytes.

        Uses librosa for F0 (via YIN) and RMS; falls back to lightweight
        pure-numpy computation when librosa is unavailable (e.g. in tests).

        Args:
            pcm_bytes: Raw signed 16-bit little-endian PCM.
            sample_rate: Audio sample rate in Hz.

        Returns:
            AcousticFeatures for this audio segment.
        """
        if len(pcm_bytes) < 2:
            return AcousticFeatures(0.0, 0.0, 0.0, 0.0, 0.0)

        audio_int16 = np.frombuffer(pcm_bytes, dtype=np.int16)
        audio_f32 = audio_int16.astype(np.float32) / 32768.0
        duration_s = len(audio_f32) / sample_rate

        try:
            features = self._extract_librosa(audio_f32, sample_rate, duration_s)
        except Exception as exc:
            logger.debug("librosa unavailable, using numpy fallback: %s", exc)
            features = self._extract_numpy(audio_f32, sample_rate, duration_s)

        return features

    def _extract_librosa(
        self, audio: np.ndarray, sr: int, duration_s: float
    ) -> AcousticFeatures:
        """Librosa-based extraction: YIN F0 + frame-level RMS."""
        import librosa  # type: ignore

        # ── F0 via YIN ─────────────────────────────────────────────────────
        f0_series = librosa.yin(
            audio,
            fmin=librosa.note_to_hz("C2"),   # ~65 Hz
            fmax=librosa.note_to_hz("C7"),   # ~2093 Hz
            sr=sr,
        )
        voiced_mask = f0_series > 0
        voiced_fraction = float(voiced_mask.mean()) if len(voiced_mask) > 0 else 0.0
        f0_hz = float(f0_series[voiced_mask].mean()) if voiced_mask.any() else 0.0

        # ── RMS energy ─────────────────────────────────────────────────────
        rms_frames = librosa.feature.rms(y=audio)[0]
        rms_energy = float(rms_frames.mean())

        # ── Speaking rate heuristic ────────────────────────────────────────
        # Approximate syllable count via energy envelope zero-crossing rate
        rate = self._estimate_speaking_rate(audio, sr, duration_s)

        return AcousticFeatures(
            f0_hz=f0_hz,
            rms_energy=rms_energy,
            speaking_rate_syl_per_sec=rate,
            voiced_fraction=voiced_fraction,
            duration_s=duration_s,
        )

    def _extract_numpy(
        self, audio: np.ndarray, sr: int, duration_s: float
    ) -> AcousticFeatures:
        """Lightweight pure-numpy fallback when librosa is not available."""
        # RMS
        rms_energy = float(np.sqrt(np.mean(audio ** 2)))

        # Zero-crossing rate as a voiced/F0 proxy
        zcr = float(np.mean(np.abs(np.diff(np.sign(audio)))) / 2)
        # Very rough F0 estimate from ZCR (not accurate, used as fallback only)
        f0_hz = zcr * sr / 2 if zcr > 0 else 0.0
        f0_hz = min(f0_hz, 400.0)   # cap at plausible human pitch

        voiced_fraction = 1.0 if rms_energy > 0.01 else 0.0
        rate = self._estimate_speaking_rate(audio, sr, duration_s)

        return AcousticFeatures(
            f0_hz=f0_hz,
            rms_energy=rms_energy,
            speaking_rate_syl_per_sec=rate,
            voiced_fraction=voiced_fraction,
            duration_s=duration_s,
        )

    def _estimate_speaking_rate(
        self, audio: np.ndarray, sr: int, duration_s: float
    ) -> float:
        """Estimate syllables/sec via energy envelope peak counting."""
        if duration_s < 0.1:
            return 0.0
        # Downsample to energy envelope (10ms frames)
        frame_len = max(1, sr // 100)
        n_frames = len(audio) // frame_len
        if n_frames < 2:
            return 0.0
        envelope = np.array([
            np.sqrt(np.mean(audio[i * frame_len:(i + 1) * frame_len] ** 2))
            for i in range(n_frames)
        ])
        # Count local maxima above threshold as syllable nuclei
        threshold = envelope.mean() * 0.5
        peaks = 0
        for i in range(1, len(envelope) - 1):
            if envelope[i] > envelope[i - 1] and envelope[i] > envelope[i + 1]:
                if envelope[i] > threshold:
                    peaks += 1
        return peaks / duration_s if duration_s > 0 else 0.0

    # ── Baseline Management ────────────────────────────────────────────────

    def update_baseline(self, caller_id: str, features: AcousticFeatures) -> None:
        """Incorporate a turn's features into the caller's running baseline."""
        if caller_id not in self._baselines:
            self._baselines[caller_id] = CallerAcousticBaseline()
        self._baselines[caller_id].update(features)

    def get_baseline(self, caller_id: str) -> Optional[CallerAcousticBaseline]:
        return self._baselines.get(caller_id)

    # ── Uncertainty Computation ────────────────────────────────────────────

    def compute_uncertainty(
        self, caller_id: str, features: AcousticFeatures
    ) -> float:
        """Compute U_acoustic ∈ [0, 1] vs. caller's established baseline.

        Returns 0.5 (neutral) if the caller has fewer than MIN_BASELINE_TURNS.

        Formula (from audio.architecture.md):
            U_acoustic = min(1.0,
                |F0 - mu_F0| / (2*sigma_F0) +
                |RMS - mu_RMS| / (2*sigma_RMS)
            )
        """
        baseline = self._baselines.get(caller_id)
        if baseline is None or baseline.n_turns < MIN_BASELINE_TURNS:
            return 0.5   # neutral — insufficient history

        mu_f0, sigma_f0 = baseline.mean_std(baseline.f0_values)
        mu_rms, sigma_rms = baseline.mean_std(baseline.rms_values)

        f0_z = abs(features.f0_hz - mu_f0) / (2.0 * sigma_f0) if sigma_f0 > 0 else 0.0
        rms_z = abs(features.rms_energy - mu_rms) / (2.0 * sigma_rms) if sigma_rms > 0 else 0.0

        u_acoustic = min(1.0, f0_z + rms_z)
        return round(u_acoustic, 4)

    def caller_stats(self, caller_id: str) -> dict:
        """Return summary statistics for a caller's acoustic baseline."""
        baseline = self._baselines.get(caller_id)
        if not baseline:
            return {"caller_id": caller_id, "n_turns": 0}
        mu_f0, sigma_f0 = baseline.mean_std(baseline.f0_values)
        mu_rms, sigma_rms = baseline.mean_std(baseline.rms_values)
        return {
            "caller_id": caller_id,
            "n_turns": baseline.n_turns,
            "f0_mean_hz": round(mu_f0, 2),
            "f0_std_hz": round(sigma_f0, 2),
            "rms_mean": round(mu_rms, 4),
            "rms_std": round(sigma_rms, 4),
        }
