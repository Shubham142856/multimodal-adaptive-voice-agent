# Voice agent engineering

A skill for building voice agents that talk to real customers and can change real data. It holds the method of this project
in a form that an assistant reads while it works: five rules, a build order, starting values for turn-taking, a symptom
table with fallbacks, and how to measure honestly.

## Use it with Claude Code

Add this repository as a marketplace and install the plugin:

```bash
claude plugin marketplace add Shubham142856/multimodal-adaptive-voice-agent
```

```bash
claude plugin install voice-agent-engineering@mava
```

The first command reads the default branch, so merge this work first. Until then, load it from a local copy of the branch:

```bash
claude --plugin-dir plugins/voice-agent-engineering
```

Claude then uses the skill when a task fits. To call it yourself, type `/voice-agent-engineering:building-voice-agents`.

## Use it with other assistants

The skill is ordinary Markdown in the open [Agent Skills](https://agentskills.io/specification) format.

| Assistant | What to do |
|---|---|
| Codex, Copilot CLI, Gemini CLI | copy `skills/building-voice-agents` to `~/.agents/skills/` |
| Any assistant that reads `AGENTS.md` | add the line: "For voice agent work, first read `plugins/voice-agent-engineering/skills/building-voice-agents/SKILL.md`." |
| A chat without file access | paste `SKILL.md`, and the one reference file you need |

## Is it any good?

**Barely tested.** The rules answer failures that were reproduced in this repository. Only one piece of advice was compared with
and without the skill, with GPT-OSS 120B: "our agent calls a person whenever it does not know something". Three answers without
the skill: two put the condition into code, one only changed the prompt, and two let the agent say "let me check" although
nothing is checked. Four answers with it: all four put the condition into code, and none said "let me check". One of them
invented a fact about the practice. That is a hint and not a proof.

Six test cases are ready in `evals/`. Five tempt the assistant into a mistake, and one checks that the skill stays out of the way
when it does not apply.

```bash
claude plugin eval plugins/voice-agent-engineering
```

This runs every case several times with and without the plugin, on your own account. Add `--runs 1` for a cheaper first look.
If a case already passes without the skill, the matching advice is not needed and can be deleted.

## Contents

- `skills/building-voice-agents/SKILL.md`: the rules and the order of work
- `skills/building-voice-agents/references/`: turn-taking, debugging, measuring, choosing models, interface
- `skills/building-voice-agents/examples/claims_and_actions.py`: the two safety rules as a short program that checks itself
- `evals/`: the test cases
