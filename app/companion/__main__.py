"""Launch the Windows companion over the authenticated SIRIUS loopback UI."""

import argparse
import ctypes
import json
import os
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext
from ctypes import wintypes
from pathlib import Path
from threading import Thread

from app.application.__main__ import _ready
from app.companion.presence import BackgroundPresence, activation_signal, hotkey


SIZES = {"orb": (150, 124), "panel": (450, 645), "full": (1080, 760)}


def position(settings, screens):
    x, y = settings.get("x"), settings.get("y")
    if type(x) is int and type(y) is int and any(
        screen.x <= x <= screen.x + screen.width - 120
        and screen.y <= y <= screen.y + screen.height - 100 for screen in screens
    ):
        return x, y
    return None, None


def load_preferences(path):
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
        return values if isinstance(values, dict) else {}
    except (OSError, ValueError):
        return {}


class WindowControls:
    """The browser bridge only exposes bounded companion window operations."""

    def __init__(self, origin, path, preferences):
        self._origin = origin
        self._path = path
        self._top = preferences.get("on_top") is True
        self._window = None

    def _allowed(self):
        return self._window.get_current_url() == self._origin + "/?companion=1"

    def layout(self, mode):
        if isinstance(mode, str) and mode in SIZES and self._allowed():
            self._window.resize(*SIZES[mode])

    def pinned(self):
        return self._allowed() and self._top

    def pin(self):
        if self._allowed():
            self._top = not self._top
            self._window.on_top = self._top
        return self._top

    def minimize(self):
        if self._allowed():
            self._window.minimize()

    def close(self):
        if self._allowed():
            self._window.destroy()

    def _save(self):
        values = {"x": self._window.x, "y": self._window.y, "on_top": self._top}
        try:
            self._path.with_suffix(".tmp").write_text(json.dumps(values), encoding="utf-8")
            self._path.with_suffix(".tmp").replace(self._path)
        except OSError:
            pass


@contextmanager
def local_server(origin, port, demo):
    from app.application.api import VERSION, create_app

    if _ready(origin):
        if demo:
            raise RuntimeError("Use a free port for the demo to keep it isolated.")
        if not _ready(origin, version=VERSION):
            raise RuntimeError("Close the older SIRIUS backend before launching this companion.")
        print("Using the existing SIRIUS backend. Pair with a code from its Settings if prompted.", flush=True)
        yield
        return
    import uvicorn

    from app.application.runtime import Runtime

    with tempfile.TemporaryDirectory(prefix="sirius-companion-") if demo else nullcontext() as folder:
        if demo:
            from app.application.demo import demo_runtime

            runtime = demo_runtime(Path(folder) / "demo.db")
        else:
            runtime = Runtime()
        config = uvicorn.Config(create_app(runtime, port=port), host="127.0.0.1", port=port,
                                access_log=False, proxy_headers=False, server_header=False,
                                timeout_graceful_shutdown=5, limit_concurrency=32)
        server = uvicorn.Server(config)
        code = runtime.sessions.new_code()
        thread = Thread(target=server.run, name="SIRIUS loopback", daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started and _ready(origin):
                    print(f"SIRIUS one-time pairing code: {code}", flush=True)
                    yield
                    return
                if not thread.is_alive():
                    break
                time.sleep(0.1)
            raise RuntimeError("The local backend did not start. Check the port or close the existing CLI.")
        finally:
            server.should_exit = True
            thread.join(timeout=10)


@contextmanager
def single_instance(port):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateMutexW(None, False, f"Local\\SIRIUS.Companion.{port}")
    already_exists = ctypes.get_last_error() == 183
    if not handle:
        raise RuntimeError("Windows could not reserve the companion instance.")
    try:
        yield not already_exists
    finally:
        kernel.CloseHandle(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, choices=range(1024, 65536), metavar="PORT")
    parser.add_argument("--demo", action="store_true", help="Use a disposable demo database and WebView profile.")
    parser.add_argument("--hotkey", type=hotkey, default="Ctrl+Alt+Space", metavar="CHORD",
                        help="Restore the companion with a Windows-wide chord, or use off.")
    options = parser.parse_args()
    if sys.platform != "win32":
        parser.exit(1, "The desktop companion requires Windows. Use the browser launcher on this platform.\n")
    try:
        import webview
    except ImportError:
        parser.exit(1, "Install requirements-companion.txt in the project virtual environment.\n")
    port = options.port or (8766 if options.demo else 8765)
    origin = f"http://127.0.0.1:{port}"
    try:
        with activation_signal(port) as activation, single_instance(port) as primary:
            if not primary:
                kernel, handle = activation
                kernel.SetEvent(handle)
                print("The SIRIUS companion is already running.")
                return
            with (tempfile.TemporaryDirectory(prefix="sirius-webview-") if options.demo else nullcontext()) as profile:
                folder = Path(profile) if profile else Path(os.environ["LOCALAPPDATA"]) / "SIRIUS"
                folder.mkdir(parents=True, exist_ok=True)
                config_path = folder / "companion.json"
                preferences = load_preferences(config_path)
                controls = WindowControls(origin, config_path, preferences)
                x, y = position(preferences, webview.screens)
                with local_server(origin, port, options.demo):
                    window = webview.create_window("SIRIUS Companion", origin + "/?companion=1",
                                                   js_api=controls, width=450, height=645, x=x, y=y,
                                                   min_size=(150, 124), frameless=True, easy_drag=False,
                                                   text_select=True, on_top=controls._top, background_color="#080e1b")
                    controls._window = window
                    window.events.closing += controls._save
                    presence = BackgroundPresence(window, options.hotkey, activation)
                    try:
                        webview.start(presence.start, gui="edgechromium", private_mode=options.demo,
                                      storage_path=str(folder / "webview"))
                    finally:
                        presence.stop()
    except (RuntimeError, OSError, KeyError) as error:
        parser.exit(1, f"{error}\nThe browser launcher remains available.\n")


if __name__ == "__main__":
    main()
