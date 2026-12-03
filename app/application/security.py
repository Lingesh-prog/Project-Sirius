"""Single-user loopback authentication and bounded session state."""

import hashlib
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from threading import Lock

from app.core.conversation import ConversationContext


COOKIE = "sirius_session"
SESSION_SECONDS = 12 * 60 * 60
PAIRING_SECONDS = 10 * 60
TRUST_SECONDS = 7 * 24 * 60 * 60
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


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
    ai_fallback: object = None
    voice_lock: Lock = field(default_factory=Lock)
    stream_lock: Lock = field(default_factory=Lock)
    stream_cancel: object = None
    stream_id: str | None = None
    voice_stream_id: str | None = None
    voice_stream_cancel: object = None
    profile: str = ""
    persist_history: bool = False
    remembered: bool = False


class SessionStore:
    def __init__(self, clock=time.monotonic, *, wall_clock=time.time, durable=None, on_resume=None):
        self._clock = clock
        self._wall_clock = wall_clock
        self._durable = durable
        self._on_resume = on_resume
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

    def pair(self, supplied, remember=False):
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
            if remember and self._durable is not None:
                self._remember(session, now)
            self._sessions[token] = session
            return token, session

    def _remember(self, session, now):
        self._durable.trust_browser(session.profile, self._wall_clock() + TRUST_SECONDS)
        session.expiry = now + TRUST_SECONDS
        session.remembered = True

    def remember(self, token):
        with self._lock:
            session = self._sessions.get(token)
            now = self._clock()
            if self._durable is None or session is None or session.expiry <= now:
                return False
            self._remember(session, now)
            return True

    def _resume(self, token, now):
        if self._durable is None or len(self._sessions) >= 6:
            return None
        profile = profile_for(token)
        expiry = self._durable.browser_expiry(profile)
        if expiry is None:
            return None
        left = min(expiry - self._wall_clock(), TRUST_SECONDS)
        if left <= 0:
            self._durable.revoke_browser(profile)
            return None
        session = Session(secrets.token_urlsafe(24), now + left, profile=profile, remembered=True)
        if self._on_resume is not None:
            self._on_resume(session)
        self._sessions[token] = session
        return session

    def authenticate(self, token):
        if not isinstance(token, str) or not _TOKEN_PATTERN.fullmatch(token):
            return None
        with self._lock:
            now = self._clock()
            session = self._sessions.get(token) or self._resume(token, now)
            if session is None:
                return None
            if session.expiry <= now:
                self._sessions.pop(token, None)
                if session.remembered:
                    self._durable.revoke_browser(session.profile)
                _end_session(session)
                return None
            if not _budget(session.requests, now, 180):
                raise PermissionError("Too many requests. Try again shortly.")
            return session

    def revoke(self, token):
        with self._lock:
            session = self._sessions.pop(token, None)
            if session and session.remembered:
                self._durable.revoke_browser(session.profile)
        if session:
            _end_session(session)

    def shutdown(self):
        with self._lock:
            sessions = tuple(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            _end_session(session)


def _end_session(session):
    with session.stream_lock:
        if session.stream_cancel is not None:
            session.stream_cancel.set()
        if session.voice_stream_cancel is not None:
            session.voice_stream_cancel.set()
    if session.voice:
        session.voice.shutdown()
    session.conversation.actions.cancel()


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
