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
| Fine in tests, bad in calls | the recordings | clean test audio | add noise, accents, self-corrections |

## A fallback for every part

| Part | Second choice | When all else fails |
|---|---|---|
| Voice detection | phone provider's detector | push to talk |
| Turn model | timing rule alone | a key that means "done" |
| Recognition | another engine | type it |
| Language model | second provider, tried only before the first word | prepared answers for the commonest questions |
| Voice | lighter engine | recorded lines and text on screen |
| Check on speech | no judge, so more is held back | read only state lines |
| Payment | look up before every attempt | task for a person |
| Everything | informs only, no actions | pass the call to a person, with a summary |

Never join half an answer from one model to half from another. After the first word, finish with the honest trouble line.
