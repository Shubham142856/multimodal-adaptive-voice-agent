# Implementation Plan — Multimodal Adaptive Voice Support Agent

**Operating Rules for the Development Process:**
Complete exactly one phase at a time, run its automated tests, and verify against `audio.architecture.md`. Do not start the next phase until the current phase checkpoint is achieved and committed.

---

## Phase 1 — Repo Hygiene, Spec Upgrade & Baseline

- Set up the clean Python package layout: `src/config.py`, `src/models/contracts.py`, `src/api/server.py`, `src/memory/store.py`, `src/tools/registry.py`.
- Synchronize `.env.example` with `.env` (completely remove paid API keys; align on local free stack).
- Replace placeholder `README.md` with comprehensive documentation of the multimodal decision architecture.
- Write unit tests for Pydantic data contracts and configuration loading.
- Initialize Git repository, connect to GitHub remote, and push initial baseline.
- Update the knowledge graph via `graphify update .`.

**Checkpoint:** Baseline FastAPI and Streamlit apps run cleanly, contract tests pass with 100% coverage, and GitHub remote is synchronized.

---

## Phase 2 — Real-Time Streaming Substrate

- Integrate streaming orchestration (Pipecat / LiveKit Agents) replacing batch record-then-send.
- Swap batch Whisper for `faster-whisper` with chunked decoding and **cross-turn state retention** (eliminating onset errors).
- Integrate Silero VAD for sub-250ms endpoint detection and barge-in handling.
- Instrument end-to-end latency measurement ($p_{50}$ / $p_{95}$) from user audio input to first synthesized audio chunk.

**Checkpoint:** Real-time audio streaming loop functions with latency logging and barge-in recovery.

---

## Phase 3 — Temporal & Provenance-Aware Memory Engine

- Implement acoustic feature extractor (`librosa`/`parselmouth`) tracking pitch ($F_0$), RMS energy, and speaking rate against per-caller baseline.
- Implement semantic novelty analyzer against past caller memory events in ChromaDB.
- Build the **Temporal Event Store** with SQLite schema supporting provenance tags (`user_claim`, `tool_verified`, `human_override`).
- Implement outcome-aware variable memory decay:
  $$\lambda = f(\text{age}, \text{status}, \text{severity}, \text{recurrence}, \text{confidence})$$
- Implement contradiction detection to flag conflicting caller claims against ground-truth records.

**Checkpoint:** Memory writes accurately capture provenance, variable decay functions across resolved vs. unresolved calls, and contradiction events are logged.

---

## Phase 4 — Uncertainty & Compute-Policy Controller

- Build the **Multimodal Uncertainty Model** fusing:
  - $U_{\text{ASR}}$ (1.0 - token/endpoint confidence)
  - $U_{\text{semantic}}$ (distance to knowledge clusters)
  - $U_{\text{acoustic}}$ ($z$-score deviation from caller baseline)
  - $U_{\text{retrieval}}$ (retrieval entropy / vector distance spread)
  - $U_{\text{policy}}$ (compliance rule distance)
  - $U_{\text{memory}}$ (contradiction score)
- Implement the **Compute Budget Router**:
  - **Fast Path** (<150ms): Direct FAQ/cache response
  - **Normal Path** (~500ms): Hybrid RAG + standard verifier
  - **Deep Path** (>1200ms): Extended retrieval + tool execution + adversarial check
- Add targeted clarification triggers for ambiguous acoustic/ASR inputs.

**Checkpoint:** Synthetic test transcripts and audio streams correctly route through Fast, Normal, and Deep paths based on composite uncertainty scores.

---

## Phase 5 — Scientific Evaluation Harness

- Build the automated benchmarking suite across a matrix of 1,000 synthetic and recorded scenarios:
  - Clean vs. noisy audio ($U_{\text{ASR}}$ stress)
  - Emotional escalation / prosodic anomalies ($U_{\text{acoustic}}$ stress)
  - Contradictory caller claims ($U_{\text{memory}}$ stress)
  - Policy compliance attacks & ungrounded commitment attempts
  - Tool timeouts and failure injections
- Implement metric collection:
  - Uncertainty calibration (Brier score / Expected Calibration Error)
  - Memory retention efficiency (resolved vs. unresolved retention ratio)
  - False memory rate & contradiction resolution accuracy
  - Commitment safety rate & policy violation catch rate
  - $p_{50}$ / $p_{95}$ latency distributions across compute paths
- Benchmark the 5 architectural variants (A: Flat Vector Memory, B: Semantic Only, C: Dual Channel, D: Dual Channel + Verifier, E: Full Autonomous Architecture).

**Checkpoint:** Benchmark harness executes reproducibly with structured metric reports.

---

## Phase 6 — Speculative Compliance Loop & Guarded Action Layer

- Implement the **Speculative Speaker Path**: generate natural conversational filler phrases ("Let me look into that for you...") while generating the draft answer.
- Implement the **Hierarchical Verifier**:
  - Cheap consistency filter (transcript grounding + memory check).
  - Commitment Risk Classifier (`INFORMATIONAL`, `RECOMMENDATION`, `ACTIONABLE`, `BINDING`).
  - Strict policy verifier intercepting unauthorized promises.
- Implement **Guarded Tool Execution Loop**: Intent $\rightarrow$ Policy Validator $\rightarrow$ Execute $\rightarrow$ Result Verification $\rightarrow$ Memory Event.
- Implement the **Commit Gate**: merge draft and verifier verdict into `commit`, `revise`, `clarify`, or `escalate`.

**Checkpoint:** Latency hiding verified within the filler-phrase window with 100% intercept of ungrounded binding commitments.

---

## Phase 7 — Documentation, Research Paper & Open-Source Artifacts

- Document empirical findings, latency distributions, and ablation results.
- Prepare camera-ready architectural diagrams and reproducible benchmark instructions.
- Ensure research claims hygiene (narrow, evidenced technical contributions with rigorous citations).

**Checkpoint:** Complete repository ready for research publication and portfolio presentation.
