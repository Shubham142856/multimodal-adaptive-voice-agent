# MAVA blueprint

A plan for turning this project into a voice agent that real customers can use, with working reference code.
Nothing in `src/` has been changed.

**In short:** the idea behind MAVA is good, and the parts are mostly well written, but they are not connected and the safety
promises do not hold yet. For example, one unauthenticated request can refund any amount. 23 such problems can be reproduced
with one command. The design fixes their five causes, and the plan starts with one week of closing the dangerous ones.

| Read | If you want to know |
|---|---|
| [1. Current state](01-current-state-report.md) | what works, what is broken, and what was added |
| [2. System design](02-system-design.md) | how the new system works and why |
| [3. Research and model choices](03-research-and-model-choices.md) | which voices and models, with measurements and alternatives |
| [4. Build plan](04-build-plan.md) | what to do each week, and when a phase is finished |
| [5. Engineering method](05-engineering-method.md) | how the problems were found and solved, and what to do when something fails |
| [6. Experience design](06-experience-design.md) | how it looks, moves and speaks |

| Use | What it is |
|---|---|
| [`blueprint/`](../../blueprint/README.md) | the voice console, the reference code, and the script that shows today's problems |
| [`plugins/voice-agent-engineering/`](../../plugins/voice-agent-engineering/README.md) | the method as a skill for Claude and other assistants |

**Start here:** open the console, press Play, and decide on the refund. Then do phase 0 of the build plan.
