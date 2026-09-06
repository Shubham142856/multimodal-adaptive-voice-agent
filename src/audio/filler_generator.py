"""Filler phrase generator for Speaker-Thinker conversational latency masking.

Latency Masking Architectural Invariant:
    User stops speaking (speech endpoint detected)
            │
            ├── Concurrently: ASR finalization, Cognitive Routing, RAG, LLM generation, Verification
            │
            └── Filler Generator
                    │
                    ▼
            Immediate acknowledgment audio dispatched (<200ms)
                    │
                    ▼
            Final response payload becomes ready in background
                    │
                    ▼
            Seamless transition to actual response playback

Key Metrics:
    - endpoint_to_filler_ms: Speech endpoint detection -> first filler audio frame dispatched.
    - endpoint_to_response_ms: Speech endpoint detection -> final verified response ready.
    - filler_duration_ms: Duration of synthesized or cached acknowledgment audio.
    - filler_coverage_rate: % of turns where response is ready before filler audio is exhausted.
    - perceived_wait_time_ms: max(0, endpoint_to_response_ms - (endpoint_to_filler_ms + filler_duration_ms)).
"""

import random
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from src.models.contracts import ComputeBudgetRoute


class FillerCoverageMetrics(BaseModel):
    """Structured metrics tracking the latency-masking efficacy per turn."""
    endpoint_to_filler_ms: float = Field(
        default=0.0,
        description="Time from speech endpoint detection to first filler audio frame dispatched (target <200ms)."
    )
    endpoint_to_response_ms: float = Field(
        default=0.0,
        description="Total turnaround time from endpoint to completed verified response."
    )
    filler_duration_ms: float = Field(
        default=0.0,
        description="Acoustic playback duration of the filler audio."
    )
    filler_text: str = Field(
        default="",
        description="Text content of the emitted acknowledgment phrase."
    )
    filler_type: str = Field(
        default="general",
        description="Intent category: fast_informational, transactional_action, complex_epistemic, general."
    )
    covered: bool = Field(
        default=False,
        description="True if final response was ready before filler audio ended."
    )
    perceived_wait_time_ms: float = Field(
        default=0.0,
        description="User-perceived dead air duration: max(0, endpoint_to_response_ms - (endpoint_to_filler_ms + filler_duration_ms))."
    )


# Contextual phrase library with approximate conversational speech durations (at ~150 wpm)
FILLER_LIBRARY: Dict[str, List[Tuple[str, float]]] = {
    "fast_informational": [
        ("Let me check that for you.", 900.0),
        ("One moment please.", 800.0),
        ("Looking into that right now.", 1000.0),
        ("Just a second...", 750.0),
    ],
    "transactional_action": [
        ("Looking up your account details now.", 1300.0),
        ("Checking your order status right now...", 1400.0),
        ("Pulling up that record for you...", 1250.0),
        ("Accessing our systems to check that...", 1500.0),
    ],
    "complex_epistemic": [
        ("Let me investigate that for you.", 1400.0),
        ("Reviewing the policy details on that right now...", 1700.0),
        ("Checking our guidelines to give you an accurate answer...", 1900.0),
        ("Let me look into the specifics of your request...", 1600.0),
    ],
    "general": [
        ("One second, let me check...", 900.0),
        ("Looking that up now...", 950.0),
        ("Give me just a moment...", 1050.0),
    ],
}


class FillerGenerator:
    """Generates contextual filler acknowledgments and computes latency-masking budgets."""

    def __init__(self, seed: Optional[int] = None) -> None:
        self._rng = random.Random(seed)

    def select_filler(
        self,
        route: Optional[ComputeBudgetRoute] = None,
        caller_utterance: Optional[str] = None,
        intent_hint: Optional[str] = None,
    ) -> Tuple[str, float, str]:
        """Select an acknowledgment phrase matched to the estimated query complexity.

        Args:
            route: Predicted or determined compute budget route.
            caller_utterance: Raw transcript text of caller.
            intent_hint: Optional explicit intent classification.

        Returns:
            Tuple of (filler_text, estimated_duration_ms, category_name).
        """
        # Category resolution
        category = "general"
        if intent_hint in FILLER_LIBRARY:
            category = intent_hint
        elif route == ComputeBudgetRoute.FAST_PATH:
            category = "fast_informational"
        elif route == ComputeBudgetRoute.DEEP_PATH:
            category = "complex_epistemic"
        elif route == ComputeBudgetRoute.NORMAL_PATH:
            category = "transactional_action"
        elif caller_utterance:
            lower = caller_utterance.lower()
            if any(k in lower for k in ["order", "account", "status", "cancel", "refund", "ticket", "bill"]):
                category = "transactional_action"
            elif any(k in lower for k in ["why", "how", "policy", "legal", "terms", "explain", "investigate"]):
                category = "complex_epistemic"
            elif any(k in lower for k in ["hours", "location", "address", "phone", "hello", "hi"]):
                category = "fast_informational"

        candidates = FILLER_LIBRARY.get(category, FILLER_LIBRARY["general"])
        text, duration_ms = self._rng.choice(candidates)
        return text, duration_ms, category

    @staticmethod
    def compute_metrics(
        endpoint_to_filler_ms: float,
        endpoint_to_response_ms: float,
        filler_duration_ms: float,
        filler_text: str = "",
        filler_type: str = "general",
    ) -> FillerCoverageMetrics:
        """Compute the turn-level latency-masking metrics."""
        total_covered_window = endpoint_to_filler_ms + filler_duration_ms
        covered = endpoint_to_response_ms <= total_covered_window
        perceived_wait = max(0.0, endpoint_to_response_ms - total_covered_window)

        return FillerCoverageMetrics(
            endpoint_to_filler_ms=round(endpoint_to_filler_ms, 2),
            endpoint_to_response_ms=round(endpoint_to_response_ms, 2),
            filler_duration_ms=round(filler_duration_ms, 2),
            filler_text=filler_text,
            filler_type=filler_type,
            covered=covered,
            perceived_wait_time_ms=round(perceived_wait, 2),
        )

    @staticmethod
    def calculate_filler_coverage_budget(
        mean_response_latency_ms: float,
        filler_duration_ms: float = 1200.0,
        endpoint_to_filler_ms: float = 120.0,
    ) -> Dict[str, Any]:
        """Analyze the latency budget needed to mask conversational dead air.

        Args:
            mean_response_latency_ms: Total turnaround time of the inference/router pipeline.
            filler_duration_ms: Duration of acknowledgment phrase playback.
            endpoint_to_filler_ms: Dispatch latency to start filler playback.

        Returns:
            Dict containing coverage analysis and latency gap.
        """
        masked_window_ms = endpoint_to_filler_ms + filler_duration_ms
        latency_gap_ms = max(0.0, mean_response_latency_ms - masked_window_ms)
        is_fully_masked = mean_response_latency_ms <= masked_window_ms

        return {
            "mean_response_latency_ms": mean_response_latency_ms,
            "endpoint_to_filler_ms": endpoint_to_filler_ms,
            "filler_duration_ms": filler_duration_ms,
            "total_masked_window_ms": masked_window_ms,
            "unmasked_dead_air_ms": latency_gap_ms,
            "is_fully_masked": is_fully_masked,
            "max_tolerable_llm_latency_ms": masked_window_ms,
        }
