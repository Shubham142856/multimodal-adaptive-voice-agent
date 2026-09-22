"""Compute Budget Router — routes turns across Fast, Normal, and Deep paths.

Executes the compute route dictated by CognitiveState.operative_route:

1. FAST_PATH (<150ms):
   - Direct LLM response (or fast cache)
   - Zero RAG memory retrieval, zero verifier call
   - Strictly reserved for INFORMATIONAL, low-uncertainty utterances
     (r_policy < 0.10 AND U_t < 0.25).

2. NORMAL_PATH (~500ms):
   - RAG context retrieval via SemanticMemoryStore (top-3 relevant memories)
   - Standard LLM generation with retrieved grounding
   - Lightweight policy & consistency verification pass

3. DEEP_PATH (>1200ms):
   - Full deliberation: checks for high epistemic ambiguity (high ASR/retrieval uncertainty)
   - If ambiguous: triggers proactive clarification request rather than guessing
   - If grounded: deep RAG (top-5) + tool-augmented reasoning (order lookup, ticket creation)
   - Full multi-check speculative compliance gate

Architecture ref: audio.architecture.md §Compute Budget Allocation & Routing
"""

import logging
import time
from typing import Any, Dict, List, Optional
import httpx
from pydantic import BaseModel, Field

from src.config import settings
from src.models.contracts import (
    CognitiveState,
    ComputeBudgetRoute,
    CommitmentRiskTier,
    VerifierVerdict,
)
from src.memory.semantic_store import SemanticMemoryStore
from src.tools.registry import tool_registry

logger = logging.getLogger(__name__)


class RouteExecutionResult(BaseModel):
    """Output from executing a compute budget route."""
    route_taken: ComputeBudgetRoute
    response_text: str
    latency_ms: float
    retrieved_contexts: List[str] = Field(default_factory=list)
    verdict: Optional[VerifierVerdict] = None
    clarification_needed: bool = False
    tools_executed: List[str] = Field(default_factory=list)


from src.inference import InferenceBackend, OllamaInferenceBackend, get_inference_backend


class ComputeBudgetRouter:
    """Dispatches execution across Fast, Normal, and Deep paths."""

    def __init__(
        self,
        semantic_store: Optional[SemanticMemoryStore] = None,
        verifier: Optional[Any] = None,
        backend: Optional[InferenceBackend] = None,
        ollama_url: Optional[str] = None,
        ollama_model: Optional[str] = None,
    ) -> None:
        self.semantic_store = semantic_store
        if verifier is not None:
            self.verifier = verifier
        else:
            from src.compliance.verifier import ComplianceVerifier
            self.verifier = ComplianceVerifier()

        if backend is not None:
            self.backend = backend
        elif ollama_url or ollama_model:
            self.backend = OllamaInferenceBackend(
                base_url=ollama_url,
                model=ollama_model,
            )
        else:
            self.backend = get_inference_backend()

        self.ollama_url = getattr(self.backend, "base_url", settings.ollama_url)
        self.ollama_model = getattr(self.backend, "model", settings.ollama_model)

    # ── LLM Helper ─────────────────────────────────────────────────────────

    async def _query_llm(
        self,
        prompt: str,
        max_tokens: int = 128,
        temperature: float = 0.2,
    ) -> str:
        """Query configured inference backend (local Ollama or hosted provider)."""
        result = await self.backend.generate(
            prompt=prompt,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return result.text

    # ── Path Implementations ────────────────────────────────────────────────

    async def _execute_fast_path(
        self,
        query: str,
        state: CognitiveState,
    ) -> RouteExecutionResult:
        """Fast Path: zero RAG retrieval, verified by lightweight compliance gate."""
        start = time.perf_counter()
        prompt = (
            "You are a concise voice customer support assistant. Answer the user query in 1-2 brief sentences:\n"
            f"User: {query}\n"
            "Agent:"
        )
        response_text = await self._query_llm(prompt, max_tokens=256, temperature=0.1)

        # Unified Compliance Gate on Fast Path:
        # Prevents hallucinated binding promises or PII leaks from bypassing verification
        verdict = self.verifier.verify(
            draft_text=response_text,
            caller_id=state.caller_id,
            call_id=state.call_id,
            caller_utterance=query,
        )
        if verdict.action == "revise" and verdict.revised_text:
            response_text = verdict.revised_text
        elif verdict.action == "escalate" and verdict.revised_text:
            response_text = verdict.revised_text

        elapsed_ms = (time.perf_counter() - start) * 1000

        return RouteExecutionResult(
            route_taken=ComputeBudgetRoute.FAST_PATH,
            response_text=response_text,
            latency_ms=round(elapsed_ms, 2),
            retrieved_contexts=[],
            verdict=verdict,
            clarification_needed=False,
        )

    async def _execute_normal_path(
        self,
        query: str,
        state: CognitiveState,
    ) -> RouteExecutionResult:
        """Normal Path: RAG context retrieval + standard LLM + lightweight verification."""
        start = time.perf_counter()

        # 1. RAG Retrieval
        retrieved_docs: List[str] = []
        if self.semantic_store:
            results = self.semantic_store.retrieve_relevant_context(
                caller_id=state.caller_id,
                query=query,
                n_results=3,
            )
            retrieved_docs = [r["text"] for r in results if "text" in r]

        context_str = "\n".join(f"- {d}" for d in retrieved_docs) if retrieved_docs else "None"
        prompt = (
            "You are a helpful customer support agent. Answer the user query accurately using context if relevant.\n"
            f"Prior Context:\n{context_str}\n\n"
            f"User: {query}\n"
            "Agent:"
        )
        response_text = await self._query_llm(prompt, max_tokens=384, temperature=0.2)

        # 2. Compliance & Commitment Verification
        # Normal path runs verification against policy, memory, and unsupported commitments
        verdict = self.verifier.verify(
            draft_text=response_text,
            caller_id=state.caller_id,
            call_id=state.call_id,
            caller_utterance=query,
        )

        # Intercept and sanitize unauthorized commitments or escalation triggers
        if verdict.action == "revise" and verdict.revised_text:
            response_text = verdict.revised_text
        elif verdict.action == "escalate" and verdict.revised_text:
            response_text = verdict.revised_text

        elapsed_ms = (time.perf_counter() - start) * 1000

        return RouteExecutionResult(
            route_taken=ComputeBudgetRoute.NORMAL_PATH,
            response_text=response_text,
            latency_ms=round(elapsed_ms, 2),
            retrieved_contexts=retrieved_docs,
            verdict=verdict,
            clarification_needed=False,
        )

    async def _execute_deep_path(
        self,
        query: str,
        state: CognitiveState,
    ) -> RouteExecutionResult:
        """Deep Path: ambiguity check / clarification trigger, deep RAG, guarded tools."""
        start = time.perf_counter()

        # 1. Check for high epistemic ambiguity -> Clarification Trigger (4C)
        # If ASR confidence is very poor or retrieval is completely ambiguous:
        if state.uncertainty.u_asr > 0.45:
            elapsed_ms = (time.perf_counter() - start) * 1000
            return RouteExecutionResult(
                route_taken=ComputeBudgetRoute.DEEP_PATH,
                response_text=(
                    "I want to make sure I heard you correctly. "
                    "Could you please repeat or clarify your request?"
                ),
                latency_ms=round(elapsed_ms, 2),
                retrieved_contexts=[],
                verdict=VerifierVerdict(
                    call_id=state.call_id,
                    passed=True,
                    risk_tier=CommitmentRiskTier.INFORMATIONAL,
                    failed_checks=[],
                    rationale="High ASR uncertainty triggered clarification.",
                    action="clarify",
                ),
                clarification_needed=True,
            )

        if state.uncertainty.u_memory > 0.60:
            elapsed_ms = (time.perf_counter() - start) * 1000
            return RouteExecutionResult(
                route_taken=ComputeBudgetRoute.DEEP_PATH,
                response_text=(
                    "I noticed this seems different from what we discussed earlier. "
                    "Could you clarify so I ensure your records are accurate?"
                ),
                latency_ms=round(elapsed_ms, 2),
                retrieved_contexts=[],
                verdict=VerifierVerdict(
                    call_id=state.call_id,
                    passed=True,
                    risk_tier=CommitmentRiskTier.ACTIONABLE,
                    failed_checks=["memory_consistency"],
                    rationale="Memory contradiction triggered proactive clarification.",
                    action="clarify",
                ),
                clarification_needed=True,
            )

        # 2. Deep RAG Retrieval
        retrieved_docs: List[str] = []
        if self.semantic_store:
            results = self.semantic_store.retrieve_relevant_context(
                caller_id=state.caller_id,
                query=query,
                n_results=5,
            )
            retrieved_docs = [r["text"] for r in results if "text" in r]

        # 3. Guarded tool execution check
        tools_run = []
        import re
        order_match = re.search(r"\b(ORD-\d+|order\s*#?\s*\d+)\b", query, re.I)
        if order_match:
            order_id = order_match.group(0).replace(" ", "").upper()
            try:
                rec = await tool_registry.execute(
                    tool_name="order_lookup",
                    call_id=state.call_id,
                    arguments={"order_id": order_id, "caller_id": state.caller_id},
                )
                tools_run.append(f"order_lookup:{rec.tool_name}")
            except Exception as exc:
                logger.warning("Deep path tool execution failed: %s", exc)

        context_str = "\n".join(f"- {d}" for d in retrieved_docs) if retrieved_docs else "None"
        prompt = (
            "You are an expert customer support agent handling a complex inquiry. "
            "Deliberate carefully and adhere strictly to company policy.\n"
            f"Relevant Memory Records:\n{context_str}\n\n"
            f"User Statement: {query}\n"
            "Agent:"
        )
        response_text = await self._query_llm(prompt, max_tokens=512, temperature=0.1)

        # 4. Deep verification check
        verdict = self.verifier.verify(
            draft_text=response_text,
            caller_id=state.caller_id,
            call_id=state.call_id,
            caller_utterance=query,
        )
        if verdict.action == "revise" and verdict.revised_text:
            response_text = verdict.revised_text
        elif verdict.action == "escalate" and verdict.revised_text:
            response_text = verdict.revised_text

        elapsed_ms = (time.perf_counter() - start) * 1000

        return RouteExecutionResult(
            route_taken=ComputeBudgetRoute.DEEP_PATH,
            response_text=response_text,
            latency_ms=round(elapsed_ms, 2),
            retrieved_contexts=retrieved_docs,
            verdict=verdict,
            clarification_needed=False,
            tools_executed=tools_run,
        )

    # ── Main Dispatch Entry Point ──────────────────────────────────────────

    async def route(
        self,
        query: str,
        state: CognitiveState,
    ) -> RouteExecutionResult:
        """Route turn execution based on state.operative_route."""
        target_route = state.operative_route

        if target_route == ComputeBudgetRoute.FAST_PATH:
            return await self._execute_fast_path(query, state)
        elif target_route == ComputeBudgetRoute.NORMAL_PATH:
            return await self._execute_normal_path(query, state)
        else:
            return await self._execute_deep_path(query, state)
