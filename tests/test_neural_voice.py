"""Kokoro provider tests with no model dependencies or sound devices."""

import unittest
from threading import Event
from unittest.mock import Mock, patch

from app.voice.config import VoiceConfig
from app.voice.interfaces import VoiceCancelled, VoiceError
from app.voice.neural import KokoroTextToSpeech


class NeuralVoiceTests(unittest.TestCase):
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

    def test_playback_failure_does_not_replay_already_spoken_text(self):
        fallback = Mock()
        provider = KokoroTextToSpeech(VoiceConfig(), fallback)
        with patch.object(provider, "_available", return_value=True), patch.object(
            provider, "synthesize", return_value=([0.1], 24000)
        ), patch.object(provider, "_play", side_effect=VoiceError("output failed")):
            with self.assertRaises(VoiceError):
                provider.speak("Synthetic text.", 15, Event())
            fallback.speak.assert_not_called()
