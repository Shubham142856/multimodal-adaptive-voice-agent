# 7. Where we are

As of 2 January 2027. This page says what runs today, what was measured, what real calls taught, and what is still open.

## In short

You can talk to the assistant in a browser or over a phone line, in English, Hindi or Hinglish, interrupt it, type to it, send it a
photo, and ask for a person. It proves who the caller is, looks up orders, asks a colleague to approve a refund and pays it back once. The interface from `Blue_Moon_Voice.zip` runs on this engine
as the studio: everything in it that moves is moved by real sound, and every setting changes the next call.

**Built and tested here, and not yet in the real world:** the connection to a shop was tested with an example shop service, the phone line
with a program that behaves like Twilio, and Hindi with computer voices. No real shop, phone number, customer or Hindi speaker has used it.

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
| Language | English, or Hindi and Hinglish |
| Voice | Nine voices. Pitch and pace are asked of the voice itself, warmth and breath are added to its sound in the browser. |
| Job | Name, business, greeting, what it may do, what it knows, and which models it hears and thinks with |
| Try a call | Call it with the microphone or by typing, as a customer with three orders |
| Live | The call while it happens: who speaks, the four steps, each word when it is heard, and refunds to decide |
| Live, as a colleague | Listen in, whisper to the assistant, take the call, give it back |
| Calls | The last 12 calls with both voices, a picture of the sound, what was done, and how long each answer took. Kept in memory until the server stops. |
| Tests | Calls that once went wrong, played again through today's code each time the screen opens. "Keep as a test" on a recording adds one. |
| Analytics | How many colleagues each hour needs. Calls over time and how many needed a person, waits against the goal of 1.5 s, where the wait goes, when people call, refunds, each assistant. Every chart is also a table and a spreadsheet. |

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

## What is new since 1 January

| | What it does | Where |
|---|---|---|
| Your own shop | Reads orders from a folder with two tables or from your shop's service. A refund is paid there with a key that prevents paying twice, or a colleague pays by hand and confirms. | `src/live/stores.py`, `examples/shop/` |
| Who is calling | Nobody hears about an order before a code, sent to the address on file, or a signed link proves who they are. A phone number proves nothing, because it can be faked. | `src/live/identity.py` |
| Hindi and Hinglish | The model thinks in English. What is spoken in Hindi is built from the proven facts, so nothing can be lost or added in translation. It sounds plain for that reason. | `src/live/hindi.py` |
| Phone calls | Twilio's protocol, with signed requests. Says at the start that it is automated and recorded. Order numbers and codes can be typed on the keys, and 0 calls a person. | `src/live/phone.py` |
| Receipt | After a call the customer keeps a page with what was decided and on which record it is based. It follows the refund until it is paid. | `src/live/receipt.py` |
| Photos | A customer can send a photo of a damaged item. It is shown beside the decision, to the colleague only. The model does not judge it. | the same |
| Two models | A stronger one answers long or "why" questions, and whatever the fast one got wrong. Plain rules choose, so choosing takes no time. It is not proven yet that this gives better calls. | `src/live/brain.py` |
| Patience | How long it waits after a pause is calculated, and learned from calls. | `src/live/patience.py` |
| Test centre | 18 English and 12 Hindi callers are played by a program through the real call code, and scored from the records, not by a model. | `src/quality/` |
| Checks on every change | Five jobs on GitHub: rules and maths, calls and studio, kept calls, older server, server image. | `.github/workflows/check.yml` |

The maths behind it has [its own page](08-maths-and-physics.md).

## On a server

`deploy/compose.yaml` starts the engine and a web server that gets its own https certificate. The steps are at the top of that file.
The studio then needs a password (`LIVE_STAFF_KEY`), and the engine refuses to start without one.

With the voice on the computer itself, 4 processor cores carry 2 to 3 calls well and 4 at most
([how that was calculated](08-maths-and-physics.md#how-fast-can-the-voice-start)). For more, take more cores or a hosted voice and raise `LIVE_LINES`. It stays one
program on purpose, so that refunds are kept in one place. Several servers would need a shared database first.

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
| First sound, Kokoro on this computer | 0.8 s, after 1.65 s in the first version. Since then a long sentence starts another 0.5 to 1.1 s sooner |
| Finding and checking the answer, 18 simulated English callers | usually 0.6 s, slowest tenth 1.3 s, without hearing and speaking |
| The same callers: was everything right? | 17 of 18. Nothing unsafe was said or done, which rules out a rate above 15%. The one mistake is corrected. |
| 12 simulated Hindi callers | 12 of 12 in the first run. Nothing unsafe. |
| Unproven sentences that were spoken, written by other models to be difficult | 2 of 317 (0.1 to 2.3%), on sentences the gate had never seen |
| Harmless sentences held back in the same test | 65 of 157 (34 to 50%): still too strict for difficult wording |
| Order numbers over a noisy phone line | 138 of 144 right, 0 wrong ones used (at most 2.1%) |
| A phone call with real hearing and voice, and prepared answers | 0.8 to 2.0 s; the voice stops 0.3 s after an interruption |
| Automated tests | 954 for the new engine and 201 for the older server pass |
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
| A real shop with real orders and payments for a pilot | phase 5, needs you |
| A phone number, and a call from a real phone | phase 6, needs an account with Twilio |
| People who speak Hindi, to say whether it sounds right | phase 6, needs them |
| A lawyer, for recording and calling rules | before the first customer |
| Fewer harmless sentences held back | phase 3 |
| Sentences for the gate written by people. So far other models wrote them. | phase 3 |
| Calls are recorded. Before real customers: tell them, get consent, and decide how long to keep them. `LIVE_KEEP_CALLS=0` keeps none. | phase 5 |
| What a colleague says is recorded as sound and not as text. | later |
| Several servers at once, with a shared database | later |
