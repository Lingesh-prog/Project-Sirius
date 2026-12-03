# R1 acceptance and measurements

## Before and after

Measurements use the Ryzen 5 5500U host with 15.3 GiB usable RAM, Python 3.13,
repeated disposable fixtures, and monotonic clocks. Startup excludes imports
where the ASGI fixture is used. The Edge harness starts the loopback backend
before starting Edge and measures Python working set separately.

| Metric | v0.5.0 | R1 | Change and method |
|---|---:|---:|---|
| ASGI fixture startup | 120.4 ms | 160.4 ms | +33.2%, one run each |
| SQLite task read | 1.026 / 1.867 ms | 1.268 / 1.741 ms | Median +23.6%, p95 fell 6.7%, 35 reads each |
| ASGI local command | 3.579 / 4.162 ms | 4.035 / 4.865 ms | Median +12.7%, 25 runs each, still under 5 ms p95 |
| ASGI fake voice | 3.270 / 4.143 ms | 3.828 / 4.807 ms | Median +17.1%, fake capture and playback only |
| ASGI fake research | 2.001 / 2.522 ms | 2.437 / 3.126 ms | Median +21.8%, fake network only |
| Headless harness startup | 0.695 s | 0.707 s | Single end-to-end readiness checks |
| Python working set before Edge | 59.2 MiB | 59.7 MiB | Single observations |
| Idle CPU over 2 seconds | 0.031 s | 0.016 s | Short sampling intervals, no sustained improvement implied |
| Browser acknowledgement | Unmeasured | 3.4 / 7.6 ms | Median/p95 over nine scripted submissions |
| Local first streamed text | Unavailable in the released app | 22.359 s cold, 0.219 and 0.209 s warm | Explicit Qwen2.5 7B prompts on loopback |
| Full local generation | Unavailable in the released app | 26.279 s cold, 5.021 and 6.427 s warm | Same three requests |
| Trailing silence before recognition | Fixed five-second capture by default | 650 ms after voiced audio by default | Endpoint policy, synthetic frame tests, excludes model finalization |
| Hardware recognition finalization and audible start | Unmeasured | Unmeasured | Requires deliberate user hardware acceptance |
| Cancellation | Unmeasured | 212.7 / 214.2 ms | Nine synthetic cancel-to-stream-close runs, upstream timing varies |

Cells with two timings are median and p95. Cold and warm model timings use
three requests and need larger samples for reliable tails. The initial model
comparison ran the plain and 16k Qwen variants consecutively. Shared or warm
weights prevented a fair cold comparison. R1 defaults to the existing
`qwen2.5:7b` with a bounded context and prediction count. No new model was
downloaded. Qwen2.5 3B is an untested alternative at 1.9 GB under the Qwen Research License. [Ollama model listing](https://ollama.com/library/qwen2.5:3b)

A separate live authenticated ASGI test with installed Qwen2.5 7B took
23.122 s for the explanation, 4.719 s to simplify it, and 25.666 s to produce
a Python example. The replies streamed 14, 12 and 148 text chunks, respectively.
Gemini routing was tested with fixtures and SDK construction was verified with
`google-genai` 2.34.0. A live Gemini request requires an operator-supplied key.

Reproduce the fixture timings with `python -B -m benchmarks.interaction`.
Use `python -B -m benchmarks.conversation --runs 3` to explicitly exercise the
installed local model. For browser flows, run
`python -B -m tests.browser_smoke --output <disposable-directory>` on Windows.

## Operator acceptance

| Scenario | Check |
|---|---|
| A · Natural conversation | Select a connected provider. Ask “Hey Sirius, how's it going?” |
| B · Follow-ups | Ask for machine learning, simplify it, then request a Python example. Verify each reply follows the same thread. |
| C · Agenda | Create synthetic tasks and a reminder. Ask what is due today. |
| D · Reminder follow-up | Request “Remind me to study Python at 7 PM,” then “Actually, make that 8 PM.” Check that one reminder was updated. |
| E · Voice | Select the input device and deliberately start a voice turn. Check actual capture, transcription, and the selected voice. |
| F · Interruption | During a deliberate voice turn, use Stop. Repeat with a streamed text response. |
| G · Desktop | Enable VS Code in Computer control, request its launch, verify the approval detail, then approve once with a disposable target. |
| H · Provider failure | Select Offline or disconnect the provider. Verify local commands and the availability notice. |
| I · Persistent context | Remember this browser and enable local history. Restart, verify the conversation is restored, then clear it and sign out. |
| J · Duplicate launch | Launch twice. Verify the existing browser endpoint opens and a second scheduler is not created. |

Voice remains half duplex. Push-to-talk and explicit hands-free sessions are
available. The latter stop on timeout, approval, quiet recognition, page hide,
or explicit Stop. Native Vosk still uses a bounded model worker per turn.
Speech playback uses complete replies. Hardware echo suppression, partial
transcripts, representative Indian English error rates, and alternative-engine
latency have yet to be established.

Faster-Whisper has a local CPU inference path. Piper offers local neural TTS.
Neither was selected without measured compatibility and speech-quality
evidence. openWakeWord would require a verified custom “Hey Sirius” model and
false-activation testing before enablement. The current browser-only
Ctrl+Shift+Space shortcut gives a deliberate activation path.
[Speech recognition evaluation source](https://github.com/SYSTRAN/faster-whisper) ·
[Local TTS evaluation source](https://github.com/OHF-Voice/piper1-gpl) ·
[Wake-word evaluation source](https://github.com/dscripka/openWakeWord)
