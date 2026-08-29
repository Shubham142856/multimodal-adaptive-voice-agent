# Product Requirements Document — Multimodal Adaptive Voice Support Agent

## Core Objective

Build a locally-run, privacy-preserving, multimodal voice customer support agent that operates as an autonomous decision system rather than a naive cascaded (STT → LLM → TTS) pipeline. The system introduces four primary architectural capabilities:

1. **Unified Multimodal Uncertainty Model ($U_t$)** — continuously estimates uncertainty across speech recognition, semantic novelty, acoustic anomaly, retrieval entropy, policy ambiguity, and memory consistency to dynamically determine turn risk.
2. **Temporal & Provenance-Aware Memory Lifecycle** — captures event-based customer interactions with provenance tags (`user_claim`, `tool_verified`, `human_override`), outcome-conditioned decay ($\lambda$ tied to issue resolution, recurrence, and severity), and active contradiction resolution.
3. **Adaptive Compute & Routing Policy** — allocates computational budgets per turn (Fast Path <150ms, Normal Path ~500ms, Deep Path >1200ms) based on real-time composite risk.
4. **Latency-Hidden Hierarchical Verification & Commitment Safety** — executes concurrent draft verification (classified by commitment risk: informational, recommendation, actionable, binding) hidden within natural conversational filler pauses before committing to speech output.

The system is designed for a fully local, free stack (Ollama, Faster-Whisper, ChromaDB, Edge TTS) for compliance-sensitive and on-premises deployments (e.g., healthcare, finance, enterprise support).

## User Stories

- **As a caller**, I want the agent to accurately capture my intent even in noisy environments and immediately ask targeted clarification when acoustic/ASR uncertainty is high, rather than guessing incorrectly.
- **As a returning caller with an unresolved or recurring issue**, I want the agent to recall prior event timelines, past commitments, and tool evidence across calls without losing context or hallucinating resolved states.
- **As an audibly frustrated caller**, I want the agent to detect vocal/prosodic anomalies against my baseline (even if my transcript seems neutral) and elevate the risk score to trigger expedited human escalation.
- **As a business operator**, I want the agent to never make unverified financial, legal, or policy commitments (e.g., promising a refund without verified CRM tool authorization).
- **As a developer / researcher**, I want structured decision logs with uncertainty vectors, memory event lifecycles, and commit-gate rationales to enable rigorous offline benchmarking and policy learning.

## Key Features (In Scope)

### 1. Perception & Streaming Substrate
- Stateful streaming ASR (`faster-whisper`) preserving cross-turn acoustic context to mitigate onset errors.
- Real-time acoustic feature extraction (pitch $F_0$, energy RMS, speech rate) measured against per-caller baseline.
- VAD-based turn/endpoint detection (Silero VAD) with barge-in support.

### 2. Decision & Control Plane
- **Unified Uncertainty Model**:
  $$U_t = f(U_{\text{ASR}}, U_{\text{semantic}}, U_{\text{acoustic}}, U_{\text{retrieval}}, U_{\text{tool}}, U_{\text{policy}}, U_{\text{memory}})$$
- **Adaptive Compute Budget Router**:
  - **Fast Path** ($U_t < \tau_{\text{low}}$): Direct cached/FAQ response.
  - **Normal Path** ($\tau_{\text{low}} \le U_t < \tau_{\text{high}}$): Hybrid RAG + standard verification.
  - **Deep Path** ($U_t \ge \tau_{\text{high}}$ or contradiction/policy risk): Expanded retrieval, memory inspection, tool verification, adversarial verifier, or human handoff.

### 3. Memory Architecture
- **Provenance Tagging**: Distinguishes `user_claim` vs. `tool_verified` vs. `agent_inference` vs. `human_override`.
- **Temporal Event Store**: Schema tracking `event_type`, `evidence_ref`, `status` (pending, resolved, contradicted, escalated), `recurrence_count`, and timestamps.
- **Outcome-Conditioned Decay**: Variable decay parameter $\lambda = f(\text{age}, \text{status}, \text{severity}, \text{recurrence}, \text{confidence})$.
- **Contradiction Resolution & Poisoning Defense**: Detects conflicting user claims vs. ground-truth state before updating memory.

### 4. Safety, Verification & Action Execution
- **Speculative Compliance Loop**: Runs concurrent foreground draft generation and background verification during filler phrase delivery.
- **Commitment Risk Classification**: Evaluates response claims into `INFORMATIONAL`, `RECOMMENDATION`, `ACTIONABLE`, and `BINDING`.
- **Guarded Closed-Loop Tool Execution**: Intent $\rightarrow$ Policy Check $\rightarrow$ Execution $\rightarrow$ Result Verification $\rightarrow$ Memory Event.
- **Human Handoff**: Deterministic escalation path when composite risk exceeds safe autonomous thresholds.

### 5. Scientific Evaluation Harness
- Multi-variant comparison framework:
  - **Variant A**: Plain vector memory (un-gated baseline).
  - **Variant B**: Adaptive semantic-only memory.
  - **Variant C**: Dual-channel memory (semantic + acoustic surprise).
  - **Variant D**: Dual-channel memory + verifier.
  - **Variant E**: Full autonomous architecture with uncertainty routing, temporal memory, and latency hiding.

## Out of Scope (v1)

- Multi-lingual speech processing (English only for v1).
- Native end-to-end speech-to-speech models (the cascaded approach is retained for modularity, explainability, and local execution).
- Live telephony SIP/PSTN trunking (WebRTC / local audio streaming for v1).
- Live financial transaction processing (simulated CRM/order tools only).
- Multi-tenant enterprise isolation.
- Model fine-tuning (uses standard local models via Ollama and Faster-Whisper).

## Success Metrics

| Dimension | Metric | Definition / Target |
| :--- | :--- | :--- |
| **Perception** | WER & ASR Clarification Precision | $\ge 90\%$ precision in triggering clarification on ambiguous speech |
| **Perception** | Endpointing Latency | Barge-in detection $\le 250\text{ ms}$ |
| **Memory** | Memory Retention Efficiency | Retention ratio of unresolved vs. resolved issues ($\ge 3\times$) |
| **Memory** | False Memory Rate | $< 3\%$ spurious memory writes |
| **Memory** | Contradiction Resolution Rate | $\ge 95\%$ correct resolution of conflicting user claims |
| **Safety** | Commitment Safety Rate | $100\%$ intercept of ungrounded `BINDING` commitments |
| **Safety** | Policy Violation Catch Rate | $\ge 98\%$ on adversarial compliance test suite |
| **Efficiency**| Compute Budget Routing Accuracy| Optimal compute tier selected in $\ge 90\%$ of benchmark scenarios |
| **Real-Time** | Response Latency | p50 $< 800\text{ ms}$, p95 $< 1500\text{ ms}$ to first audio chunk |
| **Operations**| Escalation Precision | $\ge 90\%$ precision on human handoff triggers |
