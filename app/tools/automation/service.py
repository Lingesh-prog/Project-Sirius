"""Safe automation service layer for SIRIUS (Module 3.3).

The only SIRIUS layer that talks to the operating system, exposing exactly
two explicit actions:

- ``open_url``: open a validated http(s) URL in the user's default browser.
- ``launch_app``: start one of the fixed allowlisted applications.

The AI never calls this layer directly. Requests arrive only through
AgentLoop -> ToolRegistry -> core.tools validation, so this service receives
either a validated http(s) URL or one allowlist identifier. It never accepts
shell commands, command arguments, executable paths, or arbitrary
executables, and it re-checks both rules itself (defense in depth) before
any OS call. Launchers are injectable so tests never open real browsers or
start real applications.
"""

import ctypes
import os
import sys
from pathlib import Path
import webbrowser

from app.core.tools import (OPTIONAL_AUTOMATION_APPS, SAFE_AUTOMATION_APPS, TOOL_AUTOMATION_OPEN_URL,
                            normalize_app_name, validate_tool_request)


def open_url(url, open_url_fn=None):
    """Open a validated http(s) URL in the user's default browser.

    Returns True when the opener reported success and False when opening
    failed. Raises ValueError for anything that is not a well-formed
    http(s) URL.
    """
    _require_allowed_url(url)
    opener = open_url_fn if open_url_fn is not None else _open_in_browser
    try:
        return bool(opener(url))
    except Exception:
        # OS/browser failures never leak out of the service; the registry
        # executor turns this into a clean user-facing observation.
        return False


def launch_app(app, launch_fn=None, *, approved_apps=()):
    """Start one allowlisted application through its fixed executable.

    Returns True on success and False when launching failed. Raises
    ValueError for any identifier that is not on the safe allowlist.
    """
    canonical = _require_allowed_app(app, approved_apps)
    try:
        if canonical == "browser":
            return bool((launch_fn or _open_in_browser)("about:blank"))
        if canonical == "vscode":
            return bool((launch_fn or _launch_vscode)(OPTIONAL_AUTOMATION_APPS[canonical]["executable"]))
        executable = SAFE_AUTOMATION_APPS[canonical]["executable"]
        return bool((launch_fn or _launch_executable)(executable))
    except Exception:
        return False


def _require_allowed_url(url):
    """Re-check the URL rules at the OS boundary (defense in depth)."""
    if not isinstance(url, str) or url != url.strip():
        raise ValueError("A URL is required to open a link.")
    validate_tool_request(TOOL_AUTOMATION_OPEN_URL, {"url": url})


def _require_allowed_app(app, approved_apps=()):
    """Re-check the allowlist at the OS boundary; return the canonical id."""
    if not isinstance(app, str):
        raise ValueError(
            "That application is not on the SIRIUS automation allowlist."
        )
    canonical = normalize_app_name(app)
    if canonical not in SAFE_AUTOMATION_APPS and not (canonical in OPTIONAL_AUTOMATION_APPS and canonical in approved_apps):
        raise ValueError(
            "That application is not on the SIRIUS automation allowlist."
        )
    return canonical


def _open_in_browser(url):
    """Default browser opener; kept separate so tests can inject a fake."""
    return webbrowser.open(url)


def _launch_vscode(executable):
    if sys.platform != "win32" or executable != "Code.exe":
        return False
    locations = (("ProgramFiles", ()), ("LOCALAPPDATA", ("Programs",)))
    for variable, parent in locations:
        setting = os.environ.get(variable)
        if not setting:
            continue
        base = Path(setting)
        if not base.is_absolute() or len(base.drive) != 2 or base.drive[1] != ":":
            continue
        folder = base.joinpath(*parent, "Microsoft VS Code")
        try:
            candidate = (folder / executable).resolve(strict=True)
        except OSError:
            continue
        if candidate.parent == folder.resolve() and candidate.name.casefold() == "code.exe" and candidate.is_file():
            os.startfile(str(candidate))
            return True
    return False


def _launch_executable(executable):
    """Start one allowlisted executable with no shell and no arguments."""
    if sys.platform != "win32":
        return False
    directory = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < size < len(directory):
        return False
    os.startfile(str(Path(directory.value) / executable))
    return True