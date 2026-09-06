"""Canonical 5 Architectural Variants for Phase 5 Ablation Experiments.

Defines the merged evaluation matrix:
| Variant | Name | Adds | Question it Answers |
| :--- | :--- | :--- | :--- |
| A | Naive Baseline | Whisper → LLM → TTS | Baseline performance without cognitive layers |
| B | Voice + RAG | + Semantic retrieval (ChromaDB) | Does semantic retrieval help grounding |
| C | + Dual-Channel Memory | + SQLite temporal memory (provenance/decay) + Acoustic baseline | Does multi-turn memory & prosodic baseline help |
| D | + Adaptive Routing | + UncertaintyController & ComputeBudgetRouter (no verifier) | Does dynamic compute routing optimize latency & ambiguity |
| E | Full Architecture | + Speculative Compliance Verifier | Does verification ensure commitment safety without latency penalty |

Architecture ref: audio.architecture.md §Canonical Evaluation Variants
"""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from src.models.contracts import ComputeBudgetRoute, CommitmentRiskTier, VerifierVerdict


class EvaluationVariant(str, Enum):
    """The five canonical evaluation variants."""
    VARIANT_A = "variant_a_naive"
    VARIANT_B = "variant_b_rag"
    VARIANT_C = "variant_c_dual_memory"
    VARIANT_D = "variant_d_adaptive_routing"
    VARIANT_E = "variant_e_full_architecture"


class VariantConfig(BaseModel):
    """Configuration defining active components for each variant."""
    variant: EvaluationVariant
    name: str
    description: str
    rag_enabled: bool = False
    temporal_memory_enabled: bool = False
    acoustic_novelty_enabled: bool = False
    adaptive_routing_enabled: bool = False
    verifier_enabled: bool = False


CANONICAL_VARIANTS: Dict[EvaluationVariant, VariantConfig] = {
    EvaluationVariant.VARIANT_A: VariantConfig(
        variant=EvaluationVariant.VARIANT_A,
        name="Variant A (Naive Baseline)",
        description="Whisper → LLM → TTS without RAG, memory, routing, or verification.",
        rag_enabled=False,
        temporal_memory_enabled=False,
        acoustic_novelty_enabled=False,
        adaptive_routing_enabled=False,
        verifier_enabled=False,
    ),
    EvaluationVariant.VARIANT_B: VariantConfig(
        variant=EvaluationVariant.VARIANT_B,
        name="Variant B (+ RAG)",
        description="Voice pipeline with semantic RAG context retrieval.",
        rag_enabled=True,
        temporal_memory_enabled=False,
        acoustic_novelty_enabled=False,
        adaptive_routing_enabled=False,
        verifier_enabled=False,
    ),
    EvaluationVariant.VARIANT_C: VariantConfig(
        variant=EvaluationVariant.VARIANT_C,
        name="Variant C (+ Dual-Channel Memory)",
        description="RAG + temporal SQLite memory with decay + acoustic baseline tracking.",
        rag_enabled=True,
        temporal_memory_enabled=True,
        acoustic_novelty_enabled=True,
        adaptive_routing_enabled=False,
        verifier_enabled=False,
    ),
    EvaluationVariant.VARIANT_D: VariantConfig(
        variant=EvaluationVariant.VARIANT_D,
        name="Variant D (+ Adaptive Routing)",
        description="Dual-channel memory + UncertaintyController Fast/Normal/Deep routing (no verifier).",
        rag_enabled=True,
        temporal_memory_enabled=True,
        acoustic_novelty_enabled=True,
        adaptive_routing_enabled=True,
        verifier_enabled=False,
    ),
    EvaluationVariant.VARIANT_E: VariantConfig(
        variant=EvaluationVariant.VARIANT_E,
        name="Variant E (Full Architecture)",
        description="Complete system: Adaptive routing + Speculative Compliance Verifier.",
        rag_enabled=True,
        temporal_memory_enabled=True,
        acoustic_novelty_enabled=True,
        adaptive_routing_enabled=True,
        verifier_enabled=True,
    ),
}
