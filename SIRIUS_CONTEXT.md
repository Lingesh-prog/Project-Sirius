# SIRIUS development context

SIRIUS is a Python 3.13 local assistant with terminal and browser entry points
and a shared SQLite service/repository boundary. `run.py` starts the CLI.
`python -m app.application` starts the loopback application. Keep one coding
agent editing at a time, inspect the existing diff, and preserve user data.
Never commit secrets, private database records, captures, or audio.

## R2 development checkpoint

The R2 candidate adds a Windows WebView2 companion, tray and activation chord,
optional isolated Piper voice, streamed speech, and explicitly approved local
window OCR and accessibility inspection. The browser and CLI use the same
assistant runtime. [R2 handoff](docs/R2_REFINEMENT_PROGRESS.md) records the
verified checkpoints. [R2 acceptance](docs/R2_ACCEPTANCE.md) covers remaining
operator checks before the stable tag. Module 6 remains outside R2.

## Milestones

- Module 1, Sirius Focus (`75e33d6` historical), covers task and reminder
  persistence, deterministic commands, scheduling and task priority/deadlines.
- Module 2.1?2.8 covers the optional Gemini adapter, validated tool proposals,
  bounded conversation, task changes, explicit memory, retrieval, context
  assembly and sanitized response handling. The historical checkpoint is
  `8cd689f`.
- Module 3.1?3.4 covers the agent loop, repeat detection and observation
  budget, fixed browser/app operations, and controlled Windows desktop.
  The historical 3.3 checkpoint `9d633a9` reproduced 384 tests. The Module 3
  stabilization checkpoint is identifiable by its commit subject. The offline
  suite passed 462 tests at the Module 3 software checkpoint. Native OS acceptance is pending.

## Application boundaries

`app/core/assistant.py` is the user-facing entry point. It handles trusted
controls and deterministic inputs before AI. An `ActionSession` owns a
single-use approval token, expiry, selected desktop target and memory
disclosure preference. Destructive, external and capture actions require a
trusted-text token. The registry is internal and validates arguments.
Each approved external action executes once and ends. Model text and tool
data have no grant authority. Desktop discovery requires explicit opt-in.
Desktop changes and capture also require per-action approval. Window access
uses a native handle plus process/thread and lifetime data, rejects ambiguity,
and denies elevated or unverifiable windows. Input checks the foreground and
visible client area and rejects system-wide shortcuts. The OS can still change focus between a check and an
input call. Capabilities remain disabled by default.

The registry has 27 tools. Tasks provide add/list/complete/update/delete.
Reminders provide add/list/complete/delete. Memory provides save/list/search/
delete. Automation provides open_url/launch_app. Desktop supplies window
listing, active window, focus, minimize, maximize, key, hotkey, text, pointer
move, click, double-click and capture. The AI catalog excludes unavailable or
disabled desktop tools and defaults memory reads to local access only.

Agent defaults are five steps and 1,200 characters of cumulative observation
content per provider prompt, plus truncation annotations. Each prior tool's
argument summary is limited and string values are redacted. Interactive
commands are limited to 4,000 characters. Conversation context keeps up to
12 messages of 1,000 characters each and sends at most 4,000 characters of
history. Opted-in retrieved memory is limited to three matches and 2,000
characters. Prompt sections are untrusted data. Windows titles and desktop
observations are withheld from follow-up model prompts.

Tasks store calendar dates without rewriting existing records. Reminder
timestamps without offsets use machine-local time. Aware timestamps are
compared as UTC instants. The scheduler completes rows only after successful
callback delivery, serialized by SQLite. It attempts delivery up to three
times per scheduler run, keeps exhausted records pending, and logs only an ID
and retry status. A crash between delivery and commit can cause redelivery
after restart. Callbacks should finish promptly and avoid re-entering writes
to the same database during the delivery transaction.

See the README for environment configuration. Gemini uses
`SIRIUS_AI_PROVIDER`, `SIRIUS_GEMINI_API_KEY`, and `SIRIUS_GEMINI_MODEL`.
Use a temporary database and fake providers and backends for every automated
test. Use the project venv on Windows and avoid bytecode writes if working
inside a restricted read-only test sandbox.


## Module 5 public web research

`app/tools/web` contains a bounded public HTTP client, an HTML extractor and
a provider-neutral research service. Wikipedia is the default key-free
provider, with optional Brave Search for general queries. The shared command
boundary selects web research only for explicit trusted-text requests. Fetches
validate every DNS answer and redirect and connect to a vetted literal address.
Optional synthesis calls `AIClient` with the topic and public excerpts only.
It has no tool registry, conversation or memory. Actual retrieved links are
rendered by the research service. Fake HTTP and provider fixtures keep tests offline.

## Module 4 voice interaction

`app/voice` contains protocols, validated configuration, provider adapters and
a single-turn session coordinator. PortAudio capture stores PCM in memory.
Vosk recognition uses an explicitly configured model in a disposable worker
process with timeout and cancellation. SAPI is optional, uses an installed
Windows voice and releases its COM context after playback.

Manual recording, processing and speaking run serially. The CLI reports
each phase and shares its `ConversationContext` with the voice channel. A
transcription enters `handle_command` with `trusted_text=False`. Only trusted
text can redeem approval tokens or change desktop and disclosure settings.
Generic acknowledgments avoid speaking private results by default. Optional
provider dependencies are separate. Opting into voice-to-Gemini also enables
recording voice turns in AI conversation history. No wake word, ongoing recording,
audio files or automatic downloads.

The recovered standalone Module 4 checkpoint passed 478 tests. See the README for
commands, privacy controls and settings. Native desktop,
microphone, speaker and model acceptance remain separate from the automated
software checks. Native device acceptance is a separate user-initiated check.

## v0.5 local application

`app/application` serves the authenticated loopback API and static PWA. It
reuses `handle_command`, the same SQLite services, the same ActionSession and
the existing voice providers. `AssistantLifecycle` locks the database's
scheduler ownership across the CLI and browser launch paths. Session auth is
separate from action confirmation. Domain record endpoints use services and
route deletes through the shared confirmation policy. The browser never
renders source markup or caches API responses.

`Start-SIRIUS.cmd` launches on `127.0.0.1:8765`. `--demo` uses disposable
synthetic data on port 8766. `--hardware` asks for an explicit recording or
playback choice. The default Vosk model is the official small US English
model in the ignored `models` directory, with `SIRIUS_STT_MODEL_PATH` as an
override. The installer preserves existing files. The app has a responsive
mobile layout and loopback-only connectivity. Remote access awaits verified
HTTPS and pairing. Keep later work tied to everyday-use feedback.

Final offline regression passed 499 tests. Independent Edge smoke checks
passed at 1440×1050 and 390×844 with synthetic records and providers. One
measured synthetic server run reached readiness in 0.695 seconds, with a
59.2 MiB working set and 0.031 CPU seconds over the following two seconds.
That measurement covers the Python test harness, before Edge started.
The real Vosk model processed synthetic PCM under normal Windows permissions.
Physical microphone recording, speaker playback, native desktop input and
live Gemini remain separate from the software release checks.

See [architecture](docs/ARCHITECTURE.md), [user guide](docs/USER_GUIDE.md) and
[security notes](docs/SECURITY.md) for workflow, threat boundaries and limits.

## v0.5.1 Human Interaction Update

The R1 refinement adds loopback Ollama, cloud configuration, streamed text,
conversation-first Overview, opt-in remembered browsers and history, and
voice endpointing. The main agent still validates complete tool proposals.
Provider discovery never loads model weights. Voice remains manually activated
and half duplex. Module 6 is outside this release. Start with the
[R1 progress handoff](docs/R1_REFINEMENT_PROGRESS.md) and
[R1 acceptance report](docs/R1_ACCEPTANCE.md).
