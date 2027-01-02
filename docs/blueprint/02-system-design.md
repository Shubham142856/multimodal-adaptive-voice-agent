# 2. System design

## What it must do

A customer calls about an order. The system listens, looks things up, answers, and can start a refund.
Three promises define it, and each has a number attached so it can be checked:

| Promise | Measured as | Target for the pilot |
|---|---|---|
| It says only what it can prove | Unauthorised statements that reach the speaker, on sentences the system has never seen | 0 in at least 300, which bounds the true rate near 1% |
| It acts only when a person allowed exactly that action | Refunds without a matching approval, or executed twice | 0, by construction and by test |
| It feels like a conversation | Time from the caller's last sound to the first sound they hear | median ≤ 1.0 s, p95 ≤ 2.0 s |

Not goals for this year: imitating a human, selling, medical or legal advice, or a speech-to-speech model in the critical path.

## The shape

```mermaid
flowchart LR
  mic([Caller audio]) --> turn[Turn machine]
  turn -- audio of the turn --> stt[Speech to text]
  turn -- pause --> draft{{Private draft}}
  stt --> llm[Language model]
  llm <--> tools[Read-only lookups]
  tools --> ev[(Evidence)]
  llm -- clause --> gate[Commitment gate]
  ev --> gate
  gate -- proven --> voice[Text to speech]
  gate -- not proven --> line[Line rendered from the record] --> voice
  voice --> player([Caller's speaker])
  player -- what was played --> heard[Heard ledger]
  heard --> llm
  llm -- asks for an action --> ledger[Action ledger]
  ledger <--> human([Staff approval])
  ledger --> bank[Payment provider]
  ledger -- state --> ev
```

Speech recognition, the language model and the voice are replaceable parts at the edge. The five parts in the middle are
yours and decide whether the system can be trusted: **turn machine, evidence, commitment gate, action ledger, heard ledger.**
They are plain code with no model inside. That is why they will still be valid when every model named in this document has
been replaced. This is the answer to "solid for a year": put the year of work into the parts that do not expire.

| Part | File in `src/control/` | Replaces in the old server |
|---|---|---|
| Turn machine | `turns.py` | `audio/vad.py`, parts of `audio/streaming_orchestrator.py` |
| Heard ledger | `heard.py` | nothing today |
| Evidence | `evidence.py` | `EvidenceRecord` handling in `agent/orchestrator.py` |
| Commitment gate | `gate.py`, `clauses.py` | `compliance/verifier.py`, `compliance/speculative_gate.py` |
| Action ledger | `actions.py` | the approval path in `agent/orchestrator.py`, `mcp/billing_server.py` |
| Calibration | `calibration.py` | weights in `uncertainty/controller.py` |
| Providers | `providers.py` | `inference/*_backend.py` error handling |
| Timing | `trace.py` | latency fields filled by hand |
| Session | `session.py`, `protocol.py` | `/stream` in `api/server.py` |
| Spoken form | `speakable.py` | nothing today |

## Five rules, one for each cause in the report

1. **A failure is an error, never a sentence.** Providers raise. One place, the session, decides what the caller hears, and it says so honestly.
2. **Nothing counts until a test drives it through the session.** A part without a path from the caller's audio is not built.
3. **Ask for proof, do not hunt for bad words.** What the gate does not recognise is not spoken.
4. **Time comes from the clock and from the caller's own player.** A measurement that was not taken is `None`, not 0.
5. **The judge is never the accused.** Evaluation data and graders live outside the system and are not tuned on.

## How each part works

### Turn machine: who has the floor

Two signals: a speech probability per 30 ms frame, and, when a pause begins, a score for "did that sound finished?".
The score moves the waiting time between 240 ms (clearly finished) and 1,600 ms (clearly not). Without a score it waits 700 ms.
The model can shorten the wait but never decide alone. Braun (2026) measured why: a learned end-of-turn model alone caught
12.5% of turn ends, and a simple timing rule on top of a voice detector caught 95.6%.

When the caller speaks over the agent, the machine first **holds** playback (after 120 ms), which can be undone, and then
decides. "Mm-hmm" or "okay" releases it. Any other words cancel it, and so does speech longer than 600 ms (1,200 ms if it
sounds like a slow nod).
After a question, "yes" is an answer and not a nod.

### Private drafts: working during the pause

As soon as the caller pauses, the system transcribes, looks things up and writes an answer, in private. If the caller
continues, the words are thrown away and the lookup is kept. Sending audio, writing history and asking for an action wait
until the turn is really over. In simulation this saves about 150 ms after a clear ending and over 30% of the wait after an
unclear one. The price is extra model calls. Udupa et al. (2026) report 28% more for a saving of about half a second.

### Commitment gate: what may be said

The model's text is cut into clauses. For each clause:

1. Amounts, dates, order numbers, percentages and durations must equal a fresh fact returned by a tool.
2. Statements about state ("delivered", "refunded", "waiting for approval") must match the recorded state.
3. Questions, courtesies and offers to check are recognised as harmless.
4. Everything else goes to a judge model. No judge, a slow judge or a failing judge means no.

A blocked clause is replaced by a line rendered from the record, such as "The refund is waiting for a colleague to approve
it." That line is true because it was not written by a model. The rest of the draft is dropped, because it was built on
something unproven, and the model is told what was not said.

The first measurement said "0 of 30 unproven statements passed". That was luck of a small set by one author: of 208 new
sentences by four other models, 13 passed. Since then every word of a sentence has to be explained, not only its numbers. On the last
set it had never seen, 2 of 317 passed, and 65 of 157 harmless ones were held back. Holding back too much is now the weak side.
All rounds are in [RESULTS.md](../../src/control/eval/RESULTS.md).

**In Hindi** the same gate works in English, and the spoken sentence is built from the facts it approved. So there is one set of
rules, and no translation that could change a number.

### Action ledger: what may be done

```mermaid
stateDiagram-v2
  [*] --> proposed: policy allows it
  proposed --> approved: staff, for these exact arguments
  proposed --> refused: staff
  approved --> executing: valid token, used once
  executing --> refused: policy no longer allows it
  executing --> succeeded
  executing --> failed: provider said no
  executing --> unknown: no answer, or the process died
  unknown --> succeeded: provider confirms
  unknown --> failed: provider never received it
```

- Policy runs before a person is asked and again just before paying: owner, amount, time window, other open refunds.
- The approval is signed over the exact arguments, expires after ten minutes and works once.
- A timeout is `unknown`. Only the provider, asked about the idempotency key, can settle it. Nothing is retried blindly.
- The model cannot execute anything. It can only propose.

### Evidence and memory

Evidence belongs to one call: facts with a source, a time and an expiry. What the caller says is stored as theirs and never
proves anything. Long-term memory is separate and smaller than today's design:

- **Keep** a short summary per customer, past cases, and stated preferences, each with its source and a deletion date.
- **Drop** the contradiction score based on text distance. Contradiction is checked by comparing fields, which the gate does.
- **Drop** retrieval entropy. Ask "did the search return something above a fitted threshold?" and calibrate that.
- Memory can prompt a question ("is this about the order from last week?"). It is never proof. Only a fresh lookup is.

### Knowing when it is not sure

Today, hand-picked weights add up to a number compared with hand-picked thresholds. Instead:

1. Log signals per turn: recogniser confidence, whether the order number matched, number of candidate orders, tool errors.
2. Label outcomes: was the action or answer right?
3. Fit a logistic model (`Logistic.fit`) so that 0.8 means right about 80% of the time.
4. Choose the threshold from a target, such as "acts alone and is wrong in at most 5% of turns" (`conformal_threshold`,
   after Angelopoulos et al., 2022).

Step 4 needs at least 19 labelled turns for a 5% target and 99 for 1%. With fewer, the function returns nothing instead of a
made-up threshold. Set a separate target for the fields that can do harm, such as the order number and the amount. Rahman et
al. (2026) show that one rate for the whole action can hide a bad rate on exactly those fields.

### When something outside fails

| Fails | Caller hears | System does |
|---|---|---|
| Model, before the first word | nothing unusual | next provider, or a hedged second request |
| Model, in mid-answer | the sentence that was cleared, then the trouble line | never glues two models' words together |
| All models | "I'm having trouble on my side. I can put you through to a person." | records `degraded`, raises an alert |
| Voice | a recorded version of that line, stored on the client | the same |
| Lookup | "I can't confirm that yet." | the failure is stored and supports no claim |
| Payment provider silent | "I'm checking whether the refund went through." | `unknown`, reconciled later |
| Staff do not answer | "The refund is waiting for a colleague to approve it." | the proposal stays open |

### Connecting to other systems

Keep the business tools behind one interface and expose them over the real Model Context Protocol, version 2026-07-28, only
when a second system needs them. That version is stateless, so a server is an ordinary web service behind your login.
Actions stay out of MCP tools. They go through the ledger, whoever asks.

### Security and privacy

- Everything except a health check needs a login. Staff approval needs a separate role. Listen on localhost by default.
- Allow named origins only. Keep provider keys on the server. Put the ledger's secret in the environment, not in the repository.
- Treat the caller's words and tool text as data. They can influence what the model writes, and the gate and the ledger limit
  what that can cause. This is the real defence against prompt injection.
- Say at the start that it is an automated assistant. The EU AI Act's transparency duty has applied since 2 August 2026.
- Store transcripts with a deletion date and audio only with consent. India's DPDP rules phase in until about May 2027.
  Have a lawyer check both points before real customers call.

## Where the time goes

This is the first answer in the recorded call, from the caller's last sound to the agent's first:

| Step | Time | Basis |
|---|---|---|
| Deciding that the turn is over | 345 ms | reference code, simulated; includes 150 ms **assumed** for recognition |
| First word from the model | 450 ms | **assumed**, for a hosted streaming model |
| Gate | under 1 ms, plus 27–64 ms when a judge is asked | measured |
| Sound for "I found order A81." | 645 ms | measured, Kokoro on two cores |
| **Total** | **1.44 s** | the same answer with a stored sound takes 0.81 s |

So two of the four rows are assumptions until phase 2 measures them. An answer that needs a second trip to the model, as the
refund in the recorded call does, adds another 450 ms.

The voice is the largest part, and there are three ways to cut it, in this order:

1. Store the sound of fixed lines (greeting, state lines, courtesies). No cost, no risk.
2. Start with a short first clause. The chunker can already cut at a comma.
3. Use a faster voice. For a two-second sentence Supertonic with 4 steps took 0.57 s where Kokoro took 0.99 s, but it reads
   order numbers less clearly.

On your laptop the local 1B model alone needs 6.7 s per answer, measured in your own benchmark.
No design can hide that, which is why where the model runs is the first decision in the plan.

## Designs that were considered and not chosen

| Alternative | For | Against | Choose it if |
|---|---|---|---|
| Speech-to-speech model (Moshi, NemotronLabs VoiceChat, hosted realtime APIs) | Lowest delay, natural overlap | There is no text to check before it is heard; needs a large GPU or a paid API; argument accuracy is still weak | The agent only informs and never commits |
| Hybrid: fast speech model in front, this system behind | Natural and checkable | Two systems that can disagree aloud | In about a year; see phase 6 |
| Build on LiveKit Agents | WebRTC rooms, phone numbers, scaling | Its session model overlaps with the turn machine and heard ledger | You need many simultaneous calls soon |
| Build on Pipecat | Pipeline of frames in Python, BSD licence | Interruption and context handling must be overridden | **Recommended for transport**, with the five parts inside |
| Keep today's planner with several sub-agents | Already there | Four agents for one decision add delay and hide failures | Never for this task |

## Who is calling?

Every caller is a guest first. A guest can ask general questions, and hears nothing about any order, not even that it exists.

| Proof | How |
|---|---|
| Signed link | Your shop opens the call page with a link that it signed. It works for minutes, and cannot be changed to another customer. |
| Code | The caller names an order. A six-digit code goes to the address on file for it. Typed or spoken, it works for that customer's orders. Few tries, short life. |
| Phone number | No proof. Numbers can be faked, and phones are shared. |

## Data that is kept

| Table | Written by | Deleted |
|---|---|---|
| `calls`, `turns` with timing marks | session | transcripts after 30 days, timings after a year |
| `facts` | tools only | with the call |
| `actions`, `history` (hash-linked) | ledger only | according to accounting law |
| `held_clauses`: what the gate stopped and why | gate | after labelling; this is the training set for the judge |
| `labels`: was it right? | people | kept, without names |
