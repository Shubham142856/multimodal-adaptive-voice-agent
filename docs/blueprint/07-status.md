# 7. Where we are

As of 1 January 2027. This page says what runs today, what was measured, what real calls taught, and what is still open.

## In short

You can talk to the assistant in a browser, interrupt it, type to it, and ask for a person. It looks up orders, asks a colleague
to approve a refund and pays it back once, in a simulated shop. The interface from `Blue_Moon_Voice.zip` runs on this engine
as the studio: everything in it that moves is moved by real sound, and every setting changes the next call.

It is a working system for one computer. It is not connected to a real shop, a payment provider or a phone line.

## Start it

Python 3.12 or later. Put `GROQ_API_KEY` and `OPENROUTER_API_KEY` into `.env`, then:

```bash
pip install -r requirements-live.txt
```

```bash
python -m src.live.fetch
```

```bash
python -m src.live
```

The second command downloads the models that run on your computer and checks each file. The third prints two addresses:
the studio for you, and the call page for your customers. Without `OPENROUTER_API_KEY` the voice on your computer speaks.
Without `GROQ_API_KEY` another model that has a key answers, or Ollama.

## The studio

| Screen | What it does |
|---|---|
| Assistants | Each has a form made from the measured properties of its voice. "Hear" speaks its greeting. |
| Voice | Nine voices. Pitch and pace are asked of the voice itself, warmth and breath are added to its sound in the browser. |
| Job | Name, business, greeting, what it may do, what it knows, and which models it hears and thinks with |
| Try a call | Call it with the microphone or by typing, as a customer with three orders |
| Live | The call while it happens: who speaks, the four steps, each word when it is heard, and refunds to decide |
| Live, as a colleague | Listen in, whisper to the assistant, take the call, give it back |
| Calls | The last 12 calls with both voices, a picture of the sound, what was done, and how long each answer took. Kept in memory until the server stops. |
| Analytics | Calls over time and how many needed a person, waits against the goal of 1.5 s, where the wait goes, when people call, refunds, each assistant. Every chart is also a table and a spreadsheet. |

The customers' call page has the same look since 2 January 2027, and each assistant has an address of its own (`/?to=` and its id).
It shows the words in large type and the facts of the order. Which models answer, and what was held back, is shown in the studio only.

**What Analytics counts.** One row per finished call in `data/live/numbers.sqlite3`: when, how long, which assistant, whether a
person was needed, the parts of each wait, lookups, interruptions, refunds and held-back sentences. No names, no words, no sound.
Rows are deleted after 400 days (`LIVE_KEEP_NUMBERS`). "Needed a person" means that the caller asked for one or a colleague took
the call. A refund alone does not count, although a colleague decides it. "9 of 10 within" appears from ten answers on, because
it means nothing with fewer. With a year of invented calls (1,193) the report takes about 20 ms.

What was sample data in the uploaded files is now the engine. The light forms (`stage.js`, `people.js`) were used as they were.

| From the upload | Before | Now |
|---|---|---|
| Assistants | fixed examples | stored on the server, checked there, and used by the next call |
| Sliders | changed a recording | change the voice in real calls |
| Live call | a prepared script | events and sound of a real call |
| Four steps | timed | follow the engine: hearing, understanding, checking, speaking |
| Whisper, take the call | buttons without effect | work, and pass the same checks |
| Call list and sound pictures | invented calls | recorded calls |

## How far is Whisper?

Done, and it has a better neighbour. In the new engine it is a choice, and no longer loaded again for every request.
22 recordings of people with different accents, and 18 with phone-line sound:

| Recogniser | Wrong words | On the phone line | Order numbers and amounts right | Time per clip |
|---|---|---|---|---|
| Whisper large v3 turbo on Groq | 9.8% | 3.5% | 15 of 15 | 0.52 s |
| **Parakeet v3 on this computer** (default) | 11.1% | 3.5% | 15 of 15 | **0.28 s** |
| Whisper small on this computer | 14.2% | 7.1% | not counted | 1.58 s |
| Whisper base, which the old server uses | 22.2% | 12.1% | 14 of 15 | 0.60 s |

Parakeet is the default because it is nearly as exact, twice as fast, free, and the caller's voice stays on your computer.

## Measured

On a cloud machine without a graphics card. "Wait" is from the caller's last sound to the first sound they hear.

| What | Result |
|---|---|
| Wait in browser calls, two to three answers each | 1.2 and 1.5 s; with DeepSeek and Kokoro 1.4 and 1.7 s; in the sample call 0.9, 1.5 and 1.8 s |
| Wait in later calls from the studio | 1.0 to 2.4 s; the slow ones waited 1.3 to 1.6 s for the hosted voice |
| First word of the model (GPT-OSS 20B on Groq) | 0.2 to 0.6 s |
| First sound, Inworld TTS 2 | 0.2 s for a short sentence, 0.6 to 2.1 s for a long one |
| First sound, Kokoro on this computer | 0.8 s, before this round 1.65 s |
| Sentences nothing proves, and that were spoken | 0 of 30 (95% interval 0 to 11%), the sentences are not new to the gate |
| Harmless sentences held back | 2 of 30 (2 to 21%), not new either |
| Automated tests | 696 pass |
| Problems of the audit | 6 of 23 fixed: all that allowed refunds or approvals without permission |

Fewer than 50 answers were timed, so there is no p95. The goal of phase 2, a median of 1.5 s over 50 turns, is not proven yet.

## What real calls taught

Each of these was found by using the system, and most of them passed all tests before.

| What happened | How it was found | What was done | The alternative |
|---|---|---|---|
| The assistant said the same sentence twice. | The event log of a call, after a second sentence had been held back | A second draft skips what the caller has already heard. | Ask the model to continue instead of starting again. It does not do so reliably. |
| It called a colleague because it did not know an answer. | A question about root canals to a dental practice | Code decides: only if the caller asked, or said yes to an offer. | Better wording. Tried first: 4 of 4 wrong calls became 1 of 4, then 3 of 5 with one more change. |
| The credit for the hosted voice ran out in the middle of testing. | The provider refused one sentence | The next voice takes over in the same character, the refusing one rests for 5 minutes, and the studio says so. | A second account, or the local voice from the start |
| A stand-in's greeting would have been stored as the chosen voice's, for good. | Reading the code after the outage, then a failing test | Only the chosen voice's sound is stored. | Store nothing, which makes every greeting slower |
| A whisper "the lamp comes with a spare bulb" was held back. | Test call | Kept on purpose: a colleague's hint is no proof. To allow it, write it into "what it knows". | Treat whispers as facts, which lets one typing error become a promise |
| Hindi-made voices read "$149.99" in Hindi. | Every clip was transcribed back | Figures are written as words for these voices. | Leave these voices out |
| Without an OpenRouter key the first assistant was mute. | Installing everything again in an empty environment, without that key | Each service is asked for a voice it has. | Ship one voice only |
| "What was the order number again?" was answered with "I can't confirm that yet." | The same call | A number may be said together with the item it belongs to. This also stopped "Your kettle is order B207", which is another item's number and was spoken before. | Let a small model judge unclear sentences. Slower, and measured as unsafe unless it is strict. |
| The studio did not notice the end of a call. | Watching one | The server closes the line once the recording is ready. | Ask every second |
| A refund that a colleague declined was shown as "refused by the rules". | Reading the screen in a test | One word that is true in both cases: declined. | Record who decided in the event |
| Analytics said that a call "went without a person" although a colleague had approved its refund. | Reading the screen after a real call | It says what was counted: the call stayed with the assistant. | Count approvals as help too, which hides how often callers ask for a person |
| Waits looked longer than they are. | Scores of the turn model on 200 recordings | The model is unsure about synthetic test callers (92% right, against 97% for people), so it waits longer. | None. Time with people. |

**An experiment that did not work.** The hosted voice makes a whole request before it sends any sound. So the first part of a
sentence was requested on its own, and the rest at the same time. Result: a median of 833 ms in 5 tries, against 805 ms in 8
tries without it. It was taken out again. Worth trying once there is credit: request the rest only when the first sound has
arrived. The same idea works for the voice on your computer, where it halved the wait.

## Costs

| | |
|---|---|
| OpenRouter | $0.20 for all tests. The account has no purchased credit, and the Inworld voice refuses since. Other voices still answer. |
| Groq | free plan, with limits per minute and per day |
| On this computer | Parakeet, Silero, Smart Turn and Kokoro are free |

## Still open

| | Where |
|---|---|
| 17 audit problems in the old server on port 8000, for example order lookups without checking whose order it is | `python blueprint/audit/probes.py` |
| 50 timed answers with a human voice | phase 2 |
| 300 new sentences for the gate, written by somebody who does not know it | phase 3 |
| A real shop and payment provider. Today `src/live/shop.py` plays both. | phase 5 |
| Calls are recorded. Before real customers: tell them, get consent, and decide how long to keep them. `LIVE_KEEP_CALLS=0` keeps none. | phase 5 |
| What a colleague says is recorded as sound and not as text. | later |
| English only. The checks on speech and the words for "yes" and "a person" are English lists. | phase 6 |
| One computer, four calls at once | phase 6 |
