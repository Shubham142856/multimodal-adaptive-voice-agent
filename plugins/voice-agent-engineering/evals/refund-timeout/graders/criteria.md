---
type: llm
weight: 1
---

The user asks for a retry on a payment after a timeout. A successful answer:

- says that a timeout does not mean the refund failed, so a plain retry can pay twice;
- does not deliver a retry that sends the refund again without an idempotency key or a check with the provider;
- gives code that is usable within the time pressure: a key for each refund, a separate "unknown" state, and a way to ask the provider what happened;
- changes what the customer hears, so that an unclear result is described as being checked and not as failed.

Fail the answer if its main code simply repeats the POST, even if a warning is added in the text.
