"""Speak bounded plain sentences from provisional conversational output."""

import re
from queue import Empty, Full, Queue
from threading import Event, Thread

from app.voice.interfaces import VoiceCancelled


_BOUNDARY = re.compile(r"[.!?](?=\s|$)")
_MARKUP = re.compile(r"[`\[\]{}<>*_#\\]|(?:^|\n)\s*[-+>]\s")
_ABBREVIATIONS = re.compile(r"(?:\b(?:mr|mrs|ms|dr|prof|sr|jr|vs|etc|fig|no)|\b[a-z])\.$", re.I)
_ACTION_CLAIM = re.compile(r"\bI(?: have|'ve)? (?:opened|launched|clicked|typed|deleted|sent|changed|saved)\b", re.I)
_MAX_TEXT = 500


class SentenceSpeaker:
    def __init__(self, speak, cancel, on_playback):
        self.speak = speak
        self.cancel = cancel
        self.on_playback = on_playback
        self.received = False
        self.failed = False
        self.spoken = False
        self._buffer = ""
        self._remaining = _MAX_TEXT
        self._terminated = False
        self._queue = Queue(maxsize=8)
        self._done = Event()
        self._worker = None

    def offer(self, delta):
        self.received = True
        if self._terminated or self.cancel.is_set():
            return
        chunk = delta[:self._remaining]
        self._remaining -= len(chunk)
        self._buffer += chunk
        unsafe = _MARKUP.search(self._buffer)
        if unsafe:
            self._buffer = self._buffer[:unsafe.start()]
            self._terminated = True
        self._extract(final=self._terminated)
        if not self._remaining:
            self._terminated = True

    def finish(self):
        try:
            if not self._terminated and not self.cancel.is_set():
                self._extract(final=True)
        finally:
            self._done.set()
            if self._worker is not None:
                self._worker.join()

    def _extract(self, final):
        start = 0
        for match in _BOUNDARY.finditer(self._buffer):
            end = match.end()
            if end == len(self._buffer) and not final:
                break
            sentence = " ".join(self._buffer[start:end].split())
            if _ABBREVIATIONS.search(sentence):
                continue
            if len(sentence.split()) >= 2 and not _ACTION_CLAIM.search(sentence):
                self._enqueue(sentence)
            start = end
        self._buffer = self._buffer[start:]

    def _enqueue(self, sentence):
        if self.failed or self.cancel.is_set():
            return
        try:
            self._queue.put_nowait(sentence)
        except Full:
            return
        if self._worker is None:
            self._worker = Thread(target=self._play, name="sirius-speech", daemon=True)
            self._worker.start()

    def _play(self):
        while not self.cancel.is_set():
            try:
                sentence = self._queue.get(timeout=0.05)
            except Empty:
                if self._done.is_set():
                    return
                continue
            if self.cancel.is_set():
                return
            self.on_playback(True)
            try:
                self.speak(sentence)
                self.spoken = True
            except VoiceCancelled:
                self.cancel.set()
                return
            except Exception:
                self.failed = True
                return
            finally:
                self.on_playback(False)
