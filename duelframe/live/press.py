"""Mouse delivery to one Unity selection button on the local desktop."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import time

from ..shadow.engine import ASKING, VIEWS, display_list
from .events import ROOM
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
    conflict: bool = False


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


def binary_dialog(hand, ask, rows, plan, want):
    """A refresh can leave a room yes/no question pending. Recognize
    only the selected reply to the same pair of published alternatives."""
    from .packets import RESULT
    if (getattr(hand,"mode",None) != ROOM or tuple(ask[:2]) != ("RunDialog",3)
            or len(ask) != 4 or not ask[2] or ask[3] != 0 or len(rows) != 2
            or len(plan) != 1 or plan[0] not in rows):
        return False
    for r in rows:
        args = r.get("args")
        if (r.get("api") != "dialog" or r.get("text_id") != ask[2] or r.get("value") is not None
                or args not in ([0],[1]) or type(args[0]) is not int):
            return False
    return (rows[0]["args"] != rows[1]["args"] and rows[0].get("card_id",0) == rows[1].get("card_id",0)
            and want == (RESULT,plan[0]["args"]))


def binary_control(prompt, text):
    """Called only for an outstanding binary_dialog with a known response."""
    if (not prompt or prompt.kind != "DIALOG" or prompt.dialog_type not in ("Confirm","YesNo")
            or prompt.raw_data.get("dialog_source") != "confirmDialog"
            or [(o.index,o.action_type) for o in prompt.options] != [(0,"dialog"),(1,"dialog")]):
        return False
    cached = prompt.raw_data.get("text_id")
    if type(text) is not int or not text or type(cached) is not int or cached not in (0,text):
        return False
    published = prompt.raw_data.get("confirmation")
    if not published:
        return cached == text
    view,worker,panel,message,left,right = published
    if not panel or type(worker) is not int or worker not in (0,text):
        return False
    if cached == text:
        return True
    if view != 55:
        return False
    if worker == text:
        return True
    # No numeric text is available. Require an active RunDialog with
    # both real captions and the rendered question, not default labels.
    return (prompt.dialog_type == "YesNo"
            and all(isinstance(x,str) and x.strip() for x in (message,left,right))
            and message == prompt.summary and left.strip() != right.strip())


def pending_choices(hand, ask, plan, want):
    """Pin the nonempty, named choices of the current seat only."""
    from .packets import LIST
    from .roomstate import MULTI
    if (getattr(hand,"mode",None) != ROOM or not plan or not want or want[0] != LIST
            or ask[0] != "RunList" or ask[2] not in MULTI or ask[2] == 14
            or not hand.room or ask[1] != hand.room.me or plan[-1].get("api") != "multi"
            or not isinstance(want[1],dict) or want[1].get("multi") is not True):
        return None
    names = getattr(hand.room,"names",None) or {}
    low, high, n = (names.get(k) for k in ("selMin","selMax","itemMax"))
    chosen = plan[-1].get("args")
    if (not all(type(x) is int for x in (low,high,n,names.get("listType"))) or names.get("listType") != ask[2]
            or not chosen or want[1].get("res") != chosen or not 1 <= low <= len(chosen) <= high <= n
            or any(type(k) is not int or not 0 <= k < n for k in chosen) or len(set(chosen)) != len(chosen)):
        return None
    ids, cards = (tuple(names.get(k) or ()) for k in ("itemUids","itemIds"))
    if (len(ids) != n or len(cards) != n or len(set(ids)) != n
            or not all(type(u) is int and u > 0 for u in ids + cards)):
        return None
    return hand.room, names, (ask[2], low, high, n), ids, cards, tuple(chosen)


def compact_choices(hand, reader, worker, hud, panel, data, same_printing):
    """An unticked room picker can keep waiting after a CardUpdate.
    A disabled Decide button is evidence of the panel only. It cannot
    be used to submit the choice until the selected rows are confirmed.
    """
    pending = getattr(hand, "pending_choices", None)
    if (not pending or hand.mode != ROOM or not hand.checking_list or not worker or not hud
            or not address(panel) or not address(data) or address(hud.try_get("cardSelectionList")) != address(panel)
            or (worker.try_get("currentViewType") != VIEWS.index("CardUpdate")
                and not (hand.list_refreshed and ASKING.get(worker.try_get("currentViewType")) == "RunList"))
            or panel.try_get("m_ListType") not in range(6,14)
            or worker.try_get("inputting") is not True or worker.try_get("currentActType") != 0
            or worker.try_get("duelOver") or panel.try_get("m_Closing") or panel.try_get("m_Opening")
            or panel.try_get("m_Cancable") is not False or panel.try_get("m_UseDecideButton") is not True):
        return False
    room, names, header, ids, cards, chosen = pending
    keys = ("listType","selMin","selMax","itemMax")
    n = header[3]
    actual = tuple(data.try_get(k) for k in keys)
    if (hand.room is not room or room.names is not names or tuple(names.get(k) for k in keys) != header
            or actual != header or any(type(x) is not int for x in actual)):
        return False
    for key,expected in (("itemUids",ids),("itemIds",cards)):
        array = data.try_get(key)
        if (not array or tuple(names.get(key) or ()) != expected or tuple(array.as_array(n)) != expected):
            return False
    group, selected = panel.try_get("m_GroupedDataList"),panel.try_get("m_SelectedList")
    size = selected.try_get("_size") if selected else None
    if (type(size) is not int or not 0 <= size <= len(chosen)
            or not group or group.try_get("_size") != n):
        return False
    mapping = {}
    for row in group.as_list(n):
        if not row or row.try_get("dataSource") != 2:
            return False
        ui, engine = row.try_get("dataindex"), row.try_get("listIndexForEngine")
        rendered = row.try_get("cardid",0)
        if (type(ui) is not int or type(engine) is not int or not 0 <= ui < n or not 0 <= engine < n
                or ui in mapping or type(rendered) is not int or rendered <= 0
                or not same_printing(cards[engine],rendered)
                or row.try_any("uniqueid","uniqueId","uid",default=0) not in (0,ids[engine])):
            return False
        mapping[ui] = engine
    if len(mapping) != n or len(set(mapping.values())) != n:
        return False
    ticks = selected.as_list(size) if size else []
    if (len(ticks) != size or any(type(i) is not int for i in ticks)
            or tuple(mapping.get(i) for i in ticks) != chosen[:size]):
        return False
    active = []
    for owner,key in ((panel,"m_DecideButton"),(panel,"m_DecisionButton"),(panel,"m_CloseButton"),(hud,"decisionButton")):
        button = owner.try_get(key)
        if button and reader._component_is_active(button) and reader._btn_visible_on_screen(button):
            active.append(key)
    return len(active) == 1 and active[0] in ("m_DecideButton","m_DecisionButton")


def bind_display(hand, ask, rows, plan, want):
    """Bind one read-only publication, shared by both output adapters."""
    hand.pending_display = None
    if (getattr(hand, "mode", None) != ROOM or rows or plan or want is not None or ask[0] != "RunList"
            or not display_list(ask[2]) or ask[1] != getattr(hand.room, "me", None)):
        return
    names = getattr(hand.room, "names", None) or {}
    if getattr(hand, "pressed_display", None) is names:
        return
    ids = names.get("itemUids") or []
    if (not ids or names.get("listType") != ask[2]
            or any(type(names.get(k)) is not int for k in ("listType","selMin","selMax","itemMax"))
            or names["selMin"] or names["selMax"] or names["itemMax"] != len(ids)
            or any(type(u) is not int or u <= 0 for u in ids) or len(set(ids)) != len(ids)):
        return
    hand.pending_display = hand.room, names, (ask[2], len(ids), tuple(sorted(ids)))


def consume_display(hand):
    """The ordinary and compact layouts are one publication."""
    if hand.mode == ROOM:
        hand.pressed_display = getattr(hand.room, "names", None)
        hand.pending_display = None


def compact_display(worker, panel, name, *, active=False):
    """A read-only list can be compact at publication or after a refresh.

    Only use after checking the full display source and the single
    active on-screen control again, including during mouse capture.
    """
    selected = panel.try_get("m_SelectedList")
    return (name == "m_CloseButton"
            and worker.try_get("currentViewType") == VIEWS.index("RunList" if active else "CardUpdate")
            and worker.try_get("currentActType") == 0
            and worker.try_get("inputting") is True and not worker.try_get("duelOver")
            and panel.try_get("m_Cancable") is True and panel.try_get("m_UseDecideButton") is False
            and panel.try_get("m_IsWaitInput") is False and panel.try_get("m_Open") is False
            and (not selected or selected.try_get("_size") == 0)
            and not panel.try_get("m_Closing") and not panel.try_get("m_Opening"))


def list_control(actor, worker, panel, button, hud=None):
    """Return (present, waiting) for the same Close control as the prompt.

    The reader recognizes two layouts. The live RunList view can still
    have a usable Cancel button with both m_Open and m_IsWaitInput clear.
    A stale currentListData alone never proves an active prompt.
    """
    display = getattr(actor, "confirm_display", None)
    choosing = getattr(actor, "confirm_selection", None)
    name = (choosing[0] if isinstance(choosing,tuple)
            else display[0] if isinstance(display, tuple) else "m_CloseButton")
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
    if isinstance(choosing,tuple):
        if (isinstance(display,tuple) or name not in ("m_DecideButton","m_DecisionButton")
                or choosing[1] != (address(panel),address(data)) or not address(data)
                or not panel.try_get("m_UseDecideButton", False)):
            return False,False
        selected = panel.try_get("m_SelectedList")
        size = selected.try_get("_size") if selected else None
        if (type(size) is not int or not size or size != len(choosing[2])
                or tuple(selected.as_list(size)) != choosing[2]):
            return False,False
        return visible,bool(visible and (panel.try_get("m_IsWaitInput") or panel.try_get("m_Open")
                                       or ASKING.get(worker.try_get("currentViewType",0)) == "RunList"
                                       or (getattr(reader,"room_picker",None) and
                                           reader.room_picker(worker,hud,panel,data) is True)))
    if isinstance(display, tuple):
        if not display[1] or display_source(panel, data) != display[1]:
            return False, False
        if not hud:
            return visible, False
        _, controls = list_buttons(reader, panel, hud)
        if len(controls) != 1 or controls[0][0] != name or address(controls[0][1]) != address(button):
            return visible, False
        if getattr(actor, "compact_display", False) is True:
            active = len(display) == 3 and display[2] is True
            waiting = compact_display(worker, panel, name, active=active)
            return waiting, waiting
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
    closed = conflict = False
    if panel is not None:
        # Hovering can take several frames. Read the current HUD again
        # at the actual button boundary, including when Unity reuses the
        # original Close button for another list.
        _, worker, hud, _ = actor._get_live_roots()
        listed = hud.try_get("cardSelectionList")
        deciding = isinstance(getattr(actor,"confirm_selection",None),tuple)
        compact = getattr(actor, "compact_display", False) is True
        if compact and address(listed) != address(panel):
            conflict = True
        elif deciding and not address(listed):
            conflict = True
        else:
            closed = address(listed) != address(panel)
        if not closed and not conflict:
            present, waiting = list_control(actor, worker, listed, button, hud)
            if compact:
                # Losing our proof (e.g. a transition back to RunList)
                # is different from seeing the same panel explicitly close.
                same = address(listed.try_get("m_CloseButton")) == target
                closed = same and (listed.try_get("m_Closing") is True
                                   or not actor.reader._component_is_active(button)
                                   and not actor.reader._btn_visible_on_screen(button)
                                   and not actor.reader._is_csl_visible(listed))
                conflict = not closed and (not present or not waiting)
            else:
                closed = bool(listed.try_get("m_Closing",False)) if deciding else not present
                conflict = deciding and not present and not closed
            busy |= bool(listed.try_get("m_Opening") or not waiting
                         or listed.try_get("m_InputBlockCounter", 0) or worker.try_get("inputBlockActivated")
                         or worker.try_get("screenEffectBlockForScreenInput"))
        if (deciding or compact) and getattr(ctx,"invalid_address",False) is True:
            closed,conflict = False,True
    return State(pointed,captured,busy,previous,closed,bool(manager.try_get("currentOnReleaseMouseType")),conflict)


def deliver(read, send, guard, advanced, report, *, panel=False, deciding=False, clock=time.monotonic, on_down=None):
    """An OS click does not mean Unity saw a press. Release on positive
    capture by this item. Never press again once its click was observed."""
    guard()
    before = read()
    if (not before.pointed or before.busy or before.closed or before.conflict
            or before.down or before.releasing or advanced()):
        raise Suspended()
    guard()
    started = clock()
    send(True)
    try:
        if on_down is not None:
            on_down()
        while True:
            guard()
            current = read()
            if current.closed or current.conflict or advanced():
                return False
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
        if not deciding and advanced():
            return "progressed"
        current = read()
        clicked = current.click is not None and current.click != before.click
        if current.conflict:
            return "unbound_click" if clicked else False
        if current.closed or clicked and (not panel or deciding):
            return "panel_changed" if current.closed else "clicked"
        # A clock packet can be queued alongside a release. It neither
        # confirms our selection nor authorizes a second mouse press.
        if deciding and advanced():
            return "unbound_click"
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


def press(actor, button, guard, advanced, report, panel=None, *, on_down=None):
    return deliver(lambda: state(actor, button, panel), left_button, guard, advanced, report,
                   on_down=on_down,
                   panel=panel is not None,deciding=isinstance(getattr(actor,"confirm_selection",None),tuple))


def press_display(hand, actor, panel, button, check):
    """Recheck an idle display at the mouse boundary and issue one press.

    Losing focus or losing the panel after mouse-down cannot authorize
    another click. Only an observed panel change confirms this delivery.
    """
    pending = getattr(hand, "pending_display", None)
    if pending is None or not callable(check):
        raise Suspended()
    pressed = False

    def guard():
        if not pressed:
            if hand.pending_display is not pending or hand.advanced():
                raise Suspended()
            check()
        actor.win.before_button()
        if not pressed and (hand.pending_display is not pending or hand.advanced()):
            raise Suspended()

    def consume():
        nonlocal pressed
        pressed = True
        consume_display(hand)

    status = press(actor, button, guard, hand.advanced, hand.say, panel, on_down=consume)
    if not pressed or status != "panel_changed":
        raise Suspended()
    return status


def confirm_selection(actor, button, hand, click):
    """Use a checked down/up pair for the current list's Decide button.
    The actuator's row, tick and control guard still runs at the press."""
    _, _, hud, _ = actor._get_live_roots()
    panel = hud.try_get("cardSelectionList")
    source = getattr(actor.reader, "list_source", None)
    if not panel or not address(panel) or not address(button) or not source or source[0] != address(panel):
        raise Suspended("selection changed before confirmation")
    found = [k for k in ("m_DecideButton","m_DecisionButton") if address(panel.try_get(k)) == address(button)]
    selected = panel.try_get("m_SelectedList")
    n = selected.try_get("_size") if selected else None
    if not found or type(n) is not int or not 0 < n <= actor.reader.list_size:
        raise Suspended("selection is not ready for confirmation")
    ticks = tuple(selected.as_list(n))
    if len(ticks) != n or any(type(i) is not int or i < 0 for i in ticks) or len(set(ticks)) != n:
        raise Suspended("invalid selection state")
    captured = False
    def submit():
        nonlocal captured
        # The first poll in deliver() is the last queue check before
        # mouse-down. A newly seen refresh must rebind the checked ticks.
        pressed = False
        def down():
            nonlocal pressed
            pressed = True

        def advanced():
            before = getattr(hand, "list_refreshed", False)
            if hand.advanced():
                return True
            return bool(not pressed and not before and getattr(hand,"pending_choices",None)
                        and getattr(hand,"list_refreshed",False))

        receipt = press(actor,button,actor.win.before_button,advanced,hand.say,panel,on_down=down)
        hand.unbound_click = receipt == "unbound_click"
        captured = receipt in ("progressed","panel_changed","clicked")
        hand.say("list confirmation",dict(control=found[0],count=n,captured=bool(captured),
                                           transition=receipt or "unconfirmed"))
    actor.confirm_selection = found[0],source,ticks
    actor.win.delivery = submit
    try:
        result = click()
        hand.confirmed_list_click = bool(result[0] and captured)
        if result[0] and not captured:
            # A panel change before the game acknowledged this button
            # cannot complete an action, even if Windows sent both edges.
            return False, "selection changed before the button captured input"
        return result
    finally:
        actor.win.delivery = None
        actor.confirm_selection = None
