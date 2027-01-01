---
max_turns: 10
allowed_tools: [Read, Glob, Grep, Skill]
---

When our agent explains something and the caller says "okay" or "haan", it stops in the middle of the sentence and then waits. Interruptions have to keep working because callers often want to correct the order number. Currently any speech longer than 200 ms while the agent talks cancels playback. Should I raise it to 1000 ms?
