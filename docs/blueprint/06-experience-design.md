# 6. Experience design: how it looks, moves and speaks

Start the engine with `python -m src.live` and keep the call page and the studio open next to this page.

There are two interfaces, for two people:

| | For | Shows | Look |
|---|---|---|---|
| Call page, `/` | the customer | the conversation as a tape, and the facts behind it | one strong colour, black and white |
| Studio, `/studio/` | the owner and colleagues | assistants, voices, live calls, refunds to decide, past calls | Blue Moon Voice: a figure of light on a dark ground |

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

Most voice interfaces show a glowing ball. It says "something is happening", and nothing else. The questions people really
have are: *did it hear me, is it my turn, and is what it says true?* So the interface is a **tape**: the conversation itself,
moving past a line that means "now".

| On the tape | Means |
|---|---|
| Black hills above the line | the caller's voice, from the real sound |
| White shapes below the line | the agent's voice |
| The dark vertical string | now; it swings with the sound of whoever speaks |
| Words to the right of the string | written by the agent and not said yet |
| A bracket over a gap | how long the caller waited, in seconds |
| A thread from a word to a value | the fact that proves this word |
| Struck-out text | what the model wrote and the gate stopped |
| The dark band turning into a question | a person is needed |

Nothing on it is decoration. If an event does not exist in `protocol.py`, it is not drawn.

![A refund waits for a decision in the studio](images/studio-call.jpg)

## Look

- **Colour:** one strong field (`#d83814`), black, white. Black is the caller and white is the agent, everywhere.
  Status never depends on colour alone.
- **Type:** Schibsted Grotesk in few sizes, heavy for what was said and for facts, regular for everything else.
- **Layout:** full width. Lists are separated by space and single lines, without boxes around them.
- **Avoid:** glowing balls, purple or cyan on black, glass panels, rows of cards with icons, invented statistics.
  These are what make a page look generated. `stitch_frontend.html`, the page of the older server, has several of them.

## Motion

Motion is allowed when it answers a question, and the whole page uses one small set of values.

| Name | Value | Used for |
|---|---|---|
| fast | 160 ms | pressing, hovering |
| base | 280 ms | controls changing into the approval question |
| slow | 380 ms | a fact arriving after a lookup |
| the tape | driven by the clock of the audio | everything that belongs to the call |

The tape is drawn from a single time value, so dragging the slider, pausing and playing always show the same picture, and
sound and image cannot drift apart. With "reduce motion" switched on, transitions are off and the string stays straight.
The tape still advances during playback, because it is the content.

## Screens

Live call, staff view and call review exist. Health does not.

1. **Live call** (phase 2): the tape with microphone frames instead of the recording. Controls: end call, mute, speak to a person.
2. **Staff view** (phase 1): a queue of proposals, oldest first. Each shows the exact amount, the order, the reason, and the
   last 20 seconds of tape. Buttons say what they do: "Pay back $149.99", "Decline". No dialog that asks "Are you sure?",
   because the screen already is that question.
3. **Call review** (phase 3): the tape with a mark wherever a clause was replaced, a nod was released, or the wait passed 2 s.
   Labelling happens here, with one key for each answer.
4. **Health** (phase 5): median and p95 wait, held-back rate, unknown payments. Four numbers, each with the number of turns behind it.

## States that are easy to forget

| State | Show | Say |
|---|---|---|
| No microphone permission | the reason and a text field | nothing |
| Connection lost | the tape stops, "Reconnecting" | a stored line: "I lost you for a moment." |
| Model down | "Trouble on our side" | "I'm having trouble on my side. I can put you through to a person." |
| Waiting for approval | the question in the staff view, "Waiting for a colleague" for the caller | "The refund is waiting for a colleague to approve it." |
| Payment unclear | "Checking with the bank" | "I'm checking whether the refund went through." |
| Nobody speaks for 8 s | the tape runs on | "Are you still there?", once, then close politely |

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

- The whole call exists as text on the same page, and live captions are the words on the tape.
- The tape has a text description; the status line is announced to screen readers.
- Everything works with the keyboard. Targets are at least 44 pixels high.
- White on the field has a contrast of 4.7 to 1, black on the field 4.0 to 1. So black text there is large and bold only,
  and captions stay white.
- People who cannot or do not want to speak can type. The same session handles both.

## What to test with five people

Let each of them play the call once without an explanation, then ask:

1. Who is above the line and who is below?
2. Why was one sentence struck out?
3. What did the agent wait for?
4. Which of the three voices would you trust with your order number?
5. Where did you get impatient?

If more than one person misses question 1 or 2, change the drawing and do not add an explanation.
