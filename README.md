# Project SIRIUS — The Living Desktop Companion (release candidate)

SIRIUS is a local personal assistant for Windows 10 and 11 with a responsive
browser dashboard and a preserved terminal interface. It manages tasks,
reminders and explicit memory in SQLite. Public research and optional local
voice share the same command boundary. Conversation can use an installed
local Ollama model, optional Gemini, or offline deterministic tools.

## Start on Windows

Double-click **Start-SIRIUS-Companion.cmd**, then enter the one-time code from
its console. If a browser backend is already running on this version and its
initial code was used, open its Settings and choose **Pair another local window**.
The companion offers an orb, compact chat, and the full dashboard.
The tray can restore it or exit completely. **Ctrl+Alt+Space** restores it from
other applications. Pass `--hotkey off` to disable the global shortcut, or
`--hotkey Ctrl+Shift+F9` to change it.

**Start-SIRIUS.cmd** opens the browser dashboard. Keep its console open for
reminders and press Ctrl+C to shut it down. Both launchers use the project
Python 3.13 virtual environment. The companion requires Microsoft Edge WebView2.
Run `.\Setup-SIRIUS.ps1 -Voice -Model` once to add optional local voice and the
lightweight English model. The Dashboard microphone button starts one explicit
recording. Enable spoken responses under Settings if desired.

The terminal remains available with `.\.venv\Scripts\python.exe run.py`.
Close the desktop application before running the terminal against the same
database. For optional Gemini support, run `.\Setup-SIRIUS.ps1 -AI`.
SIRIUS reads the current process environment. A .env file is a reference for values you manage locally
and is never loaded automatically. Export any desired settings in your shell.
Set `SIRIUS_GEMINI_API_KEY` using your local secret manager and optionally set
`$env:SIRIUS_GEMINI_MODEL` to override `gemini-3.8-flash`. Interactive startup
uses `SIRIUS_AI_PROVIDER=auto` by default and looks for an installed Qwen
model through the local Ollama service. Select Gemini explicitly to use cloud
intelligence. Set `SIRIUS_OLLAMA_MODEL` to choose an installed model. Settings
can warm the chosen local model on demand. Keep-alive is limited to 0–600
seconds, with a 120-second default. Startup leaves large models unloaded.

## Start a conversation

Run `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\Setup-SIRIUS.ps1 -Model -NeuralVoice`
to install the isolated Piper runtime
and the local English voice and recognition assets. In Settings, select **Piper
neural (local)**, save, and use **Preview saved voice**. Enabling spoken replies
and response text lets SIRIUS begin speaking complete sentences during streamable
explanations. To speak typed questions as well, enable that option separately.

Use the Overview composer for questions and follow-ups. In Settings, select
**Local Ollama**, **Gemini**, or **Offline tools only** and use **Test connection**
if needed. An optional Gemini key entered here stays in the current backend
session. You can also configure it in the process environment. If both providers
are configured, Settings can opt in to local fallback for Gemini explanations
that fail before returning text. Gemini access
is subject to your account's quota and billing settings.
[Gemini API key setup](https://aistudio.google.com/docs/api-key)

Explanations stream as they arrive. Stop cancels the in-flight turn. Local
agenda, task, and reminder requests work without either provider. For timing,
workflow verification, and current limits, see the [R1 acceptance report](docs/R1_ACCEPTANCE.md).

## Use the assistant

```text
add task Outline the presentation
list tasks
complete task 1
add reminder Check the draft at 2027-01-15T14:00
list reminders
memory save study time = evenings
memory list
delete task 1
```

Deletion requests and external actions produce a single-use approval token.
Type the displayed `confirm <token>` in the same session within 90 seconds, or
type `cancel`. The token binds the proposed action and its arguments. Reminder
times with no offset use the machine's local timezone. Offset-qualified times
are compared as UTC instants. Pending tasks display as overdue from the day
after their deadline. An AI task update can clear a deadline with JSON null.

## Automation and privacy

The AI can propose HTTP(S) browser opens and fixed Notepad/Calculator launches.
A successful launch means Windows accepted the dispatch request. Desktop
tools are off by default. Use `desktop status`, then `desktop on`,
`desktop windows`, and `desktop select <unique title>` to select an approved
window. The next desktop mutation or capture requires a fresh token. Input
requires the same approved native window and checks foreground and mouse
coordinates before delivery. System-wide shortcuts are unavailable. Windows can deny focus or input. The native
foreground can also change between verification and OS dispatch, so use an
isolated session with a synthetic target when checking native behavior.
`desktop off` revokes session access.

A model-proposed capture is limited to the approved window. The trusted text
command `desktop capture screen` requests separate consent for full primary
screen capture. Captures stay in a private temporary directory, with at most
five recent files and best-effort cleanup at normal exit. Abrupt process exit
can leave files behind. Image pixels are never sent to the model.

The selected AI provider receives the current request, bounded prior context and eligible
tool results. `privacy memory on` explicitly opts the session into sending
relevant stored memories and enabling model memory queries. Memory sharing is
off at startup. Use the deterministic memory commands for local handling.
The terminal trace redacts string arguments. Use synthetic data for demos.

## Architecture and status

```mermaid
flowchart TD
    CLI[Terminal] --> CMD[Shared command boundary]
    UI[Responsive local dashboard] --> API[Authenticated loopback FastAPI]
    API --> CMD
    UI --> VOICE[Manual local voice]
    VOICE --> CMD
    CMD --> TTS[Optional Windows speech]
    CMD --> INT[Deterministic intents]
    CMD --> AG[Bounded agent] --> AI[Optional Gemini adapter]
    CMD --> WEB[Explicit public research]
    WEB --> READ[Bounded retrieval and optional isolated synthesis]
    AG --> GRANT[Validation and session approval]
    INT --> GRANT
    GRANT --> SVC[Task, reminder and memory services]
    SVC --> DB[(SQLite)]
    GRANT --> OS[Browser, launcher and Windows desktop services]
    SCHED[Reminder scheduler] --> SVC
```

Module 1 is Sirius Focus. Module 2 provides the Gemini adapter, tool calls,
conversation and explicit memory. Module 3 adds the bounded agent,
guardrails, external actions and controlled Windows desktop support. The
desktop backend is verified with mocks. Live Windows acceptance is separate.

Install the local server test dependencies with `.\Setup-SIRIUS.ps1`, then run
`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. Certified release
checks use Python 3.13 and isolated SQLite fixtures.
Tests use temporary databases and fake providers and OS boundaries. See
[SIRIUS_CONTEXT.md](SIRIUS_CONTEXT.md) for development conventions and remaining
work.


## Optional local voice

Install the optional providers in the Windows x64 venv:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
$env:SIRIUS_STT_MODEL_PATH = 'C:\path\to\an\unpacked-vosk-model'
.\.venv\Scripts\python.exe run.py
```

Download and unpack a language model manually from the
[Vosk model library](https://alphacephei.com/vosk/models). The application
never downloads one. PortAudio captures mono 16 kHz PCM, Vosk recognizes it
offline, and Windows SAPI can speak using installed voices through pywin32.
Python 3 Windows x64 Vosk and CPython 3.13 Windows x64 pywin32 wheels are
published. Live model, microphone and speaker acceptance remains pending.

At the SIRIUS prompt, type:

```text
voice status
voice on
voice start
voice speak on
voice stop
voice off
```

`voice start` visibly records one turn, then closes the input stream before
recognition and playback. Use Ctrl+C during recording, recognition or playback
to cancel and return to text. A timeout or missing dependency leaves text
available. Recordings remain in memory and are not uploaded or saved.
Recognized commands run through the shared command and confirmation boundary.
For example, try ?add task outline the slides? or ?list reminders.? Raw
transcriptions are not logged. Typed confirmation remains mandatory for
sensitive actions.

Speech defaults to off. When enabled, it speaks generic acknowledgments
without private result text. Voice-to-Gemini routing is opt-in even if Gemini
is configured. With it off, transcriptions are also excluded from the AI
session transcript. Enabling it can send transcribed requests and eligible context
to Gemini. Voice audio never goes to Gemini.

| Variable | Default and accepted values |
|---|---|
| `SIRIUS_VOICE_ENABLED` | false. Enable the manual input channel at startup. |
| `SIRIUS_STT_PROVIDER` | vosk |
| `SIRIUS_TTS_PROVIDER` | `sapi` (default), `piper`, `kokoro` (experimental), or `none`. |
| `SIRIUS_STT_MODEL_PATH` | Optional directory override. Defaults to `models/vosk-model-small-en-us-0.15`. |
| `SIRIUS_TTS_PROVIDER` | sapi or none |
| `SIRIUS_VOICE_DURATION` | 5 seconds, range 1?30. |
| `SIRIUS_VOICE_TIMEOUT` | 15 seconds, range 1?90 for each recognition or playback operation. |
| `SIRIUS_VOICE_RATE` | 0, range ?10 to 10. |
| `SIRIUS_VOICE_VOLUME` | 75, range 0?100. |
| `SIRIUS_VOICE_NAME` | Optional exact Windows voice description. |
| `SIRIUS_VOICE_ALLOW_AI` | false. Allow recognized text to use the selected AI provider. |
| `SIRIUS_VOICE_SILENCE` | 0.65 seconds of silence after speech, range 0.35–2. |
| `SIRIUS_VOICE_SPEAK_CONTENT` | false. Allow reading ordinary response text aloud. |

Run the simulated offline demo with
`.\.venv\Scripts\python.exe -m examples.synthetic_demo`.
The demo uses fake AI, desktop and voice providers and temporary SQLite data.

## Public web research

Type `web search <topic>`, `web research <topic>`, or `web read <public URL>`.
The default provider searches English Wikipedia without a key. For general
web search, set `SIRIUS_WEB_PROVIDER=brave` and export `SIRIUS_BRAVE_SEARCH_KEY`.
Set `SIRIUS_WEB_PROVIDER=off` to disable research. A search sends the typed
query to the provider. A page request sends the URL to its public host. If
Gemini is configured, research and page-reading may send the topic and bounded
public excerpts for an optional synthesis. Source URLs come from the search
or retrieval response. Offline synthesis falls back to excerpts and links.
The reader supports static HTML and plain text, limits sizes and redirects,
and rejects local destinations. It cannot render JavaScript-only pages.

## Application, privacy and release checks

The dashboard provides Conversation, Tasks, Reminders, Memory, Research,
Computer control and Settings. The server listens at `127.0.0.1:8765`.
The PWA can be installed in supported desktop browsers. Its service worker
caches the interface shell only. The responsive layout fits mobile screens.
Remote phone connectivity requires a separately verified HTTPS and pairing
configuration and remains disabled in the R2 candidate.

The optional personality setting `SIRIUS_PERSONALITY=calm` or `direct` changes
ordinary model response style. Personal data and credentials stay outside
browser storage. The `--hardware` launcher mode checks local capabilities and
then requests an explicit recording or playback choice. Use `--demo` for
synthetic data on port 8766.

Read the [user guide](docs/USER_GUIDE.md), [architecture](docs/ARCHITECTURE.md),
and [security and privacy](docs/SECURITY.md) for details. Follow the R2
[acceptance checklist](docs/R2_ACCEPTANCE.md) before publishing v0.6.0.
