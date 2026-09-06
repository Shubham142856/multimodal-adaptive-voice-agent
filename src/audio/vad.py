"""Voice Activity Detection (VAD) with debounced turn endpointing and barge-in detection.

Note on Acoustic Echo Cancellation (AEC):
Hardware/WebRTC transport (e.g., Pipecat/LiveKit client with echoCancellation=True)
is assumed to perform echo cancellation upstream. The debouncer ensures transient acoustic
leaks or clicks do not falsely trigger barge-in.
"""

import math
# numpy removed; using built‑in math for calculations
from enum import Enum
from typing import Optional, Tuple, Dict, Any
from src.config import settings


class VADState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    SPEECH_DETECTED = "speech_detected"
    TURN_ENDED = "turn_ended"
    BARGE_IN = "barge_in"


class VADProcessor:
    """Frame-by-frame VAD processor supporting debounced speech detection and barge-in."""

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_duration_ms: int = 30,
        silence_threshold_ms: Optional[int] = None,
        energy_threshold: Optional[float] = None,
        min_speech_duration_ms: int = 90,
        min_barge_in_duration_ms: int = 120,
    ):
        self.sample_rate = sample_rate
        self.frame_duration_ms = frame_duration_ms
        self.frame_size = int(sample_rate * (frame_duration_ms / 1000.0))

        self.silence_threshold_ms = silence_threshold_ms or settings.vad_silence_threshold_ms
        self.energy_threshold = energy_threshold or settings.vad_energy_threshold
        self.min_speech_duration_ms = min_speech_duration_ms
        self.min_barge_in_duration_ms = min_barge_in_duration_ms

        # Internal state counters
        self.state: VADState = VADState.IDLE
        self.consecutive_speech_frames: int = 0
        self.consecutive_silence_frames: int = 0
        self.total_speech_frames_in_turn: int = 0
        self.is_agent_speaking: bool = False

        # Metrics for confidence calculation
        self.trailing_probabilities: list[float] = []

    def set_agent_speaking(self, speaking: bool) -> None:
        """Inform VAD processor whether the agent TTS output is currently active."""
        self.is_agent_speaking = speaking

    def reset_turn(self) -> None:
        """Reset turn detection state for the next incoming conversational turn."""
        self.state = VADState.IDLE
        self.consecutive_speech_frames = 0
        self.consecutive_silence_frames = 0
        self.total_speech_frames_in_turn = 0
        self.trailing_probabilities.clear()

    def calculate_frame_speech_prob(self, pcm_frame: bytes) -> float:
        """Calculate speech probability based on RMS energy and zero-crossing dynamics.

        Can be swapped with a neural model (e.g. Silero VAD) when ONNX runtime is initialized.
        """
        if len(pcm_frame) < self.frame_size * 2:
            return 0.0

        # Convert PCM bytes to signed 16‑bit integers
        int_samples = [int.from_bytes(pcm_frame[i:i+2], byteorder='little', signed=True)
                       for i in range(0, len(pcm_frame), 2)]
        # Normalize to [-1.0, 1.0]
        norm_samples = [s / 32768.0 for s in int_samples]
        # Compute RMS energy
        rms = math.sqrt(sum(s * s for s in norm_samples) / max(len(norm_samples), 1))

        # Sigmoid transform around energy threshold
        scale = 20.0
        prob = 1.0 / (1.0 + math.exp(-scale * (rms - (self.energy_threshold * 0.05))))
        # Clip to [0.0, 1.0]
        prob = max(0.0, min(1.0, prob))
        return prob

    def process_frame(self, pcm_frame: bytes) -> Tuple[VADState, Dict[str, Any]]:
        """Process a single PCM frame (e.g. 30ms) and return updated VAD state with metadata."""
        speech_prob = self.calculate_frame_speech_prob(pcm_frame)
        self.trailing_probabilities.append(speech_prob)
        if len(self.trailing_probabilities) > 50:
            self.trailing_probabilities.pop(0)

        is_speech = speech_prob >= 0.5
        required_onset_frames = max(1, int(self.min_speech_duration_ms / self.frame_duration_ms))
        required_silence_frames = max(1, int(self.silence_threshold_ms / self.frame_duration_ms))
        required_barge_frames = max(1, int(self.min_barge_in_duration_ms / self.frame_duration_ms))

        event_state = self.state

        if is_speech:
            self.consecutive_speech_frames += 1
            self.consecutive_silence_frames = 0

            # ── Barge-In Check (Agent is speaking) ────────────────────
            if self.is_agent_speaking:
                if self.consecutive_speech_frames >= required_barge_frames:
                    self.state = VADState.BARGE_IN
                    event_state = VADState.BARGE_IN
                    return event_state, {
                        "speech_prob": speech_prob,
                        "barge_in": True,
                        "speech_duration_ms": self.consecutive_speech_frames * self.frame_duration_ms,
                    }

            # ── Standard Speech Onset (Debounced) ─────────────────────
            if self.consecutive_speech_frames >= required_onset_frames:
                self.state = VADState.SPEECH_DETECTED
                event_state = VADState.SPEECH_DETECTED
                self.total_speech_frames_in_turn += 1
        else:
            self.consecutive_silence_frames += 1
            self.consecutive_speech_frames = 0

            # ── Turn Endpoint Check (Caller was speaking and stopped) ─
            if self.state == VADState.SPEECH_DETECTED:
                if self.consecutive_silence_frames >= required_silence_frames:
                    self.state = VADState.TURN_ENDED
                    event_state = VADState.TURN_ENDED

        # Calculate endpoint confidence from recent trailing silence stability
        endpoint_confidence = 1.0
        if len(self.trailing_probabilities) >= 5:
            recent_silence_probs = [1.0 - p for p in self.trailing_probabilities[-5:]]
            endpoint_confidence = sum(recent_silence_probs) / len(recent_silence_probs)

        metadata = {
            "speech_prob": speech_prob,
            "endpoint_confidence": max(0.0, min(1.0, endpoint_confidence)),
            "consecutive_speech_ms": self.consecutive_speech_frames * self.frame_duration_ms,
            "consecutive_silence_ms": self.consecutive_silence_frames * self.frame_duration_ms,
            "is_agent_speaking": self.is_agent_speaking,
        }

        return event_state, metadata
