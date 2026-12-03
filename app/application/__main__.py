"""SIRIUS v0.5 local server and explicit hardware acceptance entry point."""

import argparse
import http.client
import json
import tempfile
import webbrowser
from contextlib import nullcontext
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlsplit

from app.application.runtime import Runtime
from app.tools.desktop import service as desktop
from app.voice.interfaces import VoiceError
from app.voice.service import VoiceSession


def _ready(origin, *, version=None):
    connection = http.client.HTTPConnection("127.0.0.1", urlsplit(origin).port, timeout=0.5)
    try:
        connection.request("GET", "/health")
        with connection.getresponse() as reply:
            if reply.status != 200:
                return False
            payload = json.loads(reply.read(4096))
            return (isinstance(payload, dict) and payload.get("application") == "sirius-local"
                    and payload.get("ready") is True and (version is None or payload.get("version") == version))
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def _open_ready(origin, stopped):
    for _ in range(100):
        if stopped.is_set():
            return
        if _ready(origin):
            webbrowser.open(origin)
            return
        stopped.wait(0.15)


def _hardware():
    print("Desktop support:", desktop.capability_status(), "(capability probe; no desktop input)")
    try:
        voice = VoiceSession.from_environment()
        print(voice.status())
        choice = input("Type record for one short microphone sample, speak for a playback sample, or Enter to exit: ").strip()
        if choice == "record":
            pcm = voice.audio.record(voice.config.recording_seconds, Event())
            print("Recognized:", voice.stt.transcribe(pcm, voice.config.timeout, Event()) or "(no speech)")
        elif choice == "speak" and voice.tts is not None:
            voice.tts.speak("SIRIUS voice playback is ready.", voice.config.timeout, Event())
    except (VoiceError, KeyboardInterrupt, EOFError):
        print("Hardware check ended. Check installed providers and device permissions.")


def main():
    parser = argparse.ArgumentParser(description="Run the SIRIUS personal assistant on loopback.")
    parser.add_argument("--port", type=int, help="Defaults to 8765, or 8766 in demo mode.")
    parser.add_argument("--open", action="store_true", help="Open the dashboard after its readiness check.")
    parser.add_argument("--demo", action="store_true", help="Use disposable synthetic data and providers.")
    parser.add_argument("--hardware", action="store_true", help="Run explicitly initiated native device checks.")
    options = parser.parse_args()
    port = options.port if options.port is not None else (8766 if options.demo else 8765)
    if not 1024 <= port <= 65535:
        parser.error("Use a port between 1024 and 65535.")
    if options.hardware:
        _hardware()
        return
    try:
        import uvicorn
        from app.application.api import create_app
    except ImportError:
        parser.exit(1, "Application dependencies are missing. Run Setup-SIRIUS.ps1 first.\n")
    origin = f"http://127.0.0.1:{port}"
    if _ready(origin):
        print("SIRIUS is already running at", origin)
        if options.open:
            webbrowser.open(origin)
        return
    with (tempfile.TemporaryDirectory(prefix="sirius-demo-") if options.demo else nullcontext()) as demo:
        if demo:
            from app.application.demo import demo_runtime

            runtime = demo_runtime(Path(demo) / "demo.db")
        else:
            runtime = Runtime()
        app = create_app(runtime, port=port)
        code = runtime.sessions.new_code()
        print(f"SIRIUS {origin}", flush=True)
        print(f"One-time browser pairing code: {code}", flush=True)
        print("Keep this window open for reminders. Press Ctrl+C to stop.", flush=True)
        stopped = Event()
        if options.open:
            Thread(target=_open_ready, args=(origin, stopped), daemon=True).start()
        try:
            config = uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False,
                                    proxy_headers=False, server_header=False, timeout_graceful_shutdown=10,
                                    limit_concurrency=32)
            server = uvicorn.Server(config)
            server.run()
            if not server.started:
                parser.exit(1, "SIRIUS could not start. Check the port or close an existing CLI session.\n")
        finally:
            stopped.set()


if __name__ == "__main__":
    main()
