# R2.1 reference architecture

The reference points to Ken Kai's Roamies. The supplied YouTube URL could not be opened directly in the research tool. Its video ID is cited by a fork that credits Ken Kai, and the upstream documentation corroborates the interaction shown in the indexed description.

| Area | Roamies | SIRIUS direction |
| --- | --- | --- |
| Desktop | Tauri 2 Rust shell, dynamically created transparent click-through webview overlays per monitor, and a separate control panel | One small movable native window with an expandable panel |
| Process model | Bundled Node sidecar runs the agent and owns settings, the tray menu, and logins. Native helpers handle speech and desktop operations | Keep the FastAPI runtime, scheduler lock and SQLite. Own the local server only when the companion starts it |
| Speech input | On-device Apple recognition where supported and Parakeet TDT 0.6B v3 via ONNX on Windows and Linux. Upstream reports about 670 MB for the model | Keep Vosk as fallback. Evaluate a compatible local alternative on representative speech |
| Speech output and streaming | Optional Fish Audio or Gemini voice; upstream releases describe a short-sentence conversation mode | Test a local neural provider and allow sentence-level playback through the existing shared command handler |
| Screen | Windows UI Automation and OS text recognition, with screenshot and window context available to a selected provider | Start with explicit per-request access to one approved target and local analysis |
| Interaction | Native shortcuts, tray and optional startup. Windows can dispatch input at user-level privilege | Preserve session confirmation and target revalidation |
| Intelligence and memory | Provider sign-ins and API keys, local-compatible model endpoints, on-disk facts and commitments, optional encrypted folder sync | Preserve Ollama, Gemini and SQLite, with selective context and no silent cloud fallback |
| Distribution and resources | Bundles Node and platform helpers, obtains the recognition model separately. Comparable idle and active resource measurements were unavailable | Benchmark the native window separately from model inference and reuse installed components where practical |

The upstream manifest pins Tauri, global-hotkey, single-instance and updater dependencies. Its Windows onboarding documents DPAPI for voice keys, and its privacy policy says chosen providers may receive transcribed conversation, memory, and authorized screenshots. SIRIUS retains its own restrictive loopback perimeter and granular approvals. The upstream project is AGPL-3.0-only. The R2 implementation uses independently written code and original SIRIUS assets.

- [Roamies upstream repository](https://github.com/KenKaiii/Roamies)
- [Rust manifest](https://raw.githubusercontent.com/KenKaiii/Roamies/main/showcase/tauri/src-tauri/Cargo.toml)
- [Tauri native entry point](https://raw.githubusercontent.com/KenKaiii/Roamies/main/showcase/tauri/src-tauri/src/main.rs)
- [Tauri bundle configuration](https://raw.githubusercontent.com/KenKaiii/Roamies/main/showcase/tauri/src-tauri/tauri.conf.json)
- [Privacy policy](https://github.com/KenKaiii/Roamies/blob/main/PRIVACY.md)
- [Upstream license](https://github.com/KenKaiii/Roamies/blob/main/LICENSE)
