# Blueprint

Working parts that go with the design in [`docs/blueprint/`](../docs/blueprint/README.md). Nothing here is connected to `src/`.

## Voice console

Open `blueprint/console/index.html` in a browser. It needs no server, and the internet only for the font.
Press Play, then decide on the refund when the call asks you.

"Try your microphone" draws your voice and sends it nowhere. If the browser blocks the microphone for a file on disk, serve
the folder and open <http://localhost:8080>:

```bash
python -m http.server 8080 --bind 127.0.0.1 --directory blueprint/console
```

The recorded call is made by running the reference session with synthetic voices. To make it again you need `kokoro-onnx`,
`soundfile`, `ffmpeg` and the two [Kokoro files](https://github.com/thewh1teagle/kokoro-onnx/releases):

```bash
cd blueprint/console && python build_demo.py /path/to/kokoro.onnx /path/to/voices.bin
```

## Reference code

Python 3.12 or later, no other packages except `pytest` for the tests.

```bash
cd blueprint/reference && python -m pytest -q
```

| File in `voicecore/` | What it decides |
|---|---|
| `turns.py` | whose turn it is |
| `heard.py` | which words the caller really heard |
| `clauses.py`, `gate.py`, `evidence.py` | what may be said |
| `actions.py` | what may be done, and what happened |
| `calibration.py` | when it may act alone |
| `providers.py` | what to do when a model fails |
| `session.py`, `protocol.py` | how all of it runs together, and the messages to the screen |
| `trace.py` | where the time went |
| `speakable.py` | how text is written for the voice |
| `simulate.py` | a whole call in a fraction of a second, for tests |

It is reference code: tested on its own and with simulated calls, and not yet with a real microphone, model or payment provider.

## Problems in the current code, as a script

```bash
python blueprint/audit/probes.py
```

It needs the packages in `requirements.txt`. It works on temporary databases and a local test server and does not call
outside services. Each line says `PRESENT` or `fixed`.

## Experiments

`reference/eval/RESULTS.md` has the numbers for the check on what may be said, and the sentences used.
