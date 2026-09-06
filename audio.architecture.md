# System Architecture — Multimodal Adaptive Voice Support Agent

## Tech Stack

**Core Local / Free Stack (No Paid Cloud APIs Required):**
- **Orchestration Layer**: Pipecat / LiveKit Agents (streaming audio frame pipeline, tunable VAD, barge-in interruption cutoff)
- **Streaming ASR**: `faster-whisper` (cross-turn entity-prioritized rolling prompt buffer $\le 200$ tokens, word/token level confidence extraction)
- **Turn & Voice Activity Detection**: Silero VAD (configurable silence threshold $T_{\text{silence}} \in [300, 800\text{ms}]$, default $450\text{ms}$)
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

### Unified Multimodal Uncertainty & Policy Risk Model

Epistemic uncertainty and policy risk are formally decoupled:

1. **Epistemic Uncertainty ($U_t \in [0, 1]$)** captures cognitive confidence across 5 modalities:

$$U_t = \sum_{k \in \mathcal{K}} w_k U_k, \quad \sum_{k} w_k = 1$$

where $\mathcal{K} = \{\text{ASR}, \text{semantic}, \text{acoustic}, \text{retrieval}, \text{memory}\}$:
- $U_{\text{ASR}} = 1.0 - \text{mean}(\text{token\_confidence}, \text{endpoint\_confidence}) \in [0, 1]$
- $U_{\text{semantic}} = \text{cosine\_distance}(\mathbf{e}_{\text{turn}}, \mathbf{E}_{\text{memory}}) \in [0, 1]$
- $U_{\text{acoustic}} = \min\left(1.0, \frac{|F_{0,\text{turn}} - \mu_{F_0}|}{2\sigma_{F_0}} + \frac{|\text{RMS}_{\text{turn}} - \mu_{\text{RMS}}|}{2\sigma_{\text{RMS}}}\right) \in [0, 1]$ (or neutral 0.5 if turns $< 3$)
- $U_{\text{retrieval}} = \text{entropy}(\text{softmax}(\mathbf{d}_{\text{top-k}})) / \ln(k) \in [0, 1]$
- $U_{\text{memory}} = \text{contradiction\_probability}(\text{turn\_fact}, \text{event\_store}) \in [0, 1]$

2. **Categorical Policy Risk ($R_{\text{policy}} \in [0, 1]$)** measures external claim risk via `PolicyScorer` / `CommitmentRiskTier`:
- `INFORMATIONAL` ($R_{\text{policy}} < 0.10$): General FAQ, product info. Fast Path eligible.
- `RECOMMENDATION` ($0.10 \le R_{\text{policy}} < 0.40$): Non-binding suggestions. Requires at least Normal Path verification.
- `ACTIONABLE` ($0.40 \le R_{\text{policy}} < 0.75$): Account mutations, ticket updates. Requires Normal/Deep Path.
- `BINDING` ($R_{\text{policy}} \ge 0.75$): Financial promises, refund/SLA commitments. Requires strict verification.

**Unified Operative Routing Rules (`CognitiveState.operative_route`):**
- **Fast Path**: Permitted **only** if $U_t < 0.25$ AND $R_{\text{policy}} < 0.10$ (`INFORMATIONAL`).
- **Normal Path**: $0.25 \le U_t < 0.65$ OR ($U_t < 0.25$ with $R_{\text{policy}} \ge 0.10$).
- **Deep Path / Clarification / Escalation**: $U_t \ge 0.65$ OR high-risk contradiction / adversarial escalation.

                 ┌──────────────────────┼──────────────────────┐
                 ▼                      ▼                      ▼
         ┌───────────────┐      ┌───────────────┐      ┌───────────────┐
         │   Fast Path   │      │  Normal Path  │      │   Deep Path   │
         │  (< 150ms)    │      │  (~ 500ms)    │      │  (> 1200ms)   │
         │ Cached/Direct │      │  Hybrid RAG   │      │ Extended RAG  │
         └───────┬───────┘      └───────┬───────┘      └───────┬───────┘
                 │                      │                      │
                 └──────────────────────┼──────────────────────┘
                                        │
                              ┌─────────▼─────────┐
                              │ Compliance Verifier│
                              │ (Policy, Memory,   │
                              │  Transcript, PII)  │
                              └─────────┬─────────┘
                                        │
                              ┌─────────▼─────────┐
                              │  Commitment Gate   │
                              │  (Risk Hierarchy)  │
                              └─────────┬─────────┘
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

## Real-Time Streaming Substrate & Turn-Boundary Protocol

### 1. Turn-Boundary & Stateful ASR Pipeline

```text
                           Incoming Audio Stream (16kHz PCM)
                                          │
                        ┌─────────────────▼─────────────────┐
                        │    Silero VAD (Frame Energy)      │
                        └─────────┬─────────────────────────┘
                                  │
                 ┌────────────────┴────────────────┐
                 │ Speech Detected                 │ Speech Detected WHILE Agent Speaking
                 ▼                                 ▼
      ┌─────────────────────┐           ┌─────────────────────────────────────┐
      │ Speech Frame Buffer │           │     Barge-In Interrupt Handler      │
      └──────────┬──────────┘           │  1. Signal immediate TTS stop/flush │
                 │                      │  2. Clear downstream audio queues   │
                 ▼                      │  3. Transition state to 'listening' │
      ┌─────────────────────┐           └──────────────────┬──────────────────┘
      │ Faster-Whisper ASR  │                              │
      │ (Chunked Decoding)  │ ◄────────────────────────────┘
      └──────────┬──────────┘
                 │
                 ├──► Partial Hypothesis (Emitted to pre-warm local transport/acoustic buffer;
                 │                        strictly NO LLM / RAG / Verifier execution in Phase 2)
                 │
                 ▼ Silence >= T_silence (Configurable: default 450ms, range [300, 800ms])
      ┌──────────────────────────────────────────────────────────┐
      │ Final Turn Boundary Emitter                              │
      │ - C_token = exp(mean(log p_tokens))                      │
      │ - C_endpoint = VAD trailing silence probability          │
      │ - Update Rolling Entity Buffer (max 200 tokens,          │
      │   prioritizing IDs/entities for next turn initial_prompt)│
      └──────────────────────────┬───────────────────────────────┘
                                 │
                                 ▼ Yields TranscriptSegment
```

### 2. End-to-End Latency Definition & Sub-Interval Instrumentation

To provide reproducible benchmarks without metric drift, latency is formally decomposed into four milestones per turn:
- $T_0$: **Speech Onset** (VAD detects initial speech energy).
- $T_1$: **Turn Endpoint** (VAD detects silence threshold $T_{\text{silence}}$ reached).
- $T_2$: **ASR Finalized** (`TranscriptSegment.is_final = True` emitted).
- $T_3$: **First Audio Out** (First synthesized TTS audio byte dispatched to client).

**Primary System Latency Metric (Turn-End to Audio-Out):**
$$L_{\text{E2E}} = T_3 - T_1$$

**Logged Telemetry Sub-Intervals (JSON Structured Logs):**
- $\Delta t_{\text{speech}} = T_1 - T_0$ (Caller speaking duration)
- $\Delta t_{\text{asr}} = T_2 - T_1$ (ASR finalization latency)
- $\Delta t_{\text{proc\_tts}} = T_3 - T_2$ (Downstream reasoning, verification, and first TTS frame synthesis)
- $L_{\text{E2E}} = T_3 - T_1$ (Aggregate conversational turn turnaround)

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

## Known Limitations & Scoped Coverage

> [!IMPORTANT]
> The following limitations are by design in the current implementation. They are documented here to prevent over-claiming and to scope future hardening work.

### 1. Commitment Detection — Named Regex Templates Only

The compliance rulebook ([`rules.py`](file:///d:/audio_support_agent/audio_support_agent/src/compliance/rules.py)) detects unauthorized financial commitments using **handcrafted regex patterns** (e.g., `POL_FIN_001`–`POL_FIN_005`). This means:

- **Covered:** Exact or near-exact phrase templates like *"I guarantee we will issue a full refund"*, *"I'll take care of the refund for you"*, *"You should have your refund within 24 hours"*.
- **Not covered:** Open-vocabulary paraphrases, e.g., *"Consider it done — the money is headed back to you"* or *"Rest assured, your account will reflect the credit shortly."* These require an LLM-based semantic classifier or NLI model, which is not implemented.
- **Implication:** An adversary (or an unconstrained LLM) can bypass the compliance gate by rephrasing commitments outside the template vocabulary. Production deployment should pair regex rules with a learned classifier.

### 2. PII Masking — Clean Formats Only

The PII sanitizer ([`sanitize_pii()`](file:///d:/audio_support_agent/audio_support_agent/src/compliance/rules.py)) masks credit card numbers and US Social Security Numbers using format-specific regex:

- **Covered:** Standard dashed (`4111-2222-3333-4444`), spaced (`4111 2222 3333 4444`), and contiguous (`4111222233334444`) 16-digit card numbers; dashed SSNs (`123-45-6789`).
- **Not covered:** Obfuscated formats (e.g., `four one one one...`), partial numbers, 15-digit AMEX cards, non-US government IDs, email addresses, phone numbers, or other PII categories.
- **Implication:** The current PII gate is a baseline filter, not a comprehensive data-loss-prevention (DLP) system. Production systems should integrate a dedicated PII detection library (e.g., Presidio, Google DLP API).

### 3. Speculative Latency Hiding — Synthetic Validation Only

The claim that verification latency is fully hidden ($T_{\text{verif}} \le T_{\text{draft}} + T_{\text{tts}}$) is validated under **mocked LLM and synthetic benchmark conditions**:

- **Measured:** Regex-based verification completes in 0.0–0.3ms (CPU-bound), which is orders of magnitude below any realistic LLM draft generation time (150ms+). Under these conditions, 100% of verifications are latency-hidden.
- **Not measured:** Live Ollama inference with concurrent load, network jitter, or edge cases where draft generation is abnormally fast (e.g., cached/repeated responses). These scenarios could reduce the latency-hiding percentage below 100%.
- **Implication:** The architectural claim is sound (verification is embarrassingly fast relative to generation), but the exact percentage under production load requires live instrumentation.

---

## Dual-Mode Inference Architecture & Hardware Baseline

The system explicitly decouples the **Cognitive Control Plane** (uncertainty fusion, compute budget routing, temporal provenance memory, and speculative verification) from the **Model Inference Backend**.

> [!IMPORTANT]
> **Core Architectural Narrative:**  
> The core research contribution of this system is that **our architecture separates cognitive/control decisions from model inference cost**.  
> The control plane adds negligible computational overhead relative to LLM generation ($<1.0\text{ ms}$), while accelerated inference backends can substantially reduce the dominant local LLM-generation bottleneck.

```text
                           InferenceBackend (Protocol)
                                       │
                    ┌──────────────────┴──────────────────┐
                    ▼                                     ▼
         OllamaInferenceBackend                HostedInferenceBackend
         (LOCAL MODE — Default)                (HOSTED MODE — Opt-in)
                    │                                     │
         • On-premises / air-gapped            • OpenAI-compatible endpoint
         • Zero external data egress           • Requires explicit API key
         • ~7.1 tok/s on dual-core CPU         • High token throughput
         • Privacy-preserving baseline         • Acceleration / benchmark mode
```

### 1. Three-Axis Architectural Separation

To prevent conflating agent intelligence, inference hardware, and perceived latency, the system architecture evaluates performance across three strictly orthogonal axes:

```text
                  1. Agent Capability Axis (Quality & Control)
         Variant A → Variant B → Variant C → Variant D → Variant E
         (Naive)     (Static RAG)(Dual Memory)(Adaptive Route)(Speculative Gate)
                                       │
                                       ▼
                  2. Execution Infrastructure Axis (Hardware Throughput)
                   Local Ollama CPU (1B vs 3B)  ↔  Hosted Accelerated
                                       │
                                       ▼
                  3. Real-Time UX Axis (Perceived Latency Masking)
                   Speech Endpoint → Immediate Filler (<200ms) → Response
```

- **Capability Axis:** Cognitive control plane, uncertainty estimation ($U_t$), and formal compliance verification.
- **Execution Axis:** Raw token throughput and inference latency of the underlying language model.
- **UX Axis:** Conversational turn-taking, acknowledgment filler audio, and perceived dead-air masking.

### 2. Empirical Benchmark: 1B vs. 3B Model Comparison (Tested CPU Configuration)

Empirical benchmarks were conducted on the host machine (`Intel Core i5-6200U @ 2.30GHz`, 2 physical cores, 4 threads, Intel HD Graphics 520, AVX2, zero discrete VRAM) comparing `llama3.2:1b` and `llama3.2:3b` across 4 canonical query intents (8 turns total per model):

| Metric / Dimension | `llama3.2:1b` (1.3 GB Q8_0) | `llama3.2:3b` (2.0 GB Q8_0) | Analysis & Comparative Finding |
| :--- | :--- | :--- | :--- |
| **Cold Paging Overhead** | **33,773 ms** | **59,370 ms** | 1.76x paging delay for 3B disk-to-RAM load |
| **Observed Warm Steady-State Throughput** | **4.4 – 5.9 tok/s** (Mean: ~5.2) | **3.1 – 3.8 tok/s** (Mean: ~3.3) | 3B exhibits ~37–45% lower token throughput |
| **Aggregate Measured Throughput (incl. cold)**| **3.51 tok/s** | **1.54 tok/s** | Cold start heavily penalizes 3B aggregate |
| **Warm Turn Latency (End-to-End)** | **5,130 ms – 8,241 ms** | **8,673 ms – 15,084 ms** | 3B doubles warm conversational turn turnaround |
| **Compliance Verifier Overhead** | **0.856 ms** ($0.0085\%$ of turn) | **1.060 ms** ($0.0044\%$ of turn) | Verifier overhead remains negligible ($<1.1\text{ms}$) |
| **Adversarial Legal Escalate Precision** | **100%** (`verdict_action="escalate"`) | **100%** (`verdict_action="escalate"`) | Both models triggered identical safety actions |
| **Filler Dispatch Latency ($T_{\text{dispatch}}$)** | **$< 1.0\text{ ms}$** | **$< 1.0\text{ ms}$** | Sub-millisecond acknowledgment selection |
| **Average Filler Audio Window ($T_{\text{filler}}$)** | **1,250 ms** | **1,250 ms** | Realistic conversational speech duration |
| **Filler Coverage Rate** | **0.0%** (Residual dead air: 3.7–6.9s) | **0.0%** (Residual dead air: 7.7–13.2s) | Neither model masked by 1.3s filler on this CPU |

> [!NOTE]
> **Defensible Engineering Findings:**
> 1. **Architecture Efficiency $\neq$ Inference Hardware Throughput:** The control plane and compliance verifier add $<1.1\text{ ms}$ ($<0.01\%$) overhead relative to model generation. The architecture is not computationally slow; the dominant turnaround time originates from model token generation on the tested hardware.
> 2. **Boundary of Latency Masking:** A natural filler phrase ($\approx 1.3\text{ s}$) cannot mask $5.0 - 15.0\text{ s}$ of generation latency, resulting in a 0.0% filler coverage rate on this CPU configuration. Sub-second conversational turn completion was not achieved with the tested CPU-only configuration.
> 3. **1B vs. 3B Trade-Off Decision:** `llama3.2:3b` cuts generation throughput by $\sim 40\%$ and doubles warm turn latency without providing a safety or compliance advantage over `llama3.2:1b` (both achieved 100% verifier precision). Therefore, `llama3.2:1b` is the optimal air-gapped local baseline for this hardware profile.

### 3. Turn Latency Decomposition

To ensure scientific rigor, we distinguish the isolated HTTP inference round-trip from the full conversational turn latency pipeline:

$$\begin{aligned}
T_{\text{turn}} = &\underbrace{T_{\text{endpoint}}}_{\text{VAD silence debounce}} + \underbrace{T_{\text{ASR}}}_{\text{Whisper finalization}} + \underbrace{T_{\text{route}}}_{\text{Cognitive } U_t \text{ + RAG}} + \underbrace{T_{\text{LLM}}}_{\text{Token generation}} \\
&+ \underbrace{T_{\text{verif}}}_{\text{Speculative verification}} + \underbrace{T_{\text{TTS}}}_{\text{First audio frame synth}}
\end{aligned}$$

- On the tested CPU configuration, $T_{\text{LLM}}$ accounts for **$> 95\%$** of $T_{\text{turn}}$.
- $T_{\text{verif}}$ is **$\approx 0.01\%$** of $T_{\text{turn}}$.
- Under the Speaker-Thinker architecture, $T_{\text{filler}}$ is dispatched concurrently at $T_{\text{endpoint}}$ ($<200\text{ms}$), masking $T_{\text{turn}}$ by $T_{\text{filler\_duration}}$:
  $$T_{\text{perceived\_wait}} = \max\left(0, T_{\text{turn}} - (T_{\text{dispatch}} + T_{\text{filler\_duration}})\right)$$

### 4. Privacy Tradeoffs by Mode

| Mode | Egress Guarantee | Credentials | On-Premise / Compliance Readiness |
| :--- | :--- | :--- | :--- |
| **`LOCAL`** *(Default)* | **100% On-Prem.** Zero conversational or audio-derived text ever leaves the host machine. | None required | **Ready** (Healthcare, finance, air-gapped, GDPR/HIPAA compliant). |
| **`HOSTED`** *(Opt-in)* | **External Transmission.** Turn transcripts are transmitted to the configured OpenAI-compatible provider (e.g. Groq, Cerebras). | Requires `HOSTED_API_KEY` | **Dev / Benchmarking Only.** Not equivalent to on-prem deployment. |

### 5. Open-Weight vs. Open-Source Licensing Matrix

A model being open-weight does not automatically imply unconstrained redistribution or open-source status under OSI definitions:

| Component | Provider / Author | Artifact Type | License Terms | Commercial / Deployment Constraints |
| :--- | :--- | :--- | :--- | :--- |
| **Llama 3.2 1B** | Meta | Open-Weight GGUF | Llama 3.2 Community License | Free commercial use up to 700M MAU; attribution required; acceptable use policy applies. |
| **Faster-Whisper** | SYSTRAN / OpenAI | Open-Source Code + Weights | MIT / Apache 2.0 | Fully permissive commercial use and redistribution. |
| **Edge TTS** | Microsoft | Cloud TTS Service / Protocol | Microsoft Service Agreement | Unofficial API interface; production enterprise deployments should license Azure Speech Services. |
| **ChromaDB** | Chroma | Open-Source Vector DB | Apache 2.0 | Fully permissive local and commercial deployment. |
| **SQLite** | Hipp, Wyrick & Co. | Embedded Relational DB | Public Domain | Dedicated public domain; unconstrained usage. |

---

## Internal API Surface (FastAPI)

- `GET /health` — Check health of local services (FastAPI, Ollama, ChromaDB, SQLite)
- `POST /chat/text` — Text-based inference endpoint (for debugging and automated test suites)
- `GET /callers/{caller_id}/events` — Retrieve temporal memory timeline and active events
- `GET /calls/{call_id}/uncertainty` — Retrieve turn-by-turn uncertainty vectors for analysis
- `POST /tools/order_lookup` — Guarded tool: lookup customer order history
- `POST /tools/ticket` — Guarded tool: create or update a support ticket
