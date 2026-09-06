# Implementation Plan: Dual-Mode Inference Architecture & Speaker-Thinker Turn-Taking

## Goal
Resolve the voice agent's real-time conversational latency bottleneck through a two-part architectural evolution:
1. **Dual-Mode Inference Abstraction (`src/inference/`)**: Establish a clean `InferenceBackend` protocol supporting **`LOCAL` mode** (Ollama on-prem, default, privacy-preserving, ~7 tok/s on CPU) and **`HOSTED` mode** (OpenAI-compatible endpoints e.g. Groq/Cerebras, opt-in, high throughput) without altering the router, memory, cognitive controller, or compliance verifier.
2. **Speaker-Thinker Turn-Taking (Immediate Acknowledgment / Filler Phrase)**: Implement an immediate audio acknowledgment dispatch (<200ms) upon speech endpoint detection to decouple perceived conversational latency from computational reasoning latency across both inference backends.

---

## Empirical Findings & Frozen Local Baseline

Empirical benchmarks conducted on the host machine (`Intel Core i5-6200U @ 2.30GHz`, 2 physical cores, 4 threads, Intel HD Graphics 520, AVX2):

| Metric | Measured Value | Analysis / Note |
| :--- | :--- | :--- |
| **Model** | `llama3.2:1b` (1.3 GB Q8_0 GGUF) | Installed and running in local Ollama |
| **Cold-Start Paging Latency** | **26,327 ms** (20,386 ms disk-to-RAM load) | First-run paging overhead |
| **Warm Steady-State LLM Latency** | **4,185 ms – 4,268 ms** (Mean: **`4,238 ms`**) | 28 output tokens generated |
| **Warm Steady-State Router Latency** | **4,458 ms – 5,063 ms** (Mean: **`4,661 ms`**) | End-to-end Fast Path via Router |
| **Generation Throughput** | **7.12 tokens / sec** | Physical CPU compute ceiling |
| **Token Truncation Limit** | **64 tokens strictly respected** (`done_reason: length`) | Hard cap at $64 / 7.12 \approx 8.98\text{s}$ |
| **Thread Optimization Test** | `num_thread: 4` $\rightarrow$ 6.49 tok/s vs. default $\rightarrow$ 7.12 tok/s | 2 physical cores hit hyperthread thrashing |

> [!IMPORTANT]
> **Conclusion:** 7.1 tokens/sec (~4.5s per turn) is the hard physical ceiling of the host CPU. The verifier overhead (0.0–0.3ms) is negligible ($0.006\%$), but unmasked 4.5s generation creates dead air. We need both inference acceleration and conversational turn-taking.

---

## User Review Required

> [!NOTE]
> **Privacy-First Invariant:** `LOCAL` mode remains the strict default. `HOSTED` mode will require explicit configuration in `.env` (`INFERENCE_BACKEND=hosted` + provider credentials). No user conversation data will ever leave the local machine unless explicitly opted into.

---

## Proposed Changes

### Phase A: Dual-Mode Inference Abstraction Layer

#### [NEW] [`src/inference/base.py`](file:///d:/audio_support_agent/audio_support_agent/src/inference/base.py)
- Define strongly-typed data contracts:
  - `GenerationResult(BaseModel)`: `text: str`, `latency_ms: float`, `prompt_tokens: int`, `completion_tokens: int`, `model_name: str`, `backend_type: str`, `finish_reason: str`.
- Define `InferenceBackend(Protocol)`:
  - `async def generate(self, prompt: str, max_tokens: int = 128, temperature: float = 0.2) -> GenerationResult`
  - `async def stream_generate(self, prompt: str, max_tokens: int = 128, temperature: float = 0.2) -> AsyncIterator[str]`

#### [NEW] [`src/inference/ollama_backend.py`](file:///d:/audio_support_agent/audio_support_agent/src/inference/ollama_backend.py)
- Implements `InferenceBackend` for local Ollama.
- Connects to `http://localhost:11434/api/generate` using `httpx.AsyncClient`.
- Reports accurate token metrics from Ollama response (`eval_count`, `eval_duration`, `load_duration`).

#### [NEW] [`src/inference/hosted_backend.py`](file:///d:/audio_support_agent/audio_support_agent/src/inference/hosted_backend.py)
- Implements `InferenceBackend` for any OpenAI-compatible `/chat/completions` API (e.g. Groq, Cerebras, DeepInfra, OpenRouter, self-hosted vLLM).
- Reads `HOSTED_API_KEY`, `HOSTED_BASE_URL`, `HOSTED_MODEL` from settings.
- Formats prompts as standard messages `[{"role": "user", "content": prompt}]`.
- Supports streaming token chunks for downstream TTS synthesis.

#### [NEW] [`src/inference/factory.py`](file:///d:/audio_support_agent/audio_support_agent/src/inference/factory.py)
- `get_inference_backend(settings) -> InferenceBackend`:
  - If `INFERENCE_BACKEND == "hosted"`, returns `HostedInferenceBackend`.
  - Otherwise (default), returns `OllamaInferenceBackend`.

#### [MODIFY] [`src/config.py`](file:///d:/audio_support_agent/audio_support_agent/src/config.py) & [`.env.example`](file:///d:/audio_support_agent/audio_support_agent/.env.example)
- Add settings:
  - `inference_backend: Literal["local", "hosted"] = "local"`
  - `hosted_api_key: Optional[str] = None`
  - `hosted_base_url: str = "https://api.groq.com/openai/v1"`
  - `hosted_model: str = "llama-3.1-8b-instant"`
  - `hosted_timeout: int = 30`

#### [MODIFY] [`src/uncertainty/router.py`](file:///d:/audio_support_agent/audio_support_agent/src/uncertainty/router.py)
- Inject `InferenceBackend` into `ComputeBudgetRouter.__init__`.
- Update `_query_llm()` to delegate to `self.backend.generate(...)`.
- The router's three compute paths (`Fast`, `Normal`, `Deep`), cognitive controller, memory stores, and compliance verifier remain **100% untouched**.

---

### Phase B: Speaker-Thinker Turn-Taking (Conversational Latency Masking)

#### [NEW] [`src/audio/filler_generator.py`](file:///d:/audio_support_agent/audio_support_agent/src/audio/filler_generator.py)
- Implements contextual turn-taking acknowledgment generator:
  - Fast/informational queries: *"Let me check that..."*, *"One moment..."* (~0.8–1.0s audio)
  - Actionable/tool queries: *"Looking up your account details now..."* (~1.2–1.5s audio)
  - Complex/epistemic queries: *"Let me investigate that for you..."* (~1.5s audio)
- Provides pre-synthesized or low-latency cached audio frames for immediate dispatch.

#### [MODIFY] [`src/audio/streaming_orchestrator.py`](file:///d:/audio_support_agent/audio_support_agent/src/audio/streaming_orchestrator.py)
- Wire Speaker-Thinker concurrency:
  - Upon VAD silence detection ($T_1$):
    1. Immediately emit acknowledgment filler audio to caller (<200ms perceived response).
    2. Concurrently launch background ASR finalization, uncertainty routing, RAG retrieval, LLM generation, and compliance verification.
    3. Seamlessly transition audio output from filler to verified response payload.

---

### Phase C: Dual-Mode Comparative Benchmarking & Documentation

#### [MODIFY] [`scripts/run_evaluation.py`](file:///d:/audio_support_agent/audio_support_agent/scripts/run_evaluation.py)
- Update evaluation harness to report:
  - Backend type (`local_ollama_cpu` vs. `hosted_openai_compatible`)
  - End-to-end turn turnaround ($L_{\text{E2E}}$)
  - Generation throughput (tokens/sec)
  - Verification latency and hiding percentage

#### [MODIFY] [`audio.architecture.md`](file:///d:/audio_support_agent/audio_support_agent/audio.architecture.md) & [`audio.prd.md`](file:///d:/audio_support_agent/audio_support_agent/audio.prd.md)
- Document the Dual-Mode Inference Architecture and explicit privacy tradeoffs:
  - `LOCAL`: Zero data exfiltration, on-prem compliance, CPU throughput bound.
  - `HOSTED`: Opt-in acceleration, external transmission, benchmark/dev use.
- Include open-weight vs. open-source licensing table.

---

## Verification Plan

### Automated Tests
1. **Unit Tests for Inference Layer**:
   ```powershell
   .\venv\Scripts\python.exe -m pytest tests/test_inference.py -v
   ```
   - Test `OllamaInferenceBackend` instantiation and error fallback.
   - Test `HostedInferenceBackend` prompt formatting and mocked HTTP response parsing.
   - Test `get_inference_backend` factory switching based on config.
2. **Regression Test Suite**:
   ```powershell
   .\venv\Scripts\python.exe -m pytest tests/ -v
   ```
   - Confirm all 120 existing tests pass with zero regressions.
3. **Live Benchmark Comparison**:
   ```powershell
   # 1. Local CPU Baseline:
   .\venv\Scripts\python.exe scripts/run_evaluation.py --live
   ```

### Manual Verification
- Verify that setting `INFERENCE_BACKEND=local` uses Ollama with zero external calls.
- Verify that setting `INFERENCE_BACKEND=hosted` connects to the configured OpenAI-compatible endpoint.
- Verify that the filler phrase is dispatched immediately upon silence detection before the full response is ready.
