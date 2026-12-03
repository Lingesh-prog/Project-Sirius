"""Windows notification area controls and a single registered activation chord."""

import ctypes
import re
import sys
from contextlib import contextmanager
from ctypes import wintypes
from threading import Event, Thread

from app.application.api import ASSETS


_MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4}
_KEYS = {"space": 32, **{f"f{number}": 0x6F + number for number in range(1, 13)}}
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012


def hotkey(value):
    if value.casefold() == "off":
        return None
    *modifiers, key = value.casefold().split("+")
    if len(set(modifiers)) != len(modifiers) or len(modifiers) < 2 or any(
        item not in _MODIFIERS for item in modifiers
    ):
        raise ValueError("Use two modifiers (Ctrl, Alt, Shift) and Space, a letter, or a function key.")
    code = ord(key.upper()) if re.fullmatch(r"[a-z]", key) else _KEYS.get(key)
    if not code:
        raise ValueError("Use Space, a letter, or F1 to F12 for the activation key.")
    return sum(_MODIFIERS[item] for item in modifiers) | 0x4000, code


class GlobalShortcut:
    def __init__(self, binding, callback):
        self.binding = binding
        self.callback = callback
        self.ready = Event()
        self.worker = None
        self.thread_id = None
        self.registered = False

    def start(self):
        if self.binding is None:
            return
        self.worker = Thread(target=self._listen, name="SIRIUS activation key", daemon=True)
        self.worker.start()
        self.ready.wait(2)

    def _listen(self):
        user = ctypes.windll.user32
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        message = wintypes.MSG()
        user.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
        self.registered = bool(user.RegisterHotKey(None, 1, *self.binding))
        self.ready.set()
        if not self.registered:
            print("The Windows activation shortcut is unavailable. Use the tray or change --hotkey.",
                  file=sys.stderr, flush=True)
            return
        try:
            while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == _WM_HOTKEY and message.wParam == 1:
                    try:
                        self.callback()
                    except Exception:
                        print("SIRIUS could not restore the companion window.", file=sys.stderr, flush=True)
        finally:
            user.UnregisterHotKey(None, 1)
            self.registered = False

    def stop(self):
        if self.worker is not None:
            self.ready.wait(2)
            if self.thread_id is not None and self.worker.is_alive():
                ctypes.windll.user32.PostThreadMessageW(self.thread_id, _WM_QUIT, 0, 0)
            self.worker.join(timeout=3)


@contextmanager
def activation_signal(port):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = (wintypes.HANDLE,)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateEventW(None, False, False, f"Local\\SIRIUS.Restore.{port}")
    if not handle:
        raise RuntimeError("Windows could not reserve the companion activation signal.")
    try:
        yield kernel, handle
    finally:
        kernel.CloseHandle(handle)


class BackgroundPresence:
    def __init__(self, window, binding, activation):
        self.window = window
        self.shortcut = GlobalShortcut(binding, self.open)
        self.activation = activation
        self.stopped = Event()
        self.tray = None
        self.listener = None

    def start(self):
        from PIL import Image
        from pystray import Icon, Menu, MenuItem

        with Image.open(ASSETS / "icon-192.png") as image:
            icon_image = image.copy()

        def item(title, callback, **options):
            return MenuItem(title, lambda _icon, _item: callback(), **options)

        self.tray = Icon("SIRIUS", icon_image, "SIRIUS Companion", Menu(
            item("Open SIRIUS", self.open, default=True),
            item("Start conversation", lambda: self.dispatch("listen", show=True)),
            item("Stop speaking", lambda: self.dispatch("stop")),
            item("Mute microphone", lambda: self.dispatch("mute")),
            item("View status", lambda: self.dispatch("status", show=True)),
            item("Disable background listening", lambda: self.dispatch("stop")),
            Menu.SEPARATOR,
            item("Exit completely", self.exit),
        ))
        self.tray.run_detached()
        self.shortcut.start()
        self.listener = Thread(target=self._watch_activation, name="SIRIUS duplicate launch", daemon=True)
        self.listener.start()

    def _watch_activation(self):
        kernel, handle = self.activation
        while not self.stopped.is_set():
            if kernel.WaitForSingleObject(handle, 250) == 0 and not self.stopped.is_set():
                self.open()

    def dispatch(self, action, *, show=False):
        if self.stopped.is_set() or action not in {"open", "listen", "stop", "mute", "status", "exit"}:
            return
        try:
            if show:
                self.window.show()
                self.window.restore()
                try:
                    from System import Action
                except ImportError:
                    pass
                else:
                    form = self.window.native
                    form.BeginInvoke(Action(form.Activate))
            self.window.evaluate_js(f"window.dispatchEvent(new Event('sirius-native-{action}'))")
        except Exception:
            if action == "exit":
                self.window.destroy()

    def open(self):
        self.dispatch("open", show=True)

    def exit(self):
        try:
            ready = self.window.evaluate_js("Boolean(window.siriusNativeReady)")
        except Exception:
            ready = False
        if ready:
            self.dispatch("exit")
        else:
            self.window.destroy()

    def stop(self):
        self.stopped.set()
        self.shortcut.stop()
        if self.listener is not None:
            kernel, handle = self.activation
            kernel.SetEvent(handle)
            self.listener.join(timeout=3)
        if self.tray is not None:
            self.tray.stop()
