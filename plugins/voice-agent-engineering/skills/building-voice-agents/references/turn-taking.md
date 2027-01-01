# Turn-taking

## Frames and detection

- Work on fixed frames (20 or 30 ms) with their own timestamps. Never use the wall clock inside the turn logic, so that tests
  can replay audio exactly.
- Use a trained detector such as Silero. Loudness alone hears a fan as speech and never ends the turn.
- Two thresholds: higher to start speech (0.5), lower to stay in it (0.35). One threshold cuts quiet syllables.
- Keep the 300 ms before speech was detected. Without it "no" becomes "o".
- End any turn after about 30 s, whatever the detector says.

## End of turn

Silence decides, and a model moves the limit. In one published evaluation (Voice-Light, arXiv 2609.20995) a learned model
alone found 12.5% of turn ends, at a false cut-off rate of 2.7%. A timing rule on a voice detector found 95.6%.

Wait longer after an unfinished number, a trailing "and" or "um", and whenever the agent has asked for an order number.

## Overlap is not one event

1. **Hold**: stop the sound, remember the place. Cheap and reversible, so do it early.
2. **Decide** with the words, as soon as the recogniser has them.
3. **Release** for nods, or if the sound ended and no words came.
   **Cancel** for anything else.

Real nods are slower than you imagine. A spoken "okay" can last 900 ms, so allow nods about twice the normal limit, and test
with real audio instead of typed durations.

## What was heard

The player in the browser or phone bridge reports how many milliseconds it has played. Cut the history at that point, on a
word boundary. If no report arrives, assume less was heard, not more.

## Echo

Use echo cancellation in the client. If the agent interrupts itself, confirm with headphones first: if the problem goes away
it is echo, and no threshold will fix it well.

## Drafting during a pause

- On a pause, start recognition, lookups and a draft in private.
- If the caller continues, drop the words and keep the lookups.
- Until the turn is final: no sound, no history entry, no action proposal.
- It saves the time between the pause and the end of the turn and nothing more. Expect little after clear endings.

## One queue for each kind of work

Speech synthesis must not block tool calls, and a model call must not block reading audio. If lookups start only after the
first sentence was synthesised, they share a queue.
