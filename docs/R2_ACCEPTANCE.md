# R2 candidate acceptance and measurements

The R2 candidate targets SIRIUS v0.6.0. Run the operator checks below before
creating the stable tag. Benchmarks use a Ryzen 5 5500U, 15.3 GiB usable RAM,
Windows and Python 3.13. All application tests use temporary databases.

## Operator checks

| Scenario | Check |
| --- | --- |
| A · Activation | Start the companion and pair once. From another application, press Ctrl+Alt+Space and check that the panel appears. Launch the companion twice and check that the same panel restores. |
| B · Early speech | Select Local Ollama, warm the model, then enable spoken replies and response text with Piper selected. Ask for a short multi-sentence explanation. Confirm it starts speaking while text is still arriving. Enable typed-question speech separately if desired. |
| C · Stop | During an explanation press Stop, or choose Stop speaking from the tray. Verify speech and generation stop, then submit a fresh request. |
| D · Screen | Open a disposable editor window containing a synthetic error or short code example. Enable Computer control, select that exact window, ask “Explain this error,” inspect the destination in the approval card, and approve once. Check the explanation against the editor content. |
| E · Desktop action | Select an approved browser or editor. Request a supported action, approve once, and verify the actual resulting window state. Decline one proposal and confirm the action is skipped. |
| F · Background | Collapse to the orb or minimize. Restore from the tray or shortcut and check that the original session remains connected. |
| G · Microphone and exit | Deliberately start a recording. Mute from the tray and verify that the microphone is released. Exit completely and verify that an owned backend and the companion's audio resources stop. |

The automated checks cover the application protocol, fake capture and playback,
and the native GUI with synthetic data. Hardware acceptance still requires a
deliberate microphone/speaker check and a real approved editor and browser window.
The active audio path is half-duplex.

## Performance

| Metric | v0.5.1 | R2 candidate | Measurement |
| --- | ---: | ---: | --- |
| Browser backend readiness | 0.707 s | 0.711 s | Disposable browser fixtures |
| Browser backend working set | 59.7 MiB | 60.4 MiB | Python before Edge launch |
| Browser backend CPU | 0.016 s | 0.000 s | Two seconds idle, single samples |
| Browser acknowledgement | 3.4 / 7.6 ms | 2.8 / 5.1 ms | Median/p95 over nine scripted turns per version |
| Native bridge readiness | Unavailable | 5.011 s | Disposable authenticated WebView2 harness |
| Native orb working set | Unavailable | 132.4 MiB Python and 334.8 MiB WebView2 | Summed WebView2 process working sets may count shared pages |
| Native orb CPU | Unavailable | 0.031 s Python and 0.078 s WebView2 | Two seconds idle, one run |
| First text, cold Ollama | 22.359 s | 16.955 s | Qwen2.5 7B, individual cold samples |
| First text, warm Ollama | 0.209–0.219 s | 0.193–0.203 s | Two repeated synthetic warm turns per version |
| Completion, cold Ollama | 26.279 s | 21.806 s | Qwen2.5 7B, individual cold samples |
| Completion, warm Ollama | 5.021–6.427 s | 3.079–3.970 s | Two synthetic warm turns per version |
| Readiness of synthesized local audio | Unmeasured | 3.037 s cold, 0.311 s warm | Piper produces PCM in memory. Audible startup requires operator testing |
| Voice synthesis cancellation | Unmeasured | 96.3 ms | Cancel signal to worker cleanup, no playback |
| Voice synthesis working set | Unmeasured for SAPI | 195.1 MiB | Single resident Piper worker after warm generation |
| Active model residency | Not captured in the release benchmark | 5.01 GB at 3,072 context tokens, 0 VRAM | Ollama runner reported by its local process API |
| Local OCR | Unavailable | 0.191 s BMP-only, 0.419 s approved fixture | Windows OCR on a generated BMP and a rendered synthetic editor window, without model inference |
| Approved window explanation | Unavailable | 24.287 s | Actual synthetic window, OCR and cold local Qwen2.5 7B |

The direct generation samples are small. No p95 inference claim follows from
them. In a separate experiment, explicit cold warm-up took 14.919 seconds. The
first texts for two different prompts after that arrived in 2.373 and 1.003
seconds. This moves model loading before the question when the user chooses
Warm local model. Start-up never loads a large model.

Use `python -B -m tests.companion_smoke --output .test-temp/r2-preview` to
exercise the real WebView2 renderer, pairing, chat stream, tray restore, hotkey
registration and shutdown. The screenshot mechanism captures only the test
window's web content. Use `python -B -m tests.browser_smoke --output
.test-temp/r2-browser` for the two browser viewport sizes.

## Voice model assessment

Piper 1.8.0 and the 78.6 MB LibriTTS-R voice are installed separately. The Piper
package is GPL-3.0-or-later, and the LibriTTS-R model card identifies CC BY 4.0
training data. SIRIUS downloads these only on explicit setup and ships neither
the runtime nor the voice assets. It starts the two-thread CPU worker on demand,
reuses it across nearby sentences, and releases it after 30 idle seconds.
SAPI is the default and fallback. The operating system confirmed that the
isolated Piper worker exited after cancellation. [Piper package](https://pypi.org/project/piper-tts/1.8.0/) · [Voice model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/libritts_r/medium/MODEL_CARD)

The Kokoro trial used verified 109 MiB INT8 weights and a 26.9 MiB voice bundle.
It generated valid PCM but took about 38 seconds for both short trial inputs on
this host. Kokoro stays experimental and falls back after a synthesis deadline.
The engine wrapper is MIT and the model is Apache 2.0. Fish Audio was assessed
as a credentialed cloud alternative. SIRIUS's implemented speech engines work
locally and have no cloud voice path. [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M) · [Kokoro assets](https://github.com/thewh1teagle/kokoro-onnx/releases/expanded_assets/model-files-v1.1) · [Fish Audio API](https://docs.fish.audio/api-reference/endpoint/openapi-v1/text-to-speech)

## Recognition comparison

Both recognizers received the same 16 kHz mono input from five public WAV files.
Vosk used the installed 40 MB small US English model and its application worker.
Whisper used the standalone Windows CPU build of whisper.cpp 1.8.3 and 32.2 MB
quantized Tiny English weights. Timings include worker startup and model load.
Four L2-ARCTIC Hindi-first-language speakers read the same eight-word sentence.
The US English fixture is the JFK recording included with whisper.cpp.

| Fixture | Vosk word errors / median | Whisper word errors / median |
| --- | ---: | ---: |
| Four Hindi-first-language speakers | 10/32 (31.3%), 4.439 s | 8/32 (25.0%), 4.031 s |
| One US English fixture | 1/22 (4.5%), 5.021 s | 0/22 (0.0%), 4.564 s |

The repeated sentence and single US recording make this a small comparison.
Command intent accuracy and physical microphone latency remain unmeasured.
Vosk remains installed as the application recognizer. Reproduce locally with
`python -B -m benchmarks.speech_recognition --help`. WAV files and model weights
are kept outside Git. [L2-ARCTIC sample page](https://psi.engr.tamu.edu/l2-arctic-corpus/) · [whisper.cpp release](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.8.3)

## Remaining release gates

- Complete the deliberate operator audio, editor-window and desktop-action
  acceptance above. A configured Gemini key is still needed for a live cloud
  check.
- Assess pronunciation and spoken-command accuracy with more speakers and tasks.
- Custom “Hey Sirius” activation needs a verified compatible model and
  false-trigger testing. openWakeWord was reviewed. SIRIUS defaults to deliberate
  microphone activation and supports the Windows shortcut. [openWakeWord upstream](https://github.com/dscripka/openWakeWord)
