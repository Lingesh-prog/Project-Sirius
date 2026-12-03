"""Authenticated loopback API and static application shell."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path as FilePath
from secrets import token_hex
from threading import Event
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from app.ai import AIConfigurationError
from app.ai.client import AIProviderError
from app.ai.ollama import OllamaClient
from app.application.runtime import Runtime
from app.application.security import COOKIE, PAIRING_SECONDS, SESSION_SECONDS, TRUST_SECONDS, Session, csrf_matches
from app.application.streaming import command_stream, event_stream
from app.tools.memory import service as memory
from app.tools.reminders import service as reminders
from app.tools.tasks import service as tasks


VERSION = "0.6.0-rc.1"
ASSETS = FilePath(__file__).with_name("static")
MAX_BODY = 16_384
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'self'")
Identifier = Annotated[int, Path(ge=1, le=2**63 - 1)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Small = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Command(Input):
    text: Message


class CommandCancellation(Input):
    turn_id: str | None = Field(default=None, min_length=16, max_length=16)


class Pair(Input):
    code: Small


class BrowserPair(Pair):
    remember: bool = False


class Task(Input):
    title: Title
    description: str = Field(default="", max_length=2000)
    due_date: str | None = Field(default=None, max_length=10)
    priority: Literal["Low", "Medium", "High"] = "Medium"


class Reminder(Input):
    text: Title
    remind_at: Small


class Memory(Input):
    key: Small
    value: Message


class Research(Input):
    mode: Literal["search", "read", "research"]
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    limit: int = Field(default=5, ge=1, le=8)


class Intelligence(Input):
    provider: Literal["auto", "gemini", "ollama", "offline"]
    model: str | None = Field(default=None, max_length=120)
    keep_alive: int | None = Field(default=None, ge=0, le=600)
    local_fallback: bool = False
    gemini_model: str | None = Field(default=None, max_length=120, pattern=r"^[a-z0-9.-]+$")
    gemini_key: SecretStr | None = Field(default=None, max_length=300)


class Settings(Input):
    enabled: bool | None = None
    speech: bool | None = None
    rate: int | None = Field(default=None, ge=-10, le=10)
    volume: int | None = Field(default=None, ge=0, le=100)
    voice_name: str | None = Field(default=None, max_length=120)
    tts_provider: Literal["sapi", "kokoro", "piper", "none"] | None = None
    neural_voice: Literal["af_heart", "am_michael", "bf_emma"] | None = None
    piper_voice: Literal["0", "1", "2"] | None = None
    memory_sharing: bool | None = None
    microphone: int | None = Field(default=None, ge=0, le=1024)
    silence: float | None = Field(default=None, ge=0.35, le=2)
    speak_content: bool | None = None
    speak_typed: bool | None = None
    allow_ai: bool | None = None
    persist_history: bool | None = None
    personality: Literal["calm", "direct", "warm"] | None = None


def _failure(message, code):
    return JSONResponse({"detail": message}, status_code=code)


def create_app(runtime=None, *, port=8765):
    runtime = runtime if runtime is not None else Runtime()

    @asynccontextmanager
    async def lifespan(_app):
        runtime.start()
        try:
            yield
        finally:
            runtime.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.state.runtime = runtime
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @app.middleware("http")
    async def perimeter(request, call_next):
        host = request.headers.get("host", "").lower()
        origin = request.headers.get("origin")
        method = request.method
        if host not in hosts or not request.client or request.client.host not in ("127.0.0.1", "::1"):
            response = _failure("SIRIUS accepts local connections only.", 403)
        elif (origin is not None and origin != f"http://{host}") or (
            method not in {"GET", "HEAD"} and origin != f"http://{host}"
        ):
            response = _failure("This request did not come from the SIRIUS interface.", 403)
        elif method in {"PUT", "PATCH", "POST", "DELETE"} and (
            request.headers.get("transfer-encoding") is not None
            or not _valid_length(request.headers.get("content-length", "0"))
        ):
            response = _failure("The request is too large or has unsupported framing.", 413)
        elif method in {"PUT", "PATCH", "POST"} and (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json"
        ):
            response = _failure("Send an application/json request.", 415)
        else:
            response = await call_next(request)
        response.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                                 "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                                 "Permissions-Policy": "camera=(), microphone=(), geolocation=()"})
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_request, _error):
        return _failure("Check the required fields and their limits.", 422)

    @app.exception_handler(ValueError)
    async def bad_input(_request, error):
        # Domain services deliberately raise short validation messages.
        return _failure(str(error) if str(error) in _DOMAIN_ERRORS else "Check the supplied values.", 422)

    def authenticate(request: Request):
        token = request.cookies.get(COOKIE)
        try:
            session = runtime.sessions.authenticate(token)
        except PermissionError as error:
            raise HTTPException(429, str(error)) from None
        if session is None:
            raise HTTPException(401, "Pair this browser using the code shown by the SIRIUS launcher.")
        if request.method not in {"GET", "HEAD"} and not csrf_matches(session.csrf, request.headers.get("x-sirius-csrf")):
            raise HTTPException(403, "This request lacks a valid session confirmation.")
        return session

    LocalSession = Annotated[Session, Depends(authenticate)]

    @app.get("/health")
    def health():
        return {"application": "sirius-local", "version": VERSION, "ready": runtime.ready}

    @app.post("/api/pair")
    def pair(values: BrowserPair, response: Response):
        try:
            issued = runtime.sessions.pair(values.code, remember=values.remember)
        except PermissionError as error:
            raise HTTPException(429, str(error)) from None
        if issued is None:
            raise HTTPException(401, "The pairing code is invalid, expired, or already used.")
        token, session = issued
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                            max_age=TRUST_SECONDS if session.remembered else SESSION_SECONDS, path="/")
        return {"csrf": session.csrf, "remembered": session.remembered}

    @app.get("/api/session")
    def session_info(session: LocalSession):
        return {"csrf": session.csrf, "remembered": session.remembered}

    @app.post("/api/session/pair-code")
    def pair_another_window(_session: LocalSession):
        return {"code": runtime.sessions.new_code(), "expires_in": PAIRING_SECONDS}

    @app.post("/api/session/remember")
    def remember_browser(request: Request, response: Response, session: LocalSession):
        token = request.cookies.get(COOKIE)
        if not runtime.sessions.remember(token):
            raise HTTPException(409, "Pair the browser again before remembering it.")
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=TRUST_SECONDS, path="/")
        return {"remembered": True}

    @app.post("/api/logout")
    def logout(request: Request, response: Response, session: LocalSession):
        runtime.sessions.revoke(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"status": "ok"}

    @app.get("/api/capabilities")
    def capabilities(session: LocalSession):
        return runtime.capabilities(session)

    @app.get("/api/dashboard")
    def dashboard(session: LocalSession):
        task_rows = tasks.get_tasks(runtime.database)
        upcoming = sorted((row for row in reminders.list_reminders(runtime.database) if row[3] == "Pending"),
                          key=lambda row: _reminder_order(row[2]))
        return {"pending_tasks": sum(item[5] == tasks.PENDING_STATUS for item in task_rows),
                "overdue_tasks": sum(tasks.is_overdue(item[3], item[5]) for item in task_rows),
                "upcoming": _reminder_rows(upcoming[:8]),
                "notifications": list(runtime.delivery.copy())}

    @app.get("/api/notifications")
    def notifications(session: LocalSession):
        return list(runtime.delivery.copy())

    @app.get("/api/conversation")
    def conversation(session: LocalSession):
        with session.lock:
            return list(session.history)

    @app.post("/api/conversation/clear")
    def clear_conversation(session: LocalSession):
        with session.lock:
            runtime.clear_history(session)
        return {"status": "cleared"}

    @app.post("/api/command")
    def command(values: Command, session: LocalSession):
        with session.lock:
            return runtime.command(session, values.text)

    @app.post("/api/command/stream")
    def stream(values: Command, session: LocalSession):
        return command_stream(runtime, session, values.text)

    @app.post("/api/command/cancel")
    def cancel_command(values: CommandCancellation, session: LocalSession):
        with session.stream_lock:
            if session.stream_cancel is not None and (values.turn_id is None or values.turn_id == session.stream_id):
                session.stream_cancel.set()
        return {"status": "cancellation_requested"}

    @app.get("/api/authorization")
    def authorization(session: LocalSession):
        return {"authorization": session.conversation.actions.pending()}

    @app.post("/api/authorization/confirm")
    def confirm(values: Pair, session: LocalSession):
        with session.lock:
            result = session.conversation.actions.confirm(values.code, trusted=True)
            return {"text": str(result), "authorization": session.conversation.actions.pending()}

    @app.post("/api/authorization/cancel")
    def cancel(session: LocalSession):
        session.conversation.actions.cancel()
        return {"text": "Pending action cancelled."}

    @app.get("/api/tasks")
    def task_list(session: LocalSession, status: Literal["Pending", "Completed"] | None = None):
        return [{"id": rid, "title": title, "description": description, "due_date": deadline,
                 "priority": priority, "status": state, "overdue": tasks.is_overdue(deadline, state)}
                for rid, title, description, deadline, priority, state, _ in tasks.get_tasks(runtime.database)
                if status is None or state == status]

    @app.post("/api/tasks", status_code=201)
    def create_task(values: Task, session: LocalSession):
        return {"id": tasks.add_task(database_path=runtime.database, **values.model_dump())}

    @app.put("/api/tasks/{item_id}")
    def edit_task(item_id: Identifier, values: Task, session: LocalSession):
        return _updated(tasks.update_task(item_id, runtime.database, **values.model_dump()))

    @app.post("/api/tasks/{item_id}/complete")
    def complete_task(item_id: Identifier, session: LocalSession):
        return _updated(tasks.complete_task(item_id, runtime.database))

    @app.delete("/api/tasks/{item_id}")
    def delete_task(item_id: Identifier, session: LocalSession):
        with session.lock:
            return runtime.command(session, f"delete task {item_id}")

    @app.get("/api/reminders")
    def reminder_list(session: LocalSession):
        return _reminder_rows(reminders.list_reminders(runtime.database))

    @app.post("/api/reminders", status_code=201)
    def create_reminder(values: Reminder, session: LocalSession):
        return {"id": reminders.create_reminder(values.text, values.remind_at, runtime.database)}

    @app.put("/api/reminders/{item_id}")
    def edit_reminder(item_id: Identifier, values: Reminder, session: LocalSession):
        return _updated(reminders.update_reminder(item_id, values.text, values.remind_at, runtime.database))

    @app.post("/api/reminders/{item_id}/complete")
    def complete_reminder(item_id: Identifier, session: LocalSession):
        return _updated(reminders.mark_reminder_completed(item_id, runtime.database))

    @app.delete("/api/reminders/{item_id}")
    def delete_reminder(item_id: Identifier, session: LocalSession):
        with session.lock:
            return runtime.command(session, f"delete reminder {item_id}")

    @app.get("/api/memory")
    def memory_list(session: LocalSession):
        return [{"id": rid, "key": key, "value": value, "updated_at": updated}
                for rid, key, value, _, updated in memory.list_memories(runtime.database)]

    @app.post("/api/memory", status_code=201)
    def save_memory(values: Memory, session: LocalSession):
        return {"id": memory.save_memory(values.key, values.value, runtime.database)}

    @app.put("/api/memory/{item_id}")
    def edit_memory(item_id: Identifier, values: Memory, session: LocalSession):
        return _updated(memory.edit_memory(item_id, values.key, values.value, runtime.database))

    @app.delete("/api/memory/{item_id}")
    def delete_memory(item_id: Identifier, session: LocalSession):
        with session.lock:
            return runtime.command(session, f"delete memory {item_id}")

    @app.post("/api/research")
    def research(values: Research, session: LocalSession):
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "SIRIUS is processing another request in this session.")
        try:
            return runtime.research.run(values.mode, values.topic, runtime.active_ai(session), limit=values.limit).as_dict()
        finally:
            session.lock.release()

    @app.get("/api/intelligence")
    def intelligence(session: LocalSession):
        return runtime.intelligence(session)

    @app.put("/api/intelligence")
    def select_intelligence(values: Intelligence, session: LocalSession):
        with session.lock:
            try:
                key = values.gemini_key.get_secret_value() if values.gemini_key is not None else None
                if key and values.provider != "gemini":
                    raise HTTPException(422, "Select Gemini before supplying a key.")
                return runtime.select_intelligence(session, values.provider, values.model, values.gemini_model,
                                                   key, values.keep_alive, values.local_fallback)
            except AIConfigurationError:
                raise HTTPException(422, "That provider is unavailable. Check your local model or backend API configuration.") from None

    @app.post("/api/intelligence/warm")
    def warm_intelligence(session: LocalSession):
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "A command is already running.")
        try:
            client = runtime.active_ai(session)
            if not isinstance(client, OllamaClient):
                raise HTTPException(409, "Select a local Ollama model before warming it.")
            client.warm_up()
        except (AIConfigurationError, AIProviderError) as error:
            raise HTTPException(422, str(error)) from None
        finally:
            session.lock.release()
        return {"ok": True, "text": "The selected local model is loaded."}

    @app.post("/api/intelligence/test")
    def test_intelligence(session: LocalSession):
        client = runtime.active_ai(session)
        if client is None:
            return {"ok": False, "text": "No intelligence provider is connected."}
        if not session.lock.acquire(blocking=False):
            raise HTTPException(409, "A command is already running.")
        try:
            answer = client.generate_text("Reply with OK.", system_prompt="This is a short connection check.")
            return {"ok": bool(answer), "text": "The selected provider responded." if answer else "The provider returned no text."}
        except Exception:
            return {"ok": False, "text": "The selected provider could not complete the check."}
        finally:
            session.lock.release()

    @app.get("/api/settings")
    def settings(session: LocalSession):
        return {"voice": runtime.voice_config(session), "capabilities": runtime.capabilities(session),
                "persist_history": session.persist_history, "personality": session.conversation.personality}

    @app.put("/api/settings")
    def save_settings(values: Settings, session: LocalSession):
        updates = values.model_dump(exclude_unset=True)
        with session.lock:
            if "memory_sharing" in updates:
                session.conversation.actions.share_memory = bool(updates.pop("memory_sharing"))
            if "persist_history" in updates:
                runtime.set_history(session, bool(updates.pop("persist_history")))
            if "personality" in updates:
                session.conversation.personality = updates.pop("personality")
            voice_updates = {key: value for key, value in updates.items() if value is not None or key in {"voice_name", "microphone"}}
            return {"voice": runtime.voice_config(session, voice_updates),
                    "memory_sharing": session.conversation.actions.share_memory}

    @app.get("/api/voice")
    def voice_status(session: LocalSession):
        voice = runtime.voice(session)
        return {"state": (voice.phase or voice.state.value) if voice else "idle", "enabled": bool(voice and voice.enabled),
                "speech": bool(voice and voice.speech_enabled),
                "level": getattr(voice.audio, "level", 0.0) if voice and isinstance(getattr(voice.audio, "level", 0.0), (int, float)) else 0.0}

    @app.get("/api/voice/devices")
    def voice_devices(session: LocalSession):
        from app.voice.neural import KokoroTextToSpeech
        from app.voice.piper import PiperTextToSpeech
        from app.voice.providers import SapiTextToSpeech, SoundDeviceInput

        voice = runtime.voice(session)
        return {"microphones": voice.audio.devices() if voice and isinstance(voice.audio, SoundDeviceInput) else [],
                "voices": voice.tts.voices() if voice and isinstance(voice.tts, (SapiTextToSpeech, KokoroTextToSpeech, PiperTextToSpeech)) else []}

    @app.post("/api/voice/preview")
    def voice_preview(session: LocalSession):
        voice = runtime.voice(session)
        if voice is None or not runtime.voice_slot.acquire(blocking=False):
            raise HTTPException(409, "Voice preview is unavailable or busy.")
        try:
            with session.lock:
                return {"text": voice.preview()}
        finally:
            runtime.voice_slot.release()

    def voice_result(session, answer):
        pending = session.conversation.actions.pending()
        pending = pending if pending and pending["token"] in answer.text else None
        text = pending["summary"] if pending else answer.text
        if answer.transcription:
            session.history.append({"role": "user", "text": answer.transcription})
        session.history.append({"role": "assistant", "text": text})
        runtime.save_context(session)
        return {"text": text, "feedback": answer.feedback, "authorization": pending}

    @app.post("/api/voice/stream")
    def voice_stream(session: LocalSession):
        voice = runtime.voice(session)
        if voice is None:
            raise HTTPException(503, "Voice is unavailable. Open Settings for details.")
        if not runtime.voice_slot.acquire(blocking=False):
            raise HTTPException(409, "Another voice interaction is active.")
        if not session.lock.acquire(blocking=False):
            runtime.voice_slot.release()
            raise HTTPException(409, "This session is busy.")
        with session.stream_lock:
            cancel = session.voice_stream_cancel = Event()
            turn_id = session.voice_stream_id = token_hex(8)

        def work(send, cancellation):
            answer = voice.run_turn(
                lambda state: send({"type": "status", "state": voice.phase or state.value}),
                on_delta=lambda delta: send({"type": "delta", "text": delta}),
                on_transcription=lambda text: send({"type": "transcription", "text": text}),
                cancel=cancellation,
            )
            if cancellation.is_set():
                return None
            return voice_result(session, answer)

        def release():
            with session.stream_lock:
                session.voice_stream_cancel = None
                session.voice_stream_id = None
                session.lock.release()
                runtime.voice_slot.release()

        return event_stream(work, release, cancel, {"type": "status", "state": "thinking", "turn_id": turn_id})

    @app.post("/api/voice/start")
    def voice_start(session: LocalSession):
        voice = runtime.voice(session)
        if voice is None:
            raise HTTPException(503, "Voice is unavailable. Open Settings for details.")
        if not runtime.voice_slot.acquire(blocking=False):
            raise HTTPException(409, "Another voice interaction is active.")
        try:
            with session.lock:
                return voice_result(session, voice.run_turn())
        finally:
            runtime.voice_slot.release()

    @app.post("/api/voice/cancel")
    def voice_cancel(values: CommandCancellation, session: LocalSession):
        with session.stream_lock:
            if session.voice_stream_cancel is not None:
                if values.turn_id is None or values.turn_id == session.voice_stream_id:
                    session.voice_stream_cancel.set()
            elif values.turn_id is None and session.voice is not None:
                session.voice.stop_turn()
        return {"text": "Voice cancellation requested."}

    @app.get("/")
    def shell():
        return FileResponse(ASSETS / "index.html", media_type="text/html")

    @app.get("/assets/{name}")
    def asset(name: str):
        if name not in {"style.css", "app.js", "manifest.webmanifest", "icon-192.png", "icon-512.png"}:
            raise HTTPException(404)
        return FileResponse(ASSETS / name)

    @app.get("/sw.js")
    def worker():
        return FileResponse(ASSETS / "sw.js", media_type="application/javascript",
                            headers={"Service-Worker-Allowed": "/"})

    return app


_DOMAIN_ERRORS = {"Task deadline must use YYYY-MM-DD.", "remind_at must be a valid ISO datetime.",
                  "That memory key is already in use."}


def _valid_length(length):
    return length.isascii() and length.isdecimal() and len(length) <= 6 and int(length) <= MAX_BODY


def _updated(changed):
    if not changed:
        raise HTTPException(404, "The record is missing or no longer editable.")
    return {"status": "ok"}


def _reminder_order(timestamp):
    try:
        return datetime.fromisoformat(timestamp).astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return datetime.max.replace(tzinfo=timezone.utc)


def _reminder_rows(rows):
    return [{"id": rid, "text": text, "remind_at": timestamp, "status": state}
            for rid, text, timestamp, state, _ in rows]
