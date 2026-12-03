"""Loopback protocol and application integration without network or hardware."""

import asyncio
import json
import tempfile
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
from threading import Event
from unittest import mock

from app.ai import AIClient
from app.application.api import create_app
from app.application.runtime import Runtime
from app.application.security import SessionStore
from app.core.lifecycle import AssistantLifecycle
from app.tools.web.research import ResearchResult, Source
from app.voice.config import VoiceConfig
from app.voice.service import VoiceSession


class ApplicationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / "test.db"
        self.research = mock.Mock()
        self.research.status.return_value = {"enabled": True, "provider": "Fake", "search": "configured"}
        self.research.run.return_value = ResearchResult("Public facts", (Source("Source", "https://example.com/"),))
        self.audio, self.stt, self.tts = [mock.Mock() for _ in range(3)]
        for backend in (self.audio, self.stt, self.tts):
            backend.status.return_value = "available"
        self.audio.record.return_value = b"synthetic"
        self.stt.transcribe.return_value = "list tasks"
        def voice_factory(**kwargs):
            return VoiceSession(VoiceConfig(enabled=True), self.audio, self.stt, self.tts, **kwargs)
        self.runtime = Runtime(database, ai=None, research=self.research, voice_factory=voice_factory)
        self.app = create_app(self.runtime)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.addAsyncCleanup(self.lifespan.__aexit__, None, None, None)
        self.cookie = ""
        self.csrf = ""

    async def call(self, path, method="GET", data=None, *, origin="http://127.0.0.1:8765",
                   host="127.0.0.1:8765", auth=True, csrf=True, extra=None):
        seen = []
        payload = b"" if method == "GET" else json.dumps(data or {}).encode()
        headers = {"host": host}
        if origin is not None:
            headers["origin"] = origin
        if method != "GET":
            headers.update({"content-type": "application/json", "content-length": str(len(payload))})
        if auth and self.cookie:
            headers["cookie"] = self.cookie
        if csrf and self.csrf:
            headers["x-sirius-csrf"] = self.csrf
        headers.update(extra or {})
        path, _, query = path.partition("?")
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                 "http_version": "1.1", "method": method, "scheme": "http", "path": path,
                 "root_path": "", "query_string": query.encode(), "server": ("127.0.0.1", 8765),
                 "client": ("127.0.0.1", 53000), "headers": [(k.encode(), v.encode()) for k, v in headers.items()]}
        done = False

        async def receive():
            nonlocal done
            if not done:
                done = True
                return {"type": "http.request", "body": payload, "more_body": False}
            await asyncio.Future()

        async def send(message):
            seen.append(message)

        await self.app(scope, receive, send)
        status = seen[0]["status"]
        headers = {key.decode(): value.decode() for key, value in seen[0]["headers"]}
        body = b"".join(item.get("body", b"") for item in seen[1:])
        return status, headers, json.loads(body) if "application/json" in headers.get("content-type", "") else body

    async def pair(self):
        code = self.runtime.sessions.new_code()
        status, headers, data = await self.call("/api/pair", "POST", {"code": code}, auth=False)
        self.assertEqual(status, 200, data)
        cookies = SimpleCookie(headers["set-cookie"])
        self.cookie = "sirius_session=" + cookies["sirius_session"].value
        self.csrf = data["csrf"]
        return code, headers

    async def test_startup_shell_health_and_private_endpoints(self):
        self.assertTrue(self.runtime.lifecycle.scheduler.is_running)
        status, headers, data = await self.call("/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ready"])
        self.assertEqual(headers["cache-control"], "no-store")
        status, headers, shell = await self.call("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Start microphone", shell)
        self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
        for path in ("/api/dashboard", "/api/tasks", "/api/memory", "/api/settings", "/api/conversation"):
            self.assertEqual((await self.call(path))[0], 401)
        self.runtime.stop()
        self.assertFalse(self.runtime.lifecycle.scheduler.is_running)

    async def test_pair_expiry_replay_and_revocation(self):
        code, headers = await self.pair()
        self.assertIn("HttpOnly", headers["set-cookie"])
        self.assertIn("SameSite=strict", headers["set-cookie"])
        self.assertEqual((await self.call("/api/pair", "POST", {"code": code}))[0], 401)
        self.assertEqual((await self.call("/api/logout", "POST"))[0], 200)
        self.assertEqual((await self.call("/api/tasks"))[0], 401)
        clock = mock.Mock(return_value=0)
        store = SessionStore(clock)
        code = store.new_code()
        clock.return_value = 601
        self.assertIsNone(store.pair(code))

    async def test_origin_host_csrf_and_size_are_enforced(self):
        await self.pair()
        for outcome in (
            await self.call("/api/tasks", "POST", {"title": "demo"}, origin="https://outside.example"),
            await self.call("/api/tasks", "POST", {"title": "demo"}, csrf=False),
            await self.call("/api/tasks", "POST", {"title": "demo"}, origin=None),
            await self.call("/api/tasks", host="outside.example"),
        ):
            self.assertEqual(outcome[0], 403)
        self.assertEqual((await self.call("/api/tasks", "POST", extra={"content-length": "99999"}))[0], 413)
        self.assertEqual((await self.call("/api/tasks", "POST", {"title": ""}))[0], 422)
        self.assertEqual((await self.call("/api/tasks", "POST", {"title": "X", "unexpected": "secret"}))[0], 422)
        self.assertEqual((await self.call("/api/tasks"))[2], [])

    async def test_records_commands_and_destructive_approval(self):
        await self.pair()
        self.assertEqual((await self.call("/api/tasks", "POST", {"title": "Test"}))[0], 201)
        self.assertEqual((await self.call("/api/tasks/1", "PUT", {"title": "Edited", "due_date": "2000-01-01"}))[0], 200)
        self.assertTrue((await self.call("/api/tasks"))[2][0]["overdue"])
        text = (await self.call("/api/command", "POST", {"text": "list tasks"}))[2]["text"]
        self.assertIn("Edited", text)
        pending = (await self.call("/api/tasks/1", "DELETE"))[2]["authorization"]
        self.assertTrue(pending)
        self.assertEqual(len((await self.call("/api/tasks"))[2]), 1)
        self.assertEqual((await self.call("/api/authorization/confirm", "POST", {"code": pending["token"]}))[2]["text"], "Task deleted.")
        self.assertEqual((await self.call("/api/tasks"))[2], [])
        self.assertEqual((await self.call("/api/reminders", "POST", {"text": "Future", "remind_at": "2099-01-01T10:00"}))[0], 201)
        self.assertEqual((await self.call("/api/reminders/1", "PUT", {"text": "Changed", "remind_at": "2099-01-02T10:00"}))[0], 200)
        self.assertEqual((await self.call("/api/reminders"))[2][0]["text"], "Changed")
        self.assertEqual((await self.call("/api/memory", "POST", {"key": "Topic", "value": "Initial"}))[0], 201)
        self.assertEqual((await self.call("/api/memory/1", "PUT", {"key": "Edited", "value": "Updated"}))[0], 200)
        self.assertEqual((await self.call("/api/memory"))[2][0]["value"], "Updated")
        self.assertIn("Edited", str((await self.call("/api/conversation"))[2]))

    async def test_pending_actions_and_conversation_are_isolated(self):
        await self.pair()
        first = self.cookie, self.csrf
        await self.call("/api/command", "POST", {"text": "add task Private first conversation"})
        pending = (await self.call("/api/tasks/1", "DELETE"))[2]["authorization"]
        await self.pair()
        self.assertIsNone((await self.call("/api/authorization"))[2]["authorization"])
        self.assertEqual((await self.call("/api/conversation"))[2], [])
        self.assertIn("no pending", (await self.call("/api/authorization/confirm", "POST", {"code": pending["token"]}))[2]["text"])
        self.cookie, self.csrf = first
        self.assertEqual((await self.call("/api/authorization"))[2]["authorization"], pending)

    async def test_remembered_browser_resumes_with_fresh_csrf_and_revokes(self):
        code = self.runtime.sessions.new_code()
        status, headers, data = await self.call("/api/pair", "POST", {"code": code, "remember": True})
        self.assertEqual(status, 200)
        token = SimpleCookie(headers["set-cookie"])["sirius_session"].value
        self.cookie = "sirius_session=" + token
        self.csrf = data["csrf"]
        await self.call("/api/settings", "PUT", {"persist_history": True})
        await self.call("/api/command", "POST", {"text": "add task Synthetic restart item"})
        self.runtime.sessions.shutdown()
        self.assertEqual((await self.call("/api/tasks", "POST", {"title": "Old CSRF"}))[0], 403)
        profile = (await self.call("/api/session"))[2]
        self.assertTrue(profile["remembered"])
        self.assertNotEqual(profile["csrf"], self.csrf)
        self.csrf = profile["csrf"]
        self.assertIn("Synthetic restart item", str((await self.call("/api/conversation"))[2]))
        self.assertEqual((await self.call("/api/logout", "POST"))[0], 200)
        self.assertEqual((await self.call("/api/session"))[0], 401)

    async def test_provider_settings_do_not_return_or_echo_session_key(self):
        await self.pair()
        with mock.patch("app.application.runtime.create_ai_client") as create, mock.patch(
            "app.application.runtime.installed_models", return_value=("qwen2.5:7b",)
        ):
            provider = create.return_value
            provider.provider = "gemini"
            provider.model = "gemini-3.8-flash"
            provider.generate_text.return_value = "OK"
            status, _, payload = await self.call("/api/intelligence", "PUT", {
                "provider": "gemini", "gemini_key": "synthetic-key", "gemini_model": "gemini-3.8-flash",
            })
            self.assertEqual(status, 200)
            self.assertEqual(create.call_args.args[0]["SIRIUS_GEMINI_API_KEY"], "synthetic-key")
            self.assertNotIn("synthetic-key", repr(payload))
            self.assertTrue((await self.call("/api/intelligence/test", "POST"))[2]["ok"])
            provider.generate_text.assert_called_once_with("Reply with OK.", system_prompt="This is a short connection check.")

    async def test_browser_history_is_opt_in_and_can_be_cleared(self):
        await self.pair()
        session = self.runtime.sessions.authenticate(self.cookie.split("=", 1)[1])
        self.assertIsNone(self.runtime.history_store.load(session.profile))
        await self.call("/api/settings", "PUT", {"persist_history": True, "personality": "direct"})
        await self.call("/api/command", "POST", {"text": "add task Synthetic conversation"})
        await self.call("/api/command", "POST", {"text": "confirm example-secret"})
        saved = self.runtime.history_store.load(session.profile)
        self.assertIn("Synthetic conversation", str(saved))
        self.assertNotIn("example-secret", str(saved))
        self.assertEqual(session.conversation.personality, "direct")
        await self.call("/api/conversation/clear", "POST")
        self.assertEqual(self.runtime.history_store.load(session.profile), [])
        await self.call("/api/settings", "PUT", {"persist_history": False})
        self.assertIsNone(self.runtime.history_store.load(session.profile))

    async def test_stream_authentication_and_complete_final_response(self):
        route = "/api/command/stream"
        self.assertEqual((await self.call(route, "POST", {"text": "list tasks"}))[0], 401)
        await self.pair()
        self.assertEqual((await self.call(route, "POST", {"text": "list tasks"}, csrf=False))[0], 403)
        status, headers, data = await self.call(route, "POST", {"text": "list tasks"})
        self.assertEqual(status, 200)
        lines = [json.loads(line) for line in data.splitlines()]
        self.assertEqual(lines[0]["type"], "status")
        self.assertEqual(lines[-1]["result"]["text"], "No tasks found.")
        self.assertIn("application/x-ndjson", headers["content-type"])

    async def test_stream_cancellation_prevents_partial_tool_execution(self):
        started = Event()

        class Provider(AIClient):
            def generate_text(self, *args, **kwargs):
                raise AssertionError("Expected streaming")

            def stream_text(self, *args, cancel=None, **kwargs):
                yield '{"tool":"tasks.add",'
                started.set()
                cancel.wait(2)
                yield '"arguments":{"title":"Must not be created"}}'

        self.runtime.ai = Provider()
        await self.pair()
        streaming = asyncio.create_task(self.call("/api/command/stream", "POST", {"text":"Please add an agenda item"}))
        self.assertTrue(await asyncio.to_thread(started.wait, 2))
        stale = await self.call("/api/command/cancel", "POST", {"turn_id": "0000000000000000"})
        self.assertEqual(stale[0], 200)
        session = self.runtime.sessions.authenticate(self.cookie.split("=", 1)[1])
        self.assertFalse(session.stream_cancel.is_set())
        response = await self.call("/api/command/cancel", "POST", {"turn_id": session.stream_id})
        self.assertEqual(response[0], 200)
        _, _, data = await streaming
        self.assertIn(b'"cancelled"', data)
        self.assertNotIn(b"tasks.add", data)
        self.assertEqual((await self.call("/api/tasks"))[2], [])

    async def test_second_window_pair_code_requires_auth_and_csrf_and_is_single_use(self):
        self.assertEqual((await self.call("/api/session/pair-code", "POST", auth=False))[0], 401)
        await self.pair()
        self.assertEqual((await self.call("/api/session/pair-code", "POST", csrf=False))[0], 403)
        status, _, payload = await self.call("/api/session/pair-code", "POST")
        self.assertEqual(status, 200)
        options = {"code": payload["code"]}
        self.assertEqual((await self.call("/api/pair", "POST", options, auth=False))[0], 200)
        self.assertEqual((await self.call("/api/pair", "POST", options, auth=False))[0], 401)

    async def test_typed_speech_is_separately_opt_in_and_starts_before_text_finishes(self):
        await self.pair()
        heard = Event()

        class Provider:
            def stream_text(self, prompt, *, cancel, **kwargs):
                yield "Start by defining the smallest step. "
                heard.wait(3)
                yield "Then take it."

        self.runtime.ai = Provider()
        self.tts.speak.side_effect = lambda *_: heard.set()
        await self.call("/api/settings", "PUT", {"speech": True, "speak_content": True, "speak_typed": True})
        status, _, payload = await self.call("/api/command/stream", "POST", {"text": "Explain how to focus."})
        self.assertEqual(status, 200)
        self.assertIn(b'"speaking"', payload)
        self.assertIn(b"Then take it.", payload)
        self.assertTrue(heard.is_set())
        self.audio.record.assert_not_called()

    async def test_voice_stop_with_stale_id_does_not_cancel_current_turn(self):
        await self.pair()
        started = Event()

        def record(_seconds, cancellation):
            started.set()
            cancellation.wait(3)
            return b"synthetic"

        self.audio.record.side_effect = record
        voice = asyncio.create_task(self.call("/api/voice/stream", "POST"))
        self.assertTrue(await asyncio.to_thread(started.wait, 2))
        session = self.runtime.sessions.authenticate(self.cookie.split("=", 1)[1])
        stale = await self.call("/api/voice/cancel", "POST", {"turn_id": "0000000000000000"})
        self.assertEqual(stale[0], 200)
        self.assertFalse(session.voice_stream_cancel.is_set())
        stopped = await self.call("/api/voice/cancel", "POST", {"turn_id": session.voice_stream_id})
        self.assertEqual(stopped[0], 200)
        _, _, payload = await voice
        self.assertIn(b'"cancelled"', payload)
        self.stt.transcribe.assert_not_called()

    async def test_voice_stream_requires_session_and_csrf_before_microphone(self):
        self.assertEqual((await self.call("/api/voice/stream", "POST", auth=False))[0], 401)
        await self.pair()
        self.assertEqual((await self.call("/api/voice/stream", "POST", csrf=False))[0], 403)
        self.audio.record.assert_not_called()
        status, _, payload = await self.call("/api/voice/stream", "POST")
        self.assertEqual(status, 200)
        events = [json.loads(line) for line in payload.splitlines()]
        self.assertIn({"type": "transcription", "text": "list tasks"}, events)
        self.assertIn("No tasks found.", events[-1]["result"]["text"])
        self.audio.record.assert_called_once()

    async def test_voice_and_research_use_shared_offline_services(self):
        await self.pair()
        caps = (await self.call("/api/capabilities"))[2]
        self.assertFalse(caps["ai"])
        self.assertFalse(caps["desktop"]["enabled"])
        self.assertTrue(caps["voice"]["ready"])
        self.audio.record.assert_not_called()
        self.assertEqual((await self.call("/api/settings", "PUT", {"speech": True, "volume": 40}))[0], 200)
        result = (await self.call("/api/voice/start", "POST"))[2]
        self.assertIn("No tasks found.", result["text"])
        self.audio.record.assert_called_once()
        self.tts.speak.assert_called_once()
        research = (await self.call("/api/research", "POST", {"mode": "search", "topic": "synthetic"}))[2]
        self.assertEqual(research["sources"][0]["url"], "https://example.com/")
        self.research.run.assert_called_once()
        self.assertIn("loopback", caps["mobile"].lower())


class LifecycleTests(unittest.TestCase):
    def test_one_scheduler_can_own_a_database(self):
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "single.db"
            primary, duplicate = AssistantLifecycle(db), AssistantLifecycle(db)
            primary.start()
            self.addCleanup(primary.stop)
            with self.assertRaisesRegex(RuntimeError, "Another SIRIUS session"):
                duplicate.start()
            primary.stop()
            duplicate.start()
            duplicate.stop()
