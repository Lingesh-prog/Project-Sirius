"""Validated environment settings for offline voice."""

import math
import os
from dataclasses import dataclass
from pathlib import Path

from app.voice.interfaces import VoiceError
from app.voice.model_setup import MODELS, NAME


@dataclass(frozen=True)
class VoiceConfig:
    enabled: bool = False
    recording_seconds: float = 5
    timeout: float = 15
    rate: int = 0
    volume: int = 75
    voice_name: str | None = None
    model: Path | None = None
    tts_provider: str = "sapi"
    neural_voice: str = "af_heart"
    piper_voice: str = "0"
    speak_content: bool = False
    speak_typed: bool = False
    allow_ai: bool = False
    microphone: int | None = None
    silence: float = 0.65

    @classmethod
    def from_environment(cls, environ=None):
        env = os.environ if environ is None else environ
        stt = env.get("SIRIUS_STT_PROVIDER", "vosk").strip().lower()
        tts = env.get("SIRIUS_TTS_PROVIDER", "sapi").strip().lower()
        from app.voice.neural import PROFILES

        voice = env.get("SIRIUS_KOKORO_VOICE", "af_heart")
        piper_voice = env.get("SIRIUS_PIPER_VOICE", "0")
        if (stt != "vosk" or tts not in ("sapi", "kokoro", "piper", "none")
                or voice not in PROFILES or piper_voice not in {"0", "1", "2"}):
            raise VoiceError("Select Vosk recognition and a supported SAPI, Piper or Kokoro speech profile.")
        model = env.get("SIRIUS_STT_MODEL_PATH", "").strip()
        try:
            model_path = Path(model).expanduser() if model else MODELS / NAME
        except RuntimeError as error:
            raise VoiceError("SIRIUS_STT_MODEL_PATH could not be resolved.") from error
        return cls(
            enabled=_flag(env, "SIRIUS_VOICE_ENABLED"),
            recording_seconds=_number(env, "SIRIUS_VOICE_DURATION", 5, 1, 30),
            timeout=_number(env, "SIRIUS_VOICE_TIMEOUT", 15, 1, 90),
            rate=_number(env, "SIRIUS_VOICE_RATE", 0, -10, 10, int),
            volume=_number(env, "SIRIUS_VOICE_VOLUME", 75, 0, 100, int),
            voice_name=env.get("SIRIUS_VOICE_NAME") or None,
            model=model_path,
            tts_provider=tts,
            neural_voice=voice,
            piper_voice=piper_voice,
            speak_content=_flag(env, "SIRIUS_VOICE_SPEAK_CONTENT"),
            allow_ai=_flag(env, "SIRIUS_VOICE_ALLOW_AI"),
            silence=_number(env, "SIRIUS_VOICE_SILENCE", 0.65, 0.35, 2),
        )


def _flag(env, name):
    value = env.get(name, "false").strip().lower()
    if value in {"true", "1", "yes", "on"}:
        return True
    if value in {"false", "0", "no", "off"}:
        return False
    raise VoiceError(f"{name} must be true or false.")


def _number(env, name, default, minimum, maximum, parse=float):
    try:
        value = parse(env.get(name, default))
    except (ValueError, TypeError):
        value = math.nan
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise VoiceError(f"{name} must be between {minimum} and {maximum}.")
    return value
