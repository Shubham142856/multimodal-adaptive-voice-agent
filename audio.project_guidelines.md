# Project Guidelines — Multimodal Adaptive Voice Support Agent

These guidelines are non-negotiable unless explicitly overridden by a project maintainer in writing.

## Language & Code Quality

- **Python 3.11+**: Explicit type annotations required on all function arguments and return types.
- **Data Contracts**: All cross-module entities (transcripts, memory events, uncertainty vectors, verifier verdicts, tool executions) MUST be Pydantic models matching `audio.architecture.md`. No untyped dictionaries passed across component boundaries.
- **Strict Async I/O**: All I/O-bound operations (ASR streaming, LLM inference, vector search, SQLite queries, TTS playback, tool calls) must be non-blocking `async`/`await`.
- **Exception Safety**: No bare `except:`. Every exception block must handle the error safely with fallback actions or re-raise with enriched context.

## Configuration & Stack Discipline

- **No Hardcoded Credentials or URLs**: All configuration is loaded from `.env` via `pydantic-settings` (`src/config.py`).
- **Free & Local Stack by Default**: The standard pipeline relies on local inference (Faster-Whisper, Ollama, ChromaDB, SQLite, Edge TTS). Never introduce paid cloud API requirements without explicit written approval.

## Fail-Safe Invariants & Decision Logging

- **Fail-Safe, Never Fail-Silent**: If any gate, verifier, or tool throws an exception, the system must gracefully fall back to a safe neutral response or trigger human handoff. Dead air or crashes mid-call are strictly unacceptable.
- **Structured JSON Decision Logging**: Every gate decision (uncertainty computation, memory event write/discard, compute route selection, commit-gate verdict) must be logged as structured JSON with an explicit `rationale` field for offline evaluation.
- **Provenance Invariant**: An unverified `user_claim` must NEVER be promoted to `tool_verified` without an explicit, successful tool execution trace.
- **Commitment Safety Invariant**: Every generated utterance classified as `ACTIONABLE` or `BINDING` (e.g., refund confirmations, account cancellations) must log the backing evidence ID (CRM record, database transaction, or policy chunk) before being passed to the TTS engine.

## Testing Standards

- Every core module (Uncertainty Controller, Memory Gate, Hierarchical Verifier, Tool Guard) must include automated unit tests covering:
  1. Standard pass case
  2. Standard fail case
  3. Decision threshold / boundary case
- Integration tests must validate the end-to-end audio pipeline with mocked audio streams.

## Git & Version Control Workflow

- Each phase from `audio.implementation_plan.md` corresponds to a dedicated feature branch before merging to `main`.
- Commit messages must follow the standard convention: `phase-<N>: <action description>` (e.g., `phase-1: setup clean package structure and data contracts`).

## Documentation & Research Hygiene

- Whenever code changes affect schemas, endpoints, or data contracts, update `audio.architecture.md` and `audio.prd.md` in the same commit.
- Maintain rigorous research claims hygiene: never claim unverified "novelty" or "first-of-its-kind" without empirical ablation evidence and appropriate literature citations.
