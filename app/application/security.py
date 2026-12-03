"""Single-user loopback authentication and bounded session state."""

import hashlib
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from threading import Lock

from app.core.conversation import ConversationContext


COOKIE = "sirius_session"
SESSION_SECONDS = 12 * 60 * 60
PAIRING_SECONDS = 10 * 60


@dataclass
class Session:
    csrf: str
    expiry: float
    conversation: ConversationContext = field(default_factory=ConversationContext)
    history: deque = field(default_factory=lambda: deque(maxlen=36))
    requests: deque = field(default_factory=deque)
    lock: Lock = field(default_factory=Lock)
    voice: object = None
    ai_selection: str | None = None
    ai_client: object = None
    voice_lock: Lock = field(default_factory=Lock)
    stream_lock: Lock = field(default_factory=Lock)
    stream_cancel: object = None
    profile: str = ""
    persist_history: bool = False


class SessionStore:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = Lock()
        self._sessions = {}
        self._pairing = None
        self._expires = 0
        self._attempts = deque()

    def new_code(self):
        with self._lock:
            self._pairing = secrets.token_hex(10)
            self._expires = self._clock() + PAIRING_SECONDS
            return self._pairing

    def pair(self, supplied):
        with self._lock:
            now = self._clock()
            if not _budget(self._attempts, now, 8):
                raise PermissionError("Too many pairing attempts. Try again in a minute.")
            if (self._pairing is None or now >= self._expires
                    or not secrets.compare_digest(self._pairing.encode(), supplied.strip().lower().encode())):
                return None
            if len(self._sessions) >= 6:
                raise PermissionError("Too many local sessions. Sign out or restart SIRIUS.")
            self._pairing = None
            token = secrets.token_urlsafe(32)
            session = Session(secrets.token_urlsafe(24), now + SESSION_SECONDS, profile=profile_for(token))
            self._sessions[token] = session
            return token, session

    def authenticate(self, token):
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return None
            now = self._clock()
            if session.expiry <= now:
                self._sessions.pop(token, None)
                return None
            if not _budget(session.requests, now, 180):
                raise PermissionError("Too many requests. Try again shortly.")
            return session

    def revoke(self, token):
        with self._lock:
            session = self._sessions.pop(token, None)
        if session and session.voice:
            session.voice.shutdown()
        if session:
            with session.stream_lock:
                if session.stream_cancel is not None:
                    session.stream_cancel.set()
            session.conversation.actions.cancel()

    def shutdown(self):
        with self._lock:
            tokens = tuple(self._sessions)
        for token in tokens:
            self.revoke(token)


def profile_for(token):
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_matches(expected, supplied):
    return bool(supplied) and secrets.compare_digest(expected.encode(), supplied.encode())


def _budget(entries, now, limit):
    while entries and entries[0] <= now - 60:
        entries.popleft()
    if len(entries) >= limit:
        return False
    entries.append(now)
    return True
