# SIRIUS v0.5 architecture

```mermaid
flowchart TD
    Browser[Responsive PWA] --> Loopback[FastAPI on 127.0.0.1]
    Loopback --> Session[Browser session and CSRF checks]
    Session --> Command[Shared command interface]
    Terminal[Terminal CLI] --> Command
    Voice[Manual PortAudio and Vosk input] --> Command
    Command --> Intent[Deterministic intent router]
    Command --> Agent[Bounded Gemini agent]
    Agent --> Registry[Validation and tool registry]
    Command --> Research[Explicit public research]
    Research --> HTTP[DNS-pinned HTTP reader and search providers]
    Research --> Summary[Optional isolated Gemini synthesis]
    Intent --> Services[Task, reminder and memory services]
    Registry --> Services
    Registry --> Approval[Session-bound action approval]
    Approval --> Desktop[Authorized Windows desktop and app operations]
    Services --> SQLite[(SQLite)]
    Scheduler[Single scheduler per database] --> Services
    Scheduler --> Loopback
    Command --> Output[Text and optional Windows SAPI speech]
```

The CLI and application start the same lifecycle lock for a database. The browser
uses a host-only HttpOnly session cookie and an in-memory CSRF token. Chat history
and approvals are per session. Structured research returns source URL, title and
excerpt independently of the generated synthesis. The application shell, icons,
JavaScript and CSS are the only service-worker cache entries.

The browser server uses FastAPI and Uvicorn with a static same-origin interface.
There is no Electron or resident Windows service. Audio and provider dependencies
load on use. The scheduler runs while the application process is open. Its
notifications appear in the dashboard and through an in-app notification check.
