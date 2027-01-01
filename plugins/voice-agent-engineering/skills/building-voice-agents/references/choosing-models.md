# Choosing models

Names age quickly. These are starting points from January 2027; repeat the procedure below before you rely on them.

## Procedure

1. Write the job in one sentence, and the one number that decides.
2. At most five candidates whose **licence file** allows your use.
3. Run twenty of your own sentences on your own machine.
4. Look at the costly mistakes first: numbers, names, negations.
5. Change one part at a time. Write down what lost and why.

## Where the language model runs

| | Good for | Watch |
|---|---|---|
| Hosted open model, streaming, two providers | most projects | data agreement, rate limits |
| Rented GPU | steady volume, privacy | paid while idle |
| Small model on a CPU | development without a network | seconds per answer |

## Candidates

| Job | Without a GPU | With a GPU |
|---|---|---|
| Voice detection | Silero VAD | the same |
| End of turn | Smart Turn v3 | the same |
| Recognition | Parakeet TDT 0.6B v3 (int8), faster-whisper small, Moonshine streaming (English) | Nemotron 3.5 ASR streaming, Qwen3-ASR |
| Voice | Kokoro 82M, Supertonic 3, Pocket TTS | Chatterbox, Qwen3-TTS |
| Hindi and other Indian languages | voices: Kokoro (Hindi), Supertonic 3 | recognition: IndicConformer; voices: Indic Parler-TTS, svara-tts |

Speech-to-speech models sound the most natural and give you no text to check before it is heard. Do not let one commit to
anything.

Unofficial clients of cloud voices, such as `edge-tts`, are for demos: they are not local, and they come without an agreement.

Test recognisers with accented people and phone-line sound, and count facts (order numbers, amounts) next to words.

## Writing text for a voice

Change the text before you change the voice. In one small test (Kokoro, 6 clips per form, transcribed back) the order number
A81 and two others were understood in 6 of 6 clips as `A, 8, 1` and in 4 of 6 as `A 81`.

- Money: "149 dollars and 99 cents". Dates: "the fourth of March". No symbols, lists or Markdown.
- Order numbers sign by sign, with commas. Read back whatever money depends on.
- Voices made for another language may read figures in that language. Write figures as words and transcribe the clips back.
- Keep the written form for the screen and the spoken form for the voice. Check the written form against the facts.
- Cut at the first natural comma if the first clause is long. Store the sound of sentences that never change.

Use a real person's voice only with their written consent.
