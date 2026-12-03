"""Local PortAudio input, Vosk recognition and Windows SAPI playback."""

import importlib.util
import json
import multiprocessing
import sys
import time
from array import array
from threading import Event

from app.voice.interfaces import VoiceCancelled, VoiceError
from app.voice.endpoint import SpeechEndpoint

SAMPLE_RATE = 16000


def _check_cancel(cancel):
    if cancel.is_set():
        raise VoiceCancelled("Voice interaction cancelled.")


class SoundDeviceInput:
    def __init__(self, device=None, silence=0.65):
        self.device = device
        self.silence = silence
        self.level = 0.0

    def devices(self):
        try:
            import sounddevice
            return [{"id": index, "name": entry["name"]} for index, entry in enumerate(sounddevice.query_devices())
                    if entry["max_input_channels"] > 0]
        except (ImportError, OSError, RuntimeError):
            return []

    def status(self):
        if importlib.util.find_spec("sounddevice") is None:
            return "install sounddevice"
        try:
            import sounddevice
            sounddevice.query_devices(device=self.device, kind="input")
        except Exception:
            return "no usable microphone"
        return "available"

    def record(self, seconds, cancel):
        _check_cancel(cancel)
        if self.status() != "available":
            raise VoiceError("No microphone is available. Check voice status.")
        import sounddevice

        size = int(seconds * SAMPLE_RATE) * 2
        pcm = bytearray()
        finished = Event()
        failed = Event()
        endpoint = SpeechEndpoint(SAMPLE_RATE, silence=self.silence)

        def receive(data, frames, timing, status):
            if status:
                failed.set()
                finished.set()
                raise sounddevice.CallbackStop
            if cancel.is_set():
                raise sounddevice.CallbackStop
            block = bytes(data)[:size - len(pcm)]
            pcm.extend(block)
            ended = endpoint.accept(block)
            self.level = endpoint.level
            if len(pcm) == size or ended:
                finished.set()
                raise sounddevice.CallbackStop

        try:
            with sounddevice.RawInputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="int16", device=self.device,
                blocksize=800, callback=receive,
            ):
                deadline = time.monotonic() + seconds + 2
                while not finished.wait(0.05):
                    _check_cancel(cancel)
                    if time.monotonic() >= deadline:
                        raise VoiceError("Microphone recording timed out.")
        except VoiceError:
            raise
        except Exception as error:
            raise VoiceError("Microphone recording failed.") from error
        finally:
            self.level = 0.0
        _check_cancel(cancel)
        if failed.is_set():
            raise VoiceError("Microphone recording was interrupted.")
        return bytes(pcm)


class VoskSpeechToText:
    def __init__(self, model):
        self._model = model

    def status(self):
        if importlib.util.find_spec("vosk") is None:
            return "install vosk"
        if self._model is None:
            return "set SIRIUS_STT_MODEL_PATH to an installed model directory"
        try:
            with (self._model / "am" / "final.mdl").open("rb") as model_file:
                if model_file.read(1):
                    return "available"
        except OSError:
            pass
        return "local Vosk model is missing or unreadable"

    def transcribe(self, pcm, timeout, cancel):
        _check_cancel(cancel)
        if self.status() != "available":
            raise VoiceError("Local recognition is unavailable. Check voice status.")
        samples = array("h", pcm)
        if not samples or max(map(abs, samples)) < 200:
            return ""
        context = multiprocessing.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        worker = context.Process(
            target=_recognize, args=(sender, str(self._model), pcm), daemon=True
        )
        started = False
        try:
            worker.start()
            started = True
            sender.close()
            deadline = time.monotonic() + timeout
            while True:
                _check_cancel(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise VoiceError("Speech recognition timed out.")
                if receiver.poll(min(remaining, 0.05)):
                    try:
                        text = receiver.recv()
                    except EOFError:
                        text = None
                    if isinstance(text, str):
                        return text
                    raise VoiceError("Local recognition failed. Check the Vosk model.")
        finally:
            receiver.close()
            sender.close()
            if started:
                worker.join(0.1)
                if worker.is_alive():
                    worker.terminate()
                    worker.join(1)
                if worker.is_alive():
                    worker.kill()
                    worker.join(1)
                if not worker.is_alive():
                    worker.close()


def _recognize(sender, model, pcm):
    try:
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        recognizer = KaldiRecognizer(Model(model_path=model), SAMPLE_RATE)
        parts = []
        for offset in range(0, len(pcm), 8000):
            if recognizer.AcceptWaveform(pcm[offset:offset + 8000]):
                parts.append(json.loads(recognizer.Result()).get("text", ""))
        parts.append(json.loads(recognizer.FinalResult()).get("text", ""))
        sender.send(" ".join(part for part in parts if part))
    except Exception:
        sender.send(None)
    finally:
        sender.close()


class SapiTextToSpeech:
    def __init__(self, config):
        self._config = config

    def status(self):
        if sys.platform != "win32":
            return "Windows SAPI is unavailable on this platform"
        if importlib.util.find_spec("win32com") is None or importlib.util.find_spec("pythoncom") is None:
            return "install pywin32"
        return "available"

    def voices(self):
        if self.status() != "available":
            return []
        import pythoncom
        from win32com.client import Dispatch

        pythoncom.CoInitialize()
        speaker = None
        try:
            speaker = Dispatch("SAPI.SpVoice")
            return [item.GetDescription() for item in speaker.GetVoices()]
        except Exception:
            return []
        finally:
            speaker = None
            pythoncom.CoUninitialize()

    def speak(self, text, timeout, cancel):
        _check_cancel(cancel)
        if self.status() != "available":
            raise VoiceError("Windows speech is unavailable. Check voice status.")
        import pythoncom
        from win32com.client import Dispatch

        pythoncom.CoInitialize()
        speaker = None
        speaking = False
        try:
            speaker = Dispatch("SAPI.SpVoice")
            speaker.Rate = self._config.rate
            speaker.Volume = self._config.volume
            if self._config.voice_name:
                for candidate in speaker.GetVoices():
                    if candidate.GetDescription().casefold() == self._config.voice_name.casefold():
                        speaker.Voice = candidate
                        break
                else:
                    raise VoiceError("The configured Windows voice was not found.")
            speaker.Speak(text, 1 | 16)
            speaking = True
            deadline = time.monotonic() + timeout
            while not speaker.WaitUntilDone(50):
                _check_cancel(cancel)
                if time.monotonic() >= deadline:
                    raise VoiceError("Speech playback timed out.")
            speaking = False
        except VoiceError:
            raise
        except Exception as error:
            raise VoiceError("Windows speech playback failed.") from error
        finally:
            try:
                if speaking:
                    speaker.Speak("", 1 | 2 | 16)
            except Exception:
                pass
            finally:
                speaker = None
                pythoncom.CoUninitialize()
