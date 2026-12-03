"""Explicit single-turn voice lifecycle and shared assistant dispatch."""

from dataclasses import dataclass
from enum import Enum
from threading import Event, Lock

from app.core.assistant import handle_command
from app.voice.config import VoiceConfig
from app.voice.interfaces import VoiceCancelled, VoiceError
from app.voice.neural import KokoroTextToSpeech
from app.voice.piper import PiperTextToSpeech
from app.voice.providers import SapiTextToSpeech, SoundDeviceInput, VoskSpeechToText
from app.voice.streaming import SentenceSpeaker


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
        self.ai_fallback = None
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
        if isinstance(self.tts, PiperTextToSpeech):
            self.tts.close()
        if not self._active.locked():
            self.state = VoiceState.STOPPED

    def preview(self):
        if self._stopped.is_set() or self.tts is None or not self._active.acquire(blocking=False):
            return "Speech preview is unavailable or another voice interaction is active."
        self._cancel = Event()
        self.state = VoiceState.SPEAKING
        try:
            if self._stopped.is_set():
                return "Voice preview stopped."
            self.tts.speak("Hi, I’m Sirius. Ready when you are.", self.config.timeout, self._cancel)
            return "Voice preview finished."
        except VoiceCancelled:
            return "Voice preview stopped."
        except Exception:
            return "This voice could not play a preview."
        finally:
            self.state = VoiceState.STOPPED if self._stopped.is_set() else VoiceState.IDLE
            self._active.release()

    def run_turn(self, on_state=None, *, on_delta=None, on_transcription=None, cancel=None):
        if self._stopped.is_set() or not self.enabled:
            return VoiceTurn("Voice input is off. Type voice on to enable manual input.")
        if not self._active.acquire(blocking=False):
            return VoiceTurn("A voice interaction is already active.")
        self._cancel = cancel if cancel is not None else Event()

        def transition(state, phase=None):
            changed = self.state != state
            self.state = state
            self.phase = phase
            if on_state is not None and changed:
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
            transition(VoiceState.PROCESSING, "transcribing")
            try:
                text = self.stt.transcribe(pcm, self.config.timeout, self._cancel)
            finally:
                del pcm
            self._check_cancel()
            if not isinstance(text, str) or not text.strip():
                return VoiceTurn("No speech was recognized.")
            text = text.strip()
            transcription = None if text.casefold().split()[0] == "confirm" else text[:1000]
            if transcription and on_transcription is not None:
                on_transcription(transcription)
            transition(VoiceState.PROCESSING, "thinking")

            def playback(started):
                if started:
                    transition(VoiceState.SPEAKING)
                else:
                    transition(VoiceState.PROCESSING, "thinking")

            speaker = self.speech_queue(self._cancel, playback)

            def delta(piece):
                if on_delta is not None:
                    on_delta(piece)
                if speaker is not None:
                    speaker.offer(piece)

            try:
                response = handle_command(
                    text, database_path=self.database_path, ai_client=self.ai_client,
                    conversation=self.conversation, trusted_text=False,
                    record_context=self.config.allow_ai, cancel=self._cancel,
                    on_delta=delta if on_delta is not None or speaker is not None else None,
                    ai_fallback=self.ai_fallback,
                )
            finally:
                if speaker is not None:
                    speaker.finish()
            if self._cancel.is_set():
                return VoiceTurn(response, "Speech playback cancelled.", transcription)
            if speaker is not None and speaker.failed:
                return VoiceTurn(response, "Speech playback is unavailable. Check voice status.", transcription)
            if self.speech_enabled and self.tts is not None and not (speaker and speaker.spoken):
                transition(VoiceState.SPEAKING)
                try:
                    spoken = _speech_text(text, response, self.config.speak_content and not (speaker and speaker.received))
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

    def speech_queue(self, cancel, on_playback):
        if not self.speech_enabled or self.tts is None or not self.config.speak_content:
            return None
        tts = self.tts
        timeout = self.config.timeout
        return SentenceSpeaker(lambda text: tts.speak(text, timeout, cancel), cancel, on_playback)

    def _check_cancel(self):
        if self._cancel.is_set():
            raise VoiceCancelled("Voice interaction cancelled.")


def create_speech(config):
    if config.tts_provider == "none":
        return None
    sapi = SapiTextToSpeech(config)
    if config.tts_provider == "kokoro":
        return KokoroTextToSpeech(config, sapi)
    if config.tts_provider == "piper":
        return PiperTextToSpeech(config, sapi)
    return sapi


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
    if speak_content and not any(marker in response for marker in ("\x1b", "AGENT TRACE", "```", "<", ">")):
        return response[:500]
    return "Your response is ready in the terminal."
