# Measuring without fooling yourself

## Wait time

Measure from the caller's last sound to the first sound **they** hear. Mark each stage with the same clock. A missing mark
gives a missing value. Quote the median and p95 with the number of turns. Below about 20 turns there is no p95 worth quoting,
because it is just the maximum.

A filler phrase does not shorten the wait for the answer. Report both.

## What it says

- Two error rates, always together: unauthorised statements spoken, and harmless ones held back. Either alone is easy to
  make perfect.
- New sentences for every round. Once you have fixed something after reading a sentence, that sentence is used up.
- Someone who does not know the rules writes the sentences.
- Give intervals. 0 wrong out of 30 still allows a true rate of up to 11%, and 0 of 300 up to about 1%.
- The grader must not be the component under test. If switching the check off changes how violations are counted, the
  comparison is void.

## What it does

Score the state of the database after the call, not the transcript. Count actions without a matching approval, and the same
idempotency key executed twice. Both must be 0.

## When to act alone

1. Log signals for each turn and label whether the outcome was right.
2. Fit a logistic model. Check on other turns that 0.8 means right about 80% of the time.
3. Choose the threshold from a target error rate. For a target of 5% you need at least 19 labelled turns, for 1% at least 99.
   With fewer, always ask.
4. Use separate targets for the fields that do harm (amount, recipient, order number), because an average hides them.
5. Repeat after every change of model.

## Report template

```
What was run:            (command)
Machine:
Model:                   (name) real / scripted
Turns or sentences:      n =
Seen during tuning:      yes / no
Result with interval:
Worst case:
Not measured:
```
