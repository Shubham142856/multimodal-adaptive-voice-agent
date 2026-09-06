# Project Review — Multimodal Adaptive Voice Support Agent

## Overall Status: Phase 1 Complete, Phase 2 ~60% Done

---

## What Has Been Built

### Phase 1 — Repo Hygiene and Baseline (COMPLETE)

| Item | Status |
|---|---|
| Clean Python package layout (`src/`) | Done |
| Pydantic `config.py` with settings | Done (minor bug, see below) |
| Data contracts in `models/contracts.py` | Done — all 6 key types defined |
| FastAPI `server.py` with health, chat, tool endpoints | Done |
| `memory/store.py` — SQLite temporal store | Done — full schema with all 5 tables |
| `tools/registry.py` — guarded tool execution | Done — 3 tools registered |
| `streamlit_app.py` — debug UI | Done — text, audio, health pages |
| `.env` / `.env.example` — no paid keys | Done |
| `README.md` — comprehensive docs | Done |
| Core dependencies importable | fastapi, pydantic, httpx, sqlite3 all OK |

---

### Phase 2 — Real-Time Streaming Substrate (~60% Done)

| Item | Status |
|---|---|
| `src/audio/vad.py` — VAD with debounced endpointing + barge-in | Done — energy-based, well-architected |
| `src/audio/streaming_orchestrator.py` — VAD to ASR pipeline | Done — WebSocket `/stream` endpoint wired |
| `src/audio/faster_whisper_stream.py` — Faster-Whisper integration | STUB — yields dummy text, no real ASR |
| Silero VAD (neural model) | Not done — current VAD is RMS heuristic only |
| Real microphone or network audio source | Not done — only `dummy_audio_source` (silence) |
| End-to-end latency measurement (p50/p95) | Not done |
| pytest test suite runnable | Blocked — pytest not in active Python env |

---

### Phases 3–7 — Not Started

| Phase | What Is Needed |
|---|---|
| Phase 3 — Memory Engine | Acoustic extractor (librosa/parselmouth), semantic novelty (ChromaDB), contradiction detection, decay lambda |
| Phase 4 — Uncertainty Controller | Multimodal U_t fusion, Compute Budget Router (Fast/Normal/Deep paths), clarification triggers |
| Phase 5 — Evaluation Harness | 1000-scenario benchmark, calibration metrics, 5-variant ablation study |
| Phase 6 — Speculative Compliance | Filler phrase generator, Hierarchical Verifier, Commit Gate, Guarded Action Loop |
| Phase 7 — Docs and Research Paper | Empirical findings, architecture diagrams, publication-ready artifacts |

---

## Known Bugs to Fix Now

### 1. `config.py` — Indentation Bug (High Priority)

Lines 37-45 of `config.py` are at module level, outside the `Settings` class:

```python
# BROKEN — these are NOT inside the Settings class:
ENABLE_REALTIME_STREAMING: bool = False
STREAMING_BUFFER_MS: int = 30
MAX_LATENCY_MS: int = 200
model_config = SettingsConfigDict(...)    # pydantic ignores this!
```

`model_config` not being inside `Settings` means the `.env` file binding may not work
correctly for all fields. All four lines must be indented inside the class.

### 2. `server.py` — Port Mismatch

- `.env` sets `SERVER_PORT=8000`
- `config.py` default is `server_port=8001`
- Streamlit hardcodes `DEFAULT_SERVER_URL = "http://localhost:8000"`

When the config bug is fixed, the server will start on 8001 while Streamlit
points to 8000. Align all three to 8000.

### 3. `faster_whisper_stream.py` — Stub Only

Returns `[partial transcript N]` placeholder strings. No real ASR runs.
Also, `requirements.txt` lists `openai-whisper` but the architecture and code
both reference `faster-whisper` — these are completely different packages.

### 4. pytest Not Installed in Active Python Env

`python -m pytest` fails because the shell Python (3.11.15 system install)
does not have the project venv activated. Tests are blocked.

### 5. `/chat/audio` Endpoint Missing

Streamlit's Audio Chat page calls `POST /chat/audio` — this endpoint does not
exist in `server.py`. The Audio Chat tab will always error out.

---

## Dependency Gaps

`requirements.txt` needs these additions for Phase 2 and 3:

```
faster-whisper>=1.0.0
librosa>=0.10.0
praat-parselmouth>=0.4.3
```

---

## Recommended Next Actions (Priority Order)

### Immediate Fixes Before New Features

1. Fix `config.py` indentation — move streaming fields + `model_config` inside `Settings`
2. Fix port mismatch — align `.env`, `config.py` default, and Streamlit to port 8000
3. Add `/chat/audio` stub endpoint to `server.py` so UI does not crash
4. Fix `requirements.txt` — swap `openai-whisper` for `faster-whisper`, add `librosa`, `praat-parselmouth`
5. Install deps into venv and run `pytest tests/ -v` to verify Phase 1 baseline

### Phase 2 Completion

6. Replace `FasterWhisperStreamer` stub with real `faster-whisper` model
7. Wire Silero VAD as a switchable backend behind `VADProcessor`
8. Add per-turn latency instrumentation — p50/p95 from audio-in to first TTS chunk
9. Write Phase 2 tests for VAD state machine and orchestrator loop

### Phase 3 Kickoff (After Phase 2 Tests Pass)

10. Build acoustic feature extractor — librosa pitch/RMS/rate vs. per-caller baseline
11. Wire ChromaDB for semantic novelty scoring against caller memory
12. Implement decay lambda on `TemporalMemoryEvent.retention_score`
13. Build contradiction detector comparing `user_claim` vs `tool_verified` events

---

## Architecture Health Summary

| Component | Status |
|---|---|
| Data contracts (`contracts.py`) | Excellent — all 6 types correct |
| Memory store (`store.py`) | Solid — 5-table schema, provenance-aware |
| Tool registry (`registry.py`) | Good — guarded execution, audit records |
| VAD (`vad.py`) | Good skeleton — needs Silero upgrade |
| ASR streamer (`faster_whisper_stream.py`) | Stub only — no real model |
| Uncertainty model | Not started |
| Compute budget router | Not started |
| Speculative verifier / Commit Gate | Not started |
