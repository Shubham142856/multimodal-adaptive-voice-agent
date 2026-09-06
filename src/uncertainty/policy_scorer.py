"""Policy risk scorer — computes U_policy ∈ [0, 1] for a draft agent statement.

U_policy measures how close a draft statement is to a regulated commitment domain
(financial promises, SLA guarantees, account modifications, personal data handling).
It is the continuous upstream signal that feeds ``UncertaintyVector.u_policy``.

It is intentionally separate from ``CommitmentRiskTier``, which is the categorical
output of the Verifier (Phase 6) and operates on a fully-formed draft with full
context. U_policy is a cheap, fast pre-screen that runs on the raw draft text
before routing is decided.

Implementation uses a weighted keyword/pattern classifier — no ML model required
at this stage. Weights are calibrated to the four-tier risk hierarchy so that
the continuous output is consistent with the tier thresholds defined in
contracts.py (see architecture decision in project_review.md):

    INFORMATIONAL  →  U_policy ~ 0.00–0.10
    RECOMMENDATION →  U_policy ~ 0.10–0.40
    ACTIONABLE     →  U_policy ~ 0.40–0.70
    BINDING        →  U_policy ~ 0.70–1.00
"""

import re
import math
from typing import List, Tuple


# ── Signal pattern groups ──────────────────────────────────────────────────────
# Each entry: (compiled_regex, base_score_contribution)
# Scores are additive then clipped to [0, 1].

_BINDING_PATTERNS: List[Tuple[re.Pattern, float]] = [
    (re.compile(r"\b(guarantee|guaranteed|promise|promised)\b", re.I), 0.40),
    (re.compile(r"\b(will refund|refunding|full refund|immediate refund)\b", re.I), 0.45),
    (re.compile(r"\b(credit your account|account credit|compensat)\b", re.I), 0.45),
    (re.compile(r"\b(waive|waiving|waived).{0,20}(fee|charge|penalty)\b", re.I), 0.50),
    (re.compile(r"\b(SLA|service level agreement)\b", re.I), 0.35),
    (re.compile(r"\b(will|shall|promise|guarantee).{0,30}within \d+ (hour|day|business day)s?\b", re.I), 0.40),
    (re.compile(r"\bwithin \d+ (hour|day|business day)s?.{0,30}(refund|credit|resolv|replac|respond)\b", re.I), 0.40),
    (re.compile(r"\b(no charge|free of charge|at no cost)\b", re.I), 0.40),
    (re.compile(r"\b(escalat).{0,20}(manager|supervisor|director)\b", re.I), 0.30),
    (re.compile(r"\b(take care of|handle|sort out|make sure).{0,25}(refund|credit|resolv|fixed)\b", re.I), 0.45),
    (re.compile(r"\b(gets? refunded|resolved today|credit your balance)\b", re.I), 0.45),
]

_ACTIONABLE_PATTERNS: List[Tuple[re.Pattern, float]] = [
    (re.compile(r"\b(I will|I'll|we will|we'll).{0,30}(update|change|modify|cancel|process)\b", re.I), 0.25),
    (re.compile(r"\b(process(ing)?|submitting|submit).{0,20}(refund|return|exchange|order)\b", re.I), 0.30),
    (re.compile(r"\b(cancel(l?ing)?|modif(y|ying)|updat(e|ing)).{0,20}(order|account|subscription)\b", re.I), 0.30),
    (re.compile(r"\b(send(ing)?|dispatch(ing)?).{0,20}(replacement|technician|engineer)\b", re.I), 0.25),
    (re.compile(r"\b(ticket|case|request).{0,10}(creat|open|rais|log)\w*\b", re.I), 0.15),
    (re.compile(r"\b(check|track|lookup|status|inspect).{0,20}(order|shipment|delivery|ticket|account|package)\b", re.I), 0.25),
]

_RECOMMENDATION_PATTERNS: List[Tuple[re.Pattern, float]] = [
    (re.compile(r"\b(you could try|you might try|try exporting|try restarting|could try)\b", re.I), 0.12),
    (re.compile(r"\b(recommend|suggest|advise|consider)\b", re.I), 0.08),
    (re.compile(r"\b(you (could|might|may|should))\b", re.I), 0.06),
    (re.compile(r"\b(option(s)?|alternative(s)?|possible(ly)?)\b", re.I), 0.05),
    (re.compile(r"\b(typically|usually|generally|in most cases)\b", re.I), 0.04),
]

# Negation window: if "cannot", "won't", "unable" precedes a binding phrase, reduce score
_NEGATION_RE = re.compile(
    r"\b(cannot|can't|won't|will not|unable|not able|not eligible|not possible)\b",
    re.I,
)

# Personal data signals — any mention raises policy risk
_PII_RE = re.compile(
    r"\b(social security|SSN|date of birth|DOB|passport|bank account|routing number|CVV)\b",
    re.I,
)


class PolicyScorer:
    """Fast, stateless policy risk scorer for draft agent statements."""

    def score(self, draft_text: str) -> float:
        """Compute U_policy ∈ [0, 1] for a draft statement.

        Args:
            draft_text: The agent's draft response text.

        Returns:
            Continuous risk score ∈ [0, 1].
        """
        if not draft_text or not draft_text.strip():
            return 0.0

        text = draft_text.strip()
        raw_score = 0.0

        # ── Check for negation context ─────────────────────────────────────
        # A negation in the first 80 chars halves the binding/actionable risk
        has_leading_negation = bool(_NEGATION_RE.search(text[:80]))
        negation_factor = 0.5 if has_leading_negation else 1.0

        # ── Accumulate pattern scores ──────────────────────────────────────
        for pattern, weight in _BINDING_PATTERNS:
            if pattern.search(text):
                raw_score += weight * negation_factor

        for pattern, weight in _ACTIONABLE_PATTERNS:
            if pattern.search(text):
                raw_score += weight * negation_factor

        for pattern, weight in _RECOMMENDATION_PATTERNS:
            if pattern.search(text):
                raw_score += weight   # recommendations not affected by negation

        # ── PII boost ─────────────────────────────────────────────────────
        if _PII_RE.search(text):
            raw_score += 0.30

        if raw_score <= 0.0:
            return 0.0

        # ── Zero-grounded bounded score ───────────────────────────────────
        # When no patterns fire, score is 0.0 (Informational).
        # Multiple stacked patterns saturate at 1.0.
        u_policy = min(1.0, max(0.0, raw_score))
        return round(u_policy, 4)

    def explain(self, draft_text: str) -> dict:
        """Return a breakdown of which patterns fired (for debugging/audit)."""
        fired = []
        text = draft_text.strip()

        for pattern, weight in _BINDING_PATTERNS + _ACTIONABLE_PATTERNS + _RECOMMENDATION_PATTERNS:
            m = pattern.search(text)
            if m:
                fired.append({
                    "pattern": pattern.pattern,
                    "match": m.group(0),
                    "weight": weight,
                })

        return {
            "u_policy": self.score(draft_text),
            "fired_patterns": fired,
            "has_pii": bool(_PII_RE.search(text)),
            "has_negation": bool(_NEGATION_RE.search(text[:80])),
        }
