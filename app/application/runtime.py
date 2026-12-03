"""Shared assistant, voice and research state for the loopback API."""

from collections import deque
from dataclasses import replace
from threading import Lock

from app.ai import AIConfigurationError
from app.ai.client import create_ai_client, create_interactive_client
from app.ai.ollama import create_ollama, installed_models
from app.application.history import InteractionHistory
from app.application.security import SessionStore
from app.core.assistant import handle_command
from app.core.lifecycle import AssistantLifecycle
from app.tools.desktop import service as desktop
from app.tools.web.research import ResearchService
from app.voice.interfaces import VoiceError
from app.voice.neural import KokoroTextToSpeech
from app.voice.piper import PiperTextToSpeech
from app.voice.providers import SapiTextToSpeech, SoundDeviceInput
from app.voice.service import VoiceSession, create_speech


_DEFAULT = object()


class Runtime:
    def __init__(self, database=None, *, ai=_DEFAULT, research=None, voice_factory=None):
        self.ai = None
        self._ai_option = ai
        self.research = research if research is not None else ResearchService.from_environment()
        self.voice_factory = voice_factory or VoiceSession.from_environment
        self.delivery = deque(maxlen=40)
        self.lifecycle = AssistantLifecycle(database, self._notified)
        self.database = self.lifecycle.database
        self.history_store = InteractionHistory(self.database)
        self.sessions = SessionStore(durable=self.history_store, on_resume=self.restore_history)
        self.history = InteractionHistory(self.database)
        self.ready = False
        self.voice_slot = Lock()

    def start(self):
        if self._ai_option is not _DEFAULT:
            self.ai = self._ai_option
        else:
            try:
                self.ai = create_interactive_client()
            except AIConfigurationError:
                self.ai = None
        self.lifecycle.start()
        self.ready = True

    def stop(self):
        self.ready = False
        self.sessions.shutdown()
        self.lifecycle.stop()

    def _notified(self, reminder):
        self.delivery.appendleft({"id": reminder[0], "text": reminder[1], "scheduled": reminder[2]})

    def active_ai(self, session):
        return self.ai if session.ai_selection is None else session.ai_client

    def intelligence(self, session):
        try:
            models, ollama = installed_models(), True
        except AIConfigurationError:
            models, ollama = (), False
        from os import environ
        active = self.active_ai(session)
        return {"selection": session.ai_selection or "auto", "active": getattr(active, "provider", "configured") if active else "offline",
                "model": getattr(active, "model", None), "keep_alive": getattr(active, "keep_alive", None), "ollama_reachable": ollama, "models": models,
                "local_fallback": session.ai_fallback is not None,
                "fallback_model": getattr(session.ai_fallback, "model", None),
                "gemini_key_configured": bool(environ.get("SIRIUS_GEMINI_API_KEY", "").strip())
                or getattr(active, "provider", None) == "gemini"}

    def select_intelligence(self, session, provider, model, gemini_model=None, gemini_key=None,
                            keep_alive=None, local_fallback=False):
        from os import environ
        config = dict(environ)
        config["SIRIUS_AI_PROVIDER"] = provider
        wants_local = provider in {"ollama", "auto"} or (provider == "gemini" and local_fallback)
        if wants_local and model:
            config["SIRIUS_OLLAMA_MODEL"] = model
        if wants_local and keep_alive is not None:
            config["SIRIUS_OLLAMA_KEEP_ALIVE_SECONDS"] = str(keep_alive)
        if provider == "gemini":
            if gemini_model:
                config["SIRIUS_GEMINI_MODEL"] = gemini_model
            if gemini_key:
                config["SIRIUS_GEMINI_API_KEY"] = gemini_key.strip()
        try:
            client = None if provider == "offline" else create_ai_client(config)
        except AIConfigurationError:
            if provider != "auto":
                raise
            client = None
        fallback = create_ollama(config) if provider == "gemini" and local_fallback else None
        session.ai_client, session.ai_selection, session.ai_fallback = client, provider, fallback
        if session.voice is not None:
            session.voice.ai_client = client if session.voice.config.allow_ai else None
            session.voice.ai_fallback = fallback
        return self.intelligence(session)

    def voice(self, session):
        with session.voice_lock:
            if session.voice is None:
                try:
                    session.voice = self.voice_factory(
                        conversation=session.conversation, ai_client=self.active_ai(session), database_path=self.database,
                    )
                    session.voice.ai_fallback = session.ai_fallback
                except VoiceError:
                    return None
            return session.voice

    def capabilities(self, session):
        voice = self.voice(session)
        actions = session.conversation.actions
        devices = voice.capabilities() if voice else {}
        return {
            "ai": self.active_ai(session) is not None,
            "ai_provider": getattr(self.active_ai(session), "provider", None),
            "web": self.research.status(),
            "desktop": {"status": desktop.capability_status(), "enabled": actions.desktop_enabled,
                        "target": actions.desktop_target.title if actions.desktop_target else None,
                        "approved_apps": actions.approved_apps},
            "voice": {"state": voice.state.value, "enabled": voice.enabled,
                      "speech": voice.speech_enabled,
                      "ready": devices.get("audio") == devices.get("recognition") == "available",
                      "available": voice.status(devices)} if voice
                     else {"state": "idle", "enabled": False, "speech": False, "available": "Voice configuration unavailable."},
            "memory_sharing": actions.share_memory,
            "mobile": "Loopback only; remote pairing is unavailable.",
        }

    def save_context(self, session):
        if session.persist_history:
            self.history.save(session.profile, session.conversation)

    def restore_context(self, session):
        messages = self.history.load(session.profile)
        if messages is None:
            return
        session.persist_history = True
        for role, text in messages:
            add = session.conversation.add_user_message if role == "user" else session.conversation.add_assistant_message
            add(text)
            session.history.append({"role": role, "text": text})

    def set_history(self, session, enabled):
        session.persist_history = enabled
        if enabled:
            self.save_context(session)
        else:
            self.history.remove(session.profile)

    def restore_history(self, session):
        records = self.history_store.load(session.profile)
        if records is None:
            return
        session.persist_history = True
        for role, value in records:
            if role == "user":
                session.conversation.add_user_message(value)
            else:
                session.conversation.add_assistant_message(value)
            session.history.append({"role": role, "text": value})

    def clear_history(self, session):
        session.history.clear()
        session.conversation.clear()
        session.conversation.actions.cancel()
        self.save_context(session)

    def command(self, session, text, *, on_delta=None, cancel=None, on_status=None):
        research = []
        voice = session.voice
        wants_speech = bool(voice and voice.config.speak_typed and voice.speech_enabled and voice.tts
                            and voice.config.speak_content and on_delta is not None and cancel is not None)
        owns_audio = wants_speech and self.voice_slot.acquire(blocking=False)
        speaker = None
        try:
            if owns_audio:
                def on_playback(started):
                    if on_status is not None:
                        on_status("speaking" if started else "thinking")

                speaker = voice.speech_queue(cancel, on_playback)

            def delta(piece):
                on_delta(piece)
                if speaker is not None:
                    speaker.offer(piece)

            response = handle_command(
                text, database_path=self.database, ai_client=self.active_ai(session), conversation=session.conversation,
                research=self.research, research_results=research,
                on_delta=delta if on_delta is not None else None, cancel=cancel, on_status=on_status,
                ai_fallback=session.ai_fallback,
            )
        finally:
            try:
                if speaker is not None:
                    speaker.finish()
            finally:
                if owns_audio:
                    self.voice_slot.release()
        proposal = session.conversation.actions.pending()
        pending = proposal if proposal and proposal["token"] in response else None
        result = {"text": response if pending is None else pending["summary"],
                  "status": "pending" if pending else _command_status(response),
                  "sources": [], "authorization": pending}
        if research:
            web = research[0].as_dict()
            result.update(text=web["text"], status=web["status"], sources=web["sources"], analysis=web["analysis"])
        if cancel is not None and cancel.is_set():
            return result
        if text.split(maxsplit=1)[0].casefold() == "confirm":
            return result
        session.history.append({"role": "user", "text": text})
        session.history.append({"role": "assistant", "text": result["text"], "sources": result["sources"],
                                "analysis": result.get("analysis")})
        self.save_context(session)
        return result

    def voice_config(self, session, update=None):
        voice = self.voice(session)
        if voice is None:
            return None
        if update is not None:
            if "enabled" in update:
                voice.enabled = update.pop("enabled")
            if "speech" in update:
                voice.speech_enabled = update.pop("speech")
            previous = voice.config
            voice.config = replace(previous, **update)
            voice.ai_client = self.active_ai(session) if voice.config.allow_ai else None
            if isinstance(voice.audio, SoundDeviceInput):
                voice.audio.device = voice.config.microphone
                voice.audio.silence = voice.config.silence
            speech_fields = ("tts_provider", "neural_voice", "piper_voice", "rate", "volume", "voice_name")
            if (isinstance(voice.tts, (SapiTextToSpeech, KokoroTextToSpeech, PiperTextToSpeech)) or voice.tts is None) and any(
                getattr(previous, name) != getattr(voice.config, name) for name in speech_fields
            ):
                if isinstance(voice.tts, PiperTextToSpeech):
                    voice.tts.close()
                voice.tts = create_speech(voice.config)
        return {"enabled": voice.enabled, "speech": voice.speech_enabled, "state": voice.state.value,
                "rate": voice.config.rate, "volume": voice.config.volume, "voice_name": voice.config.voice_name,
                "microphone": voice.config.microphone, "silence": voice.config.silence,
                "tts_provider": voice.config.tts_provider, "neural_voice": voice.config.neural_voice, "piper_voice": voice.config.piper_voice,
                "allow_ai": voice.config.allow_ai, "speak_content": voice.config.speak_content,
                "speak_typed": voice.config.speak_typed}


def _command_status(text):
    if text.startswith(("AI assistant is unavailable", "The AI provider is rate-limited", "Both conversational providers are unavailable")):
        return "unavailable"
    if text.startswith(("Unknown command", "SIRIUS could not", "That request is not supported", "I could not process")):
        return "error"
    return "ok"
