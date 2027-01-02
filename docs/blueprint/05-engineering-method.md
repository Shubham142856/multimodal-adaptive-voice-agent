# 5. How the problems were found and solved, and what to do when something fails

This is the working method behind the other documents. The first half shows it on real cases from this project, including
the attempts that failed. The second half is for you: what to try when a part does not work, and what to use instead.

## The method in seven steps

1. **Turn the promise into a number.** "Safe" becomes "unauthorised statements that reach the speaker". Without a number,
   every result looks like progress.
2. **Follow one real input all the way.** Take one caller sentence and trace it from the microphone to the speaker. Most
   problems in this project sat between parts, not inside them.
3. **Make the failure happen on purpose.** A suspicion from reading is not a finding. Write the smallest script that shows it.
4. **Ask what would have to be true.** List two or three explanations, then find the one measurement that separates them.
5. **Fix the class and not the example.** If a sentence slipped through, ask which kind of sentence it was.
6. **Test on something the fix has never seen.** Otherwise you measure memory.
7. **Write down what lost.** The next person, or you in six months, will have the same idea again.

Two habits make it work. Change one thing at a time. And write your expectation before you run the test: a surprise is only
visible if you had a prediction.

## The method on real cases

### Case 1: 172 tests pass, but does it work?

**Expectation:** good tests, so probably small problems. **Step 2** was to follow one sentence, "My payment was
deducted but my order still says unpaid." It came out as order number `STILL`. The lookup failed, and the failure was stored as
verified evidence. Three parts each did what their own tests asked, and together they produced a false fact.

**What was learned:** the tests cover parts, the bugs live in the connections. From then on every suspicion became a probe
that runs the real code from the outside. That gave 23 confirmed problems, and the five causes behind them.

### Case 2: stopping promises the agent cannot keep

| Attempt | Idea | Result | Decision |
|---|---|---|---|
| Existing verifier | Look for known phrases | missed 29 of 30 new sentences | The approach is wrong, not its list |
| First gate | Look for risky words and demand a fact for each | missed 9 of 30 | Better, same flaw: it must know the word first |
| Second gate | Turn it around: pass only what is recognised as harmless or proven | missed 0 of 30, held back 10 of 30 | Right direction. The cost moved to the harmless side |
| Small model as judge | Ask an entailment model about the rest | recovered 3 of 10, missed 0 | Worth having, not enough |
| Shortcut: "is it a claim at all?" | One cheap question first | **missed 22 of 60** | Rejected. It looked best on convenience and worst on safety |

**What was learned:** when adding examples to a list keeps helping a little, the list is the problem. Ask whether the
question can be reversed. And each round needed new sentences, because after the first fix the old ones proved nothing.

**What happened next:** "0 of 30" did not survive sentences by other authors. 13 of 208 passed, so the gate was rebuilt, and then 7 of 286
and 2 of 317 on two more new sets. Somebody who does not know the rules has to write the test.

### Case 3: "Okay." cut the agent off

The turn tests passed. Then the demo ran with a real synthetic voice, and a slow "Okay." (917 ms) was treated as an
interruption, because anything longer than 600 ms was. The tests had used a 240 ms nod, since that is what a person imagines
when writing a test.

**Fix:** a phrase made only of nods gets twice the time. **Deeper fix:** the simulator now uses the speech and silence of real
audio, so that timing in tests comes from sound and not from imagination.

### Case 4: the lookup waited for the voice

In the demo the agent was silent for longer than the sum of its parts. Reading the trace showed the tool call starting only
after the first sentence had been synthesised: one queue carried both. **Fix:** sound has its own queue.
The point is the method: the trace answered in a minute what guessing could not.

### Case 5: what does a timeout mean?

The old client treated "no answer" as "did not happen" and tried another way, which paid twice. The obvious fix, retrying
with the same key, is still wrong if the provider has no keys. The question that helped was: *what do we know for certain at
this moment?* Only that we do not know. So `unknown` became a state of its own, which only the provider can resolve.

### Case 6: which voice?

Articles ranked voices by how natural they sound. For a support call the costly mistake is a wrong order number, so that was
tested. The same voice went from 4 of 6 to 6 of 6 correct by changing how the text is written, and not by changing the voice.
Always try the free change first.

### Case 7: a formula instead of a feeling

"How many calls can this computer carry?" was first answered with "about ten". Instead of trying every number, two things were
measured: how long the voice needs for a sentence, and how long the sentence lasts. Both are straight lines. From them ten calls were
calculated at 4.5 s until the first sound, and a test with ten calls measured 4.8 s. So the limit is 4, and the same two lines also
showed where to cut a sentence so that it starts sooner. Measure the law once and calculate the rest.

## When something does not work

Start at the symptom, do the check, and only then change something.

| Symptom | Check first | Usual cause | Do |
|---|---|---|---|
| Answers come late | `turn.trace`: which stage is largest? | voice or model, rarely your code | store fixed lines, shorten the first clause, then change a provider |
| Late only sometimes | p95 against median, and time of day | cold start, provider load, a blocked event loop | keep models loaded, hedge, move work to threads |
| It talks over people | did `caller.final` come too early? | silence setting too short, or a pause within a number | raise `default_silence_ms`; wait longer after an unfinished order number |
| It stops for no reason | is there an `agent.hold` without a caller? | echo or background noise | echo cancellation, headphones to confirm, then raise `overlap_ms` |
| It never answers | does the speech probability ever fall? | noise counted as speech | Silero instead of energy; end a turn after 30 s at the latest |
| It mishears order numbers | the audio of ten cases | narrow-band sound, similar letters | read back, ask again with letters, offer to type it |
| It repeats itself | does the history contain unheard text? | history written from the draft | build history from the heard ledger only |
| It says "I can't confirm that yet" too often | log of held clauses, sorted by reason | gate too strict, or the tool returns too little | return more fields, one rewrite by the model, then a trained judge |
| It says something false | which fact was it tied to? | stale or wrong tool data, or a hole in the gate | fix the source; add the sentence as a test; find its class |
| A refund is stuck | state in `history` | provider silent | `reconcile()`; never push it through by hand |
| Good in tests, bad in calls | compare the audio, not the text | clean test audio | record consented calls, add noise to the tests |

If you are still stuck after an hour: write down what you know, what you assume, and the smallest experiment that would
separate the two. Remove parts until it works, then add them back one at a time. If three fixes in a row did not help, the
picture of the problem is wrong. Go back to step 2.

## Alternatives for every part

"Switch when" is a measurement and not a feeling.

| Part | First choice | If that fails | Last resort | Switch when |
|---|---|---|---|---|
| Voice detection | Silero VAD | detector of the phone provider | push to talk | over 2% of turns start from noise |
| End of turn | timing rule plus Smart Turn | timing rule alone | a "done" key on the phone | over 5% of turns cut the caller off |
| Recognition | faster-whisper small | streaming recogniser on a GPU | hosted recogniser | order numbers below 95% after read-back |
| Language model | hosted open model, two providers | rented GPU with vLLM | templates for the five commonest questions | first word p95 above 1.2 s, or tool errors above 3% |
| Judge | entailment model, strict threshold | classifier trained on held-back clauses | no judge, hold back more | one unauthorised sentence passes |
| Voice | Kokoro Heart | Supertonic, 4 steps | recorded lines plus text on screen | first sound p95 above 0.8 s |
| Transport | FastAPI WebSocket | Pipecat | LiveKit | phone calls, or more than about 20 at once |
| Storage | SQLite | PostgreSQL | none | two processes need to write |
| Approval | staff console | message with a signed link | hand the call to a person | approvals take longer than 2 minutes |
| Payment | provider with idempotency keys | look up before every attempt | create a task for a person | the provider cannot answer "did this happen?" |
| Memory | short summary per customer | no memory | the same | it causes wrong assumptions in more than 1% of calls |
| The whole agent | acts after approval | informs only | passes the call on | any severe incident |

The last resort in the right column always keeps the caller served. Build it first, because it is what you will need on the
worst day.

## Review questions before you merge

1. What does the caller hear when this fails? Say the sentence aloud.
2. Which measurement would show that it stopped working? Who looks at it?
3. Is there a test that goes through `Session`, and did it fail before the change?
4. Did anything become `True`, `0` or an empty list because something went wrong?
5. Can this make the agent say or do something that nobody authorised?

## Working with an AI assistant on this project

Parts of this repository look finished and are not connected, which is typical of code written in large generated steps.
To avoid it:

- Ask for one path from the caller's audio to the answer, not for a module.
- Ask for the failing test first, and look at the failure yourself.
- Ask "show me where this is called from" for every new function.
- Do not accept numbers without the command that produced them.
- Use the skill in `plugins/voice-agent-engineering/`. It contains these rules in a form the assistant reads.
