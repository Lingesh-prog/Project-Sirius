"""Optional on-device Piper speech using an isolated, short-lived worker."""

import importlib.util
import json
import struct
import subprocess
import sys
import time
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread, Timer

from app.voice.interfaces import VoiceCancelled, VoiceError
from app.voice.neural import MODEL_DIR, play_frames
from app.voice.piper_worker import MAX_PCM


ROOT = MODEL_DIR.parent
PACKAGES = ROOT / "piper-runtime" / "Lib" / "site-packages"
MODEL = ROOT / "piper" / "en_US-libritts_r-medium.onnx"
WORKER = Path(__file__).with_name("piper_worker.py")
SAMPLE_RATE = 22050
IDLE_SECONDS = 30


class PiperTextToSpeech:
    def __init__(self, config, fallback):
        self.config = config
        self.fallback = fallback
        self._lock = Lock()
        self._process = None
        self._idle = None

    def _available(self):
        return ((PACKAGES / "piper" / "__init__.py").is_file() and MODEL.is_file()
                and MODEL.with_suffix(".onnx.json").is_file()
                and importlib.util.find_spec("sounddevice") is not None)

    def status(self):
        if self._available():
            return "available"
        if self.fallback.status() == "available":
            return "Piper setup is incomplete; Windows SAPI fallback"
        return "Piper runtime, audio dependency or voice assets are missing"

    def voices(self):
        return self.fallback.voices()

    def close(self):
        with self._lock:
            self._close_worker()

    def _close_worker(self):
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        if self._process is None:
            return
        process, self._process = self._process, None
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)
        process.stdin.close()
        process.stdout.close()

    def synthesize(self, text, deadline, cancel):
        with self._lock:
            if cancel.is_set():
                raise VoiceCancelled("Speech playback cancelled.")
            if self._idle is not None:
                self._idle.cancel()
                self._idle = None
            if self._process is not None and self._process.poll() is not None:
                self._close_worker()
            if self._process is None:
                try:
                    self._process = subprocess.Popen(
                        [sys._base_executable, "-I", "-S", "-B", "-X", "utf8", str(WORKER), str(MODEL), str(PACKAGES)],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                except OSError as error:
                    raise VoiceError("The local Piper runtime could not start.") from error
            process = self._process
            answer = Queue(maxsize=1)
            payload = (" ".join(text[:500].split()), int(self.config.piper_voice),
                       1 + self.config.rate / 30, self.config.volume / 100)

            def exchange():
                pcm = b""
                try:
                    process.stdin.write(json.dumps(payload).encode("ascii") + b"\n")
                    process.stdin.flush()
                    length, = struct.unpack("<I", process.stdout.read(4))
                    if 0 < length <= MAX_PCM and length % 2 == 0:
                        data = process.stdout.read(length)
                        if len(data) == length:
                            pcm = data
                except (OSError, ValueError, struct.error):
                    pass
                answer.put(pcm)

            call = Thread(target=exchange, name="sirius-piper-response", daemon=True)
            call.start()
            try:
                while not cancel.is_set() and time.monotonic() < deadline:
                    try:
                        pcm = answer.get(timeout=0.05)
                    except Empty:
                        continue
                    if pcm and not cancel.is_set():
                        def expire():
                            with self._lock:
                                if self._idle is timer:
                                    self._close_worker()

                        timer = Timer(IDLE_SECONDS, expire)
                        timer.daemon = True
                        self._idle = timer
                        timer.start()
                        return pcm
                    break
                if cancel.is_set():
                    raise VoiceCancelled("Speech playback cancelled.")
                raise VoiceError("Piper did not synthesize that sentence within its time limit.")
            except VoiceError:
                self._close_worker()
                raise
            finally:
                call.join(timeout=1)

    def speak(self, text, timeout, cancel):
        start = time.monotonic()
        try:
            pcm = self.synthesize(text, start + min(8, timeout * 0.65), cancel) if self._available() else None
        except VoiceCancelled:
            raise
        except VoiceError:
            pcm = None
        if cancel.is_set():
            raise VoiceCancelled("Speech playback cancelled.")
        if pcm is None:
            self.fallback.speak(text, max(0.1, start + timeout - time.monotonic()), cancel)
            return
        play_frames(pcm, SAMPLE_RATE, "int16", 2, start + timeout, cancel)
