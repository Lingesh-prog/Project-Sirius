# Security and privacy

## R2 desktop companion and screen context

The companion uses a separate WebView2 profile with regular one-time pairing, local
origin and CSRF checks. The native bridge exposes only bounded window operations. An authenticated
session can deliberately issue a single-use code for a second local window.
Automatic provider selection stays local. Gemini-to-Ollama fallback is
session opt-in and applies only to tool-free explanations before cloud text has
appeared. The global shortcut summons the companion and listens only for its registered chord.
The tray starts a microphone turn only after a deliberate command. Microphone mute,
Stop and Exit cancel active recording. Startup with Windows remains manual.

**Explain approved window** requires a selected target and separate trusted approval.
The visual path asks the approved application to render its client area in
memory, revalidates its identity, and runs Windows OCR locally. The render
request does not change focus or copy pixels from the desktop. An enabled local Ollama model can explain bounded OCR text
in a tool-free call. Images and OCR text remain on this machine, outside the persisted
conversation and personal memory. Approved accessibility inspection returns only
visible control names and identifiers, and excludes password controls. This workflow
is separate from the existing explicit screenshot-save action.

## Loopback perimeter and sessions

SIRIUS binds to IPv4 loopback. Private HTTP routes require local pairing.
Remembered browsers are opt-in with seven-day trust. Only token hashes are
stored in SQLite. Restarted sessions generate fresh CSRF tokens and reset
sensitive action grants. Sign-out revokes the browser token. Local transcript
persistence is separately opt-in and clearable in Conversation.
State-changing requests require both a same-origin browser request and an
anti-CSRF token. Host validation, bounded JSON requests, route-specific public
assets, rate limits and a restrictive content policy reduce local browser risks.
The application has no LAN listener, firewall changes or public service.
Cross-device access needs a separately verified HTTPS deployment and revocable
device pairing. It remains disabled.

Pairing codes are shown intentionally in the local launcher console. Browser
sessions use a host-only HttpOnly cookie and retain the CSRF token in page
memory. Private responses use `Cache-Control: no-store`. Conversation data,
record details and credentials stay out of the service-worker cache and local
browser storage. Optional Gemini keys entered in Settings are held for the backend session and
are never returned to the browser. The existing SQLite database is local and relies on Windows
user-account and filesystem permissions.

The assistant authorizes external side effects, captures and destructive
operations at the application boundary. It consumes approvals once and checks
that desktop input still has the approved window. Desktop access defaults to off.
The Windows input APIs leave a residual race between foreground verification
and dispatch. Use a disposable target during native acceptance. Screenshots
remain local and have bounded retention with cleanup on normal exit.

The public-web client accepts HTTP(S) on standard ports and validates and pins
DNS addresses at each hop. It rejects mixed public/private DNS results,
private addresses, local aliases, credentials, insecure HTTPS downgrades and
unsupported payloads. It caps time, redirects and bytes and never executes
downloaded scripts. Only the user-supplied research input is sent to the
search provider. With Gemini configured, the isolated synthesis receives
bounded public excerpts and the topic. It has no action or data tools.
Sources displayed in the app come from provider results or retrieved pages.
Source links intentionally let the browser navigate to public third-party sites.

A user click starts a short laptop microphone recording. Audio stays in
memory and Vosk recognizes it locally. Sending recognized text to the selected provider is independently
opt-in and sends transcribed text when selected. Spoken replies default to
short acknowledgments with no tool trace. Approvals and configuration changes
require trusted text or a paired UI action.
