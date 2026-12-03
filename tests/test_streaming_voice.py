"""Check that live audio begins from safe text and can be stopped before generation finishes."""

import unittest
from threading import Event
from unittest.mock import Mock

from app.voice.config import VoiceConfig
from app.voice.service import VoiceSession
from app.voice.streaming import SentenceSpeaker


class StreamingVoiceTests(unittest.TestCase):
    def test_speech_starts_before_generation_finishes(self):
        started = Event()

        class Provider:
            def stream_text(self, prompt, *, cancel, **kwargs):
                yield "Birds produce sound with an organ called the syrinx. "
                if not started.wait(3):
                    raise AssertionError("The voice waited until text generation finished.")
                yield "It sits near the base of their windpipe."

        audio = Mock()
        audio.status.return_value = "available"
        stt = Mock()
        stt.status.return_value = "available"
        stt.transcribe.return_value = "Explain how birds sing."
        tts = Mock()
        tts.speak.side_effect = lambda *_: started.set()

        session = VoiceSession(VoiceConfig(enabled=True, allow_ai=True, speak_content=True),
                               audio, stt, tts, ai_client=Provider())
        session.speech_enabled = True
        deltas = []
        result = session.run_turn(on_delta=deltas.append)
        self.assertIn("windpipe", result.text)
        self.assertTrue(started.is_set())
        self.assertEqual("".join(deltas), result.text)
        self.assertEqual(tts.speak.call_count, 2)

    def test_blocks_code_and_cancel_drops_queued_sentences(self):
        cancel, entered = Event(), Event()
        spoken = []

        def play(sentence):
            spoken.append(sentence)
            entered.set()
            cancel.wait(3)

        speaker = SentenceSpeaker(play, cancel, lambda _: None)
        speaker.offer("This part is safe. This sentence is queued. ")
        self.assertTrue(entered.wait(3))
        speaker.offer("`")
        speaker.offer("``python print('private')```")
        cancel.set()
        speaker.finish()
        self.assertEqual(spoken, ["This part is safe."])
