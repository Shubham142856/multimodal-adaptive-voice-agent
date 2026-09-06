"""Multimodal Uncertainty Controller — produces CognitiveState per turn.

Computes the 5-component epistemic uncertainty vector U_t and the separate
policy risk signal r_policy, bundles them into a CognitiveState, and exposes
the operative route via CognitiveState.operative_route.

Architecture: U and R are intentionally separate.
    - U_t = Σ(w_k * U_k), k ∈ {asr, semantic, acoustic, retrieval, memory}
    - r_policy is computed by PolicyScorer and lives on the risk side of CognitiveState
    - Routing: f(U_t, r_policy) — see CognitiveState.operative_route

Route thresholds (from contracts.py and audio.architecture.md):
    Fast Path   : r_policy < 0.10  AND  U_t < 0.25   (no Verifier call)
    Normal Path : r_policy ≥ 0.10  OR   0.25 ≤ U_t < 0.65  (cheap Verifier pass)
    Deep Path   : U_t ≥ 0.65   (full Verifier + extended reasoning)
"""

import logging
from typing import Optional

from src.models.contracts import (
    CognitiveState,
    ComputeBudgetRoute,
    UncertaintyVector,
    _R_POLICY_FAST_CEILING,
    _U_T_FAST_CEILING,
    _U_T_DEEP_FLOOR,
)
from src.uncertainty.policy_scorer import PolicyScorer

logger = logging.getLogger(__name__)


# ── Default 5-component weights (must sum to 1.0) ─────────────────────────────
# ASR carries the most weight: it is directly observable and the most frequent
# failure mode in voice systems.  Retrieval entropy is raised from 0.15→0.20
# because bad retrieval is a leading indicator of hallucination in RAG responses.
DEFAULT_WEIGHTS: dict[str, float] = {
    "asr":       0.30,
    "semantic":  0.25,
    "acoustic":  0.15,
    "retrieval": 0.20,
    "memory":    0.10,
}


class TurnInput:
    """All inputs needed to compute one turn's CognitiveState.

    Fields left as None are replaced with neutral defaults (0.5) so the
    controller can operate even when upstream components are not yet wired.
    Design principle: explicit None means "signal unavailable" — the controller
    applies a neutral estimate rather than crashing or silently ignoring.
    """

    __slots__ = (
        "asr_token_confidence",
        "asr_endpoint_confidence",
        "semantic_novelty",
        "retrieval_entropy",
        "acoustic_anomaly",
        "acoustic_available",
        "draft_text",
        "contradiction_score",
        "caller_id",
        "call_id",
        "turn_index",
    )

    def __init__(
        self,
        asr_token_confidence: float = 1.0,
        asr_endpoint_confidence: float = 1.0,
        semantic_novelty: Optional[float] = None,
        retrieval_entropy: Optional[float] = None,
        acoustic_anomaly: Optional[float] = None,
        acoustic_available: bool = True,
        draft_text: str = "",
        contradiction_score: Optional[float] = None,
        caller_id: str = "unknown",
        call_id: str = "unknown",
        turn_index: int = 0,
    ) -> None:
        self.asr_token_confidence = asr_token_confidence
        self.asr_endpoint_confidence = asr_endpoint_confidence
        self.semantic_novelty = semantic_novelty
        self.retrieval_entropy = retrieval_entropy
        self.acoustic_anomaly = acoustic_anomaly
        self.acoustic_available = acoustic_available
        self.draft_text = draft_text
        self.contradiction_score = contradiction_score
        self.caller_id = caller_id
        self.call_id = call_id
        self.turn_index = turn_index


class UncertaintyController:
    """Assembles per-turn CognitiveState from multi-source signals.

    Produces:
        - 5-component UncertaintyVector (epistemic uncertainty only)
        - r_policy from PolicyScorer (claim risk, separate from uncertainty)
        - CognitiveState bundling both, with operative_route as a property

    Args:
        weights: Optional override for 5-component weights (must sum to 1.0).
        policy_scorer: Optional pre-built PolicyScorer instance.
    """

    def __init__(
        self,
        weights: Optional[dict[str, float]] = None,
        policy_scorer: Optional[PolicyScorer] = None,
    ) -> None:
        self.weights = weights or DEFAULT_WEIGHTS
        self._validate_weights()
        self.policy_scorer = policy_scorer or PolicyScorer()

    def _validate_weights(self) -> None:
        total = sum(self.weights.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                f"Uncertainty weights must sum to 1.0, got {total:.6f}. "
                f"Weights: {self.weights}"
            )
        required = {"asr", "semantic", "acoustic", "retrieval", "memory"}
        if set(self.weights.keys()) != required:
            raise ValueError(
                f"Weights keys must match exactly {required}, got {set(self.weights.keys())}"
            )

    # ── U component computation ────────────────────────────────────────────────

    def _u_asr(self, inp: TurnInput) -> float:
        """U_asr = 1 - mean(token_confidence, endpoint_confidence)."""
        mean_conf = (inp.asr_token_confidence + inp.asr_endpoint_confidence) / 2.0
        return round(1.0 - max(0.0, min(1.0, mean_conf)), 4)

    def _u_semantic(self, inp: TurnInput) -> float:
        return round(max(0.0, min(1.0, inp.semantic_novelty)), 4) \
            if inp.semantic_novelty is not None else 0.5

    def _u_acoustic(self, inp: TurnInput) -> float:
        return round(max(0.0, min(1.0, inp.acoustic_anomaly)), 4) \
            if inp.acoustic_anomaly is not None else 0.5

    def _u_retrieval(self, inp: TurnInput) -> float:
        return round(max(0.0, min(1.0, inp.retrieval_entropy)), 4) \
            if inp.retrieval_entropy is not None else 0.5

    def _u_memory(self, inp: TurnInput) -> float:
        return round(max(0.0, min(1.0, inp.contradiction_score)), 4) \
            if inp.contradiction_score is not None else 0.0

    # ── R_policy (risk side — NOT part of U) ──────────────────────────────────

    def _r_policy(self, inp: TurnInput) -> float:
        """Compute r_policy from draft text via PolicyScorer.

        Returns 0.0 (no risk) when no draft text is provided — the response
        hasn't been drafted yet.  Callers should pass draft_text once the LLM
        response is available, not before.
        """
        if not inp.draft_text.strip():
            return 0.0
        return self.policy_scorer.score(inp.draft_text)

    # ── Route selection (informational — actual route lives on CognitiveState) ──

    @staticmethod
    def select_route_from_u(composite_u: float) -> ComputeBudgetRoute:
        """Pure-uncertainty route (ignores r_policy).

        This is stored on UncertaintyVector.recommended_route for debugging.
        The authoritative operative route is CognitiveState.operative_route.
        """
        if composite_u < _U_T_FAST_CEILING:
            return ComputeBudgetRoute.FAST_PATH
        elif composite_u < _U_T_DEEP_FLOOR:
            return ComputeBudgetRoute.NORMAL_PATH
        else:
            return ComputeBudgetRoute.DEEP_PATH

    # ── Main entry point ───────────────────────────────────────────────────────

    def compute(self, inp: TurnInput) -> CognitiveState:
        """Compute the full CognitiveState for one conversational turn.

        The returned CognitiveState.operative_route is the authoritative routing
        decision — it accounts for both U_t and r_policy gating.

        Args:
            inp: All signal inputs for this turn.

        Returns:
            CognitiveState with UncertaintyVector (5 components) + r_policy.
        """
        u_asr       = self._u_asr(inp)
        u_semantic  = self._u_semantic(inp)
        u_retrieval = self._u_retrieval(inp)
        u_memory    = self._u_memory(inp)

        # Modality availability tracking & dynamic weight re-normalization
        active_weights = {
            "asr": self.weights["asr"],
            "semantic": self.weights["semantic"],
            "retrieval": self.weights["retrieval"],
            "memory": self.weights["memory"],
        }
        active_components = {
            "asr": u_asr,
            "semantic": u_semantic,
            "retrieval": u_retrieval,
            "memory": u_memory,
        }

        if inp.acoustic_available:
            u_acoustic = self._u_acoustic(inp)
            active_weights["acoustic"] = self.weights["acoustic"]
            active_components["acoustic"] = u_acoustic
        else:
            # Modality absent: excluded from active weight denominator
            u_acoustic = 0.0

        total_weight = sum(active_weights.values())
        if total_weight > 0:
            composite_u = sum(
                active_weights[k] * active_components[k] for k in active_weights
            ) / total_weight
        else:
            composite_u = 0.0

        composite_u = round(min(1.0, max(0.0, composite_u)), 4)
        u_route = self.select_route_from_u(composite_u)

        r_policy = self._r_policy(inp)

        uncertainty = UncertaintyVector(
            u_asr=u_asr,
            u_semantic=u_semantic,
            u_acoustic=u_acoustic,
            u_retrieval=u_retrieval,
            u_memory=u_memory,
            composite_risk=composite_u,
            recommended_route=u_route,
        )

        state = CognitiveState(
            uncertainty=uncertainty,
            r_policy=r_policy,
            caller_id=inp.caller_id,
            call_id=inp.call_id,
            turn_index=inp.turn_index,
        )

        logger.debug(
            "Turn %d | caller=%s | U=[asr=%.2f sem=%.2f ac=%.2f ret=%.2f mem=%.2f] "
            "Ut=%.3f r_pol=%.3f → operative=%s",
            inp.turn_index, inp.caller_id,
            u_asr, u_semantic, u_acoustic, u_retrieval, u_memory,
            composite_u, r_policy, state.operative_route.value,
        )

        return state

    def explain(self, state: CognitiveState) -> str:
        """Human-readable explanation of routing decision for audit logs."""
        u = state.uncertainty
        components = {
            "ASR":       (u.u_asr,       self.weights["asr"]),
            "Semantic":  (u.u_semantic,   self.weights["semantic"]),
            "Acoustic":  (u.u_acoustic,   self.weights["acoustic"]),
            "Retrieval": (u.u_retrieval,  self.weights["retrieval"]),
            "Memory":    (u.u_memory,     self.weights["memory"]),
        }
        top = sorted(components.items(), key=lambda x: x[1][0] * x[1][1], reverse=True)
        dominant = top[0][0]

        r_gate = (
            f"r_policy={state.r_policy:.3f} ≥ 0.10 → Normal gate active"
            if state.r_policy >= _R_POLICY_FAST_CEILING
            else f"r_policy={state.r_policy:.3f} < 0.10 → no policy gate"
        )
        return (
            f"Operative route: {state.operative_route.value} "
            f"(Ut={u.composite_risk:.3f}, {r_gate}). "
            f"Dominant U signal: {dominant} "
            f"(U={top[0][1][0]:.2f}, w={top[0][1][1]:.2f})"
        )
