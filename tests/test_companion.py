"""Checks for native companion isolation and window lifecycle."""

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.companion.__main__ import WindowControls, local_server, position, single_instance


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

    def test_demo_cannot_attach_to_existing_non_demo_backend(self):
        from unittest.mock import patch

        with patch("app.companion.__main__._ready", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "free port"):
                with local_server("http://127.0.0.1:8765", 8765, True):
                    self.fail("demo reused a running backend")
