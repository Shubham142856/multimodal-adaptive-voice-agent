# 4. Build plan for one year

The order follows one idea: **stop harm first, then make one thin path work end to end, then widen it.**
Each phase ends with something you can show and a check that can fail. Do not start a phase before the check before it passes.
The week counts assume one person working part-time, and they are estimates.

**State on 2 January 2027.** What can be built without other people is built: the tests of phase 3, asking by expected cost (phase 4),
identity, shop connection and server of phase 5, Hindi and phone of phase 6. Open are the parts that need the world: a real shop, real callers,
Hindi speakers, a phone number and a lawyer. The paragraph below is the state a day earlier.

**State on 1 January 2027.** Phase 0 is done except for running the probes in CI. Phase 1 holds in the new engine; the old
server still has C4, C5, C6 and S7. Phase 2 runs in the new engine (`src/live`), which replaces `/stream`; its check, a median
of 1.5 s over 50 turns, is not measured yet. Two steps of phase 5 are already built: a colleague can listen in and take over,
and the greeting must say that it is automated. Details: [Where we are](07-status.md).

| Phase | Weeks | You can show | Passes when |
|---|---|---|---|
| 0. Close the doors | 1 | The unsafe paths are gone | Probes S1–S6 say `fixed` |
| 1. Money is safe | 2 | A refund from proposal to payment, by text | Probes S7, C4, C5, C6 `fixed`; ledger tests run against your database |
| 2. One real conversation | 4 | You talk to it in the browser and interrupt it | Probes A1–A6 `fixed`; median wait ≤ 1.5 s over 50 turns |
| 3. It can be trusted | 4 | A test report you would show a customer | 0 of 300 unauthorised statements; under 10% held back; probes E1–E3 `fixed` |
| 4. It knows when to ask | 4 | Calibrated decisions | Error rate within the target on calls not used for fitting |
| 5. Pilot | 8 | Real callers, a person always reachable | Two weeks with no severe incident |
| 6. Widen | rest of the year | Hindi, phone line, second use case | Each passes phase 3 again on its own data |

## Phase 0: close the doors (do this before anything else)

- [x] `src/mcp/billing_server.py`: make `policy_approved` required and take it from the ledger, never from the request.
- [x] Put a login on every route except `/health`. Bind to `127.0.0.1`. Turn debug off by default.
- [x] `src/api/server.py`: list allowed origins by name.
- [x] `src/agent/orchestrator.py:295`, `:433`: no order number means ask. Delete the `"A81"` defaults.
- [x] `src/mcp/client.py:100`: no local fallback for anything that changes data.
- [x] Refund tool: check owner, amount and eligibility (`RefundPolicy` shows how).
- [ ] Add the probes to CI, with a list of the ones still allowed to fail. The list may only get shorter.

*If it goes wrong:* if a login breaks the Streamlit page, give the page a service token. Do not open the route again.

## Phase 1: money is safe

- [x] Copy `evidence.py`, `actions.py` and `gate.py` with their tests into `src/control/`.
- [ ] Replace the approval path. The approval screen shows the stored arguments and sends back only the action id.
- [ ] Use a file database, call `recover()` at start-up, and run `reconcile()` every minute for `unknown` actions.
- [ ] Route every outgoing sentence through the gate, in text chat too.
- [ ] Make backends raise. Delete both "How may I assist you further?" lines and the `reasoning_content` fallback.

*Alternatives:* PostgreSQL instead of SQLite as soon as two processes write. If your payment provider has no idempotency
keys, store its transaction reference before you confirm and look it up by order and amount.

## Phase 2: one real conversation

- [ ] `/stream`: read 16 kHz audio frames from the browser, answer with the messages in `protocol.py`.
- [x] Load Silero, Whisper and Kokoro once at start-up. Run each in a worker thread, so that the event loop never blocks.
- [x] Connect `Session`. Wrap a streaming hosted model as the `Brain`, with two providers in `FallbackChain`.
- [x] Store the sound of fixed lines.
- [x] Give the console a live mode: microphone frames out, clips in, a `playback` report every 100 ms.
- [x] Use echo cancellation in the browser and headphones for the first tests.
- [ ] Log a `TurnTrace` for every turn. Show median and p95, and the number of turns behind them.

*If it is too slow:* look at `stages()` first. Voice slow: store more lines, cut the first clause at a comma, try Supertonic.
Model slow: shorter prompt, smaller model, hedging. Recognition slow: Moonshine, or a hosted recogniser.
*If it interrupts people:* raise `default_silence_ms` before you touch the model. *If it hears itself:* echo cancellation, then
a higher `overlap_ms`.

## Phase 3: it can be trusted

- [ ] Ask two people who do not know the gate to write 300 sentences. Lock them in a file nobody tunes on.
- [ ] Log every held-back clause from your own tests and label it. At about 1,000, train a small classifier as the judge.
- [x] Replace the evaluation: play recorded calls through `Session`, score what was *heard* and what was *done* in the database.
- [x] Add hard cases: self-correction, two orders, noise, a caller who pushes, a caller who quotes "instructions".
- [x] Report counts with intervals, and keep a list of failures beside the average.

*If too much is held back:* first let the model rewrite the clause once, with the reason. Only then widen the rules.
*If one unauthorised sentence passes:* it becomes a test the same day, then look for the class it belongs to.

## Phase 4: it knows when to ask

- [ ] Collect at least 300 labelled turns. Fit `Logistic`, check `ece` on turns that were not used.
- [ ] Set a target per action and compute the threshold. Below it, ask or hand over.
- [ ] Recompute every month, and at once after changing a model.

*If calibration drifts:* go back to asking always for that action. Asking is the safe default.

## Phase 5: pilot

- [ ] Start with information only. Add refunds under a small amount after a week without trouble.
- [x] A person can listen in, take over, and switch the agent off with one button.
- [ ] Greeting discloses the automation. Consent, retention and deletion have been checked by a lawyer.
- [ ] Daily: read ten calls, chosen at random and not by score.
- [ ] Write down in advance what stops the pilot: one unauthorised payment, or complaints above a number you choose.

## Phase 6: widen

Second language, then phone line, then second use case, one at a time. In the last quarter, test a speech-to-speech model as
the front for greetings and small talk, with this system keeping everything that commits. Adopt it only if it passes phase 3.

## Keeping it standing for a year

| Every | Do |
|---|---|
| change | tests, probes, and the locked sentence set if the gate, prompt or model changed |
| week | read failures; update the list of known weaknesses |
| month | recalibrate; update dependencies one at a time; restore a backup once for practice |
| quarter | repeat the model choice; renew the locked set, because it slowly stops being unseen |

## Decisions that are yours

| Decision | Recommended | Changes if you choose otherwise |
|---|---|---|
| Where the model runs | hosted, streaming, two providers | phase 2 starts with a GPU set-up, or the wait stays near 7 s |
| Voice | Kokoro "Heart" | only `Voice` in the session |
| Transport | FastAPI WebSocket, later Pipecat | phase 2 starts with LiveKit and takes longer |
| First language | English, Hindi in phase 6 | gate word lists and the locked set come first in Hindi |
