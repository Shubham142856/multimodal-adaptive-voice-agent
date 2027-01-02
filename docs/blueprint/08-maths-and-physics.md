# 8. Real problems of calls, and the maths and physics behind them

Most mistakes in a phone call are not mistakes of the language model. A line swallows half of the sound, a caller pauses to
think, ten people call at once. These problems are old, and other fields have solved them well. This page says for each one what
goes wrong, which method answers it, where it is in the code, what was measured, and what the result does not show.

| Problem in a real call | Method | In the code | Result |
|---|---|---|---|
| "A81" is written down as "E81" | noisy channel (Shannon) and Bayes | `src/maths/identify.py` | 138 of 144 order numbers right over a noisy phone line, 0 wrong ones used |
| It answers too early or too late | optimal stopping | `src/maths/waiting.py` | in simulation at least 10% cheaper than the best fixed pause |
| A fan, a street, a big room | acoustics, signal-to-noise ratio | `src/maths/sound.py` | test calls that are as bad as real ones |
| Callers wait because everybody is busy | queueing theory (Erlang) | `src/maths/queues.py` | colleagues for each hour, in Analytics |
| The voice starts late, or has gaps | a measured law of speed, and the best set of cuts | `src/live/voices.py` | first sound 0.5 to 1.1 s sooner, no gaps |
| "No mistakes in 30 tests" sounds safe and is not | exact limits (Clopper and Pearson) | `src/maths/bounds.py` | every test result states what it rules out |
| Is the new version better? | paired test (McNemar) | `src/maths/bounds.py` | two models against one: no difference proven |
| It sounds sure when it is not | expected cost | `identify.py`, `src/control/calibration.py` | it asks only when asking is cheaper |

## Which order did the caller mean?

On the phone, sound above 3.4 kHz is missing. The difference between "A", "eight", "H" and "J" is small, and the recogniser writes
down one of them. The usual answer is "I can't find order E81", which is wrong and annoying.

Shannon's way round: do not ask what was heard. Ask, for every order this caller really has, how likely the line would turn
it into what was heard, and how likely that order was before listening:

```text
P(order | heard)  is proportional to  P(heard | order) × P(order)
```

Letters that share a vowel are confused often, others hardly ever. "None of them" is always one of the candidates, so the
number of a stranger is not bent into an order that exists. Then costs decide. Asking costs one short question. Going on with the
wrong order costs 20 times as much. So it goes on above 95%, and otherwise asks: "Do you mean A81 or B81?"

**Measured** on a narrow phone line with a fan, a street and hiss, with computer voices and order numbers that were not used for
tuning: 138 of 144 were identified, although only 106 were written down exactly. Of the other six it asked about five. It never
used a wrong one, which rules out a rate above 2.1% (95%). `python -m src.quality.lines --noise street` repeats it.

**Not shown:** people with colds, children, strong accents. The table of similar letters is an assumption from phonetics.
Recordings of your own callers should replace it.

## When has the caller finished?

After a pause the caller has either finished, and every further moment is wasted, or is still thinking, and an answer now
talks over them. A fixed pause is wrong both times. Waiting for *t* milliseconds costs:

```text
P(finished) × t   +   P(not finished) × P(the pause is longer than t + lead) × C
```

*C* says how many milliseconds of waiting one interruption is worth, and *lead* is the time the answer needs until its first
sound. The best *t* has the lowest cost. Nothing else is tuned. How long people pause follows a lognormal distribution, and the system learns its two
numbers from calls.

**The trap:** the assistant answers after a while, so it never sees longer pauses. Who ignores that learns that pauses are
short, answers sooner, and sees even fewer. `Pauses.fit` corrects for the missing part, and 20 assumed observations keep
five short pauses from changing much.

**Not shown:** the saving comes from a simulation. Whether *C* fits your callers is for your callers to say.

## How fast can the voice start?

The local voice (Kokoro) makes a whole piece before it can be played. Measured on two processor threads:

```text
time to make a piece  =  210 ms  +  0.42 × length of its sound
length of its sound   =  336 ms  +  43 ms for each letter
```

With these two lines one can calculate where to cut a sentence: early, so that something is heard soon, and late enough that the next piece
is ready before the first one ends. The code tries the possible breaths and takes the best set. Amounts and order numbers are never cut.

The same law tells how many calls fit on a computer. Calculated for 4 processor cores and the local voice, and checked at ten
calls, where 4.5 s were calculated and 4.8 s measured:

| Calls at once | First sound, usual | First sound, slowest tenth |
|---|---|---|
| 1 | 1.0 s | 1.3 s |
| 2 | 1.0 s | 1.3 s |
| 3 | 1.1 s | 1.8 s |
| 4 | 1.1 s | 2.1 s |
| 6 | 1.6 s | 3.2 s |
| 10 | 4.5 s | 6.7 s |

So 2 to 3 calls are comfortable and 4 are the limit. More calls need more cores or a hosted voice. `LIVE_LINES` sets the limit, and
a caller beyond it hears that all are busy, which is better than a call in which every answer is late.

## How many colleagues?

Twelve callers an hour need a person for five minutes each. That is one hour of work for each hour. One colleague is still not
enough, because calls come at random: sometimes three at once, then none. Erlang solved this in 1917 for telephone exchanges.
For this example the answer is three colleagues, if 8 of 10 callers are to be helped within 20 seconds.

Large teams share the load better: five times as many calls need eight colleagues and not fifteen. Analytics shows the number for each hour
of a weekday, for your own calls or for 10 and 50 times as many, and how many lines are needed.

**Assumed:** calls come independently of each other, and nobody hangs up while waiting. Real callers give up, so real
queues are a little shorter.

## What does a test result prove?

"0 mistakes in 30" rules out only rates above 9.5%. The older documents of this project said "0 of 30", and the next 208
unseen sentences contained 13 mistakes. To show a rate below 1% it takes 299 tests without any mistake.

- Every result of the test centre comes with its exact limit.
- Two versions take the *same* tests, and only those count that one passed and the other failed.
- `Sequential` (Wald's test) allows looking after every test and stopping as soon as the evidence is enough. With an ordinary test, stopping
  when the result looks nice makes it worthless.

## Tried and not used

| Idea | Why not |
|---|---|
| A learned judge for unproven sentences (logistic regression on sentence embeddings) | Ranks well, and was most certain about "You have my word on that", which is a promise. |
| The stronger model for every sentence | It starts later and uses up the daily limits. It answers only hard questions, and even there no difference is proven yet: too few calls showed one. |
| Guessing emotions from the voice | Unreliable across cultures, and banned at work by the EU AI Act. What a caller says is enough. |
