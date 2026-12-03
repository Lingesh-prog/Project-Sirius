"""Explicit SIRIUS tools, plus the validation and safety layer for AI requests.

The LLM can only *request* one of the tools defined here. Requests are parsed
from the model's JSON reply and validated before any service is called.
Destructive tools are never executed from the AI path; they always produce a
user confirmation prompt instead.

Automation tools (automation.open_url, automation.launch_app) are validated
here as well: only well-formed http/https URLs and identifiers from the fixed
application allowlist can ever pass this layer (Module 3.3). Desktop tools
(desktop.*) are validated here too: window targets are bounded strings, keys
and hotkeys come from a fixed key-name allowlist, typed text is bounded, and
mouse coordinates are whole numbers (Module 3.4).
"""

from datetime import datetime
import json
import re
from urllib.parse import urlsplit


TOOL_TASKS_ADD = "tasks.add"
TOOL_TASKS_LIST = "tasks.list"
TOOL_TASKS_COMPLETE = "tasks.complete"
TOOL_TASKS_UPDATE = "tasks.update"
TOOL_TASKS_DELETE = "tasks.delete"
TOOL_REMINDERS_ADD = "reminders.add"
TOOL_REMINDERS_LIST = "reminders.list"
TOOL_REMINDERS_COMPLETE = "reminders.complete"
TOOL_REMINDERS_DELETE = "reminders.delete"
TOOL_MEMORY_SAVE = "memory.save"
TOOL_MEMORY_LIST = "memory.list"
TOOL_MEMORY_SEARCH = "memory.search"
TOOL_MEMORY_DELETE = "memory.delete"
TOOL_AUTOMATION_OPEN_URL = "automation.open_url"
TOOL_AUTOMATION_LAUNCH_APP = "automation.launch_app"
TOOL_DESKTOP_LIST_WINDOWS = "desktop.list_windows"
TOOL_DESKTOP_GET_ACTIVE_WINDOW = "desktop.get_active_window"
TOOL_DESKTOP_FOCUS_WINDOW = "desktop.focus_window"
TOOL_DESKTOP_MINIMIZE_WINDOW = "desktop.minimize_window"
TOOL_DESKTOP_MAXIMIZE_WINDOW = "desktop.maximize_window"
TOOL_DESKTOP_PRESS_KEY = "desktop.press_key"
TOOL_DESKTOP_HOTKEY = "desktop.hotkey"
TOOL_DESKTOP_TYPE_TEXT = "desktop.type_text"
TOOL_DESKTOP_MOVE_MOUSE = "desktop.move_mouse"
TOOL_DESKTOP_CLICK = "desktop.click"
TOOL_DESKTOP_DOUBLE_CLICK = "desktop.double_click"
TOOL_DESKTOP_CAPTURE_SCREEN = "desktop.capture_screen"

# Tools that permanently remove data. Requests for these from the AI path are
# never executed directly; the user must confirm with an explicit command.
DESTRUCTIVE_TOOLS = frozenset(
    {TOOL_TASKS_DELETE, TOOL_REMINDERS_DELETE, TOOL_MEMORY_DELETE}
)

# Tools that change existing data and must receive at least one update field.
UPDATE_FIELD_TOOLS = frozenset({TOOL_TASKS_UPDATE})

TEXT_ARGUMENT = "text"
ID_ARGUMENT = "id"
PRIORITY_ARGUMENT = "priority"
DATETIME_ARGUMENT = "datetime"
DATE_TEXT_ARGUMENT = "date_text"
URL_ARGUMENT = "url"
APP_ARGUMENT = "app"
WINDOW_ARGUMENT = "window"
KEY_ARGUMENT = "key"
HOTKEY_ARGUMENT = "hotkey"
TEXT_INPUT_ARGUMENT = "text_input"
INTEGER_ARGUMENT = "integer"

TOOL_ARGUMENT_SPECS = {
    TOOL_TASKS_ADD: {
        "title": (True, TEXT_ARGUMENT),
        "description": (False, TEXT_ARGUMENT),
        "due_date": (False, DATE_TEXT_ARGUMENT),
        "priority": (False, PRIORITY_ARGUMENT),
    },
    TOOL_TASKS_LIST: {},
    TOOL_TASKS_COMPLETE: {"task_id": (True, ID_ARGUMENT)},
    TOOL_TASKS_UPDATE: {
        "task_id": (True, ID_ARGUMENT),
        "title": (False, TEXT_ARGUMENT),
        "description": (False, TEXT_ARGUMENT),
        "due_date": (False, DATE_TEXT_ARGUMENT),
        "priority": (False, PRIORITY_ARGUMENT),
    },
    TOOL_TASKS_DELETE: {"task_id": (True, ID_ARGUMENT)},
    TOOL_REMINDERS_ADD: {
        "text": (True, TEXT_ARGUMENT),
        "remind_at": (True, DATETIME_ARGUMENT),
    },
    TOOL_REMINDERS_LIST: {},
    TOOL_REMINDERS_COMPLETE: {"reminder_id": (True, ID_ARGUMENT)},
    TOOL_REMINDERS_DELETE: {"reminder_id": (True, ID_ARGUMENT)},
    TOOL_MEMORY_SAVE: {
        "key": (True, TEXT_ARGUMENT),
        "value": (True, TEXT_ARGUMENT),
    },
    TOOL_MEMORY_LIST: {},
    TOOL_MEMORY_SEARCH: {"query": (True, TEXT_ARGUMENT)},
    TOOL_MEMORY_DELETE: {"memory_id": (True, ID_ARGUMENT)},
    TOOL_AUTOMATION_OPEN_URL: {"url": (True, URL_ARGUMENT)},
    TOOL_AUTOMATION_LAUNCH_APP: {"app": (True, APP_ARGUMENT)},
    TOOL_DESKTOP_LIST_WINDOWS: {},
    TOOL_DESKTOP_GET_ACTIVE_WINDOW: {},
    TOOL_DESKTOP_CAPTURE_SCREEN: {},
    TOOL_DESKTOP_FOCUS_WINDOW: {"window": (True, WINDOW_ARGUMENT)},
    TOOL_DESKTOP_MINIMIZE_WINDOW: {"window": (True, WINDOW_ARGUMENT)},
    TOOL_DESKTOP_MAXIMIZE_WINDOW: {"window": (True, WINDOW_ARGUMENT)},
    TOOL_DESKTOP_PRESS_KEY: {"key": (True, KEY_ARGUMENT)},
    TOOL_DESKTOP_HOTKEY: {"keys": (True, HOTKEY_ARGUMENT)},
    TOOL_DESKTOP_TYPE_TEXT: {"text": (True, TEXT_INPUT_ARGUMENT)},
    TOOL_DESKTOP_MOVE_MOUSE: {
        "x": (True, INTEGER_ARGUMENT),
        "y": (True, INTEGER_ARGUMENT),
    },
    TOOL_DESKTOP_CLICK: {
        "x": (True, INTEGER_ARGUMENT),
        "y": (True, INTEGER_ARGUMENT),
    },
    TOOL_DESKTOP_DOUBLE_CLICK: {
        "x": (True, INTEGER_ARGUMENT),
        "y": (True, INTEGER_ARGUMENT),
    },
}

VALID_PRIORITIES = ("low", "medium", "high")

# Module 3.3 safe automation allowlist: the only applications SIRIUS can
# launch, each with its fixed Windows executable. Validation accepts exactly
# these identifiers (case-insensitively) and nothing else -- no paths, no
# shell commands, no arguments, and no arbitrary executables.
SAFE_AUTOMATION_APPS = {
    "notepad": {"display_name": "Notepad", "executable": "notepad.exe"},
    "calculator": {"display_name": "Calculator", "executable": "calc.exe"},
}

OPTIONAL_AUTOMATION_APPS = {
    "vscode": {"display_name": "Visual Studio Code", "executable": "Code.exe"},
    "browser": {"display_name": "default browser", "executable": None},
}


def normalize_app_name(name):
    name = " ".join(name.casefold().split())
    return {"vs code": "vscode", "visual studio code": "vscode", "default browser": "browser",
            "my browser": "browser", "calc": "calculator"}.get(name, name)


# The only URL schemes the automation layer may open; every other scheme
# (file, javascript, data, custom protocol handlers, ...) is rejected before
# any OS call happens.
ALLOWED_URL_SCHEMES = ("http", "https")

# Module 3.4 controlled desktop interaction. Keyboard input is restricted to
# this fixed key-name allowlist (the desktop service maps names to virtual
# keys and re-checks membership at the OS boundary). A hotkey combines
# exactly one non-modifier key with one or two modifiers. Typed text and
# window targets are strictly bounded so a single action can never flood the
# OS or the agent context. Mouse coordinates must be whole numbers; the
# desktop service re-checks screen bounds at the OS boundary.
_ALLOWED_DESKTOP_KEY_NAMES = (
    "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m",
    "n", "o", "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z",
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
    "enter", "tab", "esc", "space", "backspace", "delete", "insert",
    "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
    "ctrl", "alt", "shift", "win", "printscreen",
)
ALLOWED_DESKTOP_KEYS = frozenset(_ALLOWED_DESKTOP_KEY_NAMES)
DESKTOP_MODIFIER_KEYS = frozenset({"ctrl", "alt", "shift", "win"})
MAX_TYPE_TEXT_CHARS = 500
MAX_WINDOW_TARGET_CHARS = 200


class ToolValidationError(ValueError):
    """A tool request failed the validation/safety layer."""


class ToolResponseError(ValueError):
    """The AI reply could not be parsed into a tool request."""


def parse_tool_response(text):
    """Extract one ``{"tool": ..., "arguments": {...}}`` request from an AI reply.

    Returns ``(None, {})`` when the AI explicitly reports that the request
    matches no SIRIUS tool.
    """
    if not isinstance(text, str) or not text.strip():
        raise ToolResponseError("The AI returned an empty response.")

    match = re.search(r"\{.*\}", text.strip(), flags=re.DOTALL)
    if match is None:
        raise ToolResponseError("The AI response did not contain a JSON object.")

    try:
        request = json.loads(match.group(0))
    except json.JSONDecodeError as error:
        raise ToolResponseError("The AI response was not valid JSON.") from error

    if not isinstance(request, dict):
        raise ToolResponseError("The AI response must be one JSON object.")

    tool = request.get("tool")
    arguments = request.get("arguments", {})

    if "tool" in request and tool is None:
        return None, {}
    if not isinstance(tool, str) or not tool.strip():
        raise ToolResponseError("The AI response is missing a tool name.")
    if not isinstance(arguments, dict):
        raise ToolResponseError("Tool arguments must be a JSON object.")

    return tool.strip(), arguments


def validate_tool_request(tool, arguments):
    """Validate a tool request and return its normalized arguments.

    Raises ``ToolValidationError`` for unknown tools, unknown arguments,
    missing required arguments, or values of the wrong shape. Normalization
    happens before any service is called.
    """
    if tool not in TOOL_ARGUMENT_SPECS:
        raise ToolValidationError(f"Unknown tool '{tool}'.")

    if not isinstance(arguments, dict):
        raise ToolValidationError("Tool arguments must be a JSON object.")

    spec = TOOL_ARGUMENT_SPECS[tool]
    for name in arguments:
        if name not in spec:
            raise ToolValidationError(f"Unknown argument '{name}' for tool '{tool}'.")

    normalized = {}
    for name, (required, kind) in spec.items():
        value = arguments.get(name)
        if tool == TOOL_TASKS_UPDATE and name == "due_date" and name in arguments:
            from app.tools.tasks.service import normalize_deadline

            try:
                normalized[name] = normalize_deadline(value)
            except ValueError as error:
                raise ToolValidationError(str(error)) from error
            continue
        if value is None or (isinstance(value, str) and not value.strip()):
            if required:
                raise ToolValidationError(
                    f"Missing required argument '{name}' for tool '{tool}'."
                )
            continue
        normalized[name] = _coerce_argument(tool, name, kind, value)

    if tool in UPDATE_FIELD_TOOLS:
        update_fields = [
            name for name, (required, _kind) in spec.items() if not required
        ]
        if not any(name in normalized for name in update_fields):
            raise ToolValidationError(
                f"At least one field to update must be supplied for tool '{tool}'."
            )

    return normalized


def build_tool_catalog(available_names=None):
    """Return a short catalog of the allowed tools for the AI system prompt."""
    hints = {
        TEXT_ARGUMENT: "<text>",
        ID_ARGUMENT: "<id>",
        PRIORITY_ARGUMENT: "Low|Medium|High",
        DATETIME_ARGUMENT: "<YYYY-MM-DDTHH:MM>",
        DATE_TEXT_ARGUMENT: "<YYYY-MM-DD or null>",
        URL_ARGUMENT: "<http or https URL>",
        APP_ARGUMENT: "<allowlisted app>",
        WINDOW_ARGUMENT: "<window title>",
        KEY_ARGUMENT: "<key name>",
        HOTKEY_ARGUMENT: "<key+key>",
        TEXT_INPUT_ARGUMENT: "<text to type>",
        INTEGER_ARGUMENT: "<whole number>",
    }

    lines = []
    for tool, spec in TOOL_ARGUMENT_SPECS.items():
        if available_names is not None and tool not in available_names:
            continue
        if not spec:
            lines.append(f"- {tool}()")
            continue
        parts = [
            f"{name}: {hints[kind]}" + ("" if required else " (optional)")
            for name, (required, kind) in spec.items()
        ]
        lines.append(f"- {tool}({', '.join(parts)})")
    return "\n".join(lines)


def _coerce_argument(tool, name, kind, value):
    if kind in (TEXT_ARGUMENT, DATE_TEXT_ARGUMENT):
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ToolValidationError(f"Argument '{name}' of '{tool}' must be text.")
        return str(value).strip()

    if kind == ID_ARGUMENT:
        if isinstance(value, bool):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a whole number."
            )
        if isinstance(value, int) and 0 < value <= 2**63 - 1:
            return value
        if isinstance(value, str) and value.strip().isascii() and value.strip().isdecimal() and len(value.strip()) <= 18:
            return int(value.strip())
        raise ToolValidationError(
            f"Argument '{name}' of '{tool}' must be a whole number."
        )

    if kind == PRIORITY_ARGUMENT:
        if not isinstance(value, str) or value.strip().lower() not in VALID_PRIORITIES:
            allowed = ", ".join(priority.capitalize() for priority in VALID_PRIORITIES)
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be {allowed}."
            )
        return value.strip().lower().capitalize()

    if kind == DATETIME_ARGUMENT:
        if not isinstance(value, str) or ("T" not in value and " " not in value):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be an ISO datetime "
                "like 2026-09-01T10:00."
            )
        try:
            datetime.fromisoformat(value)
        except ValueError as error:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be an ISO datetime "
                "like 2026-09-01T10:00."
            ) from error
        return value

    if kind == URL_ARGUMENT:
        if isinstance(value, bool) or not isinstance(value, str):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a URL string."
            )
        return _coerce_url(tool, name, value.strip())

    if kind == APP_ARGUMENT:
        if isinstance(value, bool) or not isinstance(value, str):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be an application name."
            )
        identifier = normalize_app_name(value)
        known = SAFE_AUTOMATION_APPS | OPTIONAL_AUTOMATION_APPS
        if identifier not in known:
            allowed = ", ".join(
                f"{info['display_name']} ({app_name})"
                for app_name, info in sorted(known.items())
            )
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be one of the applications "
                f"SIRIUS can launch: {allowed}."
            )
        return identifier

    if kind == WINDOW_ARGUMENT:
        if isinstance(value, bool) or not isinstance(value, str):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a window title."
            )
        cleaned = value.strip()
        if not cleaned:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must not be empty."
            )
        if len(cleaned) > MAX_WINDOW_TARGET_CHARS:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be at most "
                f"{MAX_WINDOW_TARGET_CHARS} characters."
            )
        return cleaned

    if kind == KEY_ARGUMENT:
        if isinstance(value, bool) or not isinstance(value, str):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a key name."
            )
        key_name = value.strip().lower()
        if key_name not in ALLOWED_DESKTOP_KEYS:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be one of the allowed "
                f"key names: {', '.join(sorted(ALLOWED_DESKTOP_KEYS))}."
            )
        return key_name

    if kind == HOTKEY_ARGUMENT:
        if isinstance(value, bool) or not isinstance(value, str):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a key combination "
                "like ctrl+s."
            )
        parts = [part.strip().lower() for part in value.split("+")]
        if any(not part for part in parts) or len(set(parts)) != len(parts):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a key combination "
                "like ctrl+s."
            )
        if not 2 <= len(parts) <= 3:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must combine exactly one key "
                "with one or two modifier keys, like ctrl+s."
            )
        modifiers = [part for part in parts if part in DESKTOP_MODIFIER_KEYS]
        plain = [part for part in parts if part not in DESKTOP_MODIFIER_KEYS]
        if len(plain) != 1 or len(modifiers) != len(parts) - 1:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must combine exactly one key "
                "with one or two modifier keys, like ctrl+s."
            )
        if any(part not in ALLOWED_DESKTOP_KEYS for part in parts):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' may only use allowed key "
                f"names: {', '.join(sorted(ALLOWED_DESKTOP_KEYS))}."
            )
        return "+".join(parts)

    if kind == TEXT_INPUT_ARGUMENT:
        if isinstance(value, bool) or not isinstance(value, str):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be text."
            )
        cleaned = value.strip()
        if not cleaned:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must not be empty."
            )
        if len(cleaned) > MAX_TYPE_TEXT_CHARS:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be at most "
                f"{MAX_TYPE_TEXT_CHARS} characters."
            )
        return cleaned

    if kind == INTEGER_ARGUMENT:
        if isinstance(value, bool):
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a whole number."
            )
        if isinstance(value, int):
            number = value
        elif isinstance(value, str) and value.strip().isdigit():
            number = int(value.strip())
        else:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a whole number."
            )
        if number < 0:
            raise ToolValidationError(
                f"Argument '{name}' of '{tool}' must be a whole number of "
                "at least 0."
            )
        return number

    raise ToolValidationError(f"Argument '{name}' of '{tool}' has an unknown type.")


def _coerce_url(tool, name, url):
    """Accept only well-formed absolute http(s) URLs; reject everything else."""
    if not url:
        raise ToolValidationError(f"Argument '{name}' of '{tool}' must not be empty.")
    if any(character.isspace() or ord(character) < 32 for character in url) or chr(92) in url:
        raise ToolValidationError(
            f"Argument '{name}' of '{tool}' must be a URL without whitespace."
        )
    try:
        parts = urlsplit(url)
        if parts.port is not None and parts.port == 0:
            raise ValueError("Invalid destination port.")
    except ValueError as error:
        raise ToolValidationError(
            f"Argument '{name}' of '{tool}' must be a well-formed URL."
        ) from error
    if parts.scheme.lower() not in ALLOWED_URL_SCHEMES:
        allowed = " or ".join(f"{scheme}://" for scheme in ALLOWED_URL_SCHEMES)
        raise ToolValidationError(
            f"Argument '{name}' of '{tool}' must be an {allowed} URL; "
            "other URL schemes are not allowed."
        )
    if not parts.hostname or parts.username is not None or parts.password is not None:
        raise ToolValidationError(
            f"Argument '{name}' of '{tool}' must be an absolute URL that "
            "includes a host."
        )
    return url