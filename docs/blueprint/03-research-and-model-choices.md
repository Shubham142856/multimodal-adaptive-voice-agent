# 3. Research and model choices

State of knowledge: 1 January 2027. Models change every few weeks, so the last section says how to choose again.
Paper results come from the abstracts on arXiv. Anything marked *own test* was measured for this project, and the code or
the method is named.

## What was chosen, after testing in real calls

| Job | Default | Stands in | Why |
|---|---|---|---|
| Hearing | Parakeet TDT 0.6B v3, int8, on this computer | Whisper large v3 turbo on Groq | nearly as exact, twice as fast, and the voice stays here ([numbers](07-status.md#how-far-is-whisper)) |
| Thinking | GPT-OSS 20B on Groq | Qwen 3.8 27B on Groq, DeepSeek V4.1 Flash on OpenRouter, then others | first word after 0.2 to 0.6 s |
| Speaking | Inworld TTS 2 on OpenRouter | Kokoro on OpenRouter, Fish S3, Kokoro on this computer | earliest first sound on short sentences |
| Local set-up | Ollama and Kokoro on this computer | nothing hosted | a call that is meant to stay on the computer never falls back to a cloud service |

The sections below are the research from before these tests. Where they differ, this table counts.

## What recent research says

| Finding | Source | What it changes here |
|---|---|---|
| The best text agent solves 85% of support tasks. Voice agents solve 31–51% in clean audio and 26–38% in realistic audio. | Ray et al., τ-Voice, [2603.13686](https://arxiv.org/abs/2603.13686) | Hearing details correctly is the bottleneck. Read back order numbers; never act on a guess. |
| Hindi results are within 3.2 points of English. | Ray et al., τ-Multilingual, [2609.35820](https://arxiv.org/abs/2609.35820) | Hindi is realistic as a second language. |
| A cascade (recogniser, text model, voice) had perfect turn-taking but took 10.1 s. Self-corrections by the caller are a common failure. | Lin et al., Full-Duplex-Bench v3, [2604.04847](https://arxiv.org/abs/2604.04847) | The cascade is right but must stream. Add "no wait, I mean…" to the test set. |
| A cascade with reversible playback, private drafts and the player's own reports reached a median of 758 ms, counted from the moment the turn was judged over (36 turns, the author's own sessions). | Braun, Voice-Light, [2609.20995](https://arxiv.org/abs/2609.20995) | The closest published design to this one. Its ideas on playback and drafts are used here. |
| Predicting the end of a turn saves about 505 ms and costs 28% more computation. | Udupa et al., [2606.13450](https://arxiv.org/abs/2606.13450) | Drafting during pauses pays, and has a price. |
| Lookups can start before the caller has finished. | Hooper et al., [2605.13360](https://arxiv.org/abs/2605.13360) | Only for read-only lookups. |
| The decisive moment of a voice agent is when it commits to something in the world. | Xu et al., [2611.29465](https://arxiv.org/abs/2611.29465) | Supports the idea this project started from. |
| One error rate for a whole tool call hides bad rates in the few fields that do harm, such as a recipient or an amount. | Rahman et al., [2607.24343](https://arxiv.org/abs/2607.24343) | Separate targets for order number and amount. |
| If the model is wrong too often to begin with, no confidence score can meet the target without declining more than allowed. | Kotte, [2606.29054](https://arxiv.org/abs/2606.29054) | Measure the plain error rate first. If it is far above the target, improve the model before tuning thresholds. |
| Hosted speech models answer at almost every pause. | Bastani et al., [2610.12802](https://arxiv.org/abs/2610.12802) | Turn-taking stays in our own code. |
| Ten full-duplex speech models claimed things nobody said or that no sound supported in 73% of the English acoustic tests. | Zhang et al., HalluFDB, [2612.08536](https://arxiv.org/abs/2612.08536) | No speech-to-speech model near money yet. |
| An open 11B speech model picks the right tool with 82.5% F1; its authors say arguments and full execution still need work. | Balam et al., [2609.21967](https://arxiv.org/abs/2609.21967) | Worth testing again in late 2027. |

The threshold method is from Angelopoulos et al., [2208.02814](https://arxiv.org/abs/2208.02814).

## Voices

### Own test, two CPU cores

Six support sentences per voice, three voices per engine. Each clip was transcribed back with faster-whisper small, and the
words were compared. Lower is better in both columns.

| Engine | Time to make 1 s of speech | Words misheard | Licence |
|---|---|---|---|
| Kokoro 82M | 0.41 s | 1.3% (Heart), 1.3% (Michael), 6.3% (Emma) | Apache 2.0 |
| Supertonic 3, 8 steps | 0.29 s | 8 to 11% | OpenRAIL |
| Supertonic 3, 4 steps | 0.17 s | 7 to 9% | OpenRAIL |

### Own test: order numbers, where a mistake costs most

Three order numbers, written six ways, in two sentences, spoken by both engines: 72 clips transcribed back.

| Written as | Kokoro | Supertonic (4 steps) |
|---|---|---|
| `A, 8, 1` | 6 of 6 | 5 of 6 |
| `A-8-1` | 6 of 6 | 4 of 6 |
| `A, 81` | 6 of 6 | 2 of 6 |
| `A81` | 5 of 6, misheard as "881" | 3 of 6 |
| `A as in Alpha, 8 1` | 5 of 6 | 4 of 6 |
| `A 81` | 4 of 6, misheard as "order 81" | 3 of 6 |

`speakable.py` therefore spells order numbers with commas. The numbers are small, and a recogniser is not a person, so
confirm the choice with five listeners before launch.

**Recommendation: Kokoro "Heart".** It was clearest in both tests, its licence is free of conditions, and it runs without a
graphics card. You can hear it, Michael and Emma in the console.

| If you need… | Use instead | Mind |
|---|---|---|
| the shortest delay on a small CPU | Supertonic 3, 4 steps | clarity of numbers; Hindi is included |
| more expression, with a GPU | Chatterbox Turbo (MIT) or Qwen3-TTS 0.6B (Apache 2.0) | not measured here |
| Hindi and other Indian languages | svara-tts v1 (Apache 2.0), Indic Parler-TTS (Apache 2.0, access on request), Kokoro's four Hindi voices (graded C by their author) | test with native speakers |
| a CPU voice that streams its first sound in about 200 ms | Pocket TTS (CC BY 4.0) | vendor's figure; the download was rate-limited, so it was not measured |
| a commercial product | not Voxtral TTS or Fish Audio S2 | their licences restrict commercial use |

`edge-tts`, used today, is an unofficial client for a Microsoft cloud service. Keep it only for demos: it has no agreement
behind it and can stop working any day. Do not clone a real person's voice without their written consent.

## Hearing

| Role | Choice | Why | Alternative |
|---|---|---|---|
| Voice detection | Silero VAD | Small, standard, replaces the energy rule that hears a fan as speech | the detector of your phone provider |
| End of turn | Smart Turn v3 (BSD, 8 MB, 23 languages) with the timing rule on top | *Own test:* 58 ms on one core. It recognised 51 of 54 finished clips, but only 30 of 54 that were cut in the middle, which is why it never decides alone. | LiveKit turn detector (own licence) |
| Recognition now | faster-whisper small, int8 | Already in the project | Moonshine streaming (MIT, English, made for CPUs) |
| Recognition with a GPU | Nemotron 3.5 ASR streaming 0.6B (40 locales with Hindi) | Streams, so text is ready at the end of the turn | Qwen3-ASR (Apache 2.0), Voxtral Mini Realtime (Apache 2.0) |
| Indian languages | IndicConformer 600M (MIT) | Trained for them | Nemotron above |

The Smart Turn test used cuts at 55% of synthetic clips. Some of those cuts may sound finished, so treat it as a warning and
not as a score.

## The language model: where does it run?

This is the first decision, because your laptop (two cores, no GPU) decides it.

| Option | Delay | Cost | Privacy | Verdict |
|---|---|---|---|---|
| **A. Hosted open model, streaming** | your own benchmark: 1.4 s median for the *whole* answer without streaming; the first word comes earlier | about a cent per call or less (30,000 tokens in, 1,000 out, at the prices below) | text leaves your machine; needs a data agreement | **Recommended to start** |
| B. Rented GPU with vLLM and an 8–30B model | similar or better, and steady | 24 GB cards are listed at about 0.27 to 0.89 dollars an hour, so 200 to 650 a month if always on, also when idle | on a server only you use, still in someone's data centre | When privacy demands it. On cost alone only from roughly a thousand calls a day, and later with the cheapest hosted models |
| C. Local 1B model on the laptop | 6.7 s median | none | best | Only for development without a network |

On OpenRouter's public list in late December 2026, suitable open models cost between 0.02 and 0.21 dollars per million input
tokens and 0.12 to 0.60 per million output tokens (for example Qwen 4 35B-A3B, DeepSeek V4.1 Flash, Mistral 5 Flash).
None of them was called for this work. Choose with the tool-calling test in phase 2 and not from a leaderboard.

Keep two providers in `FallbackChain`. Because the gate and the ledger carry the safety, the model can be changed in a day.

## Transport

| | Pipecat 1.x | LiveKit Agents 1.5 |
|---|---|---|
| Model | pipeline of frames | rooms with participants |
| Licence | BSD 2-clause | Apache 2.0 |
| Strong at | control over each step; phone providers | many calls, WebRTC, browser clients |
| Fits our five parts | as processors in the pipeline | its own session logic must be switched off in places |

**Recommendation: start with a plain FastAPI WebSocket** (already in the project) in phase 2, and move to Pipecat when you
add phone calls. `protocol.py` stays the same in both cases, so the console does not change.

## Rules and standards

- **MCP 2026-07-28** is stateless: no initialise step, no session header. [Changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog.md)
- **EU AI Act, Article 50**: people must be told that they are talking to an AI. In force since 2 August 2026 and not delayed by the later amendments. [Gibson Dunn](https://www.gibsondunn.com/eu-ai-act-omnibus-agreement-postponed-high-risk-deadlines-and-other-key-changes/), [Jones Walker](https://www.joneswalker.com/en/insights/blogs/ai-law-blog/yes-august-2-still-matters-the-eu-approved-a-high-risk-ai-delay-but-most-trans.html)
- **India, DPDP Rules** (November 2025) phase in over eighteen months. [Press Information Bureau](https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/nov/doc20251117695301.pdf)
- Automated calls in India are also subject to TRAI rules, which were amended in September 2026. That was seen in secondary sources only; check it before calling anyone.

## How to choose again in six months

1. Write down the job in one sentence and the one number that decides.
2. List at most five candidates whose licence allows your use. Read the licence file and not the announcement.
3. Run your own twenty sentences or calls, on your own machine.
4. Look first at the worst case for the customer: numbers, names, negations.
5. Change only one part at a time, and keep the old one in the fallback chain for a month.
6. Write the result here with the date, including what lost and why.
