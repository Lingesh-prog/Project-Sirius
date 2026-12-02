"""Tests for the Module 3.4 controlled desktop interaction.

Every desktop capability is exercised through fake backends, so no test can
move a real mouse, press a real key, or capture a real screen. The security
tests prove that unknown applications, unknown keys, malformed hotkeys,
oversized text, bad coordinates, and oversized window targets are rejected
before any OS call, and that all desktop actions run through the existing
bounded AgentLoop.
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.agent.loop import AgentLoop
from app.core.tool_registry import SafetyTier, build_default_registry
from app.core.tools import (
    ALLOWED_DESKTOP_KEYS,
    DESKTOP_MODIFIER_KEYS,
    MAX_TYPE_TEXT_CHARS,
    MAX_WINDOW_TARGET_CHARS,
    TOOL_ARGUMENT_SPECS,
    TOOL_DESKTOP_CAPTURE_SCREEN,
    TOOL_DESKTOP_CLICK,
    TOOL_DESKTOP_DOUBLE_CLICK,
    TOOL_DESKTOP_FOCUS_WINDOW,
    TOOL_DESKTOP_GET_ACTIVE_WINDOW,
    TOOL_DESKTOP_HOTKEY,
    TOOL_DESKTOP_LIST_WINDOWS,
    TOOL_DESKTOP_MAXIMIZE_WINDOW,
    TOOL_DESKTOP_MINIMIZE_WINDOW,
    TOOL_DESKTOP_MOVE_MOUSE,
    TOOL_DESKTOP_PRESS_KEY,
    TOOL_DESKTOP_TYPE_TEXT,
    ToolValidationError,
    validate_tool_request,
)
from app.storage.database import initialize_database
from app.tools.desktop import service as desktop_service

from tests.test_agent_loop import ScriptedAgentClient, make_context, tool_json
from tests.test_automation import FakeLauncher


class FakeDesktopBackend:
    """Records every desktop call; never touches the real desktop."""

    def __init__(self, windows=None, active=None, succeed=True):
        self.windows = list(windows or [])
        self.active = active
        self.succeed = succeed
        self.calls = []

    def list_windows(self):
        self.calls.append(("list_windows",))
        return list(self.windows)

    def get_active_window(self):
        self.calls.append(("get_active_window",))
        return self.active

    def focus_window(self, handle):
        self.calls.append(("focus_window", handle))
        return self.succeed

    def minimize_window(self, handle):
        self.calls.append(("minimize_window", handle))
        return self.succeed

    def maximize_window(self, handle):
        self.calls.append(("maximize_window", handle))
        return self.succeed

    def press_key(self, key_name):
        self.calls.append(("press_key", key_name))
        return self.succeed

    def hotkey(self, key_names):
        self.calls.append(("hotkey", tuple(key_names)))
        return self.succeed

    def type_text(self, text):
        self.calls.append(("type_text", text))
        return self.succeed

    def move_mouse(self, x, y):
        self.calls.append(("move_mouse", x, y))
        return self.succeed and 0 <= x < 100 and 0 <= y < 100

    def click(self, x, y):
        self.calls.append(("click", x, y))
        return self.succeed and 0 <= x < 100 and 0 <= y < 100

    def double_click(self, x, y):
        self.calls.append(("double_click", x, y))
        return self.succeed and 0 <= x < 100 and 0 <= y < 100

    def capture_screen(self, path):
        self.calls.append(("capture_screen", path))
        return self.succeed


class KeyboardAllowlistTests(unittest.TestCase):
    """The keyboard allowlist is the deterministic policy for keys."""

    def test_modifier_keys_are_pinned(self):
        self.assertEqual(
            DESKTOP_MODIFIER_KEYS, frozenset({"ctrl", "alt", "shift", "win"})
        )

    def test_expected_key_families_are_allowlisted(self):
        for key_name in ("enter", "esc", "space", "tab", "s", "5", "f12", "up"):
            with self.subTest(key=key_name):
                self.assertIn(key_name, ALLOWED_DESKTOP_KEYS)
        self.assertNotIn("launch", ALLOWED_DESKTOP_KEYS)
        self.assertNotIn("f13", ALLOWED_DESKTOP_KEYS)


class KeyValidationTests(unittest.TestCase):
    """core.tools accepts only allowlisted key names for desktop.press_key."""

    def validate(self, key):
        return validate_tool_request(TOOL_DESKTOP_PRESS_KEY, {"key": key})

    def test_valid_keys_are_canonicalized(self):
        self.assertEqual(self.validate("Enter"), {"key": "enter"})
        self.assertEqual(self.validate("  CTRL  "), {"key": "ctrl"})
        self.assertEqual(self.validate("F5"), {"key": "f5"})

    def test_the_key_argument_is_required(self):
        for arguments in ({}, {"key": ""}, {"key": "   "}):
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ToolValidationError, "key"):
                    validate_tool_request(TOOL_DESKTOP_PRESS_KEY, arguments)

    def test_the_key_must_be_a_string(self):
        for bad in (1, True, None, ["enter"]):
            with self.subTest(value=bad):
                with self.assertRaises(ToolValidationError):
                    self.validate(bad)

    def test_unknown_keys_are_rejected(self):
        for key in ("launch", "powershell", "f13", "enter;calc", "meta"):
            with self.subTest(key=key):
                with self.assertRaises(ToolValidationError):
                    self.validate(key)

    def test_hotkeys_are_rejected_for_single_key_presses(self):
        with self.assertRaises(ToolValidationError):
            self.validate("ctrl+s")


class HotkeyValidationTests(unittest.TestCase):
    """core.tools accepts only one key plus one or two modifiers."""

    def validate(self, keys):
        return validate_tool_request(TOOL_DESKTOP_HOTKEY, {"keys": keys})

    def test_valid_combinations_are_canonicalized(self):
        self.assertEqual(self.validate("Ctrl+S"), {"keys": "ctrl+s"})
        self.assertEqual(
            self.validate("ctrl+shift+esc"), {"keys": "ctrl+shift+esc"}
        )
        self.assertEqual(self.validate("ALT + F4"), {"keys": "alt+f4"})

    def test_the_keys_argument_is_required(self):
        for arguments in ({}, {"keys": ""}, {"keys": "   "}):
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ToolValidationError, "keys"):
                    validate_tool_request(TOOL_DESKTOP_HOTKEY, arguments)

    def test_a_bare_key_without_a_modifier_is_rejected(self):
        for combo in ("s", "enter", "ctrl", "shift"):
            with self.subTest(combo=combo):
                with self.assertRaises(ToolValidationError):
                    self.validate(combo)

    def test_multiple_plain_keys_are_rejected(self):
        for combo in ("ctrl+s+x", "ctrl+alt+s+x"):
            with self.subTest(combo=combo):
                with self.assertRaises(ToolValidationError):
                    self.validate(combo)

    def test_duplicate_or_empty_parts_are_rejected(self):
        for combo in ("ctrl+ctrl+s", "ctrl++s", "ctrl+"):
            with self.subTest(combo=combo):
                with self.assertRaises(ToolValidationError):
                    self.validate(combo)

    def test_unknown_parts_are_rejected(self):
        for combo in ("ctrl+f13", "ctrl+launch", "super+s"):
            with self.subTest(combo=combo):
                with self.assertRaises(ToolValidationError):
                    self.validate(combo)


class TextInputValidationTests(unittest.TestCase):
    """Typed text is explicitly supplied and strictly bounded."""

    def validate(self, text):
        return validate_tool_request(TOOL_DESKTOP_TYPE_TEXT, {"text": text})

    def test_valid_text_is_stripped_and_returned(self):
        self.assertEqual(self.validate("  Hello from SIRIUS  "), {"text": "Hello from SIRIUS"})

    def test_the_text_argument_is_required(self):
        for arguments in ({}, {"text": ""}, {"text": "   "}):
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ToolValidationError, "text"):
                    validate_tool_request(TOOL_DESKTOP_TYPE_TEXT, arguments)

    def test_the_text_must_be_a_string(self):
        for bad in (1, True, None, ["text"]):
            with self.subTest(value=bad):
                with self.assertRaises(ToolValidationError):
                    self.validate(bad)

    def test_oversized_text_is_rejected(self):
        with self.assertRaisesRegex(ToolValidationError, "500"):
            self.validate("a" * (MAX_TYPE_TEXT_CHARS + 1))
        self.assertEqual(MAX_TYPE_TEXT_CHARS, 500)


class WindowTargetValidationTests(unittest.TestCase):
    """Window targets are bounded strings, never handles or paths."""

    def validate(self, window):
        return validate_tool_request(TOOL_DESKTOP_FOCUS_WINDOW, {"window": window})

    def test_valid_targets_are_stripped(self):
        self.assertEqual(self.validate("  Notepad  "), {"window": "Notepad"})

    def test_the_window_argument_is_required(self):
        for arguments in ({}, {"window": ""}, {"window": "   "}):
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ToolValidationError, "window"):
                    validate_tool_request(TOOL_DESKTOP_FOCUS_WINDOW, arguments)

    def test_the_window_must_be_a_string(self):
        for bad in (11, True, None, ["Notepad"]):
            with self.subTest(value=bad):
                with self.assertRaises(ToolValidationError):
                    self.validate(bad)

    def test_oversized_targets_are_rejected(self):
        with self.assertRaisesRegex(ToolValidationError, "200"):
            self.validate("w" * (MAX_WINDOW_TARGET_CHARS + 1))
        self.assertEqual(MAX_WINDOW_TARGET_CHARS, 200)


class CoordinateValidationTests(unittest.TestCase):
    """Mouse coordinates must be whole numbers of at least zero."""

    def validate(self, x, y):
        return validate_tool_request(TOOL_DESKTOP_MOVE_MOUSE, {"x": x, "y": y})

    def test_whole_numbers_are_accepted(self):
        self.assertEqual(self.validate(100, 250), {"x": 100, "y": 250})

    def test_digit_strings_are_accepted(self):
        self.assertEqual(self.validate(" 100 ", "250"), {"x": 100, "y": 250})

    def test_missing_coordinates_are_rejected(self):
        with self.assertRaisesRegex(ToolValidationError, "x"):
            validate_tool_request(TOOL_DESKTOP_MOVE_MOUSE, {"y": 5})
        with self.assertRaisesRegex(ToolValidationError, "y"):
            validate_tool_request(TOOL_DESKTOP_MOVE_MOUSE, {"x": 5})

    def test_invalid_coordinates_are_rejected(self):
        for x, y in ((-1, 0), (0, -2), (1.5, 0), ("wide", 0), (True, 0), (None, 0)):
            with self.subTest(x=x, y=y):
                with self.assertRaises(ToolValidationError):
                    self.validate(x, y)


class DesktopServiceTests(unittest.TestCase):
    """The service resolves names itself and re-checks every rule."""

    def test_list_windows_sorts_deduplicates_and_bounds(self):
        backend = FakeDesktopBackend(
            windows=[("Zebra", 3), ("alpha", 1), ("Zebra", 2), ("", 4), ("Mint", 5), ("   ", 6), (None, 7)]
        )
        self.assertEqual(
            desktop_service.list_windows(backend=backend),
            ["alpha", "Mint", "Zebra"],
        )

    def test_get_active_window_returns_the_backend_title(self):
        backend = FakeDesktopBackend(active="Untitled - Notepad")
        self.assertEqual(
            desktop_service.get_active_window(backend=backend),
            "Untitled - Notepad",
        )
        self.assertEqual(
            desktop_service.get_active_window(backend=FakeDesktopBackend()), None
        )

    def test_focus_window_resolves_a_name_through_its_own_discovery(self):
        backend = FakeDesktopBackend(windows=[("Untitled - Notepad", 11)])
        status, title = desktop_service.focus_window("notepad", backend=backend)
        self.assertEqual((status, title), ("ok", "Untitled - Notepad"))
        self.assertIn(("focus_window", 11), backend.calls)

    def test_window_action_reports_no_match_without_touching_the_backend(self):
        for action in (
            desktop_service.focus_window,
            desktop_service.minimize_window,
            desktop_service.maximize_window,
        ):
            with self.subTest(action=action.__name__):
                backend = FakeDesktopBackend(windows=[("Mint", 1)])
                status, title = action("does-not-exist", backend=backend)
                self.assertEqual((status, title), ("not_found", None))
                self.assertEqual(backend.calls, [("list_windows",)])

    def test_window_action_reports_backend_failures_cleanly(self):
        backend = FakeDesktopBackend(windows=[("Mint", 1)], succeed=False)
        status, _title = desktop_service.focus_window("Mint", backend=backend)
        self.assertEqual(status, "failed")

    def test_window_targets_are_revalidated_at_the_boundary(self):
        backend = FakeDesktopBackend()
        for target in ("", "   ", None, 11, "w" * (MAX_WINDOW_TARGET_CHARS + 1)):
            with self.subTest(target=target):
                with self.assertRaises(ValueError):
                    desktop_service.focus_window(target, backend=backend)
        self.assertEqual(backend.calls, [])


    def test_press_key_sends_the_canonical_name(self):
        backend = FakeDesktopBackend()
        self.assertTrue(desktop_service.press_key(" eNtEr ", backend=backend))
        self.assertIn(("press_key", "enter"), backend.calls)

    def test_press_key_rejects_unknown_keys_before_the_backend(self):
        backend = FakeDesktopBackend()
        for key in ("launch", "f13", "", None, 5):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    desktop_service.press_key(key, backend=backend)
        self.assertEqual(backend.calls, [])

    def test_hotkey_sends_the_parsed_parts(self):
        backend = FakeDesktopBackend()
        self.assertTrue(desktop_service.hotkey("Ctrl+S", backend=backend))
        self.assertIn(("hotkey", ("ctrl", "s")), backend.calls)

    def test_hotkey_rejects_invalid_combinations_before_the_backend(self):
        backend = FakeDesktopBackend()
        for combo in ("s", "ctrl", "ctrl+s+x", "ctrl+ctrl+s", "ctrl+f13", "", None):
            with self.subTest(combo=combo):
                with self.assertRaises(ValueError):
                    desktop_service.hotkey(combo, backend=backend)
        self.assertEqual(backend.calls, [])

    def test_type_text_sends_the_requested_text(self):
        backend = FakeDesktopBackend()
        self.assertTrue(
            desktop_service.type_text("Hello from SIRIUS", backend=backend)
        )
        self.assertIn(("type_text", "Hello from SIRIUS"), backend.calls)

    def test_type_text_is_revalidated_at_the_boundary(self):
        backend = FakeDesktopBackend()
        for text in ("", "   ", None, 5, "a" * (MAX_TYPE_TEXT_CHARS + 1)):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    desktop_service.type_text(text, backend=backend)
        self.assertEqual(backend.calls, [])

    def test_mouse_helpers_enforce_screen_bounds_at_the_backend(self):
        backend = FakeDesktopBackend()
        self.assertTrue(desktop_service.move_mouse(50, 50, backend=backend))
        self.assertFalse(desktop_service.move_mouse(150, 50, backend=backend))
        self.assertIn(("move_mouse", 150, 50), backend.calls)

    def test_click_and_double_click_reach_the_backend(self):
        backend = FakeDesktopBackend()
        self.assertTrue(desktop_service.click(10, 20, backend=backend))
        self.assertTrue(desktop_service.double_click(30, 40, backend=backend))
        self.assertIn(("click", 10, 20), backend.calls)
        self.assertIn(("double_click", 30, 40), backend.calls)

    def test_click_rejects_invalid_coordinates_before_the_backend(self):
        backend = FakeDesktopBackend()
        for x, y in ((-1, 0), (0, -1), (1.5, 0), (True, 0), (None, 0)):
            with self.subTest(x=x, y=y):
                with self.assertRaises(ValueError):
                    desktop_service.click(x, y, backend=backend)
        self.assertEqual(backend.calls, [])

    def test_capture_screen_uses_a_controlled_temp_directory(self):
        backend = FakeDesktopBackend()
        path = desktop_service.capture_screen(backend=backend)
        self.assertTrue(path)
        self.assertIn("sirius_screenshots", path)
        self.assertTrue(path.endswith(".bmp"))
        self.assertEqual(backend.calls[0][0], "capture_screen")

    def test_capture_screen_failure_is_clean(self):
        backend = FakeDesktopBackend(succeed=False)
        self.assertIsNone(desktop_service.capture_screen(backend=backend))


class RegistryDesktopTests(unittest.TestCase):
    """All desktop tools are registered with correct tiers and chaining."""

    def setUp(self):
        self.registry = build_default_registry()

    def test_all_twelve_desktop_tools_are_registered(self):
        names = self.registry.get_tool_names()
        for name in (
            TOOL_DESKTOP_LIST_WINDOWS,
            TOOL_DESKTOP_GET_ACTIVE_WINDOW,
            TOOL_DESKTOP_FOCUS_WINDOW,
            TOOL_DESKTOP_MINIMIZE_WINDOW,
            TOOL_DESKTOP_MAXIMIZE_WINDOW,
            TOOL_DESKTOP_PRESS_KEY,
            TOOL_DESKTOP_HOTKEY,
            TOOL_DESKTOP_TYPE_TEXT,
            TOOL_DESKTOP_MOVE_MOUSE,
            TOOL_DESKTOP_CLICK,
            TOOL_DESKTOP_DOUBLE_CLICK,
            TOOL_DESKTOP_CAPTURE_SCREEN,
        ):
            with self.subTest(tool=name):
                self.assertIn(name, names)
        self.assertEqual(len(names), 27)

    def test_desktop_tiers_match_the_module_safety_model(self):
        read_only = (TOOL_DESKTOP_LIST_WINDOWS, TOOL_DESKTOP_GET_ACTIVE_WINDOW)
        self.assertEqual(self.registry.get(TOOL_DESKTOP_CAPTURE_SCREEN).safety_tier, SafetyTier.SENSITIVE_CAPTURE)
        state_modifying = (
            TOOL_DESKTOP_FOCUS_WINDOW,
            TOOL_DESKTOP_MINIMIZE_WINDOW,
            TOOL_DESKTOP_MAXIMIZE_WINDOW,
            TOOL_DESKTOP_PRESS_KEY,
            TOOL_DESKTOP_HOTKEY,
            TOOL_DESKTOP_TYPE_TEXT,
            TOOL_DESKTOP_MOVE_MOUSE,
            TOOL_DESKTOP_CLICK,
            TOOL_DESKTOP_DOUBLE_CLICK,
        )
        for name in read_only:
            with self.subTest(tool=name):
                self.assertEqual(
                    self.registry.get(name).safety_tier, SafetyTier.READ_ONLY
                )
        for name in state_modifying:
            with self.subTest(tool=name):
                self.assertEqual(
                    self.registry.get(name).safety_tier,
                    SafetyTier.STATE_MODIFYING,
                )

    def test_only_desktop_and_automation_tools_chain(self):
        chaining = {
            tool.name
            for tool in self.registry.list_tools()
            if tool.chaining
        }
        self.assertEqual(
            chaining,
            {
                TOOL_DESKTOP_FOCUS_WINDOW,
                TOOL_DESKTOP_MINIMIZE_WINDOW,
                TOOL_DESKTOP_MAXIMIZE_WINDOW,
                TOOL_DESKTOP_PRESS_KEY,
                TOOL_DESKTOP_HOTKEY,
                TOOL_DESKTOP_TYPE_TEXT,
                TOOL_DESKTOP_MOVE_MOUSE,
                TOOL_DESKTOP_CLICK,
                TOOL_DESKTOP_DOUBLE_CLICK,
                "automation.open_url",
                "automation.launch_app",
            },
        )
        self.assertFalse(self.registry.get("tasks.add").chaining)
        self.assertFalse(self.registry.get(TOOL_DESKTOP_LIST_WINDOWS).chaining)

    def test_no_desktop_tool_is_destructive(self):
        destructive = {
            tool.name
            for tool in self.registry.list_tools()
            if tool.safety_tier == SafetyTier.DESTRUCTIVE
        }
        self.assertFalse(any(name.startswith("desktop.") for name in destructive))

    def test_desktop_tools_reuse_the_shared_argument_specs(self):
        for name in (
            TOOL_DESKTOP_LIST_WINDOWS,
            TOOL_DESKTOP_GET_ACTIVE_WINDOW,
            TOOL_DESKTOP_CAPTURE_SCREEN,
            TOOL_DESKTOP_FOCUS_WINDOW,
            TOOL_DESKTOP_PRESS_KEY,
            TOOL_DESKTOP_HOTKEY,
            TOOL_DESKTOP_TYPE_TEXT,
            TOOL_DESKTOP_MOVE_MOUSE,
            TOOL_DESKTOP_CLICK,
        ):
            with self.subTest(tool=name):
                tool = self.registry.get(name)
                self.assertEqual(tool.argument_spec, TOOL_ARGUMENT_SPECS[name])
                self.assertTrue(tool.description)

    def test_registry_validation_reaches_core_tools(self):
        self.assertEqual(
            self.registry.validate_tool_call(
                TOOL_DESKTOP_FOCUS_WINDOW, {"window": "Notepad"}
            ),
            {"window": "Notepad"},
        )
        with self.assertRaises(ToolValidationError):
            self.registry.validate_tool_call(
                TOOL_DESKTOP_PRESS_KEY, {"key": "powershell"}
            )
        with self.assertRaises(ToolValidationError):
            self.registry.validate_tool_call(
                TOOL_DESKTOP_CLICK, {"x": -5, "y": 5}
            )


class RegistryExecutorTests(unittest.TestCase):
    """Desktop executors turn backend results into clean observations."""

    def setUp(self):
        self.registry = build_default_registry()

    def _with_backend(self, backend):
        return mock.patch(
            "app.tools.desktop.service._get_backend", return_value=backend
        )

    def test_list_windows_executor_formats_or_reports_empty(self):
        backend = FakeDesktopBackend(windows=[("Mint", 1), ("alpha", 2)])
        with self._with_backend(backend):
            response = self.registry.execute(TOOL_DESKTOP_LIST_WINDOWS, {})
        self.assertEqual(response, "Available windows:\n- alpha\n- Mint")

        with self._with_backend(FakeDesktopBackend()):
            response = self.registry.execute(TOOL_DESKTOP_LIST_WINDOWS, {})
        self.assertEqual(response, "No visible windows found.")

    def test_get_active_window_executor_reports_both_outcomes(self):
        with self._with_backend(FakeDesktopBackend(active="Mint")):
            response = self.registry.execute(TOOL_DESKTOP_GET_ACTIVE_WINDOW, {})
        self.assertEqual(response, "Active window: Mint.")

        with self._with_backend(FakeDesktopBackend()):
            response = self.registry.execute(TOOL_DESKTOP_GET_ACTIVE_WINDOW, {})
        self.assertEqual(response, "No active window found.")

    def test_focus_executor_reports_success_no_match_and_failure(self):
        backend = FakeDesktopBackend(windows=[("Untitled - Notepad", 7)])
        with self._with_backend(backend):
            response = self.registry.execute(
                TOOL_DESKTOP_FOCUS_WINDOW, {"window": "notepad"}
            )
        self.assertEqual(response, "Focused Untitled - Notepad.")

        with self._with_backend(FakeDesktopBackend(windows=[("Mint", 1)])):
            response = self.registry.execute(
                TOOL_DESKTOP_FOCUS_WINDOW, {"window": "ghost"}
            )
        self.assertEqual(response, "No window matching 'ghost' was found.")

        backend = FakeDesktopBackend(windows=[("Mint", 1)], succeed=False)
        with self._with_backend(backend):
            response = self.registry.execute(
                TOOL_DESKTOP_FOCUS_WINDOW, {"window": "Mint"}
            )
        self.assertEqual(response, "Could not focus the requested window.")

    def test_minimize_and_maximize_executors_report_success(self):
        backend = FakeDesktopBackend(windows=[("Mint", 3)])
        with self._with_backend(backend):
            self.assertEqual(
                self.registry.execute(
                    TOOL_DESKTOP_MINIMIZE_WINDOW, {"window": "mint"}
                ),
                "Minimized Mint.",
            )
            self.assertEqual(
                self.registry.execute(
                    TOOL_DESKTOP_MAXIMIZE_WINDOW, {"window": "mint"}
                ),
                "Maximized Mint.",
            )


    def test_key_hotkey_and_text_executors_report_success_and_failure(self):
        backend = FakeDesktopBackend()
        with self._with_backend(backend):
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_PRESS_KEY, {"key": "enter"}),
                "Pressed enter.",
            )
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_HOTKEY, {"keys": "ctrl+s"}),
                "Pressed ctrl+s.",
            )
            self.assertEqual(
                self.registry.execute(
                    TOOL_DESKTOP_TYPE_TEXT, {"text": "Hello from SIRIUS"}
                ),
                "Typed the requested text.",
            )

        backend = FakeDesktopBackend(succeed=False)
        with self._with_backend(backend):
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_PRESS_KEY, {"key": "enter"}),
                "Could not press enter.",
            )
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_HOTKEY, {"keys": "ctrl+s"}),
                "Could not press ctrl+s.",
            )
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_TYPE_TEXT, {"text": "Hello"}),
                "Could not type the requested text.",
            )

    def test_mouse_executors_report_success_and_clean_failures(self):
        backend = FakeDesktopBackend()
        with self._with_backend(backend):
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_MOVE_MOUSE, {"x": 10, "y": 20}),
                "Moved the mouse to 10, 20.",
            )
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_CLICK, {"x": 10, "y": 20}),
                "Clicked at 10, 20.",
            )
            self.assertEqual(
                self.registry.execute(
                    TOOL_DESKTOP_DOUBLE_CLICK, {"x": 10, "y": 20}
                ),
                "Double-clicked at 10, 20.",
            )

        backend = FakeDesktopBackend()
        with self._with_backend(backend):
            self.assertEqual(
                self.registry.execute(TOOL_DESKTOP_CLICK, {"x": 150, "y": 20}),
                "Could not click at 150, 20.",
            )
            self.assertEqual(
                self.registry.execute(
                    TOOL_DESKTOP_MOVE_MOUSE, {"x": 150, "y": 20}
                ),
                "Could not move the mouse to 150, 20.",
            )

    def test_capture_screen_executor_reports_the_saved_path(self):
        backend = FakeDesktopBackend()
        with self._with_backend(backend):
            response = self.registry.execute(TOOL_DESKTOP_CAPTURE_SCREEN, {})
        self.assertTrue(response.startswith("Screenshot saved to "))
        self.assertIn("sirius_screenshots", response)

        with self._with_backend(FakeDesktopBackend(succeed=False)):
            response = self.registry.execute(TOOL_DESKTOP_CAPTURE_SCREEN, {})
        self.assertEqual(response, "Could not capture the screen.")


class AgentLoopDesktopTests(unittest.TestCase):
    """Desktop actions chain through the existing bounded AgentLoop."""

    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = (
            Path(self.temporary_directory.name) / "desktop-loop-test.db"
        )
        initialize_database(self.database_path)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def make_loop(self, client, **overrides):
        options = {"ai_client": client, "database_path": self.database_path}
        options.update(overrides)
        return AgentLoop(**options)

    def _with_backend(self, backend):
        return mock.patch(
            "app.tools.desktop.service._get_backend", return_value=backend
        )

    def test_open_notepad_and_type_message_becomes_a_bounded_chain(self):
        backend = FakeDesktopBackend(windows=[("Untitled - Notepad", 11)])
        client = ScriptedAgentClient(
            replies=[
                tool_json("automation.launch_app", {"app": "notepad"}),
                tool_json("desktop.focus_window", {"window": "Notepad"}),
                tool_json("desktop.type_text", {"text": "Hello from SIRIUS"}),
                "I opened Notepad and typed your message.",
            ]
        )
        loop = self.make_loop(client)

        with mock.patch(
            "app.tools.automation.service._launch_executable", FakeLauncher()
        ), self._with_backend(backend):
            response = loop.run(
                make_context("Open Notepad and type Hello from SIRIUS")
            )

        self.assertEqual(response, "I opened Notepad and typed your message.")
        self.assertEqual(client.calls, 4)
        self.assertEqual(
            [step.tool_name for step in loop.steps if step.tool_name],
            ["automation.launch_app", "desktop.focus_window", "desktop.type_text"],
        )
        self.assertEqual(
            [step.is_final for step in loop.steps],
            [False, False, False, True],
        )
        self.assertIn(("focus_window", 11), backend.calls)
        self.assertIn(("type_text", "Hello from SIRIUS"), backend.calls)

    def test_chained_desktop_trace_is_deterministic(self):
        backend = FakeDesktopBackend(windows=[("Untitled - Notepad", 11)])
        client = ScriptedAgentClient(
            replies=[
                tool_json("desktop.focus_window", {"window": "Notepad"}),
                tool_json("desktop.type_text", {"text": "Hello"}),
                "final",
            ]
        )
        loop = self.make_loop(client)

        with self._with_backend(backend):
            loop.run(make_context("Focus Notepad and type Hello"))

        lines = loop.render_trace().splitlines()
        self.assertEqual(lines[0], "========== AGENT TRACE ==========")
        self.assertEqual(
            lines[1], '[1] desktop.focus_window(window="[redacted]")'
        )
        self.assertEqual(lines[2], '[2] desktop.type_text(text="[redacted]")')
        self.assertEqual(lines[3], "[3] final response")

    def test_identical_desktop_repeats_are_skipped_by_the_repetition_guard(self):
        backend = FakeDesktopBackend(windows=[("Mint", 1)])
        client = ScriptedAgentClient(
            replies=[
                tool_json("desktop.focus_window", {"window": "Mint"}),
                tool_json("desktop.focus_window", {"window": "Mint"}),
                "this reply must never be consumed",
            ]
        )
        loop = self.make_loop(client)

        with self._with_backend(backend):
            response = loop.run(make_context("Focus Mint twice"))

        self.assertEqual(response, "Focused Mint.")
        self.assertEqual(
            backend.calls.count(("focus_window", 1)), 1
        )
        self.assertEqual(
            [(step.tool_name, step.skipped_repeat) for step in loop.steps],
            [(TOOL_DESKTOP_FOCUS_WINDOW, False), (TOOL_DESKTOP_FOCUS_WINDOW, True)],
        )

    def test_security_attempts_never_reach_the_desktop_backend(self):
        attempts = [
            tool_json("automation.launch_app", {"app": "powershell"}),
            tool_json("automation.launch_app", {"app": "cmd.exe"}),
            tool_json(TOOL_DESKTOP_PRESS_KEY, {"key": "launch"}),
            tool_json(TOOL_DESKTOP_HOTKEY, {"keys": "ctrl+f13"}),
            tool_json(TOOL_DESKTOP_HOTKEY, {"keys": "s"}),
            tool_json(TOOL_DESKTOP_TYPE_TEXT, {"text": "a" * 600}),
            tool_json(TOOL_DESKTOP_CLICK, {"x": -5, "y": 5}),
            tool_json(TOOL_DESKTOP_MOVE_MOUSE, {"x": 1.5, "y": 5}),
            tool_json(
                TOOL_DESKTOP_FOCUS_WINDOW, {"window": "w" * 300}
            ),
            tool_json("tasks.drop_all", {}),
        ]
        backend = FakeDesktopBackend(windows=[("Mint", 1)])

        for attempt in attempts:
            with self.subTest(attempt=attempt):
                client = ScriptedAgentClient(replies=[attempt])
                loop = self.make_loop(client)
                with self._with_backend(backend):
                    response = loop.run(make_context("do it"))
                self.assertIn("That request is not supported:", response)

        self.assertEqual(backend.calls, [])

    def test_desktop_chains_still_respect_the_step_limit(self):
        backend = FakeDesktopBackend(windows=[("Mint", 1)])
        client = ScriptedAgentClient(
            replies=[
                tool_json("desktop.minimize_window", {"window": "Mint"}),
                tool_json("desktop.get_active_window", {}),
                tool_json("desktop.focus_window", {"window": "Mint"}),
                "A fourth step must not run.",
            ]
        )
        loop = self.make_loop(client, max_steps=3)

        with self._with_backend(backend):
            response = loop.run(make_context("Keep focusing"))

        self.assertEqual(
            response, "Focused Mint."
        )
        self.assertEqual(client.calls, 3)
        self.assertEqual(len(loop.steps), 3)
        self.assertFalse(any(step.is_final for step in loop.steps))


if __name__ == "__main__":
    unittest.main()