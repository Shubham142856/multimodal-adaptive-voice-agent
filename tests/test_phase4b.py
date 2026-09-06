"""Phase 4B tests: ComputeBudgetRouter execution across Fast, Normal, and Deep paths."""

import unittest
from unittest.mock import AsyncMock, patch

from src.models.contracts import (
    CognitiveState,
    ComputeBudgetRoute,
    CommitmentRiskTier,
    UncertaintyVector,
)
from src.uncertainty.router import ComputeBudgetRouter, RouteExecutionResult


class TestComputeBudgetRouterPaths(unittest.IsolatedAsyncioTestCase):
    """Verify execution logic for each compute budget path."""

    def setUp(self):
        self.router = ComputeBudgetRouter(semantic_store=None)

    def _make_state(
        self,
        u_t: float,
        r_policy: float,
        u_asr: float = 0.05,
        u_memory: float = 0.0,
    ) -> CognitiveState:
        vec = UncertaintyVector(
            u_asr=u_asr,
            u_semantic=u_t,
            u_acoustic=0.0,
            u_retrieval=0.0,
            u_memory=u_memory,
            composite_risk=u_t,
            recommended_route=ComputeBudgetRoute.FAST_PATH,
        )
        return CognitiveState(
            uncertainty=vec,
            r_policy=r_policy,
            caller_id="cust_123",
            call_id="call_456",
            turn_index=1,
        )

    async def test_fast_path_execution(self):
        """Fast path must skip RAG retrieval, pass unified compliance gate, and execute directly."""
        state = self._make_state(u_t=0.05, r_policy=0.02)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.FAST_PATH)

        with patch.object(self.router, "_query_llm", new=AsyncMock(return_value="Fast response")):
            res: RouteExecutionResult = await self.router.route("What are your hours?", state)

        self.assertEqual(res.route_taken, ComputeBudgetRoute.FAST_PATH)
        self.assertEqual(res.response_text, "Fast response")
        self.assertEqual(res.retrieved_contexts, [])
        self.assertIsNotNone(res.verdict)
        self.assertTrue(res.verdict.passed)
        self.assertFalse(res.clarification_needed)

    async def test_normal_path_execution(self):
        """Normal path must retrieve context and run lightweight verification."""
        state = self._make_state(u_t=0.35, r_policy=0.15)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.NORMAL_PATH)

        with patch.object(self.router, "_query_llm", new=AsyncMock(return_value="Normal grounded response")):
            res: RouteExecutionResult = await self.router.route("Tell me about my order", state)

        self.assertEqual(res.route_taken, ComputeBudgetRoute.NORMAL_PATH)
        self.assertEqual(res.response_text, "Normal grounded response")
        self.assertIsNotNone(res.verdict)
        self.assertTrue(res.verdict.passed)
        self.assertFalse(res.clarification_needed)

    async def test_deep_path_epistemic_clarification_trigger(self):
        """Deep path with poor ASR confidence (u_asr > 0.45) must trigger clarification."""
        state = self._make_state(u_t=0.75, r_policy=0.10, u_asr=0.60)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.DEEP_PATH)

        res: RouteExecutionResult = await self.router.route("muffled audio request", state)

        self.assertEqual(res.route_taken, ComputeBudgetRoute.DEEP_PATH)
        self.assertTrue(res.clarification_needed)
        self.assertIn("clarify", res.response_text.lower())
        self.assertEqual(res.verdict.action, "clarify")

    async def test_deep_path_contradiction_clarification_trigger(self):
        """Deep path with memory contradiction (u_memory > 0.60) must trigger clarification."""
        state = self._make_state(u_t=0.70, r_policy=0.10, u_asr=0.05, u_memory=0.80)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.DEEP_PATH)

        res: RouteExecutionResult = await self.router.route("I never received order ORD-123", state)

        self.assertEqual(res.route_taken, ComputeBudgetRoute.DEEP_PATH)
        self.assertTrue(res.clarification_needed)
        self.assertEqual(res.verdict.action, "clarify")
        self.assertIn("memory_consistency", res.verdict.failed_checks)

    async def test_deep_path_deliberation_and_tool_detection(self):
        """Deep path with grounded request should run tools if order found."""
        state = self._make_state(u_t=0.70, r_policy=0.45, u_asr=0.10, u_memory=0.10)
        self.assertEqual(state.operative_route, ComputeBudgetRoute.DEEP_PATH)

        with patch.object(self.router, "_query_llm", new=AsyncMock(return_value="Detailed order status response")):
            res: RouteExecutionResult = await self.router.route("Please check order ORD-999 for me", state)

        self.assertEqual(res.route_taken, ComputeBudgetRoute.DEEP_PATH)
        self.assertFalse(res.clarification_needed)
        self.assertIn("order_lookup:order_lookup", res.tools_executed)
        self.assertIsNotNone(res.verdict)
        self.assertEqual(res.verdict.action, "commit")


if __name__ == "__main__":
    unittest.main()
