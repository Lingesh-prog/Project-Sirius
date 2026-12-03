"""Local intelligence, provider selection and conservative intent regressions."""

import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from app.ai.client import AIConfigurationError, AIRateLimitError, create_interactive_client
from app.ai.ollama import OllamaClient, installed_models
from app.core.assistant import handle_command
from app.core.conversation import ConversationContext
from app.core.natural import local_reply
from app.storage.database import initialize_database
from app.tools.reminders.service import list_reminders


class Reply(io.BytesIO):
    status = 200


class IntelligenceTests(unittest.TestCase):
    def test_conversation_reports_rate_limit_without_provider_details(self):
        provider = mock.Mock()
        provider.generate_text.side_effect = AIRateLimitError("private quota identifier")
        reply = handle_command("Explain computational complexity", ai_client=provider)
        self.assertIn("rate-limited", reply)
        self.assertNotIn("private quota", reply)

    def test_opted_in_local_fallback_only_runs_before_cloud_text(self):
        class Cloud:
            def __init__(self, delivered):
                self.delivered = delivered

            def stream_text(self, prompt, *, cancel, **options):
                if self.delivered:
                    yield "Cloud has already sent text. "
                raise AIRateLimitError("private provider identifier")

        local = mock.Mock()
        local.generate_text.return_value = "Local explanation."
        status = []
        answer = handle_command("Explain atoms.", ai_client=Cloud(False), ai_fallback=local, on_status=status.append)
        self.assertIn("Answered using local Ollama", answer)
        self.assertEqual(status, ["thinking locally"])
        local.generate_text.assert_called_once()
        answer = handle_command("Explain atoms.", ai_client=Cloud(True), ai_fallback=local)
        self.assertIn("rate-limited", answer)
        local.generate_text.assert_called_once()

    def test_auto_selects_only_installed_local_model(self):
        with mock.patch("app.ai.ollama.installed_models", return_value=("qwen2.5:7b",)):
            client = create_interactive_client({"SIRIUS_GEMINI_API_KEY": "unused-cloud-key"})
            self.assertEqual((client.provider, client.model), ("ollama", "qwen2.5:7b"))
            with self.assertRaises(AIConfigurationError):
                create_interactive_client({"SIRIUS_OLLAMA_MODEL": "unknown", "SIRIUS_AI_PROVIDER": "ollama"})

    def test_warm_up_sends_no_prompt_and_bounds_residency(self):
        connection = mock.Mock()
        connection.getresponse.return_value = Reply(b'{"done":true}')
        client = OllamaClient("qwen2.5:7b", keep_alive=30, connection=lambda _: connection)
        client.warm_up()
        self.assertEqual(connection.request.call_args.args[:2], ("POST", "/api/generate"))
        self.assertEqual(json.loads(connection.request.call_args.args[2]),
                         {"model": "qwen2.5:7b", "keep_alive": 30, "stream": False, "options": {"num_ctx": 3072}})
        with self.assertRaises(ValueError):
            OllamaClient("qwen2.5:7b", keep_alive=601)
        with self.assertRaises(AIConfigurationError):
            OllamaClient("qwen2.5:7b", keep_alive=0).warm_up()

    def test_ollama_model_discovery_and_streaming(self):
        connection = mock.Mock()
        connection.getresponse.return_value = Reply(
            b'{"models":[{"name":"qwen2.5:7b","size":1},{"name":"x-cloud","size":1}]}'
        )
        self.assertEqual(installed_models(lambda _: connection), ("qwen2.5:7b",))
        connection.getresponse.return_value = Reply(
            b'{"message":{"content":"Hello "},"done":false}\n'
            b'{"message":{"content":"there."},"done":true}\n'
        )
        client = OllamaClient("qwen2.5:7b", connection=lambda _: connection)
        self.assertEqual(list(client.stream_text("hello")), ["Hello ", "there."])
        self.assertEqual(connection.request.call_args.args[:2], ("POST", "/api/chat"))
        self.assertEqual(json.loads(connection.request.call_args.args[2])["keep_alive"], 120)
        connection.close.assert_called()

    def test_explanations_use_single_call_and_keep_followup_context(self):
        provider = mock.Mock()
        provider.generate_text.side_effect = ["Machine learning learns patterns.", "It finds patterns in examples."]
        session = ConversationContext()
        self.assertIn("learns", handle_command("Explain machine learning.", ai_client=provider, conversation=session))
        self.assertIn("examples", handle_command("Make it simpler.", ai_client=provider, conversation=session))
        kwargs = provider.generate_text.call_args.kwargs
        self.assertIn("Explain machine learning.", kwargs["conversation_history"])
        self.assertNotIn("Tool catalog", kwargs["system_prompt"])
        self.assertEqual(provider.generate_text.call_count, 2)

    def test_natural_desktop_alias_requires_allowlist_and_confirmation(self):
        session = ConversationContext()
        with mock.patch("app.tools.automation.service._launch_vscode", return_value=True) as launch:
            self.assertIn("Enable Visual Studio Code", handle_command("Open VS Code.", conversation=session))
            self.assertIn("trusted", handle_command("desktop apps vscode on", conversation=session, trusted_text=False))
            handle_command("desktop apps vscode on", conversation=session)
            proposal = handle_command("Open my coding workspace.", conversation=session)
            self.assertIn("Approve automation.launch_app", proposal)
            launch.assert_not_called()
            token = session.actions.pending()["token"]
            self.assertIn("trusted", handle_command("confirm " + token, conversation=session, trusted_text=False))
            self.assertEqual(handle_command("confirm " + token, conversation=session), "Launching Visual Studio Code.")
            launch.assert_called_once_with("Code.exe")
            handle_command("Open VS Code.", conversation=session)
            token = session.actions.pending()["token"]
            handle_command("desktop apps vscode off", conversation=session)
            self.assertIn("revoked", handle_command("confirm " + token, conversation=session))
            launch.assert_called_once()

    def test_offline_task_and_reminder_followups_use_session_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "test.db"
            initialize_database(db)
            session = ConversationContext()
            self.assertIn("Added", handle_command("Create a task to study databases.", db, conversation=session))
            self.assertIn("high priority", handle_command("Make it high priority.", db, conversation=session))
            now = datetime(2030, 5, 4, 12)
            reply = local_reply("Remind me to study Python at 7 PM.", db, session, now=now)
            self.assertIn("7:00 PM", reply)
            self.assertIn("Which reminder", local_reply("Actually, make that 8 PM.", db, ConversationContext(), now=now))
            self.assertIn("8:00 PM", local_reply("Actually, make that 8 PM.", db, session, now=now))
            self.assertEqual(list_reminders(db)[0][2], "2030-05-04T20:00")
            self.assertIn("What time", local_reply("Remind me to read this evening.", db, session, now=now))
            self.assertIn("read", local_reply("At 9 PM.", db, session, now=now))
            self.assertIsNone(session.reminder_draft)
            self.assertIn("study databases", handle_command("What’s pending?".replace("’", "'"), db, conversation=session))
