"""Regression tests for the shared safety and service boundaries."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from app import cli
from app.core.agent.loop import AgentLoop, AgentStep
from app.core.assistant import handle_command
from app.core.authorization import ActionSession
from app.core.conversation import ConversationContext
from app.storage.database import get_connection, initialize_database
from app.tools.automation import service as automation
from app.tools.desktop import service as desktop
from app.tools.desktop.backend import WindowsDesktopBackend, KEYEVENTF_KEYUP
from app.tools.memory import service as memory
from app.tools.reminders import service as reminders
from app.tools.reminders.scheduler import ReminderScheduler
from app.tools.tasks import service as tasks


def token_from(proposal):
    return proposal.split("type confirm ", 1)[1].split(".", 1)[0]


class SharedBoundaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "test.db"
        initialize_database(self.db)
        self.session = ConversationContext()

    def command(self, text, **kwargs):
        kwargs.setdefault("conversation", self.session)
        return handle_command(text, database_path=self.db, **kwargs)

    def test_expiry_mismatch_cancellation_and_replay(self):
        clock = mock.Mock(return_value=10)
        actions = ActionSession(clock=clock, ttl=5)
        operation = mock.Mock(return_value="done")
        token = token_from(actions.propose("delete", "Delete?", operation))
        self.assertIn("trusted text", actions.confirm(token, trusted=False))
        self.assertIn("does not match", actions.confirm("wrong", trusted=True))
        self.assertIn("no pending", ActionSession().confirm(token, trusted=True))
        clock.return_value = 15
        self.assertIn("expired", actions.confirm(token, trusted=True))
        token = token_from(actions.propose("delete", "Delete?", operation))
        actions.cancel()
        self.assertIn("no pending", actions.confirm(token, trusted=True))
        token = token_from(actions.propose("delete", "Delete?", operation))
        self.assertEqual(actions.confirm(token, trusted=True), "done")
        self.assertIn("no pending", actions.confirm(token, trusted=True))
        operation.assert_called_once_with()

    def test_model_output_cannot_redeem_a_valid_token(self):
        self.command("add task synthetic title")
        token = token_from(self.command("delete task 1"))
        provider = mock.Mock()
        provider.generate_text.return_value = f"confirm {token}"
        self.command("model must not authorize", ai_client=provider)
        self.assertIn("trusted text", self.command(f"confirm {token}", trusted_text=False))
        self.assertEqual(len(tasks.get_tasks(self.db)), 1)
        self.assertEqual(self.command(f"confirm {token}"), "Task deleted.")

    def test_memory_disclosure_defaults_off_and_private_commands_stay_local(self):
        self.command("memory save synthetic = private marker")
        provider = mock.Mock()
        provider.generate_text.return_value = "A response."
        self.command("what is synthetic?", ai_client=provider)
        request = provider.generate_text.call_args.kwargs
        self.assertIsNone(request["relevant_memories"])
        self.assertIsNone(request["conversation_history"])
        self.assertNotIn("memory.list", request["system_prompt"])

    def test_desktop_denies_default_and_rechecks_native_target_at_confirmation(self):
        backend = mock.Mock()
        backend.list_windows.return_value = [("Editor", 12)]
        backend.window_identity.return_value = (12, 42)
        backend.active_handle.return_value = 12
        provider = mock.Mock()
        provider.generate_text.return_value = json.dumps({"tool": "desktop.press_key", "arguments": {"key": "enter"}})
        with mock.patch.object(desktop, "_backend", backend):
            self.assertIn("Unknown tool", self.command("press a key", ai_client=provider))
            self.assertNotIn("desktop.press_key", provider.generate_text.call_args.kwargs["system_prompt"])
            self.command("desktop on")
            self.command("desktop select Editor")
            token = token_from(self.command("press a key", ai_client=provider))
            backend.press_key.assert_not_called()
            backend.active_handle.return_value = 99
            self.assertIn("foreground", self.command(f"confirm {token}"))
            backend.press_key.assert_not_called()
            backend.active_handle.return_value = 12
            token = token_from(self.command("press a key", ai_client=provider))
            backend.window_identity.return_value = None
            self.assertIn("closed, changed", self.command(f"confirm {token}"))
            backend.press_key.assert_not_called()

    def test_full_screen_capture_requires_separate_text_approval(self):
        backend = mock.Mock()
        backend.capture_screen.return_value = True
        with mock.patch.object(desktop, "_backend", backend):
            self.command("desktop on")
            self.assertIn("trusted", self.command("desktop capture screen", trusted_text=False))
            proposal = self.command("desktop capture screen")
            backend.capture_screen.assert_not_called()
            token = token_from(proposal)
            self.assertIn("trusted", self.command(f"confirm {token}", trusted_text=False))
            self.assertIn("Screenshot saved", self.command(f"confirm {token}"))
            backend.capture_screen.assert_called_once()

    def test_screenshot_retention_cleanup_and_backend_failure(self):
        class Backend:
            succeed = True

            def capture_screen(self, path):
                return self.succeed

        backend = Backend()
        with tempfile.TemporaryDirectory() as root, mock.patch.object(desktop.tempfile, "gettempdir", return_value=root), mock.patch.object(desktop, "_capture_directories", {}):
            for _ in range(desktop.MAX_CAPTURES + 2):
                path = Path(desktop.capture_screen(backend))
                self.assertTrue(path.is_relative_to(root))
                self.assertEqual(path.suffix, ".bmp")
            self.assertEqual(len(list(path.parent.glob("*.bmp"))), desktop.MAX_CAPTURES)
            backend.succeed = False
            self.assertIsNone(desktop.capture_screen(backend))
            desktop.cleanup_captures()
            self.assertFalse(path.parent.exists())

    def test_system_shortcuts_cannot_escape_an_approved_window(self):
        backend = mock.Mock()
        target = desktop.WindowTarget("Editor", 12, (12, 42))
        with desktop.use_target(target):
            with self.assertRaisesRegex(ValueError, "System-wide"):
                desktop.hotkey("alt+tab", backend)
            with self.assertRaisesRegex(ValueError, "System-wide"):
                desktop.press_key("printscreen", backend)
        backend.hotkey.assert_not_called()
        backend.press_key.assert_not_called()

    def test_desktop_target_selection_rejects_ambiguous_titles(self):
        backend = mock.Mock()
        backend.list_windows.return_value = [("Editor alpha", 12), ("Editor beta", 13)]
        with self.assertRaisesRegex(ValueError, "More than one"):
            desktop.select_target("Editor", backend=backend)
        backend.window_identity.assert_not_called()

    def test_cli_invalid_delete_does_not_dispatch(self):
        for invalid in ("", "not a number", "0x12"):
            with mock.patch.object(cli, "display_tasks"), mock.patch(
                "builtins.input", return_value=invalid
            ), mock.patch("builtins.print"), mock.patch.object(cli, "handle_command") as handle:
                cli.delete_existing_task(self.session)
                handle.assert_not_called()

    def test_blank_context_failure_and_tool_exception_are_sanitized(self):
        provider = mock.Mock()
        self.assertEqual(self.command(" ", ai_client=provider), "Enter a command.")
        provider.generate_text.assert_not_called()
        with mock.patch("app.core.assistant.assemble_context", side_effect=RuntimeError("secret")):
            self.assertEqual(self.command("try AI", ai_client=provider), "SIRIUS could not complete that command.")
        provider.generate_text.return_value = '{"tool":"tasks.list","arguments":{}}'
        with mock.patch("app.tools.tasks.service.get_tasks", side_effect=OSError("secret")):
            self.assertEqual(self.command("show my work", ai_client=provider), "The tool could not complete the action.")

    def test_aggregate_observation_budget(self):
        loop = AgentLoop(mock.Mock(), max_observation_chars=9)
        steps = [
            AgentStep(1, "tasks.list", {"text": "redact me"}, "111111"),
            AgentStep(2, "memory.list", {}, "222222"),
        ]
        prompt = loop._compose_step_prompt("keep the request", steps)
        self.assertIn("111111", prompt)
        self.assertIn("222", prompt)
        self.assertNotIn("2222", prompt)
        self.assertNotIn("redact me", prompt)
        self.assertIn("keep the request", prompt)

    def test_reminders_mixed_timezones_and_malformed_record(self):
        for text, at in (
            ("naive", "2001-01-01T12:00"),
            ("utc", "2026-01-01T12:00Z"),
            ("offset", "2026-01-01T13:00+01:00"),
            ("future", "2026-01-01T13:00Z"),
        ):
            reminders.create_reminder(text, at, self.db)
        connection = get_connection(self.db)
        try:
            connection.execute("INSERT INTO reminders (text, remind_at, created_at) VALUES ('bad', 'broken', 'today')")
            connection.commit()
        finally:
            connection.close()
        due = reminders.get_due_reminders(datetime(2026, 1, 1, 12, tzinfo=timezone.utc), self.db)
        self.assertEqual({record[1] for record in due}, {"naive", "utc", "offset"})

    def test_reminder_delivery_retries_and_bounded_failure(self):
        reminders.create_reminder("retry", "2001-01-01T12:00", self.db)
        reminders.create_reminder("leave pending", "2001-01-01T12:00", self.db)
        attempts = {}
        def callback(row):
            key = row[1]
            attempts[key] = attempts.get(key, 0) + 1
            if key == "leave pending" or attempts[key] == 1:
                raise RuntimeError("private detail")
        scheduler = ReminderScheduler(database_path=self.db, on_trigger=callback)
        with self.assertLogs("app.tools.reminders.scheduler", "WARNING") as logs:
            for _ in range(6):
                scheduler.run_once()
        self.assertNotIn("private detail", repr(logs.output))
        self.assertEqual(attempts, {"retry": 2, "leave pending": 3})
        self.assertEqual([row[3] for row in reminders.list_reminders(self.db)], ["Completed", "Pending"])

    def test_task_deadlines_and_concurrent_memory_save(self):
        task = tasks.add_task("synthetic", due_date="2026-01-01", database_path=self.db)
        self.assertTrue(tasks.is_overdue("2026-01-01", "Pending", today=date(2026, 1, 2)))
        self.assertFalse(tasks.is_overdue("2026-01-01", "Completed", today=date(2026, 1, 2)))
        self.assertFalse(tasks.is_overdue("broken", "Pending"))
        with self.assertRaises(ValueError):
            tasks.update_task(task, self.db, due_date="2026-02-30")
        tasks.update_task(task, self.db, due_date=None)
        self.assertIsNone(tasks.get_tasks(self.db)[0][3])
        with ThreadPoolExecutor(max_workers=4) as workers:
            ids = list(workers.map(lambda number: memory.save_memory("one key", str(number), self.db), range(12)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(len(memory.list_memories(self.db)), 1)


class MockNativeTests(unittest.TestCase):
    def test_dispatch_marks_success_and_uses_system_directory(self):
        fake_windows = mock.Mock()
        def directory(buffer, size):
            buffer.value = "C:/Windows/System32"
            return len(buffer.value)
        fake_windows.kernel32.GetSystemDirectoryW.side_effect = directory
        with mock.patch.object(automation.sys, "platform", "win32"), mock.patch.object(
            automation.ctypes, "windll", fake_windows, create=True
        ), mock.patch.object(automation.os, "startfile", create=True) as launch:
            self.assertTrue(automation.launch_app("notepad"))
            self.assertEqual(Path(launch.call_args.args[0]).name, "notepad.exe")
            launch.side_effect = OSError("failed")
            self.assertFalse(automation.launch_app("notepad"))

    def test_native_window_state_uses_result_and_releases_held_modifier(self):
        backend = WindowsDesktopBackend.__new__(WindowsDesktopBackend)
        backend._user32 = mock.Mock()
        backend._verify_input = None
        backend._user32.ShowWindow.return_value = 0
        backend._user32.IsIconic.return_value = 1
        backend._user32.IsZoomed.return_value = 0
        self.assertTrue(backend.minimize_window(11))
        self.assertFalse(backend.maximize_window(11))
        with mock.patch.object(backend, "_send_key", side_effect=[True, False, True]) as send:
            self.assertFalse(backend.hotkey(["ctrl", "s"]))
            self.assertEqual(send.call_args.args[-1], KEYEVENTF_KEYUP)


    def test_gdi_reselects_original_bitmap_before_extracting_and_releases_handles(self):
        backend = WindowsDesktopBackend.__new__(WindowsDesktopBackend)
        backend._user32 = mock.Mock()
        backend._gdi32 = mock.Mock()
        backend._screen_size = mock.Mock(return_value=(2, 2))
        backend._user32.GetDC.return_value = 10
        backend._gdi32.CreateCompatibleDC.return_value = 11
        backend._gdi32.CreateCompatibleBitmap.return_value = 12
        backend._gdi32.SelectObject.side_effect = [13, 12]
        backend._gdi32.BitBlt.return_value = 1
        backend._gdi32.GetDIBits.return_value = 2
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "synthetic.bmp"
            self.assertTrue(backend.capture_screen(target))
            self.assertEqual(target.read_bytes()[:2], b"BM")
        calls = backend._gdi32.mock_calls
        reselect = calls.index(mock.call.SelectObject(11, 13))
        extract = next(index for index, call in enumerate(calls) if call[0] == "GetDIBits")
        self.assertLess(reselect, extract)
        backend._gdi32.DeleteObject.assert_called_once_with(12)
        backend._gdi32.DeleteDC.assert_called_once_with(11)
        backend._user32.ReleaseDC.assert_called_once_with(None, 10)

    def test_unicode_text_reports_partial_delivery_without_retry(self):
        backend = WindowsDesktopBackend.__new__(WindowsDesktopBackend)
        backend._verify_input = None
        with mock.patch.object(backend, "_send_key", side_effect=[True, True, False]) as send:
            with self.assertRaisesRegex(ValueError, "after 1 UTF-16 units"):
                backend.type_text("A\U0001f600")
            self.assertEqual(send.call_count, 3)
