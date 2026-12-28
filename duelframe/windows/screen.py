"""Guarded text and scrolling commands for the deck editor and card search."""

from __future__ import annotations

import time

from ..live.focus import Suspended


def _key(win, value, *, up=False, unicode=False):
    from .actuator import _INPUT, _KEYBDINPUT, _user32

    vk = 0 if unicode else value
    scan = value if unicode else _user32.MapVirtualKeyW(value, 0)
    flags = (4 if unicode else 0) | (2 if up else 0)
    win.send(_INPUT(type=1, ki=_KEYBDINPUT(vk, scan, flags, 0, 0)))


def _press(win, hwnd, value, *, unicode=False, check=None):
    # Releasing a key always completes a successful press, including on
    # cancellation. A focus change prevents any subsequent key-down.
    if check:
        check()
    win.require_foreground(hwnd)
    _key(win, value, unicode=unicode)
    try:
        if not unicode:
            time.sleep(0.05)
    finally:
        _key(win, value, up=True, unicode=unicode)


def replace_text(win, hwnd, text, *, entered, submitted, check=None):
    """Replace the focused input field. Never refocus between keystrokes."""
    if not text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("Expected single-line game text")
    if not win.is_foreground(hwnd):
        raise Suspended("game window is not active")
    if check:
        check()
    win.require_foreground(hwnd)
    _key(win, 0x11)  # Ctrl
    try:
        time.sleep(0.015)
        _press(win, hwnd, 0x41, check=check)  # A
    finally:
        _key(win, 0x11, up=True)
    time.sleep(0.08)
    _press(win, hwnd, 0x08, check=check)  # Backspace
    time.sleep(0.08)
    for char in text:
        units = char.encode("utf-16-le")
        for i in range(0, len(units), 2):
            _press(win, hwnd, int.from_bytes(units[i:i+2], "little"), unicode=True, check=check)
        time.sleep(0.01)
    time.sleep(entered)
    _press(win, hwnd, 0x0D, check=check)  # Enter
    time.sleep(submitted)


def escape(win, hwnd):
    _press(win, hwnd, 0x1B)
    time.sleep(0.4)


def scroll(win, hwnd, x, y, delta, *, steps, after):
    win.require_foreground(hwnd)
    left, top, w, h = win.get_client_geometry(hwnd)
    if w <= 0 or h <= 0 or not (0 <= x < 1 and 0 <= y < 1):
        raise Suspended("invalid scroll location")
    win.wheel(left + int(w*x), top + int(h*y), delta, steps=steps)
    time.sleep(after)
