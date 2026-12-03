"""Controlled desktop service layer for SIRIUS (Module 3.4).

The service between the validated tool requests and the Windows backend.
It resolves window NAME targets through its own window discovery (the AI
never supplies raw handles), re-checks every rule at the OS boundary
(defense in depth), chooses the screenshot location itself, and turns every
failure into a clean, deterministic result the agent loop can report.

The AI never calls this layer directly. Requests arrive only through
AgentLoop -> ToolRegistry -> core.tools validation, and the backend methods
are injectable so tests never touch a real desktop.
"""

import atexit
import sys
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from app.core.tools import (
    ALLOWED_DESKTOP_KEYS,
    DESKTOP_MODIFIER_KEYS,
    MAX_TYPE_TEXT_CHARS,
    MAX_WINDOW_TARGET_CHARS,
)

# Bounded result set: the tool reports at most this many window titles so a
# single observation can never flood the agent context.
MAX_LISTED_WINDOWS = 20
MAX_CAPTURES = 5
_capture_directories = {}
_approved_target = ContextVar("sirius_desktop_target", default=None)


@dataclass(frozen=True)
class WindowTarget:
    title: str
    handle: int
    identity: object


def capability_status():
    if _backend is not None:
        return "available"
    if sys.platform != "win32":
        return "unsupported platform"
    try:
        _get_backend()
    except (AttributeError, OSError, RuntimeError):
        return "unavailable"
    return "available"


def select_target(window, backend=None):
    _require_window_target(window)
    backend = backend if backend is not None else _get_backend()
    match = _match_windows(window, backend.list_windows())
    if match is None:
        raise ValueError("No window matches that title. Use a more specific title.")
    title, handle = match
    identity = backend.window_identity(handle)
    if identity is None:
        raise ValueError("The window identity could not be verified.")
    return WindowTarget(title, handle, identity)


@contextmanager
def use_target(target):
    marker = _approved_target.set(target)
    try:
        yield
    finally:
        _approved_target.reset(marker)


def _validate_target(backend, window=None, *, foreground=False, point=None):
    target = _approved_target.get()
    if target is None:
        return None
    if backend.window_identity(target.handle) != target.identity:
        raise ValueError("The approved window is closed, changed, or unavailable.")
    if window is not None:
        match = _match_windows(window, backend.list_windows())
        if match is None or match[1] != target.handle:
            raise ValueError("The requested window is outside the approved target.")
    if foreground and backend.active_handle() != target.handle:
        raise ValueError("The approved window is no longer in the foreground.")
    if point is not None and not backend.point_in_window(target.handle, *point):
        raise ValueError("The coordinates are outside the approved window.")
    return target


@contextmanager
def _input_target(backend, point=None):
    target = _validate_target(backend, foreground=True, point=point)
    if target is None or not hasattr(backend, "guard_input"):
        yield
        return
    with backend.guard_input(lambda: _validate_target(backend, foreground=True, point=point)):
        yield


def foreground_handle():
    return _get_backend().active_handle()


def prepare_input(previous_foreground):
    backend = _get_backend()
    target = _validate_target(backend)
    current = backend.active_handle()
    if current != previous_foreground:
        raise ValueError("The foreground window changed. Request the action again.")
    if target is None:
        raise ValueError("An approved window is required.")
    if current != target.handle and not backend.focus_window(target.handle):
        raise ValueError("The approved window could not be focused.")
    _validate_target(backend, foreground=True)


def cleanup_captures():
    for directory in _capture_directories.values():
        try:
            for capture in directory.glob("*.bmp"):
                capture.unlink(missing_ok=True)
            directory.rmdir()
        except OSError:
            continue
    _capture_directories.clear()


atexit.register(cleanup_captures)


def list_windows(backend=None):
    """Return visible window titles, sorted, de-duplicated, and bounded."""
    backend = backend if backend is not None else _get_backend()
    titles = sorted(
        {
            title.strip() for title, _handle in backend.list_windows()
            if isinstance(title, str) and title.strip()
        }, key=lambda title: (title.casefold(), title)
    )
    return titles[:MAX_LISTED_WINDOWS]


def get_active_window(backend=None):
    """Return the active window title, or None when none is available."""
    backend = backend if backend is not None else _get_backend()
    return backend.get_active_window()


def focus_window(window, backend=None):
    """Focus the first window whose title contains *window* (case-insensitive).

    Returns ``(status, title)`` where status is ``"ok"`` (title is the
    matched window), ``"not_found"``, or ``"failed"``. Raises ValueError
    for an invalid window target.
    """
    backend = backend if backend is not None else _get_backend()
    _require_window_target(window)
    approved = _validate_target(backend, window)
    match = (approved.title, approved.handle) if approved else _match_windows(window, backend.list_windows())
    if match is None:
        return ("not_found", None)
    title, handle = match
    if backend.focus_window(handle):
        return ("ok", title)
    return ("failed", None)


def minimize_window(window, backend=None):
    backend = backend if backend is not None else _get_backend()
    _require_window_target(window)
    approved = _validate_target(backend, window)
    match = (approved.title, approved.handle) if approved else _match_windows(window, backend.list_windows())
    if match is None:
        return ("not_found", None)
    title, handle = match
    if backend.minimize_window(handle):
        return ("ok", title)
    return ("failed", None)


def maximize_window(window, backend=None):
    backend = backend if backend is not None else _get_backend()
    _require_window_target(window)
    approved = _validate_target(backend, window)
    match = (approved.title, approved.handle) if approved else _match_windows(window, backend.list_windows())
    if match is None:
        return ("not_found", None)
    title, handle = match
    if backend.maximize_window(handle):
        return ("ok", title)
    return ("failed", None)


def press_key(key, backend=None):
    """Press one allowlisted key. Returns True on success."""
    backend = backend if backend is not None else _get_backend()
    key = _require_allowed_key(key)
    _require_target_shortcut([key])
    with _input_target(backend):
        return bool(backend.press_key(key))


def hotkey(keys, backend=None):
    """Press a validated key combination such as ``ctrl+s``."""
    backend = backend if backend is not None else _get_backend()
    key_names = _require_allowed_hotkey(keys)
    _require_target_shortcut(key_names)
    with _input_target(backend):
        return bool(backend.hotkey(key_names))


def type_text(text, backend=None):
    """Type the requested text into the active window."""
    backend = backend if backend is not None else _get_backend()
    _require_type_text(text)
    with _input_target(backend):
        return bool(backend.type_text(text))


def move_mouse(x, y, backend=None):
    """Move the mouse to whole-number screen coordinates."""
    backend = backend if backend is not None else _get_backend()
    _require_coordinate(x, "x")
    _require_coordinate(y, "y")
    with _input_target(backend, (x, y)):
        return bool(backend.move_mouse(x, y))


def click(x, y, backend=None):
    """Click once at the requested coordinates."""
    backend = backend if backend is not None else _get_backend()
    _require_coordinate(x, "x")
    _require_coordinate(y, "y")
    with _input_target(backend, (x, y)):
        return bool(backend.click(x, y))


def double_click(x, y, backend=None):
    """Double-click at the requested coordinates."""
    backend = backend if backend is not None else _get_backend()
    _require_coordinate(x, "x")
    _require_coordinate(y, "y")
    with _input_target(backend, (x, y)):
        return bool(backend.double_click(x, y))


def read_controls(reader, backend=None):
    backend = backend if backend is not None else _get_backend()
    target = _validate_target(backend)
    if target is None:
        raise ValueError("Select an approved window before inspecting its controls.")
    result = reader(target)
    _validate_target(backend)
    return result


def is_browser_target(target, backend=None):
    backend = backend if backend is not None else _get_backend()
    with use_target(target):
        _validate_target(backend)
        executable = backend.window_executable(target.handle)
        _validate_target(backend)
    return executable in {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}


def capture_for_review(backend=None):
    """Capture only the confirmed foreground client area and keep it in memory."""
    backend = backend if backend is not None else _get_backend()
    target = _validate_target(backend, foreground=True)
    if target is None:
        raise ValueError("Select an approved window before reviewing its contents.")
    bitmap = backend.capture_bitmap(target.handle, max_pixels=16_000_000)
    _validate_target(backend, foreground=True)
    return bitmap


def capture_screen(backend=None):
    """Capture the screen into a controlled temp-directory BMP.

    Returns the written file path, or None when the capture failed. The
    service chooses the location; nothing about the request can redirect
    the write target.
    """
    backend = backend if backend is not None else _get_backend()
    target = _validate_target(backend, foreground=True)
    root = Path(tempfile.gettempdir()).resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[3]):
        raise ValueError("Screenshots require a temporary directory outside the repository.")
    path = None
    try:
        directory = _capture_directories.get(root)
        if directory is None or not directory.is_dir():
            directory = Path(tempfile.mkdtemp(prefix="sirius_screenshots-", dir=root))
            _capture_directories[root] = directory
        captures = sorted(directory.glob("*.bmp"), key=lambda file: (file.stat().st_mtime_ns, file.name))
        for old in captures[:max(0, len(captures) - MAX_CAPTURES + 1)]:
            old.unlink()
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".bmp", delete=False) as output:
            path = Path(output.name)
        success = backend.capture_window(target.handle, path) if target else backend.capture_screen(path)
        if success:
            return str(path)
    except (OSError, RuntimeError):
        pass
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    return None


def _match_windows(target, windows):
    """Return a unique title match; require precision for ambiguous matches."""
    needle = target.strip().casefold()
    matching = [(title, handle) for title, handle in windows
                if isinstance(title, str) and needle in title.strip().casefold()]
    exact = [item for item in matching if item[0].strip().casefold() == needle]
    candidates = exact or matching
    if len(candidates) > 1:
        raise ValueError("More than one window matches. Use a unique title.")
    return candidates[0] if candidates else None


def _get_backend():
    """Build the real Windows backend lazily, once, on Windows only."""
    global _backend
    if _backend is None:
        from app.tools.desktop.backend import WindowsDesktopBackend

        _backend = WindowsDesktopBackend()
    return _backend


_backend = None


def _require_window_target(window):
    if not isinstance(window, str) or not window.strip():
        raise ValueError("A window title is required.")
    if len(window.strip()) > MAX_WINDOW_TARGET_CHARS:
        raise ValueError(
            f"A window title can be at most {MAX_WINDOW_TARGET_CHARS} "
            "characters."
        )


def _require_allowed_key(key):
    if (
        not isinstance(key, str)
        or key.strip().lower() not in ALLOWED_DESKTOP_KEYS
    ):
        raise ValueError("That key is not on the SIRIUS keyboard allowlist.")
    return key.strip().lower()


def _require_allowed_hotkey(keys):
    if not isinstance(keys, str):
        raise ValueError("That key combination is not allowed.")
    parts = [part.strip().lower() for part in keys.split("+")]
    if (
        any(not part for part in parts)
        or len(parts) != len(set(parts))
        or not 2 <= len(parts) <= 3
    ):
        raise ValueError("That key combination is not allowed.")
    modifiers = [part for part in parts if part in DESKTOP_MODIFIER_KEYS]
    plain = [part for part in parts if part not in DESKTOP_MODIFIER_KEYS]
    if len(plain) != 1 or len(modifiers) != len(parts) - 1:
        raise ValueError("That key combination is not allowed.")
    if any(part not in ALLOWED_DESKTOP_KEYS for part in parts):
        raise ValueError("That key combination is not allowed.")
    return parts


def _require_target_shortcut(keys):
    if _approved_target.get() is None:
        return
    # Global system shortcuts can act beyond the approved client window.
    if set(keys) & {"win", "alt", "printscreen"} or ("ctrl" in keys and "esc" in keys):
        raise ValueError("System-wide shortcuts are unavailable for approved window input.")


def _require_type_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text to type is required.")
    if len(text) > MAX_TYPE_TEXT_CHARS:
        raise ValueError(
            f"Text to type can be at most {MAX_TYPE_TEXT_CHARS} characters."
        )


def _require_coordinate(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            f"Coordinate {name} must be a whole number of at least 0."
        )