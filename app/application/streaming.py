"""Bridge a bounded synchronous command worker to an authenticated HTTP stream."""

import asyncio
import json
import secrets
from queue import Empty, Full, Queue
from threading import Event, Thread

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from app.tools.web.research import research_command


def command_stream(runtime, session, text):
    with session.stream_lock:
        if session.stream_cancel is not None or not session.lock.acquire(blocking=False):
            raise HTTPException(409, "A command is already running in this session.")
        cancel = Event()
        session.stream_cancel = cancel
        turn_id = session.stream_id = secrets.token_hex(8)

    def work(send, cancellation):
        return runtime.command(session, text, on_delta=lambda delta: send({"type": "delta", "text": delta}),
                               cancel=cancellation, on_status=lambda state: send({"type": "status", "state": state}))

    def release():
        with session.stream_lock:
            session.stream_cancel = None
            session.stream_id = None
            session.lock.release()

    initial = {"type": "status", "state": "researching" if research_command(text) else "thinking",
               "turn_id": turn_id}
    return event_stream(work, release, cancel, initial)


def event_stream(work, release, cancel, initial):
    events = Queue(maxsize=32)
    finished = Event()

    def send(event):
        while not cancel.is_set():
            try:
                events.put(event, timeout=0.05)
                return
            except Full:
                continue

    def run():
        try:
            result = work(send, cancel)
            if not cancel.is_set():
                send({"type": "final", "result": result})
        except Exception:
            send({"type": "error", "text": "SIRIUS could not finish the request."})
        finally:
            release()
            finished.set()

    try:
        Thread(target=run, name="sirius-command", daemon=True).start()
    except RuntimeError:
        release()
        raise HTTPException(503, "SIRIUS could not start a command worker.") from None

    async def body():
        try:
            yield _line(initial)
            while not finished.is_set() or not events.empty():
                if cancel.is_set():
                    yield _line({"type": "cancelled"})
                    return
                try:
                    event = await asyncio.to_thread(events.get, True, 0.2)
                except Empty:
                    continue
                yield _line(event)
            if cancel.is_set():
                yield _line({"type": "cancelled"})
        finally:
            if not finished.is_set():
                cancel.set()

    return StreamingResponse(body(), media_type="application/x-ndjson")


def _line(event):
    return json.dumps(event, ensure_ascii=False) + "\n"
