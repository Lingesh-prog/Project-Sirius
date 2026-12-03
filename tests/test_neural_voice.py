"""Kokoro provider tests with no model dependencies or sound devices."""

import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.voice.config import VoiceConfig
from app.voice.interfaces import VoiceCancelled, VoiceError
from app.voice.neural import KokoroTextToSpeech
from app.voice.piper import PiperTextToSpeech


class NeuralVoiceTests(unittest.TestCase):
    def setUp(self):
        runtime = SimpleNamespace(RunOptions=lambda: SimpleNamespace(terminate=False))
        self.enterContext(patch.dict("sys.modules", {"onnxruntime": runtime}))
    def test_fallback_and_cancel_do_not_open_neural_playback(self):
        fallback = Mock()
        provider = KokoroTextToSpeech(VoiceConfig(), fallback)
        cancel = Event()
        with patch.object(provider, "_available", return_value=True), patch.object(
            provider, "synthesize", side_effect=RuntimeError("unavailable model")
        ), patch.object(provider, "_play") as play:
            provider.speak("Synthetic text.", 15, cancel)
            fallback.speak.assert_called_once()
            cancel.set()
            with self.assertRaises(VoiceCancelled):
                provider.speak("Synthetic text.", 15, cancel)
            play.assert_not_called()

    def test_piper_timeout_falls_back_without_replaying_cancelled_text(self):
        fallback = Mock()
        provider = PiperTextToSpeech(VoiceConfig(), fallback)
        cancel = Event()
        with patch.object(provider, "_available", return_value=True), patch.object(
            provider, "synthesize", side_effect=[VoiceError("timeout"), VoiceCancelled("stopped")]
        ), patch("app.voice.piper.play_frames") as play:
            provider.speak("Synthetic text.", 15, cancel)
            fallback.speak.assert_called_once()
            with self.assertRaises(VoiceCancelled):
                provider.speak("Synthetic text.", 15, cancel)
            play.assert_not_called()
            fallback.speak.assert_called_once()

    def test_playback_failure_does_not_replay_already_spoken_text(self):
        fallback = Mock()
        provider = KokoroTextToSpeech(VoiceConfig(), fallback)
        with patch.object(provider, "_available", return_value=True), patch.object(
            provider, "synthesize", return_value=([0.1], 24000)
        ), patch.object(provider, "_play", side_effect=VoiceError("output failed")):
            with self.assertRaises(VoiceError):
                provider.speak("Synthetic text.", 15, Event())
            fallback.speak.assert_not_called()
