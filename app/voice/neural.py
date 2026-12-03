"""Optional on-device Kokoro speech synthesis with an explicit SAPI fallback."""

import importlib.util
import time
from pathlib import Path

from app.voice.interfaces import VoiceCancelled, VoiceError

MODEL_DIR = Path(__file__).resolve().parents[2] / "models" / "kokoro"
MODEL_NAME = "kokoro-v1.0.int8.onnx"
VOICES_NAME = "voices-v1.0.bin"
PROFILES = {"af_heart": "en-us", "am_michael": "en-us", "bf_emma": "en-gb"}


class KokoroTextToSpeech:
    def __init__(self, config, fallback, *, model_dir=MODEL_DIR):
        self.config = config
        self.fallback = fallback
        self.model_dir = model_dir
        self._engine = None

    def _available(self):
        return (importlib.util.find_spec("kokoro_onnx") is not None
                and importlib.util.find_spec("sounddevice") is not None
                and (self.model_dir / MODEL_NAME).is_file()
                and (self.model_dir / VOICES_NAME).is_file())

    def status(self):
        if self._available():
            return "available"
        if self.fallback.status() == "available":
            return "Kokoro assets unavailable; Windows SAPI fallback"
        return "Kokoro runtime or verified voice assets are missing"

    def voices(self):
        return self.fallback.voices()

    def synthesize(self, text):
        """Return float32 mono audio in memory. This method never opens a device."""
        if self._engine is None:
            from kokoro_onnx import Kokoro
            from onnxruntime import InferenceSession, SessionOptions

            options = SessionOptions()
            options.intra_op_num_threads = 2
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            inference = InferenceSession(str(self.model_dir / MODEL_NAME), options,
                                         providers=["CPUExecutionProvider"])
            self._engine = Kokoro.from_session(inference, str(self.model_dir / VOICES_NAME))
        voice = self.config.neural_voice
        return self._engine.create(text[:500], voice=voice, lang=PROFILES[voice],
                                   speed=1.0 + self.config.rate / 30)

    def speak(self, text, timeout, cancel):
        if cancel.is_set():
            raise VoiceCancelled("Speech playback cancelled.")
        deadline = time.monotonic() + timeout
        samples = None
        if self._available():
            try:
                samples, rate = self.synthesize(text)
            except Exception:
                self._engine = None
        if cancel.is_set():
            raise VoiceCancelled("Speech playback cancelled.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise VoiceError("Speech playback timed out.")
        if samples is None or not len(samples):
            self.fallback.speak(text, remaining, cancel)
            return
        self._play(samples, rate, deadline, cancel)

    def _play(self, samples, rate, deadline, cancel):
        import sounddevice

        block = max(1, rate // 50)
        gain = self.config.volume / 100
        try:
            with sounddevice.OutputStream(samplerate=rate, channels=1, dtype="float32",
                                          blocksize=block, latency="low") as stream:
                try:
                    for start in range(0, len(samples), block):
                        if cancel.is_set():
                            raise VoiceCancelled("Speech playback cancelled.")
                        if time.monotonic() >= deadline:
                            raise VoiceError("Speech playback timed out.")
                        stream.write((samples[start:start + block] * gain).reshape(-1, 1))
                except (VoiceError, KeyboardInterrupt):
                    stream.abort()
                    raise
        except VoiceError:
            raise
        except Exception as error:
            raise VoiceError("Neural speech playback is unavailable.") from error
