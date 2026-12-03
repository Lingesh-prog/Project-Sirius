"""Voice exercises use synthetic PCM, fake providers and a disposable database."""

import contextlib
import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from app import cli
from app.core.assistant import handle_command
from app.core.conversation import ConversationContext
from app.storage.database import initialize_database
from app.voice.config import VoiceConfig
from app.voice.endpoint import SpeechEndpoint
from app.voice.interfaces import VoiceError
from app.voice.providers import SapiTextToSpeech, SoundDeviceInput, VoskSpeechToText, _recognize
from app.voice.service import VoiceSession, VoiceState


def fake_provider():
    backend = mock.Mock()
    backend.status.return_value = "available"
    return backend


class VoiceConfigTests(unittest.TestCase):
    def test_defaults_and_supported_values(self):
        config = VoiceConfig.from_environment({})
        self.assertFalse(config.enabled)
        config = VoiceConfig.from_environment({
            "SIRIUS_VOICE_ENABLED": "yes", "SIRIUS_VOICE_TIMEOUT": "9",
            "SIRIUS_VOICE_RATE": "-3", "SIRIUS_VOICE_VOLUME": "42",
            "SIRIUS_STT_MODEL_PATH": "model", "SIRIUS_TTS_PROVIDER": "none",
        })
        self.assertTrue(config.enabled)
        self.assertEqual((config.timeout, config.rate, config.volume), (9, -3, 42))
        self.assertEqual(config.model, Path("model"))

    def test_invalid_settings_are_reported(self):
        for name, value in (
            ("SIRIUS_VOICE_ENABLED", "maybe"), ("SIRIUS_VOICE_TIMEOUT", "nan"),
            ("SIRIUS_VOICE_DURATION", "-1"), ("SIRIUS_VOICE_VOLUME", "101"),
            ("SIRIUS_STT_PROVIDER", "cloud"), ("SIRIUS_TTS_PROVIDER", "custom"),
        ):
            with self.subTest(name=name), self.assertRaises(VoiceError):
                VoiceConfig.from_environment({name: value})

    def test_optional_dependencies_are_checked_without_opening_audio(self):
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual(SoundDeviceInput().status(), "install sounddevice")
            self.assertEqual(VoskSpeechToText(None).status(), "install vosk")
            with mock.patch.object(sys, "platform", "win32"):
                self.assertEqual(SapiTextToSpeech(VoiceConfig()).status(), "install pywin32")


class VoiceIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "voice-test.db"
        initialize_database(self.path)
        self.conversation = ConversationContext()
        self.audio, self.stt, self.tts = [fake_provider() for _ in range(3)]
        self.audio.record.return_value = b"synthetic PCM"

    def session(self, enabled=True, provider=None, allow_ai=False):
        return VoiceSession(
            VoiceConfig(enabled=enabled, allow_ai=allow_ai),
            self.audio, self.stt, self.tts, database_path=self.path,
            ai_client=provider, conversation=self.conversation,
        )

    def text(self, command, **kwargs):
        return handle_command(command, database_path=self.path, conversation=self.conversation, **kwargs)

    def test_offline_task_reminder_and_explicit_memory_use_shared_pipeline(self):
        voice = self.session()
        voice.speech_enabled = True
        states = []
        for text, stored in (
            ("add task synthetic task", "Task created"),
            ("add reminder synthetic reminder at 2027-02-18T08:00", "Reminder created"),
            ("memory save music = jazz", "Memory saved"),
        ):
            self.stt.transcribe.return_value = text
            self.assertIn(stored, voice.run_turn(on_state=states.append).text)
        self.assertIn("synthetic task", self.text("list tasks"))
        self.assertIn("synthetic reminder", self.text("list reminders"))
        self.assertIn("jazz", self.text("memory list"))
        self.assertEqual(states[:4], [VoiceState.LISTENING, VoiceState.PROCESSING, VoiceState.SPEAKING, VoiceState.IDLE])
        spoken = [entry.args[0] for entry in self.tts.speak.call_args_list]
        self.assertNotIn("jazz", repr(spoken))
        self.assertIn("Your task was created.", spoken)

    def test_offline_voice_text_does_not_reach_a_later_typed_ai_turn(self):
        self.stt.transcribe.return_value = "add task private voice transcript"
        self.assertIn("Task created", self.session().run_turn().text)
        provider = fake_provider()
        provider.generate_text.return_value = "No action needed."
        self.text("ordinary typed question", ai_client=provider)
        self.assertIsNone(provider.generate_text.call_args.kwargs["conversation_history"])

    def test_voice_cannot_confirm_even_with_the_exact_token(self):
        self.text("add task preserve this")
        proposal = self.text("delete task 1")
        token = proposal.split("type confirm ", 1)[1].split(".", 1)[0]
        self.stt.transcribe.return_value = f"confirm {token}"
        voice = self.session()
        voice.speech_enabled = True
        self.assertIn("trusted text", voice.run_turn().text)
        self.assertNotIn(token, self.tts.speak.call_args.args[0])
        self.assertIn("preserve this", self.text("list tasks"))
        self.assertEqual(self.text(f"confirm {token}"), "Task deleted.")

    def test_voice_cannot_enable_desktop_or_grant_model_action(self):
        self.stt.transcribe.return_value = "desktop on"
        self.assertIn("trusted session text", self.session().run_turn().text)
        provider = fake_provider()
        provider.generate_text.return_value = '{"tool":"desktop.click","arguments":{"x":10,"y":12}}'
        self.stt.transcribe.return_value = "click the desktop"
        self.assertIn("Unknown tool", self.session(provider=provider, allow_ai=True).run_turn().text)

    def test_ai_requires_voice_opt_in_and_fallback_remains_text(self):
        provider = fake_provider()
        provider.generate_text.return_value = json.dumps({"tool": "tasks.add", "arguments": {"title": "through fake AI"}})
        self.stt.transcribe.return_value = "please make a task"
        self.assertIn("Unknown command", self.session(provider=provider).run_turn().text)
        provider.generate_text.assert_not_called()
        self.assertIn("Task created", self.session(provider=provider, allow_ai=True).run_turn().text)
        provider.generate_text.side_effect = RuntimeError("private provider failure")
        answer = self.session(provider=provider, allow_ai=True).run_turn()
        self.assertNotIn("private", answer.text)

    def test_disabled_missing_silent_and_failed_recording_restore_idle(self):
        self.assertIn("off", self.session(enabled=False).run_turn().text)
        self.audio.record.assert_not_called()
        voice = self.session()
        self.audio.status.return_value = "no usable microphone"
        self.assertIn("unavailable", voice.run_turn().text)
        self.audio.status.return_value = "available"
        self.stt.transcribe.return_value = "   "
        self.assertIn("No speech", voice.run_turn().text)
        self.audio.record.side_effect = VoiceError("Microphone recording timed out.")
        self.assertIn("timed out", voice.run_turn().text)
        self.assertIs(voice.state, VoiceState.IDLE)

    def test_cancel_and_concurrent_recording_fail_closed(self):
        voice = self.session()
        entered, release = threading.Event(), threading.Event()

        def record(seconds, cancel):
            entered.set()
            release.wait(2)
            return b"pcm"

        self.audio.record.side_effect = record
        answers = []
        thread = threading.Thread(target=lambda: answers.append(voice.run_turn()))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertIn("already active", voice.run_turn().text)
            voice.shutdown()
        finally:
            release.set()
            thread.join(2)
        self.assertIn("cancelled", answers[0].text)
        self.stt.transcribe.assert_not_called()
        self.assertIs(voice.state, VoiceState.STOPPED)

    def test_speech_failure_preserves_successful_command_and_text(self):
        voice = self.session()
        voice.speech_enabled = True
        self.stt.transcribe.return_value = "add task survives"
        self.tts.speak.side_effect = OSError("sensitive device name")
        answer = voice.run_turn()
        self.assertIn("Task created", answer.text)
        self.assertIn("unavailable", answer.feedback)
        self.assertIn("survives", self.text("list tasks"))

    def test_cli_running_text_then_voice_is_explicit(self):
        voice = self.session(enabled=False)
        self.stt.transcribe.return_value = "list tasks"
        with mock.patch.object(cli, "_create_optional_ai_client", return_value=None), mock.patch.object(
            cli.VoiceSession, "from_environment", return_value=voice
        ), mock.patch("builtins.input", side_effect=["voice status", "voice on", "voice start", "voice off", "5"]), mock.patch("builtins.print") as output:
            cli.run()
        self.audio.record.assert_called_once()
        self.assertIn("Voice listening", repr(output.mock_calls))
        self.assertIn("No tasks found.", repr(output.mock_calls))
        self.assertIs(voice.state, VoiceState.STOPPED)


class EndpointTests(unittest.TestCase):
    def test_silence_has_no_endpoint_until_after_voiced_audio(self):
        from array import array

        sample = SpeechEndpoint(1000)
        silence = bytes(100)
        for _ in range(20):
            self.assertFalse(sample.accept(silence))
        voice = array('h', [1400] * 50).tobytes()
        for _ in range(4):
            self.assertFalse(sample.accept(voice))
        self.assertGreater(sample.level, 0)
        for _ in range(12):
            self.assertFalse(sample.accept(silence))
        self.assertTrue(sample.accept(silence))
        self.assertEqual(sample.level, 0)


class NativeProviderTests(unittest.TestCase):
    def test_vosk_status_checks_the_model_is_readable(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("importlib.util.find_spec", return_value=object()):
            target = Path(folder)
            recognizer = VoskSpeechToText(target)
            self.assertIn("unreadable", recognizer.status())
            (target / "am").mkdir()
            (target / "am" / "final.mdl").write_bytes(b"synthetic")
            self.assertEqual(recognizer.status(), "available")

    def test_input_stream_closes_after_synthetic_capture(self):
        module = types.SimpleNamespace(CallbackStop=type("CallbackStop", (Exception,), {}))
        closed = mock.Mock()

        @contextlib.contextmanager
        def stream(**options):
            try:
                with contextlib.suppress(module.CallbackStop):
                    options["callback"](bytes(32000), 16000, None, False)
                yield
            finally:
                closed()

        module.RawInputStream = stream
        audio = SoundDeviceInput()
        with mock.patch.dict(sys.modules, {"sounddevice": module}), mock.patch.object(audio, "status", return_value="available"):
            self.assertEqual(len(audio.record(1, threading.Event())), 32000)
        closed.assert_called_once()

    def test_vosk_worker_uses_explicit_model_and_closes_pipe(self):
        model, recognizer, sender = mock.Mock(), mock.Mock(), mock.Mock()
        recognizer.AcceptWaveform.return_value = True
        recognizer.Result.return_value = '{"text":"add task"}'
        recognizer.FinalResult.return_value = '{"text":"synthetic"}'
        module = types.SimpleNamespace(Model=model, KaldiRecognizer=mock.Mock(return_value=recognizer), SetLogLevel=mock.Mock())
        with mock.patch.dict(sys.modules, {"vosk": module}):
            _recognize(sender, "local-model", b"pcm")
        sender.send.assert_called_once_with("add task synthetic")
        sender.close.assert_called_once()
        model.assert_called_once_with(model_path="local-model")

    def test_vosk_timeout_releases_worker_and_pipes(self):
        recognizer = VoskSpeechToText(Path("local-model"))
        context, pipe, output, worker = [mock.Mock() for _ in range(4)]
        context.Pipe.return_value = (pipe, output)
        context.Process.return_value = worker
        worker.is_alive.side_effect = [True, False, False]
        with mock.patch.object(recognizer, "status", return_value="available"), mock.patch(
            "app.voice.providers.multiprocessing.get_context", return_value=context
        ), mock.patch("app.voice.providers.time.monotonic", side_effect=[0, 10]):
            with self.assertRaisesRegex(VoiceError, "timed out"):
                recognizer.transcribe(b"\xff\x7f", 1, threading.Event())
        worker.terminate.assert_called_once()
        worker.close.assert_called_once()
        pipe.close.assert_called_once()

    def test_sapi_sets_options_and_purges_on_timeout(self):
        speaker, pythoncom = mock.Mock(), mock.Mock()
        speaker.WaitUntilDone.return_value = False
        backend = SapiTextToSpeech(VoiceConfig(rate=2, volume=30))
        dispatch = mock.Mock(return_value=speaker)
        with mock.patch.object(backend, "status", return_value="available"), mock.patch.dict(
            sys.modules, {"pythoncom": pythoncom, "win32com.client": types.SimpleNamespace(Dispatch=dispatch)}
        ), mock.patch("app.voice.providers.time.monotonic", side_effect=[0, 3]):
            with self.assertRaisesRegex(VoiceError, "timed out"):
                backend.speak("synthetic text", 1, threading.Event())
        self.assertEqual((speaker.Rate, speaker.Volume), (2, 30))
        speaker.Speak.assert_has_calls([mock.call("synthetic text", 17), mock.call("", 19)])
        pythoncom.CoInitialize.assert_called_once()
        pythoncom.CoUninitialize.assert_called_once()
