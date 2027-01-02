# Mava, a voice assistant for customer support

[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Customers talk to it in the browser or call it on the phone, in English, Hindi or Hinglish. It looks up their order, answers, asks a colleague to approve a refund, and pays it back
once. You choose its voice and its job in the studio, and you can listen to a call, whisper a hint, or take it over.

![The studio: a call while it happens](docs/blueprint/images/studio-call.jpg)

Two rules decide how it is built:

- **It says only what it can prove.** Every sentence is compared with the facts from your shop before it is spoken. What no
  fact supports is not said.
- **It never pays on its own.** A person approves each refund, and it is paid once, even if a connection breaks.

Both are plain code around the language model, so you can change the model without losing them.

## Start

You need Python 3.12 or later, and about 1 GB for the models that run on your computer.

```bash
git clone https://github.com/Shubham142856/multimodal-adaptive-voice-agent.git
cd multimodal-adaptive-voice-agent
```

```bash
python -m venv venv
```

On Linux and macOS, `source venv/bin/activate`. On Windows, `.\venv\Scripts\activate`. Then:

```bash
pip install -r requirements-live.txt
```

```bash
python -m src.live.fetch
```

Copy `.env.example` to `.env` and write your `GROQ_API_KEY` and `OPENROUTER_API_KEY` into it. Both have free plans.
The default voice, Inworld, also needs a little credit at OpenRouter. Without it the next voice speaks, and the studio tells you.

```bash
python -m src.live
```

It prints two addresses: the studio for you, and the call page for your customers. Both share one design. The studio has four parts:
assistants, live calls, recordings, and analytics. A call that went wrong can be kept as a test with one button. Before the first call, Analytics can show itself with example numbers, and says so.

**Without any account** it runs on your computer alone. Install [Ollama](https://ollama.com/) and load a small model. Answers
then take several seconds on a laptop.

```bash
ollama pull llama3.2:1b
```

## What works, and what does not yet

Everything above works and is tested here. It has not met real customers yet: no real shop, no real phone number, and no Hindi speakers
have tried it. [Where we are](docs/blueprint/07-status.md) has the measurements and what is open.
[Maths and physics](docs/blueprint/08-maths-and-physics.md) explains how it copes with bad lines, pauses and busy hours.

| To use it with | Do this |
|---|---|
| your own orders | Put `customers.csv` and `orders.csv` in a folder, or connect your shop's service. [`examples/shop/`](examples/shop/) has both. Set `LIVE_SHOP`. |
| your customers | They prove who they are with a code sent to the address on file, or with a signed link from your shop. |
| a phone number | Get one from Twilio, set `LIVE_PHONE_TOKEN` and `LIVE_PHONE_URL`, and enter `/phone/call?to=mava` of that address there. |
| a server | `deploy/compose.yaml` starts it with https. The steps are at the top of that file. |

Before real customers use it, have a lawyer check recording and calling rules in your country. Calls are recorded for the studio. `LIVE_KEEP_CALLS=0` turns that off.
For Analytics, times and counts of each call are kept for 400 days, without names, words or sound. `LIVE_KEEP_NUMBERS=0` turns that off.

## How it works

```text
caller's voice ─► speech detector ─► whose turn is it? ─► speech to text ─► language model ◄─► order lookup
                                          ▲                                       │                  │
                                          │                                       ▼                  ▼
caller's speaker ◄──────── voice ◄── is this sentence proven? ◄───────────────────┴─────────── facts, with a source
                                                                                                     ▲
                                         colleague approves ─► record of actions ─► payment ─────────┘
```

| Folder | What is in it |
|---|---|
| [`src/control/`](src/control/) | the rules: turns, what may be said, what may be done. No model inside. |
| [`src/live/`](src/live/) | the engine: speech detector, recognisers, models, voices, shop connection, phone, web server |
| [`src/quality/`](src/quality/) | the test centre: simulated callers, and old mistakes played again |
| [`src/maths/`](src/maths/) | order numbers over bad lines, pauses, queues, and what a test proves |
| [`src/live/web/`](src/live/web/) | the call page and the studio, with Analytics |
| [`docs/blueprint/`](docs/blueprint/README.md) | design, research, plan, method and status |
| [`plugins/voice-agent-engineering/`](plugins/voice-agent-engineering/README.md) | what this project taught, as a skill for Claude and other assistants |
| `src/api/` and the rest of `src/` | the older server, see below |

| Job | Default | If it fails |
|---|---|---|
| Hearing | Parakeet v3 on your computer, or Whisper large v3 turbo on Groq | the other one |
| Thinking | GPT-OSS 20B on Groq, and GPT-OSS 120B for hard questions | Qwen 3.8, DeepSeek V4.1 Flash, and others |
| Speaking | Inworld TTS 2 on OpenRouter | Kokoro, on OpenRouter or on your computer |
| End of a turn | Silero and Smart Turn on your computer | a fixed pause |

A part that you choose to run on your computer is never replaced by a hosted one.

## Tests

```bash
pip install pytest pytest-asyncio
```

```bash
pytest tests/live tests/control tests/maths tests/quality
```

They need no keys, no microphone and no models, and run on GitHub after every change.

```bash
python -m src.quality
```

plays the calls that once went wrong again. With `--callers all`, simulated customers call the real models, which uses your free limits.

## The older server

`src/api/` is the first version of this project: a text and upload API with memory search, an uncertainty score and a
Streamlit page. Its refund and approval paths are closed to strangers now, but 17 known problems remain, so keep it on your own
computer. `python blueprint/audit/probes.py` lists them. Its design is in [audio.architecture.md](audio.architecture.md).

```bash
pip install -r requirements.txt
```

```bash
python -m src.api.server
```

```bash
streamlit run streamlit_app.py
```

## Credits

The studio's interface is "Blue Moon Voice" by Blue Moon Labs. Its light figures are drawn from
[MakeHuman](http://www.makehumancommunity.org/) models (CC0). The typeface is Anek (SIL Open Font License, in
[`LICENSE-anek.txt`](src/live/web/studio/fonts/LICENSE-anek.txt)).

MIT License, see [LICENSE](LICENSE).
