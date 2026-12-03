"""Session-scoped approval for actions with sensitive effects."""

import secrets
import time
from threading import Lock
from dataclasses import dataclass
from enum import Enum


class ActionKind(Enum):
    READ = "read"
    WRITE = "write"
    EXTERNAL = "external"
    CAPTURE = "capture"
    DESTRUCTIVE = "destructive"


def action_kind(tool):
    if tool.safety_tier.value == "destructive":
        return ActionKind.DESTRUCTIVE
    if tool.name == "desktop.capture_screen":
        return ActionKind.CAPTURE
    if tool.name.startswith(("desktop.", "automation.")):
        return ActionKind.EXTERNAL
    if tool.safety_tier.value == "state_modifying":
        return ActionKind.WRITE
    return ActionKind.READ


@dataclass(frozen=True)
class PendingAction:
    name: str
    token: str
    expires_at: float
    execute: object
    summary: str


class ActionSession:
    """Only a trusted input channel can redeem a single-use confirmation."""

    def __init__(self, *, clock=time.monotonic, ttl=90):
        self._clock = clock
        self._ttl = ttl
        self._pending = None
        self._lock = Lock()
        self.desktop_enabled = False
        self.desktop_target = None
        self.share_memory = False
        self.approved_apps = ()

    def propose(self, name, summary, execute):
        token = secrets.token_hex(8)
        with self._lock:
            self._pending = PendingAction(name, token, self._clock() + self._ttl, execute, summary)
        return f"{summary} To approve, type confirm {token}. To decline, type cancel."

    def pending(self):
        """Return approval details for the authenticated owner of this session."""
        with self._lock:
            pending = self._pending
            if pending is None or self._clock() >= pending.expires_at:
                self._pending = None
                return None
            return {"name": pending.name, "token": pending.token, "summary": pending.summary}

    def cancel(self):
        with self._lock:
            self._pending = None

    def confirm(self, token, *, trusted):
        if not trusted:
            return "Confirm this action through trusted text input."
        with self._lock:
            pending = self._pending
            if pending is None:
                return "There is no pending action."
            if self._clock() >= pending.expires_at:
                self._pending = None
                return "That confirmation expired."
            if not secrets.compare_digest(token.encode(), pending.token.encode()):
                return "That confirmation does not match the pending action."
            self._pending = None
        return pending.execute()
