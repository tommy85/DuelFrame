"""Mouse delivery to one Unity selection button on the local desktop."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import time

from ..shadow.engine import ASKING
from .focus import Suspended


def left_button(down):
    """The corresponding up event is always sent, including on F8."""
    from ..windows.actuator import _INPUT, _MOUSEINPUT, _MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP, _user32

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


def display_source(panel, data):
    """Identity of a read-only native list. The HUD can label the
    same list Selectable and give it a default maximum of one."""
    if not address(panel) or not address(data):
        return None
    kind, low, high, count = (data.try_get(key) for key in ("listType", "selMin", "selMax", "itemMax"))
    if (not all(type(x) is int for x in (kind, low, high, count))
            or kind not in (1, 2, 3, 4, 5) or low or high or count <= 0):
        return None
    ref = data.try_get("itemUids")
    if not ref or not hasattr(ref, "as_array"):
        return None
    ids = ref.as_array(count)
    if (len(ids) != count or any(type(u) is not int or u <= 0 for u in ids)
            or len(set(ids)) != count):
        return None
    return address(panel), address(data), kind, count, tuple(sorted(ids))


def list_buttons(reader, panel, hud):
    """Return the same set of controls during planning and delivery."""
    state, candidates = {}, []
    for owner, name in ((panel, "m_DecideButton"), (panel, "m_DecisionButton"),
                        (panel, "m_CloseButton"), (hud, "decisionButton")):
        button = owner.try_get(name) if owner else None
        if not button:
            continue
        state[name] = [bool(button.try_get("_interactable", True)), bool(reader._component_is_active(button)),
                       bool(reader._btn_visible_on_screen(button))]
        if all(state[name]):
            candidates.append((name, button))
    return state, candidates


def list_control(actor, worker, panel, button, hud=None):
    """Return (present, waiting) for the same Close control as the prompt.

    The reader recognizes two layouts. The live RunList view can still
    have a usable Cancel button with both m_Open and m_IsWaitInput clear.
    A stale currentListData alone never proves an active prompt.
    """
    display = getattr(actor, "confirm_display", None)
    name = display[0] if isinstance(display, tuple) else "m_CloseButton"
    if (not panel or not address(panel) or not button or not address(button)
            or name not in ("m_CloseButton", "m_DecideButton", "m_DecisionButton")
            or address(panel.try_get(name)) != address(button)
            or panel.try_get("m_Closing", False) or worker.try_get("duelOver", False)):
        return False, False
    reader = actor.reader
    engine = actor._ctx().get_class("YgomGame.Duel.Engine").try_get("s_instance")
    work, _ = reader._get_engine_work(engine)
    data = work and work.try_get("currentListData")
    if (getattr(reader, "list_source", None) != (address(panel), address(data))
            or not reader._component_is_active(button) or not reader._btn_visible_on_screen(button)):
        return False, False
    visible = reader._is_csl_visible(panel)
    if isinstance(display, tuple):
        if not display[1] or display_source(panel, data) != display[1]:
            return False, False
        if not hud:
            return visible, False
        _, controls = list_buttons(reader, panel, hud)
        if len(controls) != 1 or controls[0][0] != name or address(controls[0][1]) != address(button):
            return visible, False
        return visible, bool(visible and (panel.try_get("m_IsWaitInput") or panel.try_get("m_Open")))
    if visible and panel.try_get("m_IsWaitInput", False):
        return True, True
    if (ASKING.get(worker.try_get("currentViewType", 0)) != "RunList"
            or not panel.try_get("m_Cancable", False) or not data or not address(data)
            or data.try_get("listType", 0) <= 0 or data.try_get("itemMax", 0) <= 0):
        return visible, False
    return True, True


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
        # Hovering can take several frames. Read the current HUD again
        # at the actual button boundary, including when Unity reuses the
        # original Close button for another list.
        _, worker, hud, _ = actor._get_live_roots()
        listed = hud.try_get("cardSelectionList")
        closed = address(listed) != address(panel)
        if not closed:
            present, waiting = list_control(actor, worker, listed, button, hud)
            closed = not present
            busy |= bool(listed.try_get("m_Opening") or not waiting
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
