"""Explicit single-turn voice lifecycle and shared assistant dispatch."""

from dataclasses import dataclass
from enum import Enum
from threading import Event, Lock

from app.core.assistant import handle_command
from app.voice.config import VoiceConfig
from app.voice.interfaces import VoiceCancelled, VoiceError
from app.voice.neural import KokoroTextToSpeech
from app.voice.providers import SapiTextToSpeech, SoundDeviceInput, VoskSpeechToText


class VoiceState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    ERROR = "error"
    STOPPED = "stopped"


@dataclass(frozen=True)
class VoiceTurn:
    text: str
    feedback: str | None = None
    transcription: str | None = None


class VoiceSession:
    """Serialize recording, dispatch and speech within one operator session."""

    def __init__(self, config, audio, stt, tts, *, ai_client=None, conversation=None, database_path=None):
        self.config = config
        self.audio = audio
        self.stt = stt
        self.tts = tts
        self.ai_client = ai_client if config.allow_ai else None
        self.conversation = conversation
        self.database_path = database_path
        self.state = VoiceState.IDLE
        self.phase = None
        self.enabled = config.enabled
        self.speech_enabled = False
        self._cancel = Event()
        self._active = Lock()
        self._stopped = Event()

    @classmethod
    def from_environment(cls, **kwargs):
        config = VoiceConfig.from_environment()
        tts = create_speech(config)
        return cls(config, SoundDeviceInput(config.microphone, config.silence), VoskSpeechToText(config.model), tts, **kwargs)

    def capabilities(self):
        return {"audio": _status(self.audio), "recognition": _status(self.stt), "speech": _status(self.tts)}

    def status(self, capabilities=None):
        capabilities = self.capabilities() if capabilities is None else capabilities
        audio, stt, tts = (capabilities[name] for name in ("audio", "recognition", "speech"))
        return (
            f"Voice {self.state.value}. Input {'on' if self.enabled else 'off'}. "
            f"Microphone: {audio}. Recognition: {stt}. Speech: {tts} "
            f"({'on' if self.speech_enabled else 'off'})."
        )

    def stop_turn(self):
        self._cancel.set()

    def shutdown(self):
        self._stopped.set()
        self.stop_turn()
        if not self._active.locked():
            self.state = VoiceState.STOPPED

    def preview(self):
        if self.tts is None or not self._active.acquire(blocking=False):
            return "Speech preview is unavailable or another voice interaction is active."
        self._cancel.clear()
        self.state = VoiceState.SPEAKING
        try:
            self.tts.speak("Hi, I’m Sirius. Ready when you are.", self.config.timeout, self._cancel)
            return "Voice preview finished."
        except VoiceCancelled:
            return "Voice preview stopped."
        except Exception:
            return "This voice could not play a preview."
        finally:
            self.state = VoiceState.STOPPED if self._stopped.is_set() else VoiceState.IDLE
            self._active.release()

    def run_turn(self, on_state=None):
        if self._stopped.is_set() or not self.enabled:
            return VoiceTurn("Voice input is off. Type voice on to enable manual input.")
        if not self._active.acquire(blocking=False):
            return VoiceTurn("A voice interaction is already active.")
        self._cancel.clear()

        def transition(state):
            self.state = state
            self.phase = None
            if on_state is not None:
                on_state(state)

        try:
            if self._stopped.is_set():
                return VoiceTurn("The voice session has stopped.")
            for backend in (self.audio, self.stt):
                if _status(backend) != "available":
                    return VoiceTurn("Voice input is unavailable. Type voice status for details.")
            transition(VoiceState.LISTENING)
            pcm = self.audio.record(self.config.recording_seconds, self._cancel)
            self._check_cancel()
            transition(VoiceState.PROCESSING)
            self.phase = "transcribing"
            try:
                text = self.stt.transcribe(pcm, self.config.timeout, self._cancel)
            finally:
                del pcm
            self._check_cancel()
            if not isinstance(text, str) or not text.strip():
                return VoiceTurn("No speech was recognized.")
            text = text.strip()
            transcription = None if text.casefold().split()[0] == "confirm" else text[:1000]
            self.phase = "thinking"
            response = handle_command(
                text, database_path=self.database_path, ai_client=self.ai_client,
                conversation=self.conversation, trusted_text=False,
                record_context=self.config.allow_ai, cancel=self._cancel,
            )
            if self._cancel.is_set():
                return VoiceTurn(response, "Speech playback cancelled.", transcription)
            if self.speech_enabled and self.tts is not None:
                transition(VoiceState.SPEAKING)
                try:
                    spoken = _speech_text(text, response, self.config.speak_content)
                    self.tts.speak(spoken, self.config.timeout, self._cancel)
                except (KeyboardInterrupt, VoiceCancelled):
                    self.stop_turn()
                    return VoiceTurn(response, "Speech playback cancelled.", transcription)
                except Exception:
                    transition(VoiceState.ERROR)
                    return VoiceTurn(response, "Speech playback is unavailable. Check voice status.", transcription)
            return VoiceTurn(response, transcription=transcription)
        except (KeyboardInterrupt, VoiceCancelled):
            self.stop_turn()
            return VoiceTurn("Voice interaction cancelled.")
        except VoiceError as error:
            transition(VoiceState.ERROR)
            return VoiceTurn(str(error))
        except Exception:
            transition(VoiceState.ERROR)
            return VoiceTurn("Voice interaction failed. You can continue using text.")
        finally:
            try:
                transition(VoiceState.STOPPED if self._stopped.is_set() else VoiceState.IDLE)
            finally:
                self._active.release()

    def _check_cancel(self):
        if self._cancel.is_set():
            raise VoiceCancelled("Voice interaction cancelled.")


def create_speech(config):
    if config.tts_provider == "none":
        return None
    sapi = SapiTextToSpeech(config)
    return KokoroTextToSpeech(config, sapi) if config.tts_provider == "kokoro" else sapi


def _status(backend):
    if backend is None:
        return "disabled"
    try:
        return backend.status()
    except Exception:
        return "unavailable"


def _speech_text(command, response, speak_content):
    """Use generic acknowledgments by default and never speak approvals."""
    if "type confirm " in response or command.lower().startswith(("confirm ", "desktop ", "memory ", "delete ")):
        return "Check the text response in the terminal."
    for prefix, acknowledgment in (
        ("Task created successfully!", "Your task was created."),
        ("Reminder created successfully!", "Your reminder was created."),
        ("Memory saved", "Your memory was saved."),
        ("Task completed!", "Your task was completed."),
        ("Reminder completed!", "Your reminder was completed."),
    ):
        if response.startswith(prefix):
            return acknowledgment
    if speak_content and not any(marker in response for marker in ("\x1b", "AGENT TRACE")):
        return response[:500]
    return "Your response is ready in the terminal."
