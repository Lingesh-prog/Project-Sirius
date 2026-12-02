"""Provider interfaces and public voice errors."""

from threading import Event
from typing import Protocol


class VoiceError(RuntimeError):
    """A safe, user-facing voice failure."""


class VoiceCancelled(VoiceError):
    """The operator interrupted the interaction."""


class AudioInput(Protocol):
    def status(self) -> str: ...
    def record(self, seconds: float, cancel: Event) -> bytes: ...


class SpeechToText(Protocol):
    def status(self) -> str: ...
    def transcribe(self, pcm: bytes, timeout: float, cancel: Event) -> str: ...


class TextToSpeech(Protocol):
    def status(self) -> str: ...
    def speak(self, text: str, timeout: float, cancel: Event) -> None: ...
