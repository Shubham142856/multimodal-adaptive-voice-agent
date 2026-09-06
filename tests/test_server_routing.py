"""Integration tests verifying end-to-end uncertainty routing in FastAPI endpoints."""

import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient

from src.api.server import app


class TestServerRoutingIntegration(unittest.TestCase):
    """Verify FastAPI chat endpoints route through CognitiveState and ComputeBudgetRouter."""

    def setUp(self):
        self.client = TestClient(app)

    @patch("src.uncertainty.router.ComputeBudgetRouter._query_llm", new_callable=AsyncMock)
    def test_chat_text_fast_path_informational(self, mock_llm):
        """Informational FAQ query should select FAST_PATH."""
        mock_llm.return_value = "Our returns are accepted within 30 days."

        resp = self.client.post(
            "/chat/text",
            json={"text": "What is the return policy?", "caller_id": "cust_test_1"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["route_taken"], "fast_path")
        self.assertLess(data["r_policy"], 0.10)
        self.assertIn("30 days", data["response_text"])

    @patch("src.uncertainty.router.ComputeBudgetRouter._query_llm", new_callable=AsyncMock)
    def test_chat_text_normal_path_recommendation(self, mock_llm):
        """Query with recommendation/actionable keywords should trigger minimum NORMAL_PATH."""
        mock_llm.return_value = "I'll submit a ticket for your issue."

        resp = self.client.post(
            "/chat/text",
            json={"text": "I'll submit a request to update my order ORD-555.", "caller_id": "cust_test_2"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn(data["route_taken"], ["normal_path", "deep_path"])
        self.assertGreaterEqual(data["r_policy"], 0.10)


if __name__ == "__main__":
    unittest.main()
