"""Unit tests for SQLite memory store and temporal event persistence."""

import os
import tempfile
import unittest
from src.memory.store import MemoryStore
from src.models.contracts import (
    ComputeBudgetRoute,
    MemoryProvenance,
    TemporalMemoryEvent,
    UncertaintyVector,
)


class TestMemoryStore(unittest.TestCase):

    def setUp(self):
        self.temp_file = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
        self.temp_file.close()
        self.store = MemoryStore(self.temp_file.name)

    def tearDown(self):
        if os.path.exists(self.temp_file.name):
            try:
                os.remove(self.temp_file.name)
            except Exception:
                pass

    def test_caller_and_call_lifecycle(self):
        """Verify caller registration and call session creation."""
        caller = self.store.create_or_get_caller("caller_123", "hash_abc")
        self.assertEqual(caller["caller_id"], "caller_123")

        call = self.store.start_call("call_999", "caller_123")
        self.assertEqual(call["call_id"], "call_999")
        self.assertEqual(call["resolution_state"], "unresolved")

        self.store.update_call_resolution("call_999", "resolved")
        events = self.store.get_caller_events("caller_123")
        self.assertEqual(len(events), 0)

    def test_temporal_event_persistence(self):
        """Verify saving and retrieving temporal memory events."""
        self.store.create_or_get_caller("caller_456")
        self.store.start_call("call_777", "caller_456")

        event = TemporalMemoryEvent(
            caller_id="caller_456",
            call_id="call_777",
            event_type="order_inquiry",
            content="Inquired about shipping delay for ORD-123.",
            provenance=MemoryProvenance.TOOL_VERIFIED,
            confidence=0.98,
            evidence_ref="tool_order_lookup",
            status="pending",
            decay_lambda=0.03,
            retention_score=0.95,
        )
        event_id = self.store.save_memory_event(event)
        self.assertIsNotNone(event_id)

        events = self.store.get_caller_events("caller_456")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "order_inquiry")
        self.assertEqual(events[0]["provenance"], "tool_verified")

    def test_uncertainty_logging(self):
        """Verify logging turn-level uncertainty vectors."""
        self.store.start_call("call_888", "caller_456")
        u = UncertaintyVector(
            u_asr=0.05,
            u_semantic=0.1,
            u_acoustic=0.08,
            u_retrieval=0.12,
            u_memory=0.04,
            composite_risk=0.09,
            recommended_route=ComputeBudgetRoute.FAST_PATH,
        )
        self.store.log_uncertainty("call_888", turn_index=1, u=u, verdict_action="commit", r_policy=0.02)

        logs = self.store.get_call_uncertainty_logs("call_888")
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["route_chosen"], "fast_path")
        self.assertEqual(logs[0]["composite_risk"], 0.09)
        self.assertEqual(logs[0]["u_policy"], 0.02)


if __name__ == "__main__":
    unittest.main()
