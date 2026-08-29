# Multimodal Adaptive Voice Support Agent

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Architecture](https://img.shields.io/badge/Architecture-Autonomous_Control_Plane-green.svg)](audio.architecture.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Local Stack](https://img.shields.io/badge/Stack-100%25_Local_&_Free-purple.svg)](audio.prd.md)

An on-premises, privacy-preserving, multimodal customer support voice agent that moves beyond traditional cascaded pipelines (STT → LLM → TTS) into an **autonomous decision and control architecture**.

The system dynamically balances uncertainty, risk, temporal memory, and computational latency per conversational turn.

---

## 🌟 Key Architecture Pillars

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

1. **Unified Multimodal Uncertainty ($U_t$)**: Fuses ASR confidence, prosodic anomaly, semantic novelty, retrieval entropy, and policy ambiguity into a unified risk tensor.
2. **Dynamic Compute Budget Router**: Selects Fast Path (<150ms), Normal Path (~500ms), or Deep Path (>1200ms) based on real-time turn uncertainty.
3. **Temporal & Provenance-Aware Memory**: Distinguishes `user_claim` from `tool_verified` ground truth with outcome-conditioned variable decay ($\lambda$).
4. **Latency-Hidden Speculative Verification**: Runs background compliance checks concurrently inside conversational filler windows.
5. **Commitment Safety**: Classifies statements (`INFORMATIONAL`, `RECOMMENDATION`, `ACTIONABLE`, `BINDING`) to intercept unauthorized financial or policy promises.

---

## 🛠️ Local & Free Technology Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Streaming Orchestration** | Pipecat / LiveKit Agents | Audio frame pipeline, VAD, interruption handling |
| **Streaming ASR** | `faster-whisper` | Stateful cross-turn speech recognition |
| **Voice Activity Detection** | Silero VAD | Low-latency endpointing and barge-in |
| **Acoustic Analysis** | `librosa` / `parselmouth` | Pitch ($F_0$), RMS energy, speaking rate anomaly |
| **Local LLM** | Ollama (`llama3` / `llama3.2`) | Local inference via asynchronous HTTP |
| **Vector Database** | ChromaDB (`sentence-transformers`) | Semantic retrieval & memory indexing |
| **Temporal Event DB** | SQLite | Relational event store with provenance tracking |
| **Speech Synthesis** | Edge TTS (`en-US-AriaNeural`) | Natural neural TTS streaming |
| **API Framework** | FastAPI | REST endpoints & tool execution server |
| **Inspection UI** | Streamlit | Real-time debugging and audio inspection |

---

## 🚀 Quick Start Guide

### 1. Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com/) installed and running locally
- Pull the local model:
  ```bash
  ollama pull llama3
  ```

### 2. Installation

```bash
# Clone repository
git clone https://github.com/Shubham142856/multimodal-adaptive-voice-agent.git
cd multimodal-adaptive-voice-agent

# Create virtual environment
python -m venv venv
# On Windows:
.\venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Environment Configuration

Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
*(No paid cloud API keys required — works completely offline!)*

### 4. Running the System

```bash
# Start FastAPI backend
python -m src.api.server

# In a separate terminal, launch the Streamlit Dev/Debug UI
streamlit run streamlit_app.py
```

---

## 🧪 Running Automated Tests

```bash
pytest tests/ -v
```

---

## 📂 Repository Structure

```text
multimodal-adaptive-voice-agent/
├── .agents/                      # Workflow specifications & rules
├── data/                         # Local database & vector store
├── src/                          # Core Python package
│   ├── __init__.py
│   ├── config.py                 # Pydantic Settings configuration
│   ├── api/                      # FastAPI endpoints & tool handlers
│   │   ├── __init__.py
│   │   └── server.py
│   ├── models/                   # Pydantic data contracts
│   │   ├── __init__.py
│   │   └── contracts.py
│   ├── memory/                   # Temporal event store & SQLite engine
│   │   ├── __init__.py
│   │   └── store.py
│   └── tools/                    # Guarded tool execution registry
│       ├── __init__.py
│       └── registry.py
├── tests/                        # Automated unit & integration tests
│   ├── __init__.py
│   ├── test_config.py
│   ├── test_contracts.py
│   ├── test_memory_store.py
│   └── test_tools.py
├── audio.prd.md                  # Product Requirements Document
├── audio.architecture.md         # System Architecture & Data Contracts
├── audio.implementation_plan.md  # 7-Phase Execution Roadmap
├── audio.project_guidelines.md   # Engineering & Research Invariants
├── requirements.txt              # Python dependencies
├── streamlit_app.py              # Streamlit inspection & chat client
└── README.md
```

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
