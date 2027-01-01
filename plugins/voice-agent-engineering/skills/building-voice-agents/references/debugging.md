# Debugging and fallbacks

Look first, change second, one change at a time. If three fixes in a row did not help, the picture of the problem is wrong:
trace one turn again from the audio.

| Symptom | Look at | Usual cause | Fix |
|---|---|---|---|
| Slow answers | largest stage of one trace | voice or model | store the sound of fixed lines, shorter first clause, then another provider |
| Slow sometimes | p95, time of day, first call after idle | cold start, blocked event loop | keep models loaded, move work to threads, hedge a second request |
| Talks over people | time of the final transcript | silence limit too short | raise the default limit, longer after unfinished numbers |
| Stops for no reason | holds without a caller | echo, noise | echo cancellation, then a higher overlap limit |
| Never answers | speech probability over time | noise counted as speech | trained detector, maximum turn length |
| Filler repeats | events per turn | "turn ended" fires on every silent frame | make it a transition, not a condition |
| Wrong order number | the audio itself | similar letters, narrow-band sound | read back, accept typing |
| Repeats or refers to things nobody heard | history | history holds the draft | build it from what was played |
| Too often "I can't confirm that" | reasons of held clauses | check too strict, tool returns too little | return more fields, let the model rewrite once, then train a judge |
| Said something false | which fact it was tied to | stale data, or a gap in the check | add the sentence as a test, then fix its class |
| Action twice | attempts per idempotency key | a retry or fallback on a write | unknown state, settle with the provider |
| Calls a person, or another tool, as a way out | the caller's words before each such call | the prompt is the only condition | the condition is code: run the tool only if the caller asked for a person, or said yes to the agent's own offer of one. Otherwise say "I can't answer that myself. Should a colleague help you?" Never "let me check" when nothing is checked |
| Says a sentence twice | clauses held back earlier in that turn | the second draft starts again from the top | skip what the caller has already heard in this turn |
| Voice changed after an outage and stays changed | the name under which fixed lines are stored | a stand-in's sound was saved as the chosen voice's | store only what the chosen voice made |
| Every sentence late while a provider refuses | attempts per sentence | the refusing provider is asked each time | leave it alone for minutes after a refusal, tell the owner who speaks instead and why |
| Amounts or dates in another language | every clip, transcribed back | the voice was made for another language | write figures as words for that voice |
| First sound late only for long sentences | first sound for a 5-word and a 15-word sentence | the service makes the whole sentence first | shorter first clause, cut at a comma or before "and" |
| Long waits only with synthetic test callers | the turn model's score on human recordings | the turn model is unsure about synthetic voices | measure waits with human recordings |
| Fine in tests, bad in calls | the recordings | clean test audio | add noise, accents, self-corrections |

## A fallback for every part

| Part | Second choice | When all else fails |
|---|---|---|
| Voice detection | phone provider's detector | push to talk |
| Turn model | timing rule alone | a key that means "done" |
| Recognition | another engine | type it |
| Language model | second provider, tried only before the first word | prepared answers for the commonest questions |
| Voice | another engine with the same character, never in the middle of a sentence | recorded lines and text on screen |
| Check on speech | no judge, so more is held back | read only state lines |
| Payment | look up before every attempt | task for a person |
| Everything | informs only, no actions | pass the call to a person, with a summary |

Never join half an answer from one model to half from another. After the first word, finish with the honest trouble line.
