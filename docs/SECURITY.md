# Security and privacy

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
