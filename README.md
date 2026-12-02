# Project SIRIUS

SIRIUS is a modular personal assistant for Windows. Start with a terminal and
a local SQLite database for tasks, reminders and explicit memory. An optional
Gemini adapter recognizes natural-language requests and proposes actions from
a fixed tool catalog.

## Start on Windows

From the repository root in PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

The dependency installation is needed for Gemini. Offline commands and the
offline tests use the Python standard library. SIRIUS reads the current
process environment. A .env file is a reference for values you manage locally
and is never loaded automatically. Export any desired settings in your shell.
Set `SIRIUS_GEMINI_API_KEY` using your local secret manager and optionally set
`$env:SIRIUS_GEMINI_MODEL` to an available Gemini model. The provider setting
`SIRIUS_AI_PROVIDER` defaults to `gemini`.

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

Gemini receives the current AI request, bounded prior context and eligible
tool results. `privacy memory on` explicitly opts the session into sending
relevant stored memories and enabling model memory queries. Memory sharing is
off at startup. Use the deterministic memory commands for local handling.
The terminal trace redacts string arguments. Use synthetic data for demos.

## Architecture and status

```mermaid
flowchart TD
    CLI[Terminal] --> CMD[Shared command boundary]
    CMD --> INT[Deterministic intents]
    CMD --> AG[Bounded agent] --> AI[Optional Gemini adapter]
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

Run the offline suite with
`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`.
Tests use temporary databases and fake providers and OS boundaries. See
[SIRIUS_CONTEXT.md](SIRIUS_CONTEXT.md) for development conventions and remaining
work.
