"""Gate output on the actual game window. The event reader stays independent."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import time


class Suspended(Exception):
    """Focus changed between reading a control and acting on it."""


class Focus:
    def __init__(self, windows, pid, stop, report):
        self.windows, self.pid, self.stop, self.report = windows, pid, stop, report
        self.hwnd = windows.find_window(pid)
        self.pause, self.off = None, 0.0
        self.api = ctypes.WinDLL("user32")
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.api.IsWindow.argtypes = self.api.IsIconic.argtypes = (wintypes.HWND,)

    def active(self):
        self.stop()
        if not self.hwnd or not self.api.IsWindow(self.hwnd):
            self.hwnd = self.windows.find_window(self.pid)
            if not self.hwnd:
                raise ConnectionError("the game window was closed")
        current = (self.hwnd == self.api.GetForegroundWindow()
                   and not self.api.IsIconic(self.hwnd) and self.windows.input_available())
        now = time.monotonic()
        if not current and self.pause is None:
            self.pause = now
            self.report("window paused")
        elif current and self.pause is not None:
            self.off += now - self.pause
            self.pause = None
            self.report("window resumed")
        return current

    def now(self):
        return (self.pause if self.pause is not None else time.monotonic()) - self.off

    def require(self):
        if not self.active():
            raise Suspended()

    def cursor(self):
        point = wintypes.POINT()
        if not self.api.GetCursorPos(ctypes.byref(point)):
            raise Suspended()
        return point.x, point.y


def active(hand):
    gate = getattr(hand, "focus", None)
    return gate is None or gate.active()


def now(hand):
    gate = getattr(hand, "focus", None)
    return gate.now() if isinstance(gate, Focus) else time.monotonic()
