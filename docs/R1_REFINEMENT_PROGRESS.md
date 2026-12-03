# R1 refinement progress

## R1.0 baseline

The starting tree was clean at `v0.5.0` / `0332e20`. The unmodified suite passed 499 tests in 12.817 seconds. The development host reported a Ryzen 5 5500U with 12 logical processors. Ollama is installed and listed `qwen2.5:7b` and `qwen2.5:7b-16k` (4.7 GB each). Gemini credentials were absent.

The duration reported by the user was perceived latency. In the original implementation, microphone input waits through a fixed capture window, Vosk opens a new model in a worker per request, and the browser waits for a complete result. Without Gemini, unsupported conversational turns return a CLI help string. With Gemini, the dispatcher prompt requires JSON or a decline for many ordinary first turns.

| Path | Median | p95 | Runs |
|---|---:|---:|---:|
| SQLite task read | 1.026 ms | 1.867 ms | 35 |
| Local command | 1.105 ms | 2.198 ms | 35 |
| Conversation fallback | 0.013 ms | 0.026 ms | 35 |
| Explicit memory read | 1.001 ms | 1.929 ms | 35 |
| Desktop disabled response | 0.001 ms | 0.005 ms | 35 |
| ASGI local command | 3.579 ms | 4.162 ms | 25 |
| ASGI synthetic research | 2.001 ms | 2.522 ms | 25 |
| ASGI fake voice | 3.270 ms | 4.143 ms | 25 |

ASGI startup was 120.4 ms after imports. Run `.\.venv\Scripts\python.exe -B -m benchmarks.interaction` for the disposable, credential-free benchmark. ASGI timings exclude browser rendering, physical audio and network transport. The previous v0.5.0 headless browser harness reported 0.695 seconds startup and a 59.2 MiB working set before Edge. Physical audio timing and cloud token latency need separate acceptance.

### Request paths reviewed

- Local list requests reach intent routing and SQLite before the provider.
- Explicit memory listing uses SQLite. AI memory lookup is opt-in and supplies a bounded subset.
- Unsupported chat has no generation without a provider. Existing tool requests pass through the bounded agent.
- Voice records, opens a Vosk worker, calls the shared handler, and optionally speaks through SAPI.
- Research makes bounded public reads and a separate synthesis request when configured.
- Desktop controls use session opt-in, target checks, tool validation and single-use authorization.

R1.0 was committed as `49bd7b4`. The host has 15.3 GiB usable RAM. In a sequence of one synthetic streaming request per installed model, `qwen2.5:7b` returned first text at 20.621 s and completed at 25.207 s with a 17.183 s load. Immediately afterward, `qwen2.5:7b-16k` returned first text at 0.257 s and completed at 3.480 s with a 0.033 s load. The second request benefited from a warm model process or shared weights, so the two measurements do not establish a model speed ranking.

## R1.1 intelligence

The app can discover installed Ollama models over loopback. The default uses a configured Gemini key or an installed local Qwen model. No model is downloaded or started at app startup. Gemini uses the officially documented `gemini-3.8-flash` default, with an optional model override. General explanations use a single provider call without tools, and other turns retain the bounded agent. Common offline agenda and reminder turns use deterministic services. The checkpoint is `046e13e` with 503 tests passing. Live SIRIUS/Qwen explained machine learning in 23.625 s and simplified it in 7.453 s. Those were individual end-to-end measurements.

## R1.2 streaming

Authenticated POST streams use newline-delimited JSON with a bounded queue, an initial state, incremental explanation text, final citations and approval data. Tool proposals remain buffered for validation. The Stop control signals both the request and server, and disconnects request cancellation. Ollama interrupts its loopback socket. A non-streaming or blocking upstream can take until its next result or timeout to return. The complete suite passed 505 tests. R1.2 checkpoint `36e8eff`. The live Qwen explanation stream yielded first text after 22.359 s cold, then 0.219 s and 0.209 s warm. Full responses took 26.279 s, 5.021 s and 6.427 s, respectively. Three runs are too few for a stable percentile estimate.

## R1.3 voice

Vosk and SAPI remain the installed providers. PortAudio now supports device selection, visible RMS levels, and configurable end-of-turn silence. The default endpoint activates after voiced audio followed by 650 ms of quiet. Voice-to-AI and full spoken response text remain independent opt-ins. Stop can cancel provider generation and SAPI playback. The suite passed 506 tests. Faster-Whisper, Piper and wake-word hosts were reviewed. No alternate model was installed because speech corpus accuracy, startup and resource costs have yet to be measured on this laptop. Native capture, accent error rate and audible latency need user-initiated acceptance. R1.3 checkpoint `bf179f6`.

## R1.4 personality and history

Per-session calm, direct and warm profiles affect both conversational and tool prompts. Recall keeps the existing disclosure boundary and caps keyword lookup at twelve unique terms. The application can persist its bounded assistant context after user opt-in. Saved data is scoped to a hashed browser profile and excludes confirmation text and private tool turns. Clear and disable controls are separate. Browser restart restoration will be wired at R1.6. R1.4 checkpoint `9926dc3` passed 507 tests.

## R1.5 interface

Overview now opens on a live conversation and composer. The voice panel and daily agenda remain next to it, with capability details collapsed. Text, code and citations are rendered through safe DOM nodes. Settings exposes provider/model selection, voice controls, personality, and local history. Browser flows passed at 1440×1050 and 390×844. The synthetic server reached readiness in 0.716 s, used 59.2 MiB before Edge started and used 0.016 CPU seconds over two idle seconds. R1.5 checkpoint `70b2eb5`.

## R1.6 activation and sessions

Trusted browser mode is explicit and lasts seven days. The database stores only a hash of the browser token, and resume generates a new CSRF token and fresh action permissions. Sign-out revokes trust. Opted-in local conversation can resume with that browser. An explicit hands-free session alternates listening and playback for up to 60 seconds, with Stop and visibility handling. Ctrl+Shift+Space operates within the focused browser page. A tested custom wake-word model, global hotkey and tray were outside this checkpoint. The suite passed 508 tests. R1.6 checkpoint `945b4cb`.

## R1.7 computer control

Typed natural requests resolve built-in launch aliases and selected-window actions. Optional browser and VS Code launches need a session allowlist setting and a separate confirmation. The native resolver accepts only fixed executable names and standard install locations. Revoking a launch prevents an outstanding proposal from dispatching. The default browser opens a fixed blank page. The suite passed 509 tests, and both Edge viewports passed again. No real launch, keyboard input or screenshot capture was used. The coding-workspace shortcut proposes the fixed VS Code app, without arbitrary workspace paths or bundled privileges. R1.7 checkpoint `cd395d9`.

## R1.8 integration and handoff

The integrated release includes per-turn stream cancellation, provider connection tests, session-scoped Gemini configuration, classified provider failures, clarification and research routing, and visible voice transcription and state. All 511 tests passed with zero failures, errors or skips. Dependency consistency and Edge runs at 1440 × 1050 and 390 × 844 passed. No personal database was opened during testing. A live local Ollama conversation retained context across an explanation, simplification and Python example. See [R1 acceptance and measurements](R1_ACCEPTANCE.md) for reproducible tests and timings.

The R1.8 integration checkpoint is `45375d0`. Resume from the R1.8 release documentation commit. The release target is `v0.5.1`. Remaining field acceptance covers live Gemini with an operator-supplied key, physical speech and native desktop dispatch. The current release uses Vosk, SAPI and explicit voice activation. Alternate speech quality, early sentence playback and a tested custom wake word are open items. Module 6 remains outside R1.
