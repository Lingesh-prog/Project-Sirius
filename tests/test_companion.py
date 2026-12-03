"""Checks for native companion isolation and window lifecycle."""

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.companion.__main__ import WindowControls, local_server, position, single_instance
from app.companion.presence import BackgroundPresence, GlobalShortcut, hotkey


class CompanionTests(unittest.TestCase):
    def test_position_restores_secondary_display_and_recovers_missing_display(self):
        primary = SimpleNamespace(x=0, y=0, width=1920, height=1080)
        secondary = SimpleNamespace(x=-1280, y=0, width=1280, height=720)
        previous = {"x": -400, "y": 40}
        self.assertEqual(position(previous, [primary, secondary]), (-400, 40))
        self.assertEqual(position(previous, [primary]), (None, None))

    def test_native_controls_refuse_unrelated_page_and_invalid_layout(self):
        controls = WindowControls("http://127.0.0.1:8765", None, {})
        window = controls._window = Mock()
        window.get_current_url.return_value = "https://example.org/"
        controls.layout("full")
        window.resize.assert_not_called()
        window.get_current_url.return_value = "http://127.0.0.1:8765/?companion=1"
        controls.layout([])
        window.resize.assert_not_called()
        controls.layout("orb")
        window.resize.assert_called_once_with(150, 124)

    @unittest.skipUnless(sys.platform == "win32", "Uses the Windows native mutex")
    def test_second_companion_cannot_acquire_held_instance(self):
        with single_instance(39872) as primary:
            self.assertTrue(primary)
            with single_instance(39872) as secondary:
                self.assertFalse(secondary)
        with single_instance(39872) as replacement:
            self.assertTrue(replacement)

    def test_activation_configuration_requires_a_deliberate_chord(self):
        self.assertIsNone(hotkey("off"))
        self.assertEqual(hotkey("Ctrl+Alt+Space"), (0x4003, 32))
        with self.assertRaises(ValueError):
            hotkey("A")
        with self.assertRaises(ValueError):
            hotkey("Ctrl+Ctrl+F2")

    @unittest.skipUnless(sys.platform == "win32", "Uses native Windows hotkey registration")
    def test_native_hotkey_can_be_released_and_registered_again(self):
        from ctypes import windll

        binding = hotkey("Ctrl+Shift+F10")
        first = GlobalShortcut(binding, Mock())
        first.start()
        try:
            if not first.registered:
                self.skipTest("Windows shortcut is already reserved on the current desktop")
            self.assertTrue(windll.user32.PostThreadMessageW(first.thread_id, 0x0312, 1, 0))
        finally:
            first.stop()
        first.callback.assert_called_once_with()
        self.assertFalse(first.registered)
        second = GlobalShortcut(binding, Mock())
        second.start()
        try:
            self.assertTrue(second.registered)
        finally:
            second.stop()

    def test_tray_dispatch_uses_only_fixed_actions_and_stops_resources(self):
        window = Mock()
        presence = BackgroundPresence(window, None, (Mock(), 1))
        presence.tray = Mock()
        presence.dispatch("open", show=True)
        window.show.assert_called_once_with()
        window.evaluate_js.assert_called_once_with("window.dispatchEvent(new Event('sirius-native-open'))")
        presence.dispatch("unrecognized")
        presence.stop()
        presence.tray.stop.assert_called_once_with()
        presence.dispatch("listen")
        self.assertEqual(window.evaluate_js.call_count, 1)

    def test_companion_refuses_an_older_running_backend(self):
        from unittest.mock import patch

        with patch("app.companion.__main__._ready", side_effect=[True, False]):
            with self.assertRaisesRegex(RuntimeError, "older SIRIUS"):
                with local_server("http://127.0.0.1:8765", 8765, False):
                    self.fail("expected older backend to be rejected")

    def test_demo_cannot_attach_to_existing_non_demo_backend(self):
        from unittest.mock import patch

        with patch("app.companion.__main__._ready", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "free port"):
                with local_server("http://127.0.0.1:8765", 8765, True):
                    self.fail("demo reused a running backend")
