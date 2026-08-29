# System Architecture — Multimodal Adaptive Voice Support Agent

## Tech Stack

**Core Local / Free Stack (No Paid Cloud APIs Required):**
- **Orchestration Layer**: Pipecat / LiveKit Agents (streaming audio frame pipeline, VAD, interruption handling)
- **Streaming ASR**: `faster-whisper` (cross-turn state retention, word/token level confidence extraction)
- **Turn & Voice Activity Detection**: Silero VAD (sub-250ms endpointing and barge-in recovery)
- **Acoustic Feature Extraction**: `librosa` / `parselmouth` (pitch $F_0$, RMS energy, speaking rate deviation vs. caller baseline)
- **LLM Reasoning & Generation**: Ollama (`llama3` / `llama3.2`), local inference via async HTTP
- **Vector Memory**: ChromaDB (`sentence-transformers` embeddings)
- **Structured Temporal Memory**: SQLite (ACID-compliant relational event store)
- **TTS Synthesis**: Edge TTS (`en-US-AriaNeural`), streaming chunk playback
- **Backend API**: FastAPI (health checks, REST debug endpoints, memory explorer)
- **Dev & Dashboard UI**: Streamlit (live acoustic visualizer, memory timeline, decision tracer)
- **Configuration**: `pydantic-settings` reading `.env` with strict type validation

---

## High-Level Component Flow

```text
                             Caller Audio (Streaming)
                                        │
                                        ▼
                      ┌───────────────────────────────────┐
                      │   VAD + Stateful Streaming ASR    │
                      │  (Cross-turn context retention)   │
                      └─────────────────┬─────────────────┘
                                        │ transcript + token confidence
                       ┌────────────────┴────────────────┐
                       ▼                                 ▼
             ┌───────────────────┐             ┌───────────────────┐
             │ Semantic Analyzer │             │ Acoustic Analyzer │
             │  (Novelty score)  │             │ (Pitch/RMS/Rate)  │
             └─────────┬─────────┘             └─────────┬─────────┘
                       └────────────────┬────────────────┘
                                        ▼
                      ┌───────────────────────────────────┐
                      │  Uncertainty & Risk Controller    │
                      │   U_t = f(ASR, Prosody, Memory)   │
                      └─────────────────┬─────────────────┘
                                        │
                 ┌──────────────────────┼──────────────────────┐
                 ▼                      ▼                      ▼
         ┌───────────────┐      ┌───────────────┐      ┌───────────────┐
         │   Fast Path   │      │  Normal Path  │      │   Deep Path   │
         │  (< 150ms)    │      │  (~ 500ms)    │      │  (> 1200ms)   │
         │ Cached/Direct │      │  Hybrid RAG   │      │ Extended RAG  │
         └───────┬───────┘      └───────┬───────┘      └───────┬───────┘
                 │                      │                      │
                 │              ┌───────┴───────┐              │
                 │              ▼               ▼              │
                 │        ┌───────────┐   ┌───────────┐        │
                 │        │  Speaker  │   │ Verifier  │        │
                 │        │  (Filler  │   │ (Policy & │        │
                 │        │  + Draft) │   │ Memory)   │        │
                 │        └─────┬─────┘   └─────┬─────┘        │
                 │              └───────┬───────┘              │
                 │                      ▼                      │
                 │            ┌───────────────────┐            │
                 │            │  Commitment Gate  │            │
                 │            │  (Risk Hierarchy) │            │
                 │            └─────────┬─────────┘            │
                 └──────────────────────┼──────────────────────┘
                                        │
                    ┌───────────────────┼───────────────────┐
                    ▼                   ▼                   ▼
            ┌───────────────┐   ┌───────────────┐   ┌───────────────┐
            │ Stream to TTS │   │ Clarification │   │ Human Handoff │
            └───────┬───────┘   └───────┬───────┘   └───────┬───────┘
                    └───────────────────┼───────────────────┘
                                        ▼
                      ┌───────────────────────────────────┐
                      │   Outcome Tracker & Event Store   │
                      │ (Provenance, Variable Decay, Log) │
                      └───────────────────────────────────┘
```

---

## Data Contracts (Pydantic Models)

```python
from datetime import datetime
from enum import Enum
from typing import Literal
from pydantic import BaseModel, Field


class MemoryProvenance(str, Enum):
    USER_CLAIM = "user_claim"
    ASR_INFERRED = "asr_inferred"
    TOOL_VERIFIED = "tool_verified"
    AGENT_INFERENCE = "agent_inference"
    HUMAN_OVERRIDE = "human_override"


class ComputeBudgetRoute(str, Enum):
    FAST_PATH = "fast_path"
    NORMAL_PATH = "normal_path"
    DEEP_PATH = "deep_path"


class CommitmentRiskTier(str, Enum):
    INFORMATIONAL = "informational"
    RECOMMENDATION = "recommendation"
    ACTIONABLE = "actionable"
    BINDING = "binding"


class TranscriptSegment(BaseModel):
    call_id: str
    text: str
    token_confidence: float = Field(ge=0.0, le=1.0)
    endpoint_confidence: float = Field(ge=0.0, le=1.0)
    is_final: bool
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class UncertaintyVector(BaseModel):
    u_asr: float = Field(ge=0.0, le=1.0)
    u_semantic: float = Field(ge=0.0, le=1.0)
    u_acoustic: float = Field(ge=0.0, le=1.0)
    u_retrieval: float = Field(ge=0.0, le=1.0)
    u_policy: float = Field(ge=0.0, le=1.0)
    u_memory: float = Field(ge=0.0, le=1.0)
    composite_risk: float = Field(ge=0.0, le=1.0)
    recommended_route: ComputeBudgetRoute


class TemporalMemoryEvent(BaseModel):
    caller_id: str
    call_id: str
    event_type: str
    content: str
    provenance: MemoryProvenance
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ref: str | None = None
    status: Literal["pending", "resolved", "contradicted", "escalated"] = "pending"
    recurrence_count: int = 1
    semantic_novelty_score: float = 0.0
    acoustic_novelty_score: float = 0.0
    decay_lambda: float = 0.05
    retention_score: float = 1.0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_updated_at: datetime = Field(default_factory=datetime.utcnow)


class ToolExecutionRecord(BaseModel):
    tool_name: str
    arguments: dict
    policy_approved: bool
    result: dict | None = None
    error: str | None = None
    execution_time_ms: float = 0.0
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class VerifierVerdict(BaseModel):
    call_id: str
    passed: bool
    risk_tier: CommitmentRiskTier
    failed_checks: list[Literal["policy", "memory_consistency", "transcript_consistency", "unsupported_commitment"]]
    rationale: str
    action: Literal["commit", "revise", "clarify", "escalate"]
```

---

## Database Schema (SQLite)

```sql
CREATE TABLE IF NOT EXISTS callers (
    caller_id TEXT PRIMARY KEY,
    session_hash TEXT NOT NULL,
    baseline_pitch REAL,
    baseline_energy REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS calls (
    call_id TEXT PRIMARY KEY,
    caller_id TEXT REFERENCES callers(caller_id),
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    ended_at TIMESTAMP,
    resolution_state TEXT CHECK(resolution_state IN ('unresolved','resolved','escalated')) DEFAULT 'unresolved',
    total_turns INTEGER DEFAULT 0
);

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
```

---

## Internal API Surface (FastAPI)

- `GET /health` — Check health of local services (FastAPI, Ollama, ChromaDB, SQLite)
- `POST /chat/text` — Text-based inference endpoint (for debugging and automated test suites)
- `GET /callers/{caller_id}/events` — Retrieve temporal memory timeline and active events
- `GET /calls/{call_id}/uncertainty` — Retrieve turn-by-turn uncertainty vectors for analysis
- `POST /tools/order_lookup` — Guarded tool: lookup customer order history
- `POST /tools/ticket` — Guarded tool: create or update a support ticket
