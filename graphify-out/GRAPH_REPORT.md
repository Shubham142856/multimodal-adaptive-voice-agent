# Graph Report - audio_support_agent  (2026-08-29)

## Corpus Check
- 23 files · ~7,611 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 207 nodes · 316 edges · 15 communities (11 shown, 4 thin omitted)
- Extraction: 94% EXTRACTED · 6% INFERRED · 0% AMBIGUOUS · INFERRED: 18 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `2c009b05`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- contracts.py
- MemoryStore
- ToolRegistry
- server.py
- Key Features (In Scope)
- Settings
- Multimodal Adaptive Voice Support Agent
- streamlit_app.py
- Implementation Plan — Multimodal Adaptive Voice Support Agent
- Project Guidelines — Multimodal Adaptive Voice Support Agent
- System Architecture — Multimodal Adaptive Voice Support Agent
- rules/graphify.md
- workflows/graphify.md
- src/__init__.py
- tests/__init__.py

## God Nodes (most connected - your core abstractions)
1. `MemoryStore` - 21 edges
2. `ToolRegistry` - 16 edges
3. `UncertaintyVector` - 13 edges
4. `TemporalMemoryEvent` - 13 edges
5. `TestContracts` - 12 edges
6. `MemoryProvenance` - 11 edges
7. `TestMemoryStore` - 11 edges
8. `ComputeBudgetRoute` - 9 edges
9. `ToolExecutionRecord` - 8 edges
10. `Implementation Plan — Multimodal Adaptive Voice Support Agent` - 8 edges

## Surprising Connections (you probably didn't know these)
- `TestMemoryStore` --uses--> `MemoryStore`  [INFERRED]
  tests/test_memory_store.py → src/memory/store.py
- `TestConfig` --uses--> `Settings`  [INFERRED]
  tests/test_config.py → src/config.py
- `TestContracts` --uses--> `MemoryProvenance`  [INFERRED]
  tests/test_contracts.py → src/models/contracts.py
- `TestMemoryStore` --uses--> `MemoryProvenance`  [INFERRED]
  tests/test_memory_store.py → src/models/contracts.py
- `TestContracts` --uses--> `ComputeBudgetRoute`  [INFERRED]
  tests/test_contracts.py → src/models/contracts.py

## Import Cycles
- None detected.

## Communities (15 total, 4 thin omitted)

### Community 0 - "contracts.py"
Cohesion: 0.09
Nodes (33): Enum, Temporal memory store implementation using SQLite for structured events and…, CommitmentRiskTier, ComputeBudgetRoute, MemoryProvenance, BaseModel, Strongly-typed Pydantic contracts for cross-module communication., Origin and verification tier of a memory record. (+25 more)

### Community 1 - "MemoryStore"
Cohesion: 0.11
Nodes (15): Connection, Memory management module for the voice support agent., MemoryStore, Any, Retrieve existing caller or initialize a new record., Record the start of a call session., Update call resolution state., Manages caller records, temporal events, and uncertainty logs in SQLite. (+7 more)

### Community 2 - "ToolRegistry"
Cohesion: 0.10
Nodes (15): Guarded tool execution module for support agent actions., Any, Guarded tool execution framework with policy verification and structured audit…, Register a new guarded tool function., Register default support desk tools., Execute a tool with policy verification and time audit., Mock lookup of order details., Registry of guarded tools ensuring strict argument validation and policy… (+7 more)

### Community 3 - "server.py"
Cohesion: 0.14
Nodes (23): get, post, API package for non-realtime management and debug endpoints., chat_text(), get_call_uncertainty(), get_caller_memory_events(), health_check(), OrderLookupRequest (+15 more)

### Community 4 - "Key Features (In Scope)"
Cohesion: 0.17
Nodes (11): 1. Perception & Streaming Substrate, 2. Decision & Control Plane, 3. Memory Architecture, 4. Safety, Verification & Action Execution, 5. Scientific Evaluation Harness, Core Objective, Key Features (In Scope), Out of Scope (v1) (+3 more)

### Community 5 - "Settings"
Cohesion: 0.21
Nodes (8): BaseSettings, Application configuration loaded from environment variables via Pydantic…, Central configuration for the voice support agent., Settings, Unit tests for application configuration., Verify that settings load defaults or environment variables., Verify that custom settings can be instantiated., TestConfig

### Community 6 - "Multimodal Adaptive Voice Support Agent"
Cohesion: 0.17
Nodes (11): 1. Prerequisites, 2. Installation, 3. Environment Configuration, 4. Running the System, 🌟 Key Architecture Pillars, 📄 License, 🛠️ Local & Free Technology Stack, Multimodal Adaptive Voice Support Agent (+3 more)

### Community 7 - "streamlit_app.py"
Cohesion: 0.33
Nodes (11): check_server(), init_session(), main(), page_audio(), page_chat(), page_docs(), page_health(), Any (+3 more)

### Community 8 - "Implementation Plan — Multimodal Adaptive Voice Support Agent"
Cohesion: 0.22
Nodes (8): Implementation Plan — Multimodal Adaptive Voice Support Agent, Phase 1 — Repo Hygiene, Spec Upgrade & Baseline, Phase 2 — Real-Time Streaming Substrate, Phase 3 — Temporal & Provenance-Aware Memory Engine, Phase 4 — Uncertainty & Compute-Policy Controller, Phase 5 — Scientific Evaluation Harness, Phase 6 — Speculative Compliance Loop & Guarded Action Layer, Phase 7 — Documentation, Research Paper & Open-Source Artifacts

### Community 9 - "Project Guidelines — Multimodal Adaptive Voice Support Agent"
Cohesion: 0.25
Nodes (7): Configuration & Stack Discipline, Documentation & Research Hygiene, Fail-Safe Invariants & Decision Logging, Git & Version Control Workflow, Language & Code Quality, Project Guidelines — Multimodal Adaptive Voice Support Agent, Testing Standards

### Community 10 - "System Architecture — Multimodal Adaptive Voice Support Agent"
Cohesion: 0.29
Nodes (6): Data Contracts (Pydantic Models), Database Schema (SQLite), High-Level Component Flow, Internal API Surface (FastAPI), System Architecture — Multimodal Adaptive Voice Support Agent, Tech Stack

## Knowledge Gaps
- **38 isolated node(s):** `graphify`, `Workflow: graphify`, `🌟 Key Architecture Pillars`, `🛠️ Local & Free Technology Stack`, `1. Prerequisites` (+33 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **4 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `MemoryStore` connect `MemoryStore` to `contracts.py`, `server.py`?**
  _High betweenness centrality (0.163) - this node is a cross-community bridge._
- **Why does `ToolRegistry` connect `ToolRegistry` to `contracts.py`?**
  _High betweenness centrality (0.110) - this node is a cross-community bridge._
- **Why does `ToolExecutionRecord` connect `contracts.py` to `ToolRegistry`?**
  _High betweenness centrality (0.054) - this node is a cross-community bridge._
- **Are the 4 inferred relationships involving `MemoryStore` (e.g. with `MemoryProvenance` and `TemporalMemoryEvent`) actually correct?**
  _`MemoryStore` has 4 INFERRED edges - model-reasoned connections that need verification._
- **Are the 2 inferred relationships involving `ToolRegistry` (e.g. with `ToolExecutionRecord` and `TestTools`) actually correct?**
  _`ToolRegistry` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Are the 3 inferred relationships involving `UncertaintyVector` (e.g. with `MemoryStore` and `TestContracts`) actually correct?**
  _`UncertaintyVector` has 3 INFERRED edges - model-reasoned connections that need verification._
- **Are the 3 inferred relationships involving `TemporalMemoryEvent` (e.g. with `MemoryStore` and `TestContracts`) actually correct?**
  _`TemporalMemoryEvent` has 3 INFERRED edges - model-reasoned connections that need verification._