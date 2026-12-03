"""Exercise authorized read-only control lookup and browser targeting."""

import unittest
from unittest.mock import Mock, patch

from app.core.assistant import handle_command
from app.core.conversation import ConversationContext
from app.tools.desktop import service
from app.tools.desktop.accessibility import format_controls


class AccessibleControlTests(unittest.TestCase):
    def test_lookup_waits_for_approval_and_discards_changed_target(self):
        conversation = ConversationContext()
        actions = conversation.actions
        actions.desktop_enabled = True
        actions.desktop_target = service.WindowTarget("Synthetic editor", 1, "old")
        with patch.object(service, "read_controls", return_value=[("Save", "saveBtn")]) as read:
            result = handle_command("Find the visible control named Save.", conversation=conversation)
            self.assertIn("Synthetic editor", result)
            token = actions.pending()["token"]
            read.assert_not_called()
            actions.desktop_target = service.WindowTarget("Different window", 2, "new")
            self.assertIn("changed", actions.confirm(token, trusted=True))
            read.assert_not_called()
            handle_command("Find an approved visible control.", conversation=conversation)
            token = actions.pending()["token"]
            self.assertIn("saveBtn", actions.confirm(token, trusted=True))
            read.assert_called_once()

    def test_control_lookup_reports_ambiguity(self):
        choices = [("Save", "saveA"), ("Save", "saveB")]
        self.assertIn("Multiple controls", format_controls(choices, "Save"))
        self.assertIn("saveA", format_controls(choices, "saveA"))
        self.assertNotIn("saveB", format_controls(choices, "saveA"))

    def test_browser_target_checks_native_executable(self):
        backend = Mock()
        backend.window_identity.return_value = "stable"
        target = service.WindowTarget("Misleading Firefox title", 1, "stable")
        backend.window_executable.return_value = "notepad.exe"
        self.assertFalse(service.is_browser_target(target, backend))
        backend.window_executable.return_value = "firefox.exe"
        self.assertTrue(service.is_browser_target(target, backend))
