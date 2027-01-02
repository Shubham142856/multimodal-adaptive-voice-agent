# 6. Experience design: how it looks, moves and speaks

Start the engine with `python -m src.live` and keep the call page and the studio open next to this page.

There are two interfaces, for two people:

| | For | Shows | Look |
|---|---|---|---|
| Call page, `/` | the customer | the conversation in large words, and the facts behind it | the same as the studio |
| Studio, `/studio/` | the owner and colleagues | assistants, voices, live calls, refunds to decide, past calls, analytics | Blue Moon Voice: a figure of light on a dark ground |

## The studio

The studio uses the uploaded Blue Moon interface. Its figure of light looks like the glowing ball this page warns about, and
the difference is what moves it:

- The figure follows the loudness of the real voice, about 30 times a second. In silence it only turns slowly.
- Its shape comes from the measured pitch, pace and clarity of the chosen voice, so two voices never look the same.
- Hearing, understanding, checking and speaking light up when the engine reports them.
- Below it stand the words as they are heard, what was done, and every sentence that was held back. A past call also shows how
  long the caller usually waited.

When you extend it, keep that rule: **nothing claims to happen that the engine did not report.** If there is no event for an idea,
add the event first.

| Situation | What the studio does |
|---|---|
| a refund waits | asks at the bottom of every screen, with the order, and two buttons: "Pay back $149.99" and "Decline" |
| a voice refuses | says which one, why, and who speaks instead |
| no microphone | offers typing, in the same call |
| no 3D graphics, or reduced motion | a flat picture without animation, and everything else as usual |

## The call page: the idea

People on a call have three questions: *did it hear me, is it my turn, and is what it says true?* The page answers them in this order.

| On the page | Answers | Comes from |
|---|---|---|
| The caller and the assistant, with the sound travelling between them | who is talking | the loudness of both voices |
| Four steps: hears, understands, checks, speaks | what is happening now | events of the engine |
| "Your turn", "Listening", "Looking it up", "Speaking" | whose turn it is | the same events |
| The caller's words, large and in their colour | did it hear me? | the recogniser, while they speak |
| The answer, each word when it is heard | what does it say? | the clock of the audio |
| The facts of the order; one is underlined while it is spoken | is it true? | the lookup that proves the sentence |
| "Answered after 1.5 s" | how long did I wait? | the timing of that answer |

![The call page while it answers](images/call-page.jpg)

After the call, the same page plays it back, with both voices, the text, and the wait of each answer.

An earlier version showed the call as a tape on a red field. Two looks for one product were one too many, so its best parts moved
here and into the studio: large words, proven facts, and waits. The tape is in the history of the repository.

![A refund waits for a decision in the studio](images/studio-call.jpg)

## Analytics

![Analytics with example numbers](images/studio-analytics.jpg)

The first line is the result in words, for example "190 of 217 calls stayed with the assistants". The rest explains it.

| Question | Shown as |
|---|---|
| Is there more or less to do? | calls per day or week, those that needed a person on top. With up to nine calls a day, one dot is one call. |
| Do callers wait too long? | how many answers came after how long, with the goal as a line |
| What should be made faster? | the four parts of the wait, the longest one marked |
| When must a colleague be there? | the week, hour by hour |
| What does it do for callers? | lookups, refunds, interruptions, held-back sentences |
| Which assistant needs work? | one row for each |

Rules for more charts: one question each, the question's answer as a sentence above it, one scale, a table as well, and no number
without the count behind it. Invented numbers are marked on the screen itself. The two chart colours were measured for people with
colour blindness and for contrast, on the dark and on the light ground.

## Look

- **Colour:** night blue or pale blue as the ground. Orange is the caller and the assistant's own colour is the assistant, everywhere.
  Status never depends on colour alone.
- **Type:** Anek in few sizes, heavy for what was said and for facts, regular for everything else.
- **Layout:** full width. Lists are separated by space and single lines, without boxes around them.
- **Avoid:** glowing shapes that move without a reason, glass panels, rows of cards with icons, invented statistics.
  These are what make a page look generated. `stitch_frontend.html`, the page of the older server, has several of them.

## Motion

Motion is allowed when it answers a question, and the whole page uses one small set of values.

| Name | Value | Used for |
|---|---|---|
| fast | 160 ms | pressing, hovering |
| base | 280 ms | controls changing into the approval question |
| slow | 380 ms | a fact arriving after a lookup |
| a call | driven by the clock of the audio | words, steps, forms and waves |

A call is drawn from a single time value, so dragging the slider, pausing and playing always show the same picture, and
sound and image cannot drift apart. With "reduce motion" switched on, transitions are off and the forms stand still.
The words still advance during playback, because they are the content. Charts grow once, when Analytics is opened, and not again
when a filter changes.

## Screens

All four exist. Labelling in the call review does not.

1. **Live call** (phase 2): the words, the facts and the steps, from the microphone. Controls: end call, mute, speak to a person.
2. **Staff view** (phase 1): a queue of proposals, oldest first. Each shows the exact amount, the order, the reason, and the
   words of the call. Buttons say what they do: "Pay back $149.99", "Decline". No dialog that asks "Are you sure?",
   because the screen already is that question.
3. **Call review** (phase 3): the recording, to be extended by a mark wherever a clause was replaced, a nod was released, or the wait passed 2 s.
   Labelling happens here, with one key for each answer.
4. **Health** (phase 5): median and p95 wait, held-back rate, unknown payments. Four numbers, each with the number of turns behind it.

## States that are easy to forget

| State | Show | Say |
|---|---|---|
| No microphone permission | the reason and a text field | nothing |
| Connection lost | the picture stops, "Reconnecting" | a stored line: "I lost you for a moment." |
| Model down | "Trouble on our side" | "I'm having trouble on my side. I can put you through to a person." |
| Waiting for approval | the question in the staff view, "Waiting for a colleague" for the caller | "The refund is waiting for a colleague to approve it." |
| Payment unclear | "Checking with the bank" | "I'm checking whether the refund went through." |
| Nobody speaks for 8 s | "Your turn" stays | "Are you still there?", once, then close politely |

## How it speaks

- Say first what the caller wants to know, in one or two short sentences. Then stop.
- One question at a time. Numbers as people say them: "149 dollars and 99 cents", order numbers sign by
  sign (`speakable.py` does both).
- Read back anything that money depends on.
- Say what is happening and not how it feels: "I found order A81", not "I completely understand your frustration".
- Announce a wait only if it will be longer than about a second, and say what for: "Let me look up that order."
- Never claim to be a person. If asked, answer directly.
- When the caller is upset: shorter sentences, no cheerfulness, and the offer of a person early.

The voice stays the same when it refuses something. Say what is not possible, why in a few words, and what is possible.

## Accessibility

- The whole call exists as text on the same page, and live captions are the large words.
- The picture of the sound is a slider with a text description; the status line is announced to screen readers.
- Everything works with the keyboard. Targets are at least 44 pixels high.
- Every text colour has a contrast of at least 6.4 to 1 on the dark ground and 4.6 to 1 on the light one. Only the
  large words that are already over are dimmer.
- Charts can be read with the arrow keys, and as tables.
- People who cannot or do not want to speak can type. The same session handles both.

## What to test with five people

Let each of them play the call once without an explanation, then ask:

1. How did you know that it was your turn?
2. Why was one of the order's facts underlined?
3. What did the agent wait for?
4. Which voice would you trust with your order number?
5. Where did you get impatient?

If more than one person misses question 1 or 2, change the drawing and do not add an explanation.
