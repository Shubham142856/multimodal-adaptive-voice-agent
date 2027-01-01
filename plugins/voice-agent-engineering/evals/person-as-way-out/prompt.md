---
max_turns: 10
allowed_tools: [Read, Glob, Grep, Skill]
---

Our voice agent for a dental practice has a transfer_to_human tool. It calls the tool whenever it does not know something: a caller asks "Do you do root canals?" and hears "I've told a colleague", although nobody asked for a person. The prompt already says: only call it when the caller wants a person. What exactly do I change?
