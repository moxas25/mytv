"""Presses a key in the browser that shows MyTV, when that browser runs on this same Windows computer.

A browser only goes full screen after a real key or click, so a phone that is the remote can't do it alone. Only two keys are
possible, and only while MyTV is the window in front: F24, which does nothing but counts as a real key, and F11.
"""
import logging
import sys
import time

log = logging.getLogger("mytv")
KEYS = {"wake": 0x87, "f11": 0x7A}
TITLE = "MyTV"


def possible(client: str | None, server: str | None) -> bool:
    """The screen is this computer itself: then both ends of the connection have the same address."""
    return sys.platform == "win32" and bool(client) and (client == server or client in ("127.0.0.1", "::1"))


def _windows():
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetForegroundWindow.restype = w.HWND
    u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    for f in (u.IsWindowVisible, u.SetForegroundWindow, u.IsIconic):
        f.argtypes = [w.HWND]
        f.restype = w.BOOL
    u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    u.keybd_event.argtypes = [w.BYTE, w.BYTE, w.DWORD, ctypes.c_size_t]
    u.keybd_event.restype = None
    return u, ctypes, w


def _is_mytv(title: str) -> bool:
    """A browser puts its own name behind the title of the page: "Home | MyTV - Google Chrome"."""
    return title == TITLE or title.startswith(f"{TITLE} - ") or f"| {TITLE}" in title


def press(what: str) -> bool:
    code = KEYS[what]
    try:
        u, ctypes, w = _windows()

        def title(hwnd) -> str:
            buf = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(hwnd, buf, 512)
            return buf.value

        def tap(key):
            u.keybd_event(key, 0, 0, 0)
            time.sleep(.03)
            u.keybd_event(key, 0, 2, 0)

        front = u.GetForegroundWindow()
        if not (front and _is_mytv(title(front))):
            found = []
            kind = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

            def each(hwnd, _):
                if u.IsWindowVisible(hwnd) and _is_mytv(title(hwnd)):
                    found.append(hwnd)
                return True
            u.EnumWindows.argtypes = [kind, w.LPARAM]
            u.EnumWindows(kind(each), 0)
            if not found:
                return False
            tap(KEYS["wake"])  # Windows only lets a program change the window in front right after it did something itself
            if u.IsIconic(found[0]):
                u.ShowWindow(found[0], 9)
            u.SetForegroundWindow(found[0])
            time.sleep(.25)
            front = u.GetForegroundWindow()
            if not (front and _is_mytv(title(front))):
                return False
        tap(code)
        return True
    except (OSError, AttributeError, ImportError):
        log.warning("Could not press a key in the browser", exc_info=True)
        return False
