"""Windows desktop backend for SIRIUS (Module 3.4).

The ONLY place where SIRIUS touches the Windows API. The backend wraps a
small, fixed set of Win32 operations -- window discovery, focus,
minimize/maximize, keyboard input, mouse movement/clicks, and one GDI screen
capture -- using ``ctypes`` from the Python standard library, so SIRIUS needs
no third-party GUI automation framework.

Security properties:
- The callable OS surface is exactly the methods of this class; nothing here
  executes shell commands, arbitrary executables, or arbitrary API calls.
- Keyboard input is limited to names in the core.tools allowlist, resolved to
  virtual key codes by the fixed table in this module.
- Every method is fail-closed: OS failures return ``False``/``None`` and are
  never raised into the service layer as raw errors.
- Importing this module never touches Windows; the backend is constructed
  lazily and only on Windows, so tests and non-Windows machines stay safe.
"""

import ctypes
import sys
from contextlib import contextmanager
from ctypes import wintypes

SW_MINIMIZE = 6
SW_MAXIMIZE = 3
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
SRCCOPY = 0x00CC0020
SM_CXSCREEN = 0
SM_CYSCREEN = 1

# Fixed name -> virtual-key code table. Only names that also appear in the
# core.tools ALLOWED_DESKTOP_KEYS allowlist can reach this mapping.
_VIRTUAL_KEY_CODES = {
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "ctrl": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "printscreen": 0x2C,
}
for _index in range(26):
    _VIRTUAL_KEY_CODES[chr(ord("a") + _index)] = 0x41 + _index
for _digit in range(10):
    _VIRTUAL_KEY_CODES[str(_digit)] = 0x30 + _digit
for _number in range(1, 13):
    _VIRTUAL_KEY_CODES[f"f{_number}"] = 0x6F + _number


class _KeyInput(ctypes.Structure):
    _fields_ = [
        ("vk", ctypes.c_ushort), ("scan", ctypes.c_ushort),
        ("flags", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("extra", ctypes.c_size_t),
    ]


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_long), ("y", ctypes.c_long),
        ("data", ctypes.c_ulong), ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong), ("extra", ctypes.c_size_t),
    ]


class _InputData(ctypes.Union):
    _fields_ = [("key", _KeyInput), ("mouse", _MouseInput)]


class _Input(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("kind", ctypes.c_ulong), ("data", _InputData)]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BitmapInfoHeader),
        ("bmiColors", ctypes.c_uint32 * 3),
    ]


def _bind_prototypes(user32, gdi32):
    """Bind explicit argument/return types so handles stay 64-bit safe."""
    enum_proc = ctypes.WINFUNCTYPE(
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p
    )
    user32.EnumWindows.argtypes = [enum_proc, ctypes.c_void_p]
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.IsWindowVisible.restype = ctypes.c_int
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    for name in ("IsWindow", "IsIconic", "IsZoomed"):
        function = getattr(user32, name)
        function.argtypes = [ctypes.c_void_p]
        function.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.IsHungAppWindow.argtypes = [wintypes.HWND]
    user32.IsHungAppWindow.restype = wintypes.BOOL
    user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.POINT)]
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = ctypes.c_void_p
    user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user32.GetAncestor.restype = ctypes.c_void_p
    user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(_Input), ctypes.c_int]
    user32.SendInput.restype = ctypes.c_uint
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.restype = ctypes.c_int
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.ShowWindow.restype = ctypes.c_int
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    user32.SetCursorPos.restype = ctypes.c_int
    user32.keybd_event.argtypes = [
        ctypes.c_ubyte,
        ctypes.c_ubyte,
        ctypes.c_uint,
        ctypes.c_size_t,
    ]
    user32.mouse_event.argtypes = [
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_size_t,
    ]
    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.ReleaseDC.restype = ctypes.c_int
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleBitmap.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
    ]
    gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.BitBlt.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    gdi32.GetDIBits.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.POINTER(_BitmapInfo),
        ctypes.c_uint,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteObject.restype = ctypes.c_int
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.restype = ctypes.c_int


class WindowsDesktopBackend:
    """Thin, fixed ctypes wrapper over the Win32 calls SIRIUS may make."""

    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError("The Windows desktop backend requires Windows.")
        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        _bind_prototypes(self._user32, self._gdi32)
        self._kernel32 = ctypes.windll.kernel32
        self._advapi32 = ctypes.windll.advapi32
        self._kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._kernel32.OpenProcess.restype = wintypes.HANDLE
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                             wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        self._kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        self._kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        self._advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        self._advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
        ]
        self._verify_input = None

    # -- window discovery and state ---------------------------------------

    def list_windows(self):
        """Return (title, handle) pairs for visible windows with titles."""
        results = []
        user32 = self._user32

        def _on_window(handle, _l_param):
            if user32.IsWindowVisible(handle):
                length = user32.GetWindowTextLengthW(handle)
                if length > 0:
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(handle, buffer, length + 1)
                    title = buffer.value.strip()
                    if title:
                        results.append((title, handle))
            return 1

        callback = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p
        )(_on_window)
        if not user32.EnumWindows(callback, None):
            return []
        return results

    def _window_title(self, handle):
        length = self._user32.GetWindowTextLengthW(handle)
        if length <= 0:
            return None
        buffer = ctypes.create_unicode_buffer(length + 1)
        self._user32.GetWindowTextW(handle, buffer, length + 1)
        title = buffer.value.strip()
        return title or None

    def active_handle(self):
        return self._user32.GetForegroundWindow()

    def get_active_window(self):
        handle = self.active_handle()
        return self._window_title(handle) if handle else None

    def window_identity(self, handle):
        """Include process lifetime, and decline elevated or unverifiable targets."""
        if not self._user32.IsWindow(handle) or not self._user32.IsWindowVisible(handle):
            return None
        pid = wintypes.DWORD()
        thread = self._user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        if not thread or not pid.value:
            return None
        process = self._kernel32.OpenProcess(0x1000, False, pid)
        if not process:
            return None
        token = wintypes.HANDLE()
        try:
            if not self._advapi32.OpenProcessToken(process, 0x0008, ctypes.byref(token)):
                return None
            elevation, length = wintypes.DWORD(), wintypes.DWORD()
            if not self._advapi32.GetTokenInformation(
                token, 20, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(length)
            ) or elevation.value:
                return None
            times = [wintypes.FILETIME() for _ in range(4)]
            if not self._kernel32.GetProcessTimes(process, *(ctypes.byref(value) for value in times)):
                return None
            return (handle, pid.value, thread, times[0].dwHighDateTime, times[0].dwLowDateTime)
        finally:
            if token:
                self._kernel32.CloseHandle(token)
            self._kernel32.CloseHandle(process)

    def window_executable(self, handle):
        pid = wintypes.DWORD()
        if not self._user32.GetWindowThreadProcessId(handle, ctypes.byref(pid)):
            return None
        process = self._kernel32.OpenProcess(0x1000, False, pid)
        if not process:
            return None
        try:
            path = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(path))
            if not self._kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                return None
            return path.value.rsplit(chr(92), 1)[-1].casefold()
        finally:
            self._kernel32.CloseHandle(process)

    def point_in_window(self, handle, x, y):
        """Use one DPI coordinate space and require the visible client area."""
        bounds = wintypes.RECT()
        origin = wintypes.POINT()
        if not self._user32.GetClientRect(handle, ctypes.byref(bounds)):
            return False
        if not self._user32.ClientToScreen(handle, ctypes.byref(origin)):
            return False
        if not (origin.x <= x < origin.x + bounds.right and origin.y <= y < origin.y + bounds.bottom):
            return False
        hit = self._user32.WindowFromPoint(wintypes.POINT(x, y))
        return bool(hit and self._user32.GetAncestor(hit, 2) == handle)

    def focus_window(self, handle):
        self._user32.SetForegroundWindow(handle)
        return self.active_handle() == handle

    def minimize_window(self, handle):
        self._user32.ShowWindow(handle, SW_MINIMIZE)
        return bool(self._user32.IsIconic(handle))

    def maximize_window(self, handle):
        self._user32.ShowWindow(handle, SW_MAXIMIZE)
        return bool(self._user32.IsZoomed(handle))

    @contextmanager
    def guard_input(self, verify):
        self._verify_input = verify
        try:
            yield
        finally:
            self._verify_input = None

    def _check_input(self):
        if self._verify_input is not None:
            self._verify_input()

    def _send_key(self, key=0, scan=0, flags=0):
        event = _Input(kind=1, key=_KeyInput(key, scan, flags, 0, 0))
        return self._user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) == 1

    def _key_sequence(self, keys):
        held = []
        released = True
        try:
            for key, scan, flags in keys:
                self._check_input()
                if not self._send_key(key, scan, flags):
                    return False
                held.append((key, scan, flags))
        finally:
            for key, scan, flags in reversed(held):
                released = self._send_key(key, scan, flags | KEYEVENTF_KEYUP) and released
        return released

    def press_key(self, key_name):
        return self.hotkey([key_name])

    def hotkey(self, key_names):
        codes = [_VIRTUAL_KEY_CODES.get(name) for name in key_names]
        return all(code is not None for code in codes) and self._key_sequence(
            (code, 0, 0) for code in codes
        )

    def type_text(self, text):
        # Preflight the whole request, including surrogate pairs, before input.
        units = text.encode("utf-16-le", errors="strict")
        completed = 0
        for offset in range(0, len(units), 2):
            code = int.from_bytes(units[offset:offset + 2], "little")
            try:
                if code == 10:
                    written = self.press_key("enter")
                elif code == 9:
                    written = self.press_key("tab")
                else:
                    written = self._key_sequence([(0, code, KEYEVENTF_UNICODE)])
            except ValueError:
                written = False
            if not written:
                raise ValueError(f"Text input stopped after {completed} UTF-16 units. Input may be partial.")
            completed += 1
        return True

    def _screen_size(self):
        width = self._user32.GetSystemMetrics(SM_CXSCREEN)
        height = self._user32.GetSystemMetrics(SM_CYSCREEN)
        return width, height

    def move_mouse(self, x, y):
        width, height = self._screen_size()
        if not (0 <= x < width and 0 <= y < height):
            return False
        self._check_input()
        return bool(self._user32.SetCursorPos(x, y))

    def _click_at_current_position(self, x, y):
        self._check_input()
        position = wintypes.POINT()
        if not self._user32.GetCursorPos(ctypes.byref(position)) or (position.x, position.y) != (x, y):
            return False
        self._user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        self._user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        return True

    def click(self, x, y):
        if not self.move_mouse(x, y):
            return False
        return self._click_at_current_position(x, y)

    def double_click(self, x, y):
        if not self.move_mouse(x, y):
            return False
        if not self._click_at_current_position(x, y):
            return False
        try:
            if self._click_at_current_position(x, y):
                return True
        except ValueError:
            pass
        raise ValueError("One click was sent. The second click was stopped.")


    # -- screenshot ----------------------------------------------------------

    def capture_window(self, handle, path):
        return self.capture_screen(path, handle)

    def capture_screen(self, path, handle=None):
        """Save a BMP for the existing explicitly authorized screenshot action."""
        data = self.capture_bitmap(handle)
        if not data:
            return False
        try:
            with open(path, "wb") as output:
                output.write(data)
            return True
        except OSError:
            return False

    def capture_bitmap(self, handle, *, max_pixels=None, render_window=False):
        """Return the selected client bitmap without writing a file."""
        user32, gdi32 = self._user32, self._gdi32
        if render_window and (handle is None or user32.IsIconic(handle) or user32.IsHungAppWindow(handle)):
            return None
        if handle is None:
            width, height = self._screen_size()
        else:
            bounds = wintypes.RECT()
            if not user32.GetClientRect(handle, ctypes.byref(bounds)):
                return False
            width, height = bounds.right, bounds.bottom
        if width <= 0 or height <= 0 or (max_pixels is not None and width * height > max_pixels):
            return None

        screen_dc = user32.GetDC(handle)
        if not screen_dc:
            return False
        memory_dc = None
        bitmap = None
        try:
            memory_dc = gdi32.CreateCompatibleDC(screen_dc)
            bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
            if not memory_dc or not bitmap:
                return False
            previous = gdi32.SelectObject(memory_dc, bitmap)
            if previous in (None, 0, ctypes.c_void_p(-1).value):
                return False
            try:
                if render_window:
                    captured = user32.PrintWindow(handle, memory_dc, 1)
                else:
                    captured = gdi32.BitBlt(memory_dc, 0, 0, width, height, screen_dc, 0, 0, SRCCOPY)
                if not captured:
                    return False

                selected = gdi32.SelectObject(memory_dc, previous)
                if selected in (None, 0, ctypes.c_void_p(-1).value):
                    return False
                previous = None

                info = _BitmapInfo()
                header = info.bmiHeader
                header.biSize = ctypes.sizeof(_BitmapInfoHeader)
                header.biWidth = width
                header.biHeight = -height  # top-down rows
                header.biPlanes = 1
                header.biBitCount = 32
                header.biCompression = 0  # BI_RGB

                pixel_buffer = ctypes.create_string_buffer(width * height * 4)
                lines = gdi32.GetDIBits(
                    memory_dc,
                    bitmap,
                    0,
                    height,
                    pixel_buffer,
                    ctypes.byref(info),
                    0,
                )
                if lines != height:
                    return False

                pixel_bytes = pixel_buffer.raw
                header_bytes = ctypes.string_at(
                    ctypes.byref(info.bmiHeader),
                    ctypes.sizeof(_BitmapInfoHeader),
                )
                file_header = (
                    b"BM"
                    + (14 + len(header_bytes) + len(pixel_bytes)).to_bytes(
                        4, "little"
                    )
                    + b"\x00\x00\x00\x00"
                    + (14 + len(header_bytes)).to_bytes(4, "little")
                )
                return file_header + header_bytes + pixel_bytes
            finally:
                if previous is not None:
                    gdi32.SelectObject(memory_dc, previous)
        except Exception:
            return False
        finally:
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if memory_dc:
                gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(handle, screen_dc)