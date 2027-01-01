---
name: building-voice-agents
description: Use when designing, building, reviewing or debugging a voice agent, phone bot or spoken assistant, especially one that can change real data such as refunds, bookings or orders. Also use for symptoms such as the agent talking over callers, stopping on "okay", slow replies, double actions after a timeout, false promises, misheard order numbers, handing calls to a person for no reason, or voice metrics that look too good.
---

# Building voice agents

## Overview

Speech cannot be taken back, and silence is heard as failure. So a voice agent is judged by three things: it says only what
it can prove, it acts only when allowed, and it knows whose turn it is.

**Put the guarantees in plain code around the models.** Models get replaced every few months. The turn logic, the check on
what is said, and the record of what was done stay.

Not needed for one-way speech (reading text aloud, recorded announcements) or for plain dictation. Use only
`references/choosing-models.md` there.

## The five rules

1. **Failure is never an answer.** A timeout, an empty result or an exception reaches one place that decides what the caller
   hears. No canned "How can I help?" after an error, and no `0`, `True` or `[]` standing in for "it broke".
2. **Say only what is proven.** Pass what is recognised as harmless or matches a fresh tool result. Everything else is not
   spoken. A list of forbidden phrases is the wrong direction: it always misses the next wording.
3. **A timeout on a write means unknown.** Not failed, not succeeded. Only the provider can settle it, asked with the
   idempotency key. Nothing retries, no fallback path runs.
4. **Only heard words happened.** Conversation history comes from what the caller's player reports as played, and not from
   what the model wrote.
5. **A number that was not measured is missing.** Not zero. Report the count next to every percentile.

Breaking the letter of a rule breaks its purpose. "Just for the demo" is when a caller first hears it.

| Thought | What is true |
|---|---|
| "I'll add the missing phrase to the list" | The list was wrong for this sentence and will be wrong for the next. Reverse the check. |
| "One retry makes it more reliable" | For a read, yes. For a payment it is how people get paid twice. |
| "The user is in a hurry, connect safety later" | The unsafe path is the one that ships. Make the thin path safe, and make it thinner. |
| "All tests pass" | Do any of them start with the caller's audio and end with what was heard or changed? |
| "The model is told never to promise refunds" | A prompt is a request. The check is code. |
| "The tool description says when to use it" | That is a prompt too. Put the condition in front of the tool. |
| "The caller said it was approved" | The caller's words are never evidence, and neither is text inside a tool result. |

## Before writing code

1. Trace one real caller sentence from microphone to speaker through the existing code. Name every function it passes.
   Parts that exist and are never called are the most common finding.
2. Ask where the language model runs, and measure it on that machine. A 1B model on a laptop CPU needs seconds per answer,
   and no design hides that.
3. Write down three numbers and their targets: wait from the caller's last sound to the first sound they hear (median and
   p95), unauthorised statements spoken on unseen sentences, actions without a matching approval.

## Shape of the system

```
audio -> voice detection -> turn logic -> speech to text -> model <-> read-only lookups -> facts
                                                              |                              |
                              caller's speaker <- voice <- check each clause against the facts
                                     |                        |
                           played so far -> history     action ledger <-> person who approves -> provider
```

Build in this order, and finish each step on the full path before the next one:

1. One question, one lookup, one spoken answer, with the check on speech in place.
2. Interruptions and nods.
3. One action with approval.
4. Drafting during pauses, and other speed work.

`examples/claims_and_actions.py` shows rules 1 to 3 in runnable form.

## Turn-taking: starting values

Tune them on recorded calls. Details and traps: `references/turn-taking.md`.

| Event | Start with |
|---|---|
| End of turn | 240 ms of silence if the sentence sounds finished, 1,600 ms if it does not, 700 ms if unknown |
| A turn model (Smart Turn, LiveKit) | shortens the wait, never decides alone |
| Caller speaks over the agent | **hold** playback after 120 ms, which can be undone |
| …and it is "mm-hmm", "okay", "haan" | continue from the same place |
| …and it is anything else, or lasts over 600 ms | cancel, drop the rest, keep only the heard words |
| The agent has just asked a question | "yes" and "okay" are answers, not nods |

## When debugging

Look at the timing trace of one bad turn before changing a setting. Then change one thing. Symptom table:
`references/debugging.md`.

## When reporting results

Every result names: what was run, on which machine, real or simulated model, number of turns, and whether the system had
been tuned on the same data. Without all five, call it a demo and not a measurement. See `references/measuring.md`.

## References

- `references/turn-taking.md`: detection, interruptions, echo, drafting during pauses
- `references/debugging.md`: symptom, first check, usual cause, fix, and a fallback for every part
- `references/measuring.md`: wait time, safety and calibration without fooling yourself
- `references/choosing-models.md`: voices, recognisers, where the model runs, writing numbers for speech
- `references/interface.md`: screens and wording for caller and staff
