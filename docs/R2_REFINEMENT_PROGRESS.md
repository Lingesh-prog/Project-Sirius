# R2 refinement progress

Starting point is v0.5.1 at `720605a`, with a clean tree. On this Windows host, 511 baseline tests passed in 19.289 seconds with disposable databases. Work is on `refinement/v0.6.0`.

## R2.1 reference investigation

Verified KenKaiii/Roamies against its source and upstream documentation. The [comparison](R2_REFERENCE_ANALYSIS.md) records the architectural patterns and AGPL licensing. R2 will retain SIRIUS authentication, backend and scheduler, with an independent desktop host. R2.1 checkpoint `ed6ec62`.

## R2.2 local intelligence

Automatic selection uses loopback Ollama only. Gemini remains an explicit selection and its `gemini-3.8-flash` identifier was checked in the official model reference. The session settings offer a manual, prompt-free warm-up and a 0–600 second keep-alive setting with a 120-second default. Warm-up and generation share a context size. Offline tools remain available independently of providers.

The installed 7B and 16k variants both produced coherent one-sentence explanations. Both wrapped requested raw JSON in code fences, so this narrow probe does not establish tool reliability. Without matching warm-up context, Ollama reported 4,096 and 16,384 context and 5.07 GB and 5.96 GB resident memory, respectively, with zero VRAM. Cold warm-up calls took 15.852 and 15.274 seconds, and the first subsequent mismatched-context requests took about 18 seconds to first text. Second requests took 1.893 and 1.666 seconds to first text and 4.753 and 4.583 seconds total. The warm-up request now sets the same bounded context as chat. Qwen2.5 7B remains the default. No alternate weights were downloaded. The complete suite passed 512 tests. R2.2 checkpoint `80f576a`.

## R2.3 native companion

Selected pywebview 6.2.1 with the installed Windows Edge WebView2 Runtime. It reuses the dashboard and avoids introducing a Rust toolchain and Tauri package or bundling Qt with PySide6. The installed WebView2 renderer, startup, 150 × 124 orb transition and backend shutdown were executed in a disposable demo. A Windows mutex prevents duplicate companions on the same port, and one-host ownership preserves an already running backend. The native bridge checks its exact loopback page and exposes only window operations. Position and pin preferences contain no credentials. All 516 tests passed. R2.3 checkpoint `717160c`.

## R2.4 optional local neural speech

Integrated optional Kokoro ONNX on Python 3.13. Speech engine and three supplied English profiles can be selected per session, with a preview. The CPU model loads only when selected for speech. Audio is held in memory and output is checked for cancellation between frames. SAPI remains the default and fallback when Kokoro cannot synthesize. The full suite passed 518 tests. The optional real model benchmark is in progress and physical speech acceptance remains open. Faster-Whisper and Vosk accuracy have yet to be compared on representative audio. R2.4 checkpoint `5351a9b`.

## R2.5 streaming voice

The authenticated microphone stream delivers provisional transcription, response text and states. Plain explanatory deltas feed a bounded sentence queue when spoken content is enabled. Tool requests keep their existing final-response boundary. A split code-fence test and cancellation test confirmed that a queued sentence is dropped on Stop. A separate fake provider waits for first playback before yielding its final text, and that test passes. Playback remains half-duplex. All 521 tests passed. R2.5 checkpoint `4c79e79`.

## R2.6 approved screen context

A screen explanation requires a selected window and a separate trusted, single-use approval. SIRIUS rechecks foreground and window identity and keeps the client-area bitmap in memory. Windows OCR reads locally. A selected local Ollama model may explain bounded OCR text through a tool-free call. Other provider modes show locally recognized text. Screen content and results are excluded from ordinary conversation context, and no cloud image or text upload path is enabled. The native OCR engine recognized a generated error message in 0.191 seconds. All 524 tests passed, including target changes and a forged tool response from OCR content. No physical desktop capture was performed. R2.6 checkpoint `958fde3`.

## R2.7 approved computer interaction

Trusted requests can now ask for visible accessibility control names and identifiers inside the selected window. The Windows UI Automation traversal is read-only and bounded to the approved process. It excludes password controls and offscreen elements. Ambiguous names are reported without dispatching input. The browser focus alias checks the approved window's executable name and reuses existing focus authorization. The native UI Automation test found a generated WinForms button by name and automation ID, with no physical keyboard, mouse, or real-window interaction. All 527 tests passed. R2.7 checkpoint `36a58c8`.

## R2.8 background presence

Added a notification-area icon with restore, deliberate conversation, Stop, microphone mute, status, background listening disable, and Exit. The default activation chord is Ctrl+Alt+Space. The launcher accepts another chord or `off`. Windows registers only the activation chord and unregisters it on exit. A named event restores an existing companion on duplicate launch. The actual native demo passed pairing, tray presence, hotkey registration, duplicate restore, full-window switching and shutdown. The browser bridge was ready at 4.825 seconds. Orb measurements summed 131.6 MiB for the Python host and 351.3 MiB of WebView2 working sets, with 0.078 and 0.062 CPU seconds respectively over two seconds. WebView2 aggregate working-set totals can include shared pages. All 530 tests passed. No custom wake-word model or Windows login startup is enabled. R2.8 checkpoint `306cd9a`.

## R2.9 integrated release candidate

Integration checkpoint `1de3f4b` implements the isolated, timed Piper worker,
opt-in text-to-speech for typed explanations, race-safe voice Stop, trusted
pairing for a second local window, native focus restore, and opt-in
Gemini-to-local fallback for explanations before any Gemini text is shown.
Kokoro generated audio but took about 38 seconds for each small test phrase.
Piper returned PCM in 3.037 seconds cold and 0.311 seconds warm. Cancellation
returned in 96.3 ms and Windows confirmed the worker exited. Piper releases
the CPU model after 30 idle seconds. The standalone Whisper comparison
provided limited evidence across five public clips and left Vosk as the
application recognizer.

After native validation, screen review was updated to ask the approved window
to render its client area without changing focus. The end-to-end synthetic
editor capture and local OCR completed in 0.419 seconds. The same approved
fixture yielded an explanation through live Ollama in 24.287 seconds. The
optional installer also passed with the local voice files and hashes verified.
The final complete
candidate suite discovered and passed 536 tests in 21.151 seconds, with zero
failures, errors or skips. Project and Piper dependency
checks passed. Browser smoke passed at 1440 × 1050 and 390 × 844. Native
WebView2 smoke verified authenticated text streaming, orb, dashboard, tray
restore, and shutdown. The [acceptance report](R2_ACCEPTANCE.md) records final
latencies, process working sets, synthetic methods and the operator checklist.

Resume from the latest R2.9 checkpoint on `refinement/v0.6.0`. Build
`0.6.0-rc.1` is ready to run locally. Complete the deliberate microphone and
speaker acceptance and verify an approved real editor and desktop action
before fast-forwarding or creating the stable `v0.6.0` tag. A live Gemini
request additionally needs operator credentials. Module 6 remains outside R2.
