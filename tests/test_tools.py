"""Unit tests for guarded tool execution framework."""

import unittest
from src.tools.registry import ToolRegistry


class TestTools(unittest.IsolatedAsyncioTestCase):

    async def test_guarded_tool_execution_success(self):
        """Verify tool executes cleanly when policy approved."""
        registry = ToolRegistry()
        record = await registry.execute(
            tool_name="order_lookup",
            call_id="call_001",
            arguments={"order_id": "ORD-123"},
            policy_approved=True,
        )
        self.assertTrue(record.policy_approved)
        self.assertIsNotNone(record.result)
        self.assertEqual(record.result["status"], "in_transit")
        self.assertIsNone(record.error)

    async def test_guarded_tool_blocked_by_policy(self):
        """Verify tool execution is blocked if policy check fails."""
        registry = ToolRegistry()
        record = await registry.execute(
            tool_name="order_lookup",
            call_id="call_001",
            arguments={"order_id": "ORD-123"},
            policy_approved=False,
        )
        self.assertFalse(record.policy_approved)
        self.assertIsNone(record.result)
        self.assertIn("blocked by safety policy", record.error)

    async def test_tool_not_found(self):
        """Verify unknown tool returns clean error."""
        registry = ToolRegistry()
        record = await registry.execute(
            tool_name="unauthorized_refund",
            call_id="call_001",
            arguments={"amount": 500},
            policy_approved=True,
        )
        self.assertIn("not found", record.error)


if __name__ == "__main__":
    unittest.main()
