"""Temporal memory store implementation using SQLite for structured events and metadata."""

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict, Any

from src.models.contracts import (
    MemoryProvenance,
    TemporalMemoryEvent,
    UncertaintyVector,
)


class MemoryStore:
    """Manages caller records, temporal events, and uncertainty logs in SQLite."""

    def __init__(self, db_path: str = "./data/agent_memory.sqlite3"):
        self.db_path = db_path
        self._ensure_db_dir()
        self.init_schema()

    def _ensure_db_dir(self) -> None:
        """Ensure parent directory exists."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Return a SQLite connection with dict-like row factory."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self) -> None:
        """Create tables per audio.architecture.md specification."""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS callers (
                caller_id TEXT PRIMARY KEY,
                session_hash TEXT NOT NULL,
                baseline_pitch REAL,
                baseline_energy REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS calls (
                call_id TEXT PRIMARY KEY,
                caller_id TEXT REFERENCES callers(caller_id),
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                ended_at TIMESTAMP,
                resolution_state TEXT CHECK(resolution_state IN ('unresolved','resolved','escalated')) DEFAULT 'unresolved',
                total_turns INTEGER DEFAULT 0
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS memory_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                caller_id TEXT REFERENCES callers(caller_id),
                call_id TEXT REFERENCES calls(call_id),
                event_type TEXT NOT NULL,
                content TEXT NOT NULL,
                provenance TEXT CHECK(provenance IN ('user_claim','asr_inferred','tool_verified','agent_inference','human_override')) NOT NULL,
                confidence REAL NOT NULL,
                evidence_ref TEXT,
                status TEXT CHECK(status IN ('pending','resolved','contradicted','escalated')) DEFAULT 'pending',
                recurrence_count INTEGER DEFAULT 1,
                semantic_novelty_score REAL DEFAULT 0.0,
                acoustic_novelty_score REAL DEFAULT 0.0,
                decay_lambda REAL NOT NULL,
                retention_score REAL NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS tool_executions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id TEXT REFERENCES calls(call_id),
                tool_name TEXT NOT NULL,
                arguments TEXT NOT NULL,
                policy_approved INTEGER NOT NULL,
                result TEXT,
                error TEXT,
                execution_time_ms REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS uncertainty_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id TEXT REFERENCES calls(call_id),
                turn_index INTEGER NOT NULL,
                u_asr REAL NOT NULL,
                u_semantic REAL NOT NULL,
                u_acoustic REAL NOT NULL,
                u_retrieval REAL NOT NULL,
                u_policy REAL NOT NULL,
                u_memory REAL NOT NULL,
                composite_risk REAL NOT NULL,
                route_chosen TEXT NOT NULL,
                verdict_action TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                caller_id TEXT REFERENCES callers(caller_id),
                call_id TEXT REFERENCES calls(call_id),
                title TEXT NOT NULL,
                status TEXT DEFAULT 'open',
                severity TEXT DEFAULT 'medium',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # ── Phase 3+ Agent Loop Tables ─────────────────────────────────

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                call_id TEXT REFERENCES calls(call_id),
                status TEXT DEFAULT 'open',
                issue_type TEXT DEFAULT 'unknown',
                utterance TEXT,
                risk_level TEXT DEFAULT 'unknown',
                next_action TEXT,
                pending_tool TEXT,
                pending_evidence_refs TEXT,
                resolved_by TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS case_timeline_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT REFERENCES cases(case_id),
                event_type TEXT NOT NULL,
                description TEXT NOT NULL,
                provenance TEXT DEFAULT 'agent_inference',
                tool_name TEXT,
                evidence_ref TEXT,
                metadata TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS follow_up_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT REFERENCES cases(case_id),
                customer_id TEXT NOT NULL,
                trigger_event TEXT NOT NULL,
                action TEXT NOT NULL,
                condition_expr TEXT,
                scheduled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                executed_at TIMESTAMP,
                status TEXT DEFAULT 'pending'
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS evidence_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                evidence_id TEXT UNIQUE NOT NULL,
                case_id TEXT REFERENCES cases(case_id),
                call_id TEXT REFERENCES calls(call_id),
                tool_name TEXT NOT NULL,
                provenance TEXT NOT NULL,
                result_summary TEXT,
                confidence REAL DEFAULT 1.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            conn.commit()


    def create_or_get_caller(self, caller_id: str, session_hash: str = "default_session") -> Dict[str, Any]:
        """Retrieve existing caller or initialize a new record."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM callers WHERE caller_id = ?", (caller_id,))
            row = cursor.fetchone()
            if row:
                return dict(row)

            cursor.execute(
                "INSERT INTO callers (caller_id, session_hash) VALUES (?, ?)",
                (caller_id, session_hash)
            )
            conn.commit()
            cursor.execute("SELECT * FROM callers WHERE caller_id = ?", (caller_id,))
            return dict(cursor.fetchone())

    def start_call(self, call_id: str, caller_id: str) -> Dict[str, Any]:
        """Record the start of a call session."""
        self.create_or_get_caller(caller_id)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO calls (call_id, caller_id, started_at, resolution_state) VALUES (?, ?, ?, 'unresolved')",
                (call_id, caller_id, datetime.utcnow())
            )
            conn.commit()
            cursor.execute("SELECT * FROM calls WHERE call_id = ?", (call_id,))
            return dict(cursor.fetchone())

    def update_call_resolution(self, call_id: str, resolution_state: str) -> None:
        """Update call resolution state."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE calls SET resolution_state = ?, ended_at = ? WHERE call_id = ?",
                (resolution_state, datetime.utcnow(), call_id)
            )
            conn.commit()

    def save_memory_event(self, event: TemporalMemoryEvent) -> int:
        """Persist a temporal memory event with provenance and decay metrics."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO memory_events (
                caller_id, call_id, event_type, content, provenance, confidence,
                evidence_ref, status, recurrence_count, semantic_novelty_score,
                acoustic_novelty_score, decay_lambda, retention_score, created_at, last_updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event.caller_id,
                event.call_id,
                event.event_type,
                event.content,
                event.provenance.value if isinstance(event.provenance, MemoryProvenance) else str(event.provenance),
                event.confidence,
                event.evidence_ref,
                event.status,
                event.recurrence_count,
                event.semantic_novelty_score,
                event.acoustic_novelty_score,
                event.decay_lambda,
                event.retention_score,
                event.created_at,
                event.last_updated_at,
            ))
            conn.commit()
            return cursor.lastrowid

    def get_caller_events(self, caller_id: str, min_retention: float = 0.1) -> List[Dict[str, Any]]:
        """Retrieve active memory events for a caller ordered by timestamp descending."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM memory_events WHERE caller_id = ? AND retention_score >= ? ORDER BY created_at DESC",
                (caller_id, min_retention)
            )
            return [dict(row) for row in cursor.fetchall()]

    def log_uncertainty(
        self,
        call_id: str,
        turn_index: int,
        u: UncertaintyVector,
        verdict_action: str = "commit",
        r_policy: float = 0.0,
    ) -> None:
        """Log turn-level uncertainty vector and decision audit."""
        policy_val = getattr(u, "u_policy", r_policy)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO uncertainty_logs (
                call_id, turn_index, u_asr, u_semantic, u_acoustic,
                u_retrieval, u_policy, u_memory, composite_risk, route_chosen, verdict_action
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                call_id,
                turn_index,
                u.u_asr,
                u.u_semantic,
                u.u_acoustic,
                u.u_retrieval,
                policy_val,
                u.u_memory,
                u.composite_risk,
                u.recommended_route.value if hasattr(u.recommended_route, "value") else str(u.recommended_route),
                verdict_action,
            ))
            conn.commit()

    def get_call_uncertainty_logs(self, call_id: str) -> List[Dict[str, Any]]:
        """Retrieve uncertainty decision trail for a given call."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM uncertainty_logs WHERE call_id = ? ORDER BY turn_index ASC",
                (call_id,)
            )
            return [dict(row) for row in cursor.fetchall()]
