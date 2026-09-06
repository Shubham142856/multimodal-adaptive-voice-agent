"""Outcome-conditioned variable memory decay engine.

Implements the retention score decay formula from audio.architecture.md:

    λ = f(age, status, severity, recurrence, confidence)

    retention(t) = exp(-λ * age_days)

Where λ is modulated by:
    - status:      resolved/contradicted events decay FASTER
    - severity:    high-severity events decay SLOWER (retained longer)
    - recurrence:  events mentioned multiple times decay SLOWER
    - confidence:  low-confidence events decay FASTER

The decay engine is called periodically (e.g., at call-start) to refresh
retention scores in the SQLite memory store.
"""

import math
import logging
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)


# ── Decay rate modifiers ───────────────────────────────────────────────────────
# Base decay λ per day (unresolved, medium severity, single mention, full confidence)
BASE_LAMBDA: float = 0.05

STATUS_MULTIPLIERS = {
    "pending":      1.0,    # normal decay
    "resolved":     2.5,    # resolved events decay faster (less relevant)
    "contradicted": 4.0,    # contradicted facts decay very fast
    "escalated":    0.5,    # escalated events retained longer (high stakes)
}

SEVERITY_MULTIPLIERS = {
    "low":      1.5,    # low severity decays faster
    "medium":   1.0,
    "high":     0.5,    # high severity retained longer
    "critical": 0.2,    # critical events barely decay
}


def compute_decay_lambda(
    status: str = "pending",
    severity: str = "medium",
    recurrence_count: int = 1,
    confidence: float = 1.0,
) -> float:
    """Compute the decay rate λ for a memory event.

    Args:
        status:          Event resolution state.
        severity:        Ticket/event severity label.
        recurrence_count: How many times this fact has been mentioned.
        confidence:      ASR / inference confidence [0, 1].

    Returns:
        λ ∈ (0, ∞) — higher means faster forgetting.
    """
    lam = BASE_LAMBDA

    # Status modifier
    status_mod = STATUS_MULTIPLIERS.get(status, 1.0)
    lam *= status_mod

    # Severity modifier
    severity_mod = SEVERITY_MULTIPLIERS.get(severity, 1.0)
    lam *= severity_mod

    # Recurrence modifier — exponential slow-down up to 10 mentions
    # Each additional mention reduces λ by ~15%
    recurrence_factor = 1.0 / (1.0 + 0.15 * min(recurrence_count - 1, 10))
    lam *= recurrence_factor

    # Confidence modifier — low confidence decays faster
    # confidence=1.0 → factor=1.0; confidence=0.5 → factor≈1.4
    confidence_factor = 1.0 + (1.0 - max(0.0, min(1.0, confidence)))
    lam *= confidence_factor

    return round(max(0.001, lam), 6)


def compute_retention(
    decay_lambda: float,
    created_at: datetime,
    reference_time: Optional[datetime] = None,
) -> float:
    """Compute current retention score using exponential decay.

    retention(t) = exp(-λ * age_days)

    Args:
        decay_lambda:    The event's λ value.
        created_at:      When the event was first recorded (UTC).
        reference_time:  Reference time for age calculation (default: now UTC).

    Returns:
        Retention score ∈ [0, 1].
    """
    if reference_time is None:
        reference_time = datetime.now(timezone.utc)

    # Normalise both timestamps to UTC-aware
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    if reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=timezone.utc)

    age_days = max(0.0, (reference_time - created_at).total_seconds() / 86400.0)
    retention = math.exp(-decay_lambda * age_days)
    return round(min(1.0, max(0.0, retention)), 6)


def refresh_event_retention(event: dict) -> dict:
    """Recompute and update the retention_score on a memory event dict.

    Accepts a dict as returned by ``MemoryStore.get_caller_events()``.
    Returns the same dict with ``retention_score`` updated in-place.
    """
    try:
        lam = float(event.get("decay_lambda", BASE_LAMBDA))
        created_raw = event.get("created_at")

        if isinstance(created_raw, str):
            # SQLite stores timestamps as strings
            try:
                created_at = datetime.fromisoformat(created_raw)
            except ValueError:
                created_at = datetime.now(timezone.utc)
        elif isinstance(created_raw, datetime):
            created_at = created_raw
        else:
            created_at = datetime.now(timezone.utc)

        event["retention_score"] = compute_retention(lam, created_at)

    except Exception as exc:
        logger.warning("Failed to refresh retention for event %s: %s", event.get("id"), exc)

    return event


def decay_summary(events: list[dict]) -> dict:
    """Return aggregate decay statistics for a list of memory events."""
    if not events:
        return {"total": 0, "active": 0, "faded": 0, "mean_retention": 0.0}

    active = [e for e in events if e.get("retention_score", 0) >= 0.1]
    faded = [e for e in events if e.get("retention_score", 0) < 0.1]
    mean_ret = (
        sum(e.get("retention_score", 0) for e in events) / len(events)
        if events else 0.0
    )
    return {
        "total": len(events),
        "active": len(active),
        "faded": len(faded),
        "mean_retention": round(mean_ret, 4),
    }
