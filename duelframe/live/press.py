"""Mouse delivery to one Unity selection button on the local desktop."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import time

from .focus import Suspended


def left_button(down):
    """The corresponding up event is always sent, including on F8."""
    from md_mcp.actuator import _INPUT, _MOUSEINPUT, _MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP, _user32

    flag = _MOUSEEVENTF_LEFTDOWN if down else _MOUSEEVENTF_LEFTUP
    value = _INPUT(type=0, mi=_MOUSEINPUT(0, 0, 0, flag, 0, 0))
    if _user32.SendInput(1, ctypes.byref(value), ctypes.sizeof(value)) != 1:
        raise OSError("Windows did not deliver the mouse event")


@dataclass(frozen=True)
class State:
    pointed: bool
    down: bool
    busy: bool
    click: float | None
    closed: bool
    releasing: bool = False


def address(item):
    return getattr(item, "a", None)


def state(actor, button, panel=None):
    ctx = actor._ctx()
    ctx.begin_snapshot()
    manager = ctx.get_class("YgomSystem.UI.SelectorManager").try_get("instance")
    if not manager:
        raise Suspended()
    target = button.a
    pressed = manager.try_get("pressedItem")
    captured = address(pressed) == target and bool(button.try_get("pointerDown"))
    previous = manager.try_get("preClickedTime") if address(manager.try_get("preClickedItem")) == target else None
    pointed = address(manager.try_get("currentPointedItem")) == target
    busy = bool(manager.try_get("mouseButtonInputBlocker", 0) or pressed and not captured
                or not button.try_get("_interactable", True))
    closed = False
    if panel is not None:
        worker, listed = panel
        closed = bool(listed.try_get("m_Closing") or not actor.reader._is_csl_visible(listed)
                      or address(listed.try_get("m_CloseButton")) != target)
        busy |= bool(listed.try_get("m_Opening") or not listed.try_get("m_IsWaitInput")
                     or listed.try_get("m_InputBlockCounter", 0) or worker.try_get("inputBlockActivated")
                     or worker.try_get("screenEffectBlockForScreenInput"))
    return State(pointed, captured, busy, previous, closed, bool(manager.try_get("currentOnReleaseMouseType")))


def deliver(read, send, guard, advanced, report, *, panel=False, clock=time.monotonic):
    """An OS click does not mean Unity saw a press. Release on positive
    capture by this item. Never press again once its click was observed."""
    guard()
    before = read()
    if not before.pointed or before.busy or before.closed or before.down or before.releasing or advanced():
        raise Suspended()
    guard()
    started = clock()
    send(True)
    try:
        while True:
            guard()
            current = read()
            if current.closed or advanced():
                return
            if current.down and current.pointed:
                break
            if not current.pointed:
                raise Suspended()
            # Only a safety release on a non-responsive desktop. Elapsed
            # time is never evidence that a click has reached the client.
            if clock() - started >= 0.75:
                raise TimeoutError("game did not capture mouse down")
            time.sleep(0.005)
    finally:
        send(False)
    report("button pressed", dict(captured_ms=round((clock() - started) * 1000)))
    while True:
        if advanced():
            return
        current = read()
        clicked = current.click is not None and current.click != before.click
        if current.closed or clicked and not panel:
            return
        guard()
        if not current.down and not current.busy and not current.releasing:
            # A pointer receipt alone cannot close the question. Unity
            # has finished dispatching the up event and this same panel
            # is still waiting for input. Read the full prompt again.
            report("button still pending", dict(click=clicked, pointed=current.pointed))
            raise Suspended()
        if clock() - started >= 1.5:
            raise TimeoutError("game did not release mouse capture")
        time.sleep(0.005)


def press(actor, button, guard, advanced, report, panel=None):
    return deliver(lambda: state(actor, button, panel), left_button, guard, advanced, report, panel=panel is not None)
