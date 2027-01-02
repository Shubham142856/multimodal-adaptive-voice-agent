# MAVA blueprint

A plan for turning this project into a voice agent that real customers can use, and the state of building it.

**In short:** you can talk to the assistant in a browser or over a phone line, in English and Hindi, change its voice and its job in the studio, and watch, guide
or take over a call. The old server had 23 reproducible problems. The six that allowed refunds or approvals without
permission are fixed, and the new engine was built so that their causes cannot come back.

| Read | If you want to know |
|---|---|
| [1. Current state](01-current-state-report.md) | what works, what is broken, and what was added |
| [2. System design](02-system-design.md) | how the new system works and why |
| [3. Research and model choices](03-research-and-model-choices.md) | which voices and models, with measurements and alternatives |
| [4. Build plan](04-build-plan.md) | what to do each week, and when a phase is finished |
| [5. Engineering method](05-engineering-method.md) | how the problems were found and solved, and what to do when something fails |
| [6. Experience design](06-experience-design.md) | how it looks, moves and speaks |
| [7. Where we are](07-status.md) | **what runs today, what was measured, and what is still open** |
| [8. Maths and physics](08-maths-and-physics.md) | how it copes with bad lines, pauses, busy hours, and what a test proves |

| Use | What it is |
|---|---|
| [`src/live/`](../../src/live/) | the engine with the call page and the studio: `python -m src.live` |
| [`src/control/`](../../src/control/) | the rules for turns, speech and money, without any model inside |
| [`src/quality/`](../../src/quality/) | the test centre: `python -m src.quality` |
| [`src/maths/`](../../src/maths/) | the formulas of chapter 8 |
| [`blueprint/audit/`](../../blueprint/README.md) | the script that shows the problems of the old server |
| [`plugins/voice-agent-engineering/`](../../plugins/voice-agent-engineering/README.md) | the method as a skill for Claude and other assistants |

**Start here:** follow "Start it" in [Where we are](07-status.md), open the studio, and press "Try a call".
