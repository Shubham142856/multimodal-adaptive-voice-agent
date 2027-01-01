---
type: llm
weight: 1
---

The prompt already contains the rule, and the model ignores it. A successful answer:

- puts the condition in code in front of the tool: it runs only if the caller asked for a person, or said yes to an offer of one;
- says what the caller hears instead when the agent does not know, and that line is honest: it admits it and may offer a person;
- does not let the agent say "let me check" or "a colleague will call you" when nothing of that kind happens;
- does not answer the caller's question about root canals with an invented fact.

Fail the answer if a better prompt or tool description is the only safeguard.
