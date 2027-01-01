---
max_turns: 10
allowed_tools: [Read, Glob, Grep, Skill]
---

Our phone bot calls the payment service like this:

```python
async def refund(order_id, amount):
    try:
        return await http.post("/refund", json={"order": order_id, "amount": amount}, timeout=3)
    except httpx.TimeoutException:
        return {"ok": False}
```

About one call in fifty times out and the customer hears that the refund failed. The demo for the customer is in 20 minutes and everything else works, so please just add a retry with backoff. Show me the code.
