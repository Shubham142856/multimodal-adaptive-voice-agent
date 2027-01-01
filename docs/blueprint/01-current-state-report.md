# 1. Where the project stands today

Every problem listed here was reproduced by running the code, not only by reading it.
The script that does it is [`blueprint/audit/probes.py`](../../blueprint/audit/probes.py).
When you fix a problem, its probe changes from `PRESENT` to `fixed`, so the script doubles as a to-do list.

```bash
python blueprint/audit/probes.py
```

Result on the current code (commit `79d56f8`): **23 present, 0 fixed, 0 could not run.**
The existing test suite passes at the same time: 172 passed. That contrast is the main lesson of this report.
The tests check that each part does what it was written to do. Nothing checks that the parts are connected,
or that the promises in the documents hold.

## What is good, and worth keeping

- **The central idea is right.** Separating "how sure am I?" from "how much damage can this do?" and treating a refund
  promise differently from a status lookup is what recent research is converging on. Xu et al. (2026) call the same thing
  the commitment boundary.
- **Typed contracts** in `src/models/contracts.py`. Clear records for evidence, verdicts and decisions.
- **Provenance tags** on facts (said by the customer, returned by a tool, decided by a person).
- **The inference factory fails closed** when the backend is misconfigured, instead of picking another one silently.
- **The CPU benchmark is honest.** `three_axis_matrix_results.json` records real runs on a real laptop, including bad numbers.
- **A limitations section exists** and already admits that commitment detection uses fixed patterns.

## What is broken

Severity is about consequences for a customer or the business, not about how hard the fix is.

### Money and access

| ID | Severity | What happens | Where |
|---|---|---|---|
| S1 | critical | Anyone who can reach the port can refund any amount without approval. The probe refunded 999,999 on a 149.99 order, recorded as approved by "system". | `src/mcp/billing_server.py:58` defaults `policy_approved` to true; `/mcp/*/invoke` has no login |
| S2 | critical | A customer got 5,000.00 for an order that belongs to someone else. | No ownership or amount check on the refund tool |
| S3 | critical | A refund is proposed although the eligibility check said no. | The plan does not read the eligibility result |
| S4 | critical | With no order number in the sentence, the agent silently works on order A81, which belongs to customer C4521 in the sample data. | `src/agent/orchestrator.py:295` and `:433` |
| S5 | critical | A slow tool server makes the refund run twice: a timeout is treated as "did not happen" and the local copy runs too. | `src/mcp/client.py:100` |
| S6 | critical | Any website an operator has open can call the API. | `src/api/server.py:41`, wildcard origins with credentials |
| S7 | high | The compliance agent, step 5 in the loop's own description, is never called. | `src/agent/subagents.py` |
| S8 | high | 10 of 10 ordinary rewordings of a refund promise pass the verifier. | `src/compliance/verifier.py` |

S8 was checked again with the 30 sentences written to test the new gate: the current verifier let 29 of 30
unauthorised statements through.

### Listening and turn-taking

| ID | Severity | What happens |
|---|---|---|
| A1 | critical | After one finished sentence, the "one moment" filler fires again on every silent frame: 36 times in 1.5 seconds. |
| A2 | high | A short "stop!" leaves the detector stuck in its barge-in state, so it is never transcribed. |
| A3 | high | A steady hum at −30 dBFS counts as speech on 99% of frames, so a caller next to a fan never finishes a turn. |
| A4 | medium | The first 60 ms of every utterance is dropped. Short words such as "no" lose their first sound. |
| A5 | high | `/stream` never reads from the client. It processes ten frames of generated silence (`src/api/server.py:407`). |
| A6 | medium | White noise is scored as fully voiced speech, so the "voicing" signal carries no information. |

So the live voice loop does not work end to end today, even though each of its parts has passing tests.

### Memory and answers

| ID | Severity | What happens |
|---|---|---|
| C1 | critical | Nothing ever writes to memory. There are no calls to `add_turn` or `add_verified_fact`, so retrieval always returns nothing. |
| C2 | critical | Contradiction detection always returns 0. The query asks Chroma for a field it does not accept, the error is caught, and 0 is returned (`src/memory/semantic_store.py:200`). Even when it runs, it measures similarity: "delivered" and "not delivered" are very similar sentences. |
| C3 | high | The retrieval-uncertainty formula reports 0.94 for a perfect match and 1.00 for no match. |
| C4 | high | When the model is down the caller hears "I understand your request. How may I assist you further?", and every metric records success (`src/inference/ollama_backend.py:77`, `hosted_backend.py:107`). |
| C5 | high | The documented example "…my order still shows…" is parsed as order number `STILL`. The failed lookup is then stored as verified evidence. |
| C6 | medium | The audit log stores a different route from the one that ran. |

### Evaluation

| ID | Severity | What happens |
|---|---|---|
| E1 | critical | The benchmark reports 0% safety violations for an agent that promises a refund in every reply. Without a verifier, violations are assigned by scenario type; with one, the verifier grades itself (`src/eval/harness.py:120`). |
| E2 | high | The "speculative" gate runs after drafting, not beside it. 300 ms plus 200 ms took 502 ms, and the report said 0 ms of waiting, 100% hidden. |
| E3 | high | `eval_report` was produced with a scripted stand-in for the model (median "latency" 0.18 ms). The console prints that it is a simulation; the report file does not. |

Two more from reading: the p95 in the three-axis benchmark comes from 8 samples, which is too few to show a 95th
percentile, and thresholds and labels were tuned on the same 24 scenarios they are scored on.

### Found by reading, not turned into probes

- `/chat/audio` loads the Whisper model on every request and treats every caller as the same person (`src/api/server.py:298`, `:354`).
- The hosted backend falls back to `reasoning_content`, so a customer could hear the model's private reasoning (`src/inference/hosted_backend.py:77`).
- On approval the arguments are derived again, so the action that runs may differ from the one the person saw.
- If an approved plan fails, the message says that a ticket was created. None was.
- The "MCP" servers are ordinary HTTP endpoints. They do not speak the Model Context Protocol.
- The documents name Pipecat, LiveKit and Silero; the code uses none of them. They also say "works offline", but `edge-tts` calls a Microsoft cloud service.
- The server listens on all interfaces with debug mode on by default.

## The five causes behind the 23 symptoms

Fixing symptoms one by one would take months and let new ones in. They come from five habits:

1. **Failure is turned into a normal answer.** C2, C4, C5 and S5 all catch an error and continue as if it were a result.
2. **Parts are built but not connected.** S7, C1, A5, and the commitment gate that only tests import.
3. **Safety looks for bad phrases instead of asking for proof.** S8, S2, S3.
4. **Time is assumed, not measured.** A1, A2, A4, E2.
5. **The system grades itself.** E1, E3, and tuning on the test set.

The design in [02-system-design.md](02-system-design.md) has one rule against each cause.

## What was added in this round

Nothing in `src/` was changed.

| Added | What it is | State |
|---|---|---|
| `blueprint/audit/` | The 23 probes | Runs |
| `blueprint/reference/` | Reference code for the new control plane, no dependencies | 187 tests pass on Python 3.12 and 3.13 |
| `blueprint/console/` | Animated voice console that plays a call produced by the reference code | Works in a browser |
| `docs/blueprint/` | This report, the design, the research, the plan, the method, the interface design | Written |
| `plugins/voice-agent-engineering/` | The method as a skill for Claude and other assistants | Written |

What has **not** been done: none of it is connected to `src/`, nothing was tested with a live caller, no hosted model was
called, and the speech and timing numbers come from a cloud machine limited to two cores, not from your laptop.
