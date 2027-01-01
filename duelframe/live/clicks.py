"""Execute a seat's choices using foreground mouse clicks and report client receipts.

The client asks for some things before it sends anything (the zone for a card of the hand, a
monster's position and zone), and answers some by itself: so each step goes by what is on the screen, until the message of the answer has gone out.
"""

import time
from collections import Counter
from functools import lru_cache
from types import SimpleNamespace
from ..cards import Cards, NAME_SEARCHES
from ..shadow import engine as d
from ..windows.notices import ACKNOWLEDGEMENTS
from .events import QUEUES, ROOM, RoomEnded, local_mode
from .focus import Focus, Suspended, active, now as active_time
from .press import (address, binary_control, binary_dialog, bind_display, compact_choices, compact_display, confirm_selection, consume_display,
                    display_source, list_buttons, list_control, pending_choices, press, press_display)
from .simulation import Simulation, mouse_operation
from . import materials

BITS = {
    n: k
    for k, n in enumerate(
        "Attack Look SummonSp Action Summon Reverse SetMonst Set Pendulum TurnAtk TurnDef Surrender Decide Draw".split()
    )
}
TURN = {BITS[k]: k for k in ("TurnAtk", "TurnDef")}
ATTACK_MASK = 1 << BITS["Attack"]


@lru_cache(maxsize=1)
def artwork_names():
    return Cards.load().md_artworks


def same_printing(printed, shown):
    if printed == shown:
        return True
    variants = artwork_names()
    return variants.get(printed, printed) == variants.get(shown, shown)


def idle_notice(ui, pid):
    """A single acknowledgement can block the opponent's turn without an input prompt."""
    if (ui.connected is not True or ui.pid != pid or not ui.in_duel or ui.duel_over
            or ui.error or ui.dialog_stack or ui.top_view != "DuelClient"):
        return None
    backdrop, buttons = [], []
    detail = {}
    for b in ui.buttons:
        if b.group == "DuelHUD":
            continue
        # The card inspector can show type and status icons, e.g.
        # IconStatueHandOpen. Only direct children in its icon group
        # may accompany the card area. None is an OK target.
        status = (b.go_path or "").removeprefix("StatueIcons/IconStatue")
        icon = status != b.go_path and status.isascii() and status.isalpha()
        if b.group == "ButtonGroup" and (b.go_path in (
                "Window/CardArea", "TypeGroup/IconType", "SpellTrapType/SpellTrapOutline",
                "IconActivatedGroup/IconActivated") or icon):
            if (b.go_path in detail or not b.btn_ptr or address(b.btn_ref) != b.btn_ptr
                    or b.btn_ptr in detail.values()):
                return None
            detail[b.go_path] = b.btn_ptr
            continue
        if b.group == "DuelDialogBase" and b.go_path == "DuelDialogBase(Clone)/FullScreen":
            backdrop.append(b.btn_ptr)
        elif b.group == "DuelOkDialog" and b.go_path == "ButtonGroup/Button":
            buttons.append(b)
        elif b.group != "DuelOkDialog" or b.go_path != "FieldViewButton/Button":
            return None
    if detail and ("Window/CardArea" not in detail
                   or any(b.group != "ButtonGroup" and b.btn_ptr in detail.values() for b in ui.buttons)):
        return None
    if (len(backdrop) == len(buttons) == 1 and backdrop[0] and buttons[0].btn_ptr
            and buttons[0].btn_ptr != backdrop[0] and address(buttons[0].btn_ref) == buttons[0].btn_ptr):
        return (backdrop[0], buttons[0].btn_ptr), buttons[0].btn_ref


def passive_notice(prompt):
    return prompt is None or (
        prompt.kind == "DIALOG" and prompt.dialog_type == "Ok"
        and prompt.raw_data.get("dialog_source") == "okDialog" and len(prompt.options) <= 1
        and all(o.action_type == "dialog" and o.index == 0 for o in prompt.options)
    )


def list_place(item):
    status = item.try_get("cardstatus")
    if status is None:
        return None
    def part(key):
        section = status.get(key)
        return bits >> section.try_any("offset", "_offset") & section.try_any("mask", "_mask")

    try:
        bits = status.get("bitVec").try_any("data", "_data") & 0xFFFFFFFF
        return tuple(part(k) for k in ("player", "position", "index"))
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        return None


def bind_list(prompt, panel):
    """Field lists can display two hand copies in the reverse of slot
    order. Use the button's own identity or card status. The reader
    otherwise reconstructs its UID from a sorted list of matching names.
    """
    if not prompt or prompt.kind != "SELECT_LIST" or not prompt.options:
        return
    for option in prompt.options:
        option.meta.pop("button_binding",None)
    if not panel or prompt.list_type == "BlindSelect":
        return
    group = panel.try_get("m_GroupedDataList")
    if not group:
        return
    items = group.as_list(len(prompt.options))
    if len(items) != len(prompt.options):
        return
    bindings = []
    for option, item in zip(prompt.options, items):
        if not item:
            continue
        field = item.try_get("dataSource",0)==1
        pos = list_place(item) if field else None
        uid = item.try_any("uniqueid","uniqueId","uid",default=0)
        uid = uid if type(uid) is int and uid>0 else 0
        link = item.try_get("listIndexForEngine",-1)
        link = link if type(link) is int and link>=0 else None
        if field:
            option.uid = uid
            option.meta["field_at"] = pos
        if uid or link is not None or pos is not None:
            # Never treat the reader's inferred UID as evidence that
            # this particular on-screen item still represents a copy.
            option.meta["button_binding"] = (uid,link,pos)
            bindings.append((option.index,option.meta.get("ui_idx"),uid,link,pos))
    if bindings:
        # Re-read by the actuator just before a click. Two menus with
        # the same names but different copies must not compare equal.
        prompt.signature += str(bindings)


def list_binding(prompt, panel, data):
    """Keep the displayed list, its choices and ticks together across a delay."""
    selected = panel and panel.try_get("m_SelectedList")
    ticks = ()
    if selected:
        count = selected.try_get("_size")
        if type(count) is not int or count < 0:
            raise Suspended("unreadable selection")
        ticks = tuple(selected.as_list(count))
        if len(ticks) != count or any(type(t) is not int for t in ticks):
            raise Suspended("incomplete selection")
    rows = tuple((o.index, o.meta.get("ui_idx"), o.meta.get("eng_idx"),
                  o.uid, o.cid, o.meta.get("field_at"), o.meta.get("button_binding")) for o in prompt.options)
    return address(panel), address(data), ticks, rows


class PendingClick:
    """Keep the original control binding until a click has actually succeeded."""

    def __init__(self, prompt, move, tries):
        self.kind, self.signature, self.tries = prompt.kind, prompt.signature, tries
        self.panel = getattr(prompt, "raw_data", {}).get("list_binding")
        self.confirmation = prompt.raw_data.get("confirmation") if "confirm_text" in move else None
        self.display = prompt.raw_data.get("display_source") if "display" in move else None
        self.indices = ()
        if self.panel and "indices" in move:
            rows = self.panel[3]
            self.indices = tuple(rows[i][1] for i in move["indices"])
            if any(type(i) is not int for i in self.indices):
                self.indices = ()

    def same(self, prompt, tries):
        if prompt.kind != self.kind:
            return False
        if self.confirmation is not None and self.confirmation != prompt.raw_data.get("confirmation"):
            return False
        if self.display is not None and self.display != getattr(prompt,"raw_data",{}).get("display_source"):
            return False
        if prompt.signature == self.signature:
            return True
        if not self.indices or tries <= self.tries:
            return False
        # A partially completed multi-selection can survive a focus
        # change. Allow exactly a prefix of this action's remaining ticks.
        next_panel = getattr(prompt, "raw_data", {}).get("list_binding")
        if not next_panel or next_panel[:2] != self.panel[:2] or next_panel[3:] != self.panel[3:]:
            return False
        old, new = self.panel[2], next_panel[2]
        missing = tuple(i for i in self.indices if i not in old)
        return len(new) > len(old) and new == old + missing[:len(new) - len(old)]


class CheckedInput:
    """Check cancellation at the actual input boundary, including
    multi-click actions and draws. A started down/up pair stays atomic."""

    def __init__(self, controller, check, focus=None, advanced=None):
        self.controller, self.check = controller, check
        self.advanced = advanced
        self.focus, self.destination = focus, None
        self.delivery = None

    def __getattr__(self, name):
        return getattr(self.controller, name)

    def ready(self):
        self.check()
        if self.focus is not None:
            self.focus.require()

    def require_foreground(self, hwnd=None, *, pointer=False):
        self.ready()
        self.controller.require_foreground(hwnd, pointer=pointer)

    def move_to(self, wx, wy):
        self.ready()
        self.destination = (int(wx), int(wy))
        return self.controller.move_to(wx, wy)

    def idle_move(self, hwnd, rect, expected, point):
        """A manual move always wins over an idle step, including during a read."""
        self.require_foreground(hwnd, pointer=True)
        if self.controller.get_client_geometry(hwnd) != rect or not self.controller.covers_point(hwnd, point):
            return False
        position, stamp, _, pressed = self.controller.pointer_sample()
        if pressed or (position, stamp) != expected:
            return False
        self.destination = None
        self.controller.move_to(*point)
        return True

    def before_button(self):
        self.ready()
        if self.focus is not None and self.destination is not None and self.focus.cursor() != self.destination:
            # A physical nudge is not a stop command. Restore the checked
            # position, then let the caller revalidate the same live control.
            self.controller.move_to(*self.destination)
            self.ready()
            if self.focus.cursor() != self.destination:
                raise Suspended()
        # List-close and rematch buttons hold a raw press until the UI
        # acknowledges it. An overlay can cover them without taking focus.
        if self.delivery is not None:
            self.controller.require_foreground(pointer=True)

    def left_click(self, *args, **kwargs):
        self.before_button()
        if self.delivery is not None:
            if verify := kwargs.get("check"):
                verify()
                self.before_button()
            return self.delivery()
        if self.advanced and (verify := kwargs.get("check")):
            def before_press():
                verify()
                self.ready()
                if self.advanced():
                    raise Suspended("the response or the active prompt changed")
            kwargs["check"] = before_press
        return self.controller.left_click(*args, **kwargs)

    def right_click(self, *args, **kwargs):
        self.before_button()
        return self.controller.right_click(*args, **kwargs)

    def ensure_foreground(self, *args, **kwargs):
        self.ready()
        if self.focus is not None:
            if not args or args[0] != self.focus.hwnd:
                raise Suspended()
            return True
        return self.controller.ensure_foreground(*args, **kwargs)

    def wheel(self, wx, wy, delta, steps=1, step_delay=0.04, *, check=None):
        for i in range(max(1, int(steps))):
            if i:
                time.sleep(step_delay)
            self.ready()
            if check:
                self.controller.wheel(wx, wy, delta, steps=1, check=check)
            else:
                self.controller.wheel(wx, wy, delta, steps=1)


class Clicks:
    simulation = None
    pending_choices = None
    pending_dialog = False
    list_refreshed = False
    idle_box = None
    issued_notice = None
    blind_source = None
    notice_number = 0
    latest_notice = None

    def __init__(self, net, say, patience=40.0, mode=ROOM, simulate=False):
        from ..windows.actuator import MasterDuelActuator
        from ..windows.reader import MasterDuelReader

        self.net, self.say, self.patience = net, say, patience
        self.mode = mode
        self.engine = False
        class Reader(MasterDuelReader):
            def room_picker(self, worker, hud, panel, data):
                return compact_choices(hand,self,worker,hud,panel,data,same_printing)

            def _is_csl_visible(self, panel):
                if not hand.pending_choices or not address(panel):
                    return super()._is_csl_visible(panel)
                dc = self._ctx.get_class("YgomGame.Duel.DuelClient").try_get("instance")
                worker = dc and dc.try_get("effectWorker")
                if hand.list_refreshed or (worker and worker.try_get("currentViewType") == d.VIEWS.index("CardUpdate")):
                    instance = self._ctx.get_class("YgomGame.Duel.Engine").try_get("s_instance")
                    work, _ = self._get_engine_work(instance)
                    return self.room_picker(worker, dc and dc.try_get("duelHUD"), panel,
                                            work and work.try_get("currentListData"))
                return super()._is_csl_visible(panel)

            def _build_prompt(self, *args, **kwargs):
                if hand.pending_choices and (hand.list_refreshed or
                        kwargs["w"].try_get("currentViewType") == d.VIEWS.index("CardUpdate")):
                    hud, work = kwargs["hud"], kwargs["work"]
                    if (kwargs["my_team"] != hand.room.me or not self.room_picker(
                            kwargs["w"], hud, hud and hud.try_get("cardSelectionList"),
                            work and work.try_get("currentListData"))):
                        return None
                    hand.list_refreshed = True
                if hand.target_act is not None:
                    hand.field_targets(kwargs["snap"], kwargs["all_cards"])
                return super()._build_prompt(*args, **kwargs)

            def _build_list_prompt(self, snap, act, act_name, csl, lst_data, my_team, all_cards):
                p = super()._build_list_prompt(snap, act, act_name, csl, lst_data, my_team, all_cards)
                self.list_source = address(csl), address(lst_data)
                self.list_size = len(p.options) if p else 0
                bind_list(p, csl)
                if p.list_type != "BlindSelect" and (source := display_source(csl, lst_data)):
                    p.raw_data["display_source"] = source
                    p.signature += str(source)
                if hand.simulation or getattr(hand, "checking_list", False):
                    seats = tuple((o.pos_id,o.meta.get("is_mine")) for o in p.options)
                    p.raw_data["list_binding"] = list_binding(p, csl, lst_data) + (p.signature,seats)
                    p.signature += str(p.raw_data["list_binding"])
                return p

        self.target_act = None
        self.reader = Reader()
        connected, why = self.reader.ensure_connected()
        if not connected:
            self.reader.close()
            raise ConnectionError(why)
        hand = self

        class Actuator(MasterDuelActuator):
            def _click_button(self, hwnd, btn, label, *args, **kwargs):
                # One selection can open a pile, choose several cards and
                # then confirm. Check again before each of these buttons.
                hand.ours()
                if hand.responding and hand.advanced():
                    return False, "the client has already advanced"
                if label in ACKNOWLEDGEMENTS.values():
                    original = kwargs.get("check")
                    if not callable(original):
                        raise Suspended("unbound acknowledgement")
                    def still_pending():
                        original()
                        hand.notice_guard()
                    kwargs["check"] = still_pending
                if hand.responding and label == "ListDecide" and getattr(hand,"checking_list",False):
                    if not callable(kwargs.get("check")):
                        raise Suspended("unbound list confirmation")
                    click = super()._click_button
                    return confirm_selection(self,btn,hand,lambda:click(hwnd,btn,label,*args,**kwargs))
                if label not in ("ListClose", "TimingListClose", "ListDisplay"):
                    return super()._click_button(hwnd, btn, label, *args, **kwargs)
                _, worker, hud, _ = self._get_live_roots()
                panel = hud.try_get("cardSelectionList")
                present, waiting = list_control(self, worker, panel, btn, hud)
                fields = dict(view=worker.try_get("currentViewType", 0), present=present, waiting=waiting,
                              open=bool(panel and panel.try_get("m_Open")),
                              waiting_flag=bool(panel and panel.try_get("m_IsWaitInput")),
                              closing=bool(panel and panel.try_get("m_Closing")))
                if fields != getattr(self, "previous_control", None):
                    hand.say("list control", fields)
                    self.previous_control = fields
                if not present or not waiting:
                    return False, "selection list has no active close control"
                # Hold the same Close button until the game's selector
                # acknowledges the down event. Hover is insufficient.
                def advanced():
                    return hand.responding and hand.advanced()

                if label == "ListDisplay" and getattr(self, "compact_display", False) is True:
                    self.win.delivery = lambda: press_display(hand, self, panel, btn, kwargs.get("check"))
                else:
                    def submitted():
                        if label == "ListDisplay":
                            consume_display(hand)
                    self.win.delivery = lambda: press(self, btn, self.win.before_button, advanced, hand.say, panel,
                                                      on_down=submitted)
                try:
                    return super()._click_button(hwnd, btn, label, *args, **kwargs)
                finally:
                    self.win.delivery = None

        self.responding = False
        self.a = Actuator(self.reader)
        if simulate:
            self.simulation = Simulation()
            self.a.card_offset = self.simulation.offset
            self.say("simulation enabled")
        self.focus = Focus(self.a.win, self.reader._pid, self.net.check, say)
        self.a.win = CheckedInput(self.a.win, self.net.check, self.focus, self.changed_before_press)
        (
            self.tended,
            self.moved,
            self.toggled,
            self.room,
            self.counts,
            self.zone,
            self.rows,
            self.told_of,
            self.looked,
            self.box,
        ) = 0.0, 0.0, False, None, Counter(), None, [], None, 0.0, None

    # What has to be done all the time --------------------------------------------------------------------------------------
    def in_room(self):
        ctx = self.a._ctx()
        ctx.begin_snapshot()
        return local_mode(ctx, self.mode)

    def ours(self):
        self.net.check()
        if not self.in_room():
            raise PermissionError("the current duel does not match the selected mode")

    def tend(self):
        """Handle draws and ask the client to show every response window."""
        self.net.check()
        sim = self.simulation
        if self.room is None or not active(self):
            if sim and sim.path:
                sim.yield_pointer()
            return
        if sim and self.responding:
            return  # an overlay is requesting another choice during a click
        try:
            if time.monotonic() - self.tended < 0.35:
                if sim and sim.path and not sim.busy and sim.clock() >= sim.next_motion:
                    self.idle_step(sim, sim.origin[0])
                return
            self.tended = time.monotonic()
            if not self.in_room():
                return
            _, worker, _, _ = self.a._get_live_roots()
            hwnd = self.a.win.find_window(self.reader._pid)
            if not self.toggled:
                r = self.a.set_chain_mode("on")
                self.toggled = r.ok
                if r.ok:
                    self.say("each chance to respond is shown", r.message, r.steps)
            if not self.engine and self.a._draw_wait_phase() in (1, 6):
                steps = []
                ok, message = self.a._exec_draw(hwnd, steps)
                self.counts["drawn" if ok else "draw pending"] += 1
                self.say("draw", ok, message, steps)
                if sim:
                    sim.reschedule()
                    return
            if time.monotonic() - self.looked > 1.0:
                self.looked = time.monotonic()
                prompt = self.prompt()
                if self.agree(prompt):
                    self.idle_box = None
                    return
                if prompt is None and self.close_display(hwnd):
                    return
                if self.acknowledge_idle(hwnd, prompt):
                    return
            required = (self.mode in QUEUES.values()
                and (worker.try_get("noOperationTimer", 0.0) > 20 or self.engine and time.monotonic() - self.moved >= 15)
                and time.monotonic() - self.moved > 2)
            if sim:
                if not sim.busy and (required or sim.clock() >= sim.next_motion):
                    self.idle_step(sim, hwnd, required)
                return
            if required and self.a.win.input_available():
                self.moved = time.monotonic()
                x, y, w, h = self.a.win.get_client_geometry(hwnd)
                self.a.win.ensure_foreground(hwnd)
                path = [(x + int(w * f), y + int(h * 0.30)) for f in (0.90, 0.92, 0.90)]
                for point in path:
                    self.ours()
                    self.a.win.move_to(*point)
                    time.sleep(0.05)
                self.counts["moved"] += 1
                self.say("pointer moved", self.counts["moved"])
        except Suspended:
            if sim:
                sim.yield_pointer()
            return
        except RoomEnded:
            raise
        except Exception as error:
            if repr(error) != self.told_of:
                self.told_of = repr(error)
                self.say("tending the client", repr(error)[:300])

    def idle_step(self, sim, hwnd, required=False):
        if sim.step(self, hwnd, required=required):
            self.moved = time.monotonic()
            self.counts["moved"] += 1
            self.say("pointer moved", self.counts["moved"])

    def notice_guard(self):
        """A decision or a new packet during hover invalidates the press."""
        self.ours()
        if self.responding or self.advanced():
            self.idle_box = self.box = None
            raise Suspended()

    @staticmethod
    def notice_text(p):
        # A controller may pool its buttons. Keep only the caller's
        # visible question in memory, never in a diagnostic event.
        if p is not None:
            text = " ".join(str(p.raw_data.get("ui_msg", p.summary) or "").split())
            if text:
                return p.raw_data.get("text_id"), text

    def notice_delivery(self, source, identity, sent, prompt=None):
        # The reader and the HUD can see the same button on successive
        # frames. One successful press owns both views until dismissal.
        if sent:
            self.issued_notice = source, identity[0], self.notice_number, self.notice_text(prompt)
            self.counts["boxes clicked away"] += 1
        self.say("notice issued" if sent else "notice pending", dict(source=source))

    def notice_closed(self):
        source = self.issued_notice[0]
        self.issued_notice = self.idle_box = self.box = None
        self.say("notice closed", dict(source=source))

    def retire_notice(self):
        if self.issued_notice is None:
            return
        from ..windows.il2cpp import OwnedRef
        source, address, _, _ = self.issued_notice
        panel = self.a._get_live_roots()[1].try_get(source, object())
        if panel is None or isinstance(panel,OwnedRef) and (panel.a != address or panel.try_get("isShowing") is False):
            self.notice_closed()

    def already_issued(self, source, identity, prompt):
        if self.issued_notice is None:
            return False
        old_source, address, number, previous = self.issued_notice
        if old_source != source or address != identity[0]:
            return True  # wait until the previous panel is confirmed gone
        current = self.notice_text(prompt)
        if current and not previous:
            # The HUD became a typed prompt. This alone is not a new box.
            self.issued_notice = old_source, address, number, current
        if not previous or not current or previous[1] == current[1]:
            return True
        changed_id = all(type(n) is int and n > 0 for n in (previous[0],current[0])) and previous[0] != current[0]
        if not changed_id and not (number < self.notice_number and self.latest_notice == source):
            return True
        self.notice_closed()
        return False

    def close_display(self, hwnd, *, active_source=None):
        """Close a zero-pick display in its observed view. A live list
        additionally requires the full source of its confirmed prompt."""
        pending = getattr(self, "pending_display", None)
        active = active_source is not None
        if (not pending or self.mode != ROOM or self.responding != active or self.rows or not hwnd
                or not self.a.win.input_available() or self.advanced()):
            return False
        room, names, expected = pending

        def current():
            self.ours()
            ui = self.a.read_ui()
            if (not ui.connected or ui.pid != self.reader._pid or ui.error or not ui.in_duel
                    or ui.duel_over or ui.dialog_stack or ui.top_view != "DuelClient" or self.responding != active or self.rows
                    or self.pending_display is not pending or self.room is not room or room.names is not names
                    or names.get("selMin") != 0 or names.get("selMax") != 0
                    or (names.get("listType"), names.get("itemMax"), tuple(sorted(names.get("itemUids") or ()))) != expected
                    or self.advanced()):
                return None
            _, worker, hud, _ = self.a._get_live_roots()
            panel = hud.try_get("cardSelectionList")
            if not panel or not compact_display(worker,panel,"m_CloseButton",active=active):
                return None
            engine = self.a._ctx().get_class("YgomGame.Duel.Engine").try_get("s_instance")
            work, _ = self.reader._get_engine_work(engine)
            source = display_source(panel,work and work.try_get("currentListData"))
            if (not source or source[2:] != expected
                    or active and (source != active_source or self.reader.list_source != source[:2])):
                return None
            _, controls = list_buttons(self.reader,panel,hud)
            if len(controls) == 1 and controls[0][0] == "m_CloseButton":
                return source, controls[0][1]

        active_display = current()
        if not active_display:
            return False
        source,button = active_display
        key = source,address(button)
        if not key[1]:
            return False

        def verify():
            fresh = current()
            if not fresh or (fresh[0],address(fresh[1])) != key:
                raise Suspended()

        with mouse_operation(self):
            original = getattr(self.reader, "list_source", None)
            self.reader.list_source = source[:2]
            self.a.confirm_display = ("m_CloseButton",source,True) if active else ("m_CloseButton",source)
            self.a.compact_display = True
            try:
                ok,_ = self.a._click_button(hwnd,button,"ListDisplay",[],check=verify,strict_hover=True)
            finally:
                self.a.confirm_display = None
                self.a.compact_display = False
                self.reader.list_source = original
        if ok:
            consume_display(self)
            self.counts["displays"] += 1
            self.say("display closed", *expected[:2])
        return ok

    def acknowledge_idle(self, hwnd, prompt):
        """Confirm only an active OK overlay. No engine decision or response is created."""
        if self.responding or getattr(self.net, "items", ()) or not passive_notice(prompt):
            self.idle_box = None
            return False
        pid = self.reader._pid
        def observe():
            live = idle_notice(self.a.read_ui(), pid)
            if not live:
                return None
            key, button = live
            worker = self.a._get_live_roots()[1]
            control = self.reader.notice_button(worker, "okDialog", standalone=button)
            if control and control[1].a == key[1]:
                return (control[0].a,*key), button
        observed = observe()
        if not observed:
            self.idle_box = None
            return False
        key, button = observed
        identity = key[0],key[2]
        if self.already_issued("okDialog",identity,prompt):
            return True
        if self.idle_box != key:
            self.idle_box = key
            return True

        def current():
            live = observe()
            if (not live or live[0] != key or self.responding
                    or not passive_notice(self.prompt())):
                self.idle_box = None
                raise Suspended()
            self.notice_guard()

        with mouse_operation(self):
            current()
            ok, _ = self.a._click_button(hwnd, button, "DuelOkDialog", [], check=current)
        self.notice_delivery("okDialog",identity,ok,prompt)
        return True

    def agree(self, p):
        """A box that only tells something ("There is no applicable card for the effect.") and stays until it is clicked away: true if it was there."""
        source = ACKNOWLEDGEMENTS
        self.retire_notice()
        if (p is None or p.kind != "DIALOG" or p.dialog_type not in source or len(p.options) != 1
                or p.raw_data.get("dialog_source") != source[p.dialog_type]
                or not p.raw_data.get("notice_identity") or p.options[0].action_type != "dialog"
                or p.options[0].index != 0):
            self.box = None
            return False
        key = p.signature, p.summary, p.raw_data["notice_identity"]
        panel = source[p.dialog_type]
        if self.already_issued(panel,key[2],p):
            return True
        if self.box is None or self.box[0] != key:
            self.box = key, time.monotonic()  # most of them go by themselves
        elif time.monotonic() - self.box[1] > 1.2:
            self.notice_guard()
            def same(snap):
                now = snap.prompt
                if (not now or now.kind != "DIALOG" or now.dialog_type != p.dialog_type
                        or now.raw_data.get("dialog_source") != source[p.dialog_type]
                        or len(now.options) != 1 or now.options[0].action_type != "dialog" or now.options[0].index != 0
                        or (now.signature,now.summary,now.raw_data.get("notice_identity")) != key):
                    return "notice changed"
                return ""
            with mouse_operation(self):
                r = self.a.execute(index=0, wait_next=False, expect_signature=p.signature, sequence_check=same)
            self.notice_delivery(panel,key[2],r.ok,p)
            self.box = None
        return True

    def hold(self, ready, seconds, *, tend=None):
        """Waits for something while it tends the client: what ready() returns, None if it takes longer."""
        end = time.monotonic() + seconds
        while (got := ready()) is None and time.monotonic() < end:
            (tend or self.tend)()
            time.sleep(0.004)
        return got

    # What the client has sent ----------------------------------------------------------------------------------------------
    def notice(self, view, kind):
        if view == "RunDialog" and kind in (0,1):
            self.notice_number += 1
            self.latest_notice = ("okDialog","infoDialog")[kind]
        self.counts["notices"] += 1  # its answer goes with the next message of the server's: Live.next()

    def next_input(self):
        """Keep a refresh queued for the table while a list or binary
        dialog is accepting input. A second prompt is always a boundary.
        """
        from .packets import CLOCK, EFFECT, chain
        self.net.pump()
        for i,event in enumerate(self.net.items):
            if not (self.pending_choices or self.pending_dialog) or event[0] != "packet":
                return i
            data = event[1]
            commands,end = chain(data,0,len(data))
            if (end != len(data) or not commands or not any(t == EFFECT for _,t,_,_ in commands)
                    or any(t != CLOCK and (t != EFFECT or row != (d.VIEWS.index("CardUpdate"),0,0,0))
                           for _,t,row,_ in commands)):
                return i
            if self.pending_choices:
                self.list_refreshed = True
        return None

    def changed_before_press(self):
        """A refresh first observed during hover requires another read
        of the same publication before any mouse-down."""
        if not self.responding:
            return False
        if not self.pending_choices:
            return (self.pending_dialog or self.target_act in (3,8,9)) and self.advanced()
        before = self.list_refreshed
        return self.advanced() or before != self.list_refreshed

    def answer(self):
        """The client's message since the server's last one: (command, value); () if the server has gone on already, None so far."""
        i = self.next_input()
        if i is None:
            return None
        item = self.net.items[i]
        if item[0] != "answer":
            return ()
        del self.net.items[i]
        return item[1:]

    def advanced(self):
        """Check for a receipt or the next event without consuming it."""
        return self.next_input() is not None

    def blind_reply(self, count, bounds=(1,1), *, tend=None):
        """A blind list may have been answered by the client itself.
        Wait for a real single selection or its actionable panel. Reading
        an ordinal needs no list identities or hidden card information.
        """
        from .packets import LIST
        from ..shadow.client import OutOfSync
        from ..windows.blind import ready

        self.blind_source = None
        began = active_time(self)
        while not self.advanced():
            if not active(self):
                self.net.pump(0.05)
                continue
            (tend or self.tend)()
            if self.net.shown:
                p = self.prompt()
                if ready(self.a,p,count,bounds) and not self.advanced():
                    self.blind_source = p.raw_data["blind_source"]
                    return None
            if active_time(self) - began > self.patience:
                raise TimeoutError("no blind selection receipt or active list")
            self.net.pump(0.025)
        entry = self.net.items[0]
        if (bounds != (1,1) or len(entry) != 3 or entry[:2] != ("answer",LIST) or not isinstance(entry[2],dict)
                or entry[2].keys() != {"multi","res"} or entry[2]["multi"] is not False
                or type(entry[2]["res"]) is not int or not 0 <= entry[2]["res"] < count):
            raise OutOfSync("no matching receipt for the blind selection")
        self.counts["automatic blind"] += 1
        self.counts["answered"] += 1
        self.say("client already answered blind list", dict(count=count, index=entry[2]["res"]))
        return self.net.items.popleft()[1:]

    def blind_control(self,p,ask,row):
        """Revalidate the original ordinal group after inference and delays."""
        from ..windows.blind import BLIND, ready
        if (not p or p.kind != "SELECT_LIST" or p.list_type != "BlindSelect"
                or tuple(ask) != ("RunList",self.room.me,BLIND,0)):
            return None
        source = p.raw_data.get("blind_source")
        args = row["args"]
        if (not source or self.blind_source != source
                or not ready(self.a,p,len(p.options),(p.min_select,p.max_select))
                or self.advanced()):
            return None
        if row["api"] == "pass":
            return 0 if not args and not p.min_select else None
        if (row["api"] != "blind" or len(args) != 1 or type(args[0]) is not int
                or not 0 <= args[0] < len(p.options)):
            return None
        return next((o.index for o in p.options if o.meta["eng_idx"] == args[0]), None)

    def automatic(self, *, tend=None):
        """The first timing packet arrives during the opening animation,
        before the HUD can be switched to ON. Wait for the client's
        receipt or an interactive prompt before asking for a decision.
        """
        from .packets import RESULT

        if self.counts["clicked"]:
            return None
        began = active_time(self)
        while not self.advanced():
            if not active(self):
                self.net.pump(0.05)
                continue
            (tend or self.tend)()
            if self.net.shown and (p := self.prompt()) and p.kind in ("CHECK_TIMING", "DIALOG"):
                if any(x.action_type == "dialog" for x in p.options) and not self.advanced():
                    return None
            if active_time(self) - began > self.patience:
                raise TimeoutError("no opening timing receipt or prompt")
            self.net.pump(0.025)
        if self.net.items[0][:2] == ("answer", RESULT):
            body = self.net.items[0][2]
            if body in ([0], [1]):
                self.counts["automatic timing"] += 1
                self.say("client already answered timing", body[0])
                return body[0]
        return None

    # A question ------------------------------------------------------------------------------------------------------------
    def prompt(self):
        s = self.reader.read_snapshot()
        if getattr(self, "last_input_state", None) is not None:
            state = {} if s.needs_action else self.input_state(s)
            if (s.needs_action and getattr(self,"target_act",None) in (3,8,9)
                    and s.prompt and s.prompt.kind in ("BATTLE","SELECT_TARGET") and self.mode in QUEUES.values()):
                # A partially populated prompt can omit the chosen
                # monster. Record the same checks as for an empty prompt.
                snapshot = self.input_state(s)
                if any(not row["ready"] or not row["offered"] or not row["in_menu"]
                       for row in snapshot.get("field", ())):
                    state = snapshot
            if state and state != self.last_input_state:
                self.say("input state", state)
            self.last_input_state = state
        return s.prompt if s.needs_action else None

    def input_state(self, snap):
        """Explain why the desktop has no prompt, without recording
        handles, error text, hidden cards or any internal identifiers."""
        state = dict(connected=snap.connected, duel=snap.in_duel, over=snap.duel_over,
                     inputting=snap.inputting, available=snap.input_available,
                     act=snap.current_act_type, view=snap.current_view, read_failure=snap.read_failure)
        if (self.mode not in QUEUES.values() or self.room is None
                or self.target_act not in (3, 8, 9) or not snap.in_duel or snap.duel_over):
            return state
        state["seat_matches"] = self.room.me == snap.my_team
        targets = state["field"] = []
        for p, z, name, command in self.field_rows():
            uid = self.room.at(p, z, 0)
            card = snap.boards[int(p != self.room.me)].mzone.get(z)
            targets.append(dict(mine=p == self.room.me, zone=z, present=bool(card), public=bool(card and card.face_up),
                                same=bool(uid and card and card.uid == uid), index_zero=bool(card and not card.index),
                                named=bool(card and card.cid), same_name=bool(card and card.cid == name),
                                from_root=bool(card and card.rendered_target),
                                rendered=any(row[:3] == (p,z,uid) for row in getattr(snap,"field_roots",())),
                                packet=bool(self.room.DuelComGetCommandMask(p,z,0) & (1 << BITS[command])),
                                native=bool(card and card.command_mask & (1 << BITS[command])),
                                offered=bool(card and command in card.commands),
                                in_menu=bool(snap.prompt and any(
                                    item.uid == uid and item.pos_id == z and not item.slot_index
                                    and item.meta.get("is_mine") == (p == self.room.me)
                                    and item.action_type == ("target" if command == "Decide" else "attack")
                                    for item in snap.prompt.options)),
                                ready=self.field_matches(snap, p, z, uid, name)))
        return state

    def confirm_battle(self, said):
        """Require the next public BattleAttack declaration, even when
        the client advanced without a separately captured mouse receipt."""
        prior, self.attacking, self.verified_targets = self.attacking, None, None
        self.verified_values = {}
        if not prior or not said.get("armed"):
            return
        turn, player, zone, uid, targets = prior
        facts, board = said["facts"], said["frame"]["board"]
        if (facts.get("ask",[])[:2] != ["WaitInput",8]
                or facts.get("log") != [["BattleAttack",player | zone<<8,1-player,-1,0]]
                or board["turn"] != turn or board["turn_player"] != player or board["phase"] != 3
                or board["my_player"] != player or self.room.at(player,zone,0) != uid
                or len(set(targets.values())) != len(targets)):
            return
        self.verified_targets = prior
        # A missing command row has no display stats of its own. Keep
        # only the values explicitly shown for this request's monster.
        for slot, target in targets.items():
            if not target or self.room.at(1-player,slot,0) != target:
                continue
            visible = [r for r in board.get("cards",())
                       if (r.get("player"),r.get("locate"),r.get("index")) == (1-player,slot,0)]
            if len(visible) != 1:
                continue
            r = visible[0]
            if (r.get("face_up") is True and r.get("card_id") == self.room.card(target)
                    and type(r.get("turned")) is bool
                    and type(r.get("atk")) is int and type(r.get("def")) is int):
                self.verified_values[target] = r["turned"],r["atk"],r["def"]

    def do(self, ask, rows, plan, want):
        """Clicks until the client has sent its answer to the question. What it has sent: (command, value), None if nothing has gone out."""
        bind_display(self, ask, rows, plan, want)
        self.delivered_row = None
        self.delivered_zone = None
        self.placement_uid = None
        self.checking_list = bool(ask[0] == "RunList" and 6 <= ask[2] <= 138
                                  and plan and plan[-1].get("api") in ("list","multi","blind"))
        self.checking_trigger = bool(ask[0] == "RunList" and ask[2] == 39 and len(plan) == 1
                                     and plan[0].get("api") == "list" and plan[0].get("candidate_slot")
                                     and plan[0]["candidate_slot"][1] < 7 and len(rows) == 2)
        self.target_act = ask[1] if ask[0] == "WaitInput" and ask[1] in (3, 8, 9) else None
        self.battle_targets, self.verified_targets = getattr(self,"verified_targets",None), None
        self.battle_values, self.verified_values = getattr(self,"verified_values",{}), {}
        self.attacking = planned = None
        if (self.target_act == 3 and self.mode == ROOM and self.room is not None and plan and len(plan) == 1
                and plan[0].get("api") == "command" and len(plan[0].get("args", ())) == 4):
            player, zone, index, operation = plan[0]["args"]
            mask = plan[0].get("attack_targets")
            if (player == self.room.me and 0 <= zone < 7 and not index and operation == BITS["Attack"]
                    and type(mask) is int and mask > 0 and self.room.DuelGetAttackTargetMask(player,zone) == mask):
                uid = self.room.at(player,zone,0)
                targets = {z:self.room.at(1-player,z,0) for z in range(7) if mask & (1<<z)}
                if uid and self.room.card(uid) == plan[0].get("card_id") and targets and all(targets.values()):
                    planned = self.room.DuelGetTurnNum(), player, zone, uid, targets
        self.last_input_state = {}
        self.list_refreshed = False
        self.pending_choices = pending_choices(self, ask, plan, want)
        self.pending_dialog = binary_dialog(self, ask, rows, plan, want)
        try:
            with mouse_operation(self):
                got = self._drive(ask, rows, plan, want)
                if planned and (got == () or got and got == want):
                    self.attacking = planned
                return got
        finally:
            self.last_input_state = None
            self.pending_choices = None
            self.pending_dialog = False
            self.list_refreshed = False
            self.target_act = None
            self.battle_targets = None
            self.battle_values = {}
            self.checking_trigger = False
            self.checking_list = False

    def confirmed_trigger(self, prompt, move, row):
        """A guarded ListDecide must still name the same public instance."""
        if (not self.confirmed_list_click or prompt.kind != "SELECT_LIST" or prompt.list_type != "Selectable"
                or prompt.min_select != 1 or prompt.max_select != 1 or len(prompt.options) != 1
                or not prompt.raw_data.get("list_binding") or move != {"indices":[0]} or row["args"] != [0]):
            return False
        option = prompt.options[0]
        slot = tuple(row["candidate_slot"])
        uid = self.room.at(*slot)
        return bool(uid and slot == (self.room.me,option.pos_id,0) and option.index == 0
                    and option.meta.get("is_mine") is True and option.meta.get("field_at") in (None,slot)
                    and option.meta.get("eng_idx") in (None,-1,0)
                    and option.uid == uid and (self.room.names or {}).get("itemUids") == [uid]
                    and self.room.card(uid) == option.cid == row.get("card_id"))

    def field_rows(self):
        """Only the current battle command or target menu authorizes a field button."""
        attack = self.target_act == 3
        command = "Attack" if attack else "Decide"
        for row in self.rows:
            if row.get("api") != ("command" if attack else "target") or len(row.get("args", ())) != 4:
                continue
            player, zone, index, op = row["args"]
            if (player not in (0, 1) or not 0 <= zone < 7 or index or op != BITS[command]
                    or attack and player != self.room.me):
                continue
            yield player, zone, row.get("card_id"), command

    def field_targets(self, snap, cards):
        """A replayed attack can target a newly arrived monster before
        the HUD updates its per-card command flags. Use the current
        room menu only if the live occupant matches the exact slot,
        UID and visible name. This runs again at the click boundary.
        """
        if (self.mode not in QUEUES.values() or self.room is None or self.target_act not in (3, 8, 9)
                or snap.current_act_type != self.target_act or snap.my_team != self.room.me or snap.duel_over):
            return
        for player, zone, name, command in self.field_rows():
            uid = self.room.at(player, zone, 0)
            seat = int(player != self.room.me)
            card = cards.get(uid)
            occupant = snap.boards[seat].mzone.get(zone)
            if self.mode == ROOM and self.target_act == 9 and occupant and card and occupant is not card:
                # The command menu enumerates by UID; the board groups by
                # slot. Keep their shared identity only if the two records
                # and the live field agree. Never merge by name alone.
                printed = self.lockon_root(snap,player,zone,uid,name)
                if (not printed or any((c.uid,c.controller,c.pos_id,c.index,c.cid,c.face_up)
                        != (uid,seat,zone,0,printed,True) for c in (occupant,card))
                        or any(k != uid and (c.uid == uid or (c.controller,c.pos_id,c.index) == (seat,zone,0))
                               for k,c in cards.items())
                        or any(c.uid == uid and c is not occupant
                               for b in snap.boards for c in b.mzone.values())):
                    # The UID record can carry its own stale Decide flag.
                    # Do not let it bypass validation in this snapshot.
                    card.commands = [cmd for cmd in card.commands if cmd != "Decide"]
                    continue
                card = cards[uid] = occupant
                card.rendered_target = True
            elif self.target_act in (3, 9) and (card is None or not card.cid):
                card = self.rendered_field_card(snap,cards,player,zone,uid,name)
            elif card is None and seat and command == "Decide":
                card = self.rendered_target(snap, cards, player, zone, uid, name)
            if (not card or command in card.commands or snap.boards[seat].mzone.get(zone) is not card
                    or not self.field_matches(snap, player, zone, uid, name)):
                continue
            card.commands.append(command)

    def lockon_root(self, snap, player, zone, uid, name):
        """A target can be on either field and need not be an attacker.
        Require the exact public instance and a unique active menu row."""
        if (self.mode != ROOM or self.target_act != 9 or not uid or not name
                or not snap.connected or not snap.in_duel or snap.duel_over or not snap.inputting
                or not snap.field_roots_complete or not snap.turn_visible
                or snap.my_team != self.room.me or snap.current_act_type != 9
                or snap.turn != self.room.DuelGetTurnNum() + 1
                or snap.phase != self.room.DuelGetCurrentPhase()
                or snap.turn_player != int(self.room.DuelWhichTurnNow() != self.room.me)
                or self.room.at(player,zone,0) != uid or self.room.card(uid) != name
                or not self.room.DuelGetCardFace(player,zone,0)
                or not self.room.DuelComGetCommandMask(player,zone,0) & d.TARGET):
            return None
        offered = [n for p,z,n,_ in self.field_rows() if (p,z) == (player,zone)]
        roots = [r for r in snap.field_roots if r[:2] == (player,zone) or r[2] == uid]
        if (offered == [name] and len(roots) == 1 and roots[0][:3] == (player,zone,uid)
                and self.field_name(player,zone,uid,name,roots[0][3])):
            return roots[0][3]
        return None

    def rendered_field_card(self, snap, cards, player, zone, uid, name):
        from ..windows.state import CardSnapshot
        root = self.lockon_root if self.target_act == 9 else self.attack_root
        printed = root(snap,player,zone,uid,name)
        if not printed:
            return None
        seat = int(player != self.room.me)
        board = snap.boards[seat].mzone
        card = cards.get(uid)
        if (board.get(zone) is not card
                or any(c.uid == uid and c is not card for b in snap.boards for c in b.mzone.values())
                or any(c is not card and c.controller == seat and c.pos_id == zone and not c.index
                       for c in cards.values())):
            return None
        if card is None:
            card = CardSnapshot(uid=uid, controller=seat, pos_id=zone, is_public=True)
            board[zone] = cards[uid] = card
        elif (card.uid != uid or card.controller != seat or card.pos_id != zone or card.index
              or not card.face_up or card.cid):
            return None
        card.cid, card.rendered_target = printed, True
        return card

    def battle_root(self, snap, player, zone, uid, name):
        if self.target_act == 3:
            return self.attack_root(snap,player,zone,uid,name)
        previous = getattr(self, "battle_targets", None)
        if (not previous or self.mode != ROOM or self.target_act != 8 or not uid or not name
                or previous[:2] != (self.room.DuelGetTurnNum(), self.room.me) or snap.turn != previous[0]+1
                or self.room.at(previous[1],previous[2],0) != previous[3] or previous[4].get(zone) != uid
                or not snap.field_roots_complete or not snap.battle_visible
                or not snap.connected or not snap.in_duel or not snap.inputting or snap.duel_over
                or snap.current_act_type != 8 or snap.phase != 3 or snap.turn_player != 0
                or player != 1 - self.room.me or snap.my_team != self.room.me
                or self.room.DuelGetCurrentPhase() != 3 or self.room.DuelWhichTurnNow() != self.room.me
                or self.room.at(player,zone,0) != uid or self.room.card(uid) != name
                or not self.room.DuelGetCardFace(player,zone,0)
                or not self.room.DuelComGetCommandMask(player,zone,0) & d.TARGET):
            return None
        matches = [r for r in snap.field_roots if r[:2] == (player,zone) or r[2] == uid]
        if (len(matches) != 1 or matches[0][:3] != (player,zone,uid)
                or not self.field_name(player,zone,uid,name,matches[0][3])):
            return None
        return matches[0][3]

    def attack_root(self, snap, player, zone, uid, name):
        """The room authorizes the attack. A visible root identifies
        the button when the per-card command record is missing."""
        if (self.mode != ROOM or not uid or not name or player != self.room.me
                or not snap.connected or not snap.in_duel or snap.duel_over or not snap.inputting
                or not snap.field_roots_complete or not snap.battle_visible
                or snap.my_team!=player or snap.current_act_type!=3 or snap.phase!=3
                or snap.turn_player!=0 or snap.turn!=self.room.DuelGetTurnNum()+1
                or self.room.DuelGetCurrentPhase()!=3 or self.room.DuelWhichTurnNow()!=player
                or self.room.at(player,zone,0)!=uid or self.room.card(uid)!=name
                or not self.room.DuelGetCardFace(player,zone,0)
                or not self.room.DuelComGetCommandMask(player,zone,0)&ATTACK_MASK):
            return None
        attacks = [row for row in self.rows if row.get("api")=="command"
                   and row.get("args")==[player,zone,0,BITS["Attack"]]]
        if len(attacks)!=1 or attacks[0].get("card_id")!=name:
            return None
        mask = attacks[0].get("attack_targets")
        if type(mask) is not int or mask<=0 or self.room.DuelGetAttackTargetMask(player,zone)!=mask:
            return None
        matches = [r for r in snap.field_roots if r[:2]==(player,zone) or r[2]==uid]
        if (len(matches)==1 and matches[0][:3]==(player,zone,uid)
                and self.field_name(player,zone,uid,name,matches[0][3],ATTACK_MASK)):
            return matches[0][3]
        return None

    def rendered_target(self, snap, cards, player, zone, uid, name):
        """A battle target can already be rendered while its command
        record is missing. Require an independent visible root and the
        exact active Room command. Never substitute another instance."""
        from ..windows.state import CardSnapshot
        board = snap.boards[1].mzone
        if (uid in cards or zone in board or any(c.uid == uid for b in snap.boards for c in b.mzone.values())
                or any(c.controller == 1 and c.pos_id == zone and c.index == 0 for c in cards.values())):
            return None
        printed = self.battle_root(snap,player,zone,uid,name)
        if not printed:
            return None
        card = CardSnapshot(uid=uid, cid=printed, owner=1, controller=1, pos_id=zone,
                            is_public=True, rendered_target=True)
        if uid in getattr(self,"battle_values",{}):
            card.is_turn,card.atk,card.defense = self.battle_values[uid]
            card.is_attack = not card.is_turn
            card.rendered_stats = True
        board[zone] = cards[uid] = card
        return card

    def field_name(self, player, zone, uid, printed, shown, mask=d.TARGET):
        """The HUD may show the current name of a face-up monster.
        Its printed ID still belongs to the same instance in the packet."""
        if not printed or not shown:
            return False
        if shown == printed:
            return True
        if (not uid or self.room.at(player, zone, 0) != uid or self.room.card(uid) != printed
                or not self.room.DuelGetCardFace(player, zone, 0)
                or not self.room.DuelComGetCommandMask(player, zone, 0) & mask):
            return False
        values = self.room.basic(player, zone, 0)
        return bool(isinstance(values, (list, tuple)) and values and values[0] == shown)

    def field_matches(self, snap, player, zone, uid, name):
        seat = int(player != self.room.me)
        card = snap.boards[seat].mzone.get(zone)
        mask = ATTACK_MASK if self.target_act == 3 else d.TARGET
        return bool(uid and name and card and card.uid == uid
                    and card.controller == seat and card.pos_id == zone and not card.index and card.face_up
                    and snap.my_team == self.room.me and not snap.duel_over
                    and self.target_act in (3, 8, 9) and snap.current_act_type == self.target_act
                    and (self.target_act != 3 or player == self.room.me)
                    and self.room.at(player, zone, 0) == uid and self.room.card(uid) == name
                    and self.room.DuelGetCardFace(player, zone, 0)
                    and self.room.DuelComGetCommandMask(player, zone, 0) & mask
                    and self.field_name(player, zone, uid, name, card.cid, mask))

    def _drive(self, ask, rows, plan, want):
        self.rows, begun, tries, odd, was = rows, active_time(self), 0, set(), None
        command_sent = False
        declaring, submitted, delayed = None, False, None
        while True:
            if (got := self.answer()) is not None:
                if not got:
                    self.counts["answered unseen"] += 1
                    # The next server prompt has arrived. Tell the caller
                    # explicitly that no local receipt was observed.
                    return ()
                self.counts["answered"] += 1
                return got
            if not active(self):
                self.net.pump(0.05)
                continue
            now = active_time(self)
            if now - begun > self.patience:
                raise TimeoutError(f"client did not accept the selected row at {ask}")
            if submitted or self.delivered_zone is not None:
                self.net.pump(0.05)
                continue
            self.tend()
            if not self.net.shown and now - begun < 6:
                self.net.pump(0.02)
                continue  # the client is still showing what happened
            p = self.prompt()
            if p is None:
                self.net.pump(0.03)
                continue
            if self.advanced():
                continue
            if delayed is not None and not delayed.same(p, tries):
                raise RuntimeError("the pending selection changed during the response delay")
            try:
                agreed = self.agree(p)
            except Suspended:
                continue
            if agreed:
                self.net.pump(0.05)
                continue
            command = p.kind in ("IDLE", "BATTLE")
            if p.signature == was or command and command_sent:
                # Closing a position or placement overlay briefly
                # exposes the original command bar before the receipt.
                # This question has already issued that command.
                self.net.pump(0.03)
                continue  # the click is under way
            move = self.move(p, ask, plan)
            if move is None:
                if p.signature not in odd:
                    odd.add(p.signature)
                    self.say("on the screen is something else", ask, plan, self.told(p), self.held())
                self.net.pump(0.05)
                continue
            if "declare_cid" in move:
                source = p.raw_data.get("declaration_source")
                if not source or declaring is not None and source != declaring:
                    raise RuntimeError("card declaration window changed")
                declaring = source
            if (self.simulation or "confirm_text" in move or getattr(self,"checking_list",False) and p.kind == "SELECT_LIST"
                    and "indices" in move) and delayed is None:
                delayed = PendingClick(p, move, tries)
                if self.simulation and self.simulation.wait(self):
                    continue  # re-check focus, menu, game receipts and control identity
            self.ours()
            # Finding a zone can require a second SDK call. If a receipt
            # arrived during that call the old command must not run again.
            if self.advanced():
                continue
            tries += 1
            self.responding = True
            self.confirmed_list_click = False
            self.unbound_click = False
            try:
                r = self.execute(p, move)
            except Suspended:
                self.net.pump(0.025)
                continue
            finally:
                self.responding = False
            was, at = p.signature, active_time(self)
            if r.ok:
                delayed = None
                if (command_sent and p.kind == "SELECT_PLACE" and "hand_source" in move and len(plan) == 2
                        and plan[0]["api"] == "command" and plan[1]["api"] == "target"):
                    self.delivered_zone = plan[1]
                if getattr(self, "checking_trigger", False) and self.confirmed_trigger(p, move, plan[0]):
                    self.delivered_row = plan[0]
            command_sent |= command and r.ok
            # The tick list can change before the submit receipt. A
            # confirmed list is never a second request for the same plan.
            # A native click with conflicting list state cannot certify
            # our choice. Wait for the actual receipt without reissuing it.
            # Filling in a missing text ID after a click cannot create
            # a second decision. Only a new server request can do that.
            submitted = self.unbound_click or r.ok and (declaring is not None or "display" in move or "confirm_text" in move
                                       or (self.simulation is not None or self.confirmed_list_click)
                                       and ask[0] == "RunList" and p.kind == "SELECT_LIST" and "indices" in move)
            self.counts["clicked" if r.ok else "click failed"] += 1
            self.say(
                "click",
                dict(
                    ask=ask,
                    kind=p.kind,
                    dialog=p.dialog_type,
                    list=p.list_type,
                    act=p.act_type,
                    min=p.min_select,
                    max=p.max_select,
                    cancelable=p.cancelable,
                    options=[] if p.list_type == "BlindSelect" else [o.label for o in p.options][:12],
                    move=move,
                    **({"declaration": p.raw_data.get("declaration_status")} if declaring is not None else {}),
                    bindings=[(x.index, x.meta.get("ui_idx"), x.uid, x.meta["field_at"])
                              for x in p.options if "field_at" in x.meta] if p.kind == "SELECT_LIST" else [],
                    chosen=r.chosen_label,
                    ok=r.ok,
                    message=r.message[:160],
                    steps=r.steps,
                    tries=tries,
                    s=round(at - now, 2),
                ),
            )
            if not r.ok:
                if declaring is None:
                    was = None
                elif any(step.startswith("declare_search[") for step in r.steps):
                    raise RuntimeError(r.message)
                # Re-read a declaration only when its panel, active
                # controls, selection or displayed results have changed.
                self.net.pump(0.2)

    def held(self):
        """The cards of my hand as the reader has them, for a command it does not list."""
        try:
            return [(c.index, c.uid, c.cid, c.command_mask) for c in self.reader.read_snapshot().boards[0].hand]
        except Exception as error:
            return repr(error)[:200]

    def end_button(self, prompt, *, empty=False, display=False):
        """Resolve the panel's actual visible control. On a display-only
        list the single End control can be exposed as the close button."""
        _, worker, hud, _ = self.a._get_live_roots()
        panel = hud.try_get("cardSelectionList")
        if not panel:
            return None
        if not self.reader._is_csl_visible(panel) and not (
            empty and list_control(self.a, worker, panel, panel.try_get("m_CloseButton"))[1]
        ):
            return None
        state, candidates = list_buttons(self.reader, panel, hud)
        if state != getattr(self, "last_buttons", None):
            self.last_buttons = state
            self.say("list controls (enabled, active, visible)", state)
        if display:
            return candidates[0] if len(candidates) == 1 and candidates[0][0] != "decisionButton" else None
        if empty:
            if prompt.min_select or not prompt.cancelable or prompt.list_type != "Selectable":
                return None
            return next(((name, button) for name, button in candidates if name == "m_CloseButton"), None)
        for name, button in candidates:
            if name != "m_CloseButton":
                return name, button
        if (len(candidates) == 1 and prompt.list_type == "BlindSelect"
                and self.rows and all(r["api"] in ("finish", "pass") for r in self.rows)):
            return candidates[0]
        return None

    def hand_placement(self, prompt, source):
        """Check the active command's own hand slot, artwork and operation."""
        player, index, command, card = source
        if (prompt is None or prompt.kind != "SELECT_PLACE" or player != self.room.me
                or not card or not prompt.options or prompt.raw_data.get("key") != f"{player} {index} {command}"
                or BITS.get(prompt.raw_data.get("target_command")) != command):
            return False
        uid = self.room.at(player, d.HAND, index)
        if not uid or self.room.card(uid) != card:
            return False
        names = [prompt.trigger_cid, *(o.cid for o in prompt.options)]
        if (any(names) and all(same_printing(card, name) for name in names if name)
                and all(o.action_type == "place" and type(o.meta.get("is_mine")) is bool
                        and BITS.get(o.meta.get("target_cmd")) == command for o in prompt.options)):
            return uid

    def bound_dialog(self, prompt, text):
        if not self.pending_dialog or not binary_control(prompt, text):
            return False
        raw = prompt.raw_data
        if raw.get("text_id") == text:
            return True
        # A missing data id may only be resolved while the same two
        # alternatives are pending, addressed to this player, on this HUD.
        box = self.room.box or {}
        return bool(self.net.shown and box.get("player") == self.room.me
                    and box.get("dlgType") == raw.get("dialog_type_id") == 3
                    and prompt.act_type == 0)

    def binary_button(self, prompt, text, index):
        """Pin both controls to this exact question. A missing button
        cannot authorize a generic right click or another dialog."""
        if not self.bound_dialog(prompt,text) or index not in (0,1):
            raise Suspended("unbound confirmation")
        publication = prompt.raw_data.get("confirmation")
        expected = prompt.signature,prompt.summary,publication
        def read():
            self.ours()
            current = self.prompt()
            if (not self.bound_dialog(current,text)
                    or expected != (current.signature,current.summary,current.raw_data.get("confirmation"))
                    or self.advanced()):
                raise Suspended("confirmation changed")
            worker = self.a._get_live_roots()[1]
            panel = worker and worker.try_get("confirmDialog")
            if (not address(panel) or panel.try_get("isShowing") is not True
                    or publication and address(panel) != publication[2]):
                raise Suspended("confirmation closed")
            left,right = self.a._find_dialog_confirm_buttons(panel)
            if (not address(left) or not address(right) or address(left)==address(right)
                    or not all(self.reader._component_is_active(btn) and self.reader._btn_visible_on_screen(btn)
                               and btn.try_get("_interactable",True) for btn in (left,right))):
                raise Suspended("confirmation controls are unavailable")
            return (address(panel),address(left),address(right)),(right,left)[index]
        key,button = read()
        def verify():
            if read()[0] != key or self.advanced():
                raise Suspended("confirmation controls changed")
        hwnd = self.a.win.find_window(self.reader._pid)
        if not hwnd or not self.a.win.input_available():
            raise Suspended()
        steps = []
        label = "Confirm(No)" if index else "Confirm(Yes)"
        ok,message = self.a._click_button(hwnd,button,label,steps,post_wait=0.35,check=verify,strict_hover=True)
        return SimpleNamespace(ok=ok,message=message,steps=steps,chosen_label=label)

    def execute(self, prompt, move):
        if "confirm_text" in move:
            return self.binary_button(prompt,move["confirm_text"],move["index"])
        if "hand_source" in move:
            source, i = move["hand_source"], move["index"]
            player, index, _, printed = source
            uid = self.placement_uid
            zone = prompt.options[i]

            def same_zone(snap):
                current = snap.prompt
                if (not snap.in_duel or snap.duel_over or snap.my_team != player or not uid
                        or self.hand_placement(current, source) != uid or current.signature != prompt.signature
                        or not 0 <= i < len(current.options)
                        or current.options[i].pos_id != zone.pos_id
                        or current.options[i].meta["is_mine"] != zone.meta["is_mine"]
                        or self.advanced()):
                    return "hand placement changed"
                cards = [c for c in snap.boards[0].hand if c.index == index or c.uid == uid]
                if (len(cards) != 1 or cards[0].uid != uid or cards[0].index != index
                        or not cards[0].cid or not same_printing(printed, cards[0].cid)):
                    return "hand instance changed"
                return ""

            return self.a.execute(index=i, wait_next=False, expect_signature=prompt.signature, sequence_check=same_zone)
        if "reposition" in move:
            return self.reposition(prompt, *move["reposition"])
        if "field_target" in move or "field_attack" in move:
            attack = "field_attack" in move
            player, zone, uid, name = move["field_attack" if attack else "field_target"]
            shown = prompt.options[move["index"]].cid
            rendered = prompt.options[move["index"]].meta.get("rendered", False)

            def same_target(snap):
                current = snap.prompt
                index = move["index"]
                root = self.lockon_root if self.target_act == 9 else self.battle_root
                if (current is None or current.kind != ("BATTLE" if attack else "SELECT_TARGET")
                        or current.act_type != self.target_act or (self.target_act == 3) != attack
                        or current.signature != prompt.signature
                        or rendered and root(snap,player,zone,uid,name) != shown
                        or not 0 <= index < len(current.options)
                        or not self.field_matches(snap, player, zone, uid, name)):
                    return "field target changed"
                option = current.options[index]
                if (option.action_type != ("attack" if attack else "target")
                        or attack and option.meta.get("cmd_bit") != "Attack"
                        or option.meta.get("rendered", False) != rendered
                        or option.uid != uid or option.cid != shown
                        or snap.boards[int(player != self.room.me)].mzone[zone].cid != shown
                        or option.pos_id != zone or option.slot_index
                        or option.meta.get("is_mine") != (player == self.room.me)):
                    return "field target changed"
                return ""

            return self.a.execute(index=move["index"], wait_next=False,
                                  expect_signature=prompt.signature, sequence_check=same_target)
        empty = move == {"empty": True}
        display = move.get("display")
        if not empty and not display and move != {"finish": True}:
            return self.a.execute(wait_next=False, expect_signature=prompt.signature, **move)
        # WaitInput's Decide bit is independent of the list reader's
        # minimum. A panel which only displays cards can report min=1
        # and an enabled End button at the same time.
        result = SimpleNamespace(ok=False, steps=[], chosen_label="End", message="waiting for the list to be ready")
        self.ours()
        current = self.prompt()
        if current is None or current.kind != "SELECT_LIST" or current.signature != prompt.signature:
            return result
        hwnd = self.a.win.find_window(self.reader._pid)
        if not hwnd or not self.a.win.input_available():
            return result
        if display and (prompt.raw_data.get("display_source") != current.raw_data.get("display_source")
                        or not self.confirm_list(current, display)):
            return result
        target = self.end_button(current, empty=empty, display=bool(display))
        if target is None:
            if display and self.close_display(hwnd,active_source=current.raw_data["display_source"]):
                result.ok,result.message = True,"confirmed compact display"
            return result
        name, button = target
        self.a.win.ensure_foreground(hwnd)
        self.ours()
        label = "ListDisplay" if display else "ListClose" if empty else "ListDecide(0) " + name
        if display:
            self.a.confirm_display = name, current.raw_data["display_source"]
        try:
            result.ok, result.message = self.a._click_button(hwnd, button, label, result.steps, post_wait=0.1)
        finally:
            if display:
                self.a.confirm_display = None
        if display and result.ok:
            consume_display(self)
        return result

    def confirm_list(self, prompt, kind):
        """The server and current native list must both ask for zero
        cards. Never close an optional selection on its title alone."""
        if (self.mode not in QUEUES.values() or prompt.kind != "SELECT_LIST" or not d.display_list(kind)
                or (self.mode == ROOM and getattr(self, "pressed_display", None) is self.room.names)
                or self.rows or prompt.raw_data.get("is_card_declare")):
            return False
        source = prompt.raw_data.get("display_source")
        names = self.room.names or {}
        if (not source or len(source) != 5 or source[:2] != self.reader.list_source or source[2:4] != (kind, len(prompt.options))
                or names.get("listType") != kind or names.get("selMin") != 0 or names.get("selMax") != 0
                or names.get("itemMax") != len(prompt.options) or not prompt.options):
            return False
        ids = names.get("itemUids") or []
        return (all(ids) and len(set(ids)) == len(ids) and all(o.action_type == "select" for o in prompt.options)
                and source[4] == tuple(sorted(ids)) == tuple(sorted(o.uid for o in prompt.options)))

    def reposition(self, prompt, zone, uid, card, command):
        """A change of position uses the button of a monster zone.
        The room supplies both the occupant and its command bits. The
        HUD's separate per-UID command list can omit an occupied zone.
        """
        name = TURN[command]
        option = SimpleNamespace(pos_id=zone, slot_index=0, uid=uid, cid=card,
                                 label=f"{name} M{zone}", action_type=name.lower(),
                                 meta=dict(is_mine=True, cmd_bit=name))
        result = SimpleNamespace(ok=False, steps=[], chosen_label=option.label, message="waiting for the field")
        self.ours()
        current = self.prompt()
        if (not current or current.kind != "IDLE" or current.act_type != 2
                or current.signature != prompt.signature or self.advanced()):
            return result
        if self.turn_subject(zone, card, command) != uid:
            raise ValueError("the monster or its position command changed")
        hwnd = self.a.win.find_window(self.reader._pid)
        if not hwnd or not self.a.win.input_available():
            return result
        self.a.win.ensure_foreground(hwnd)
        self.a._last_click = None
        self.a._exit_field_viewing_if_needed(hwnd, result.steps)
        # The actuator opens this zone and resolves its command button
        # by the numeric command. It must not click the zone a second time.
        result.ok, result.message = self.a._exec_card_command(hwnd, option, result.steps, retry=False)
        if not result.ok and not self.advanced():
            raise RuntimeError(f"position command {name} on M{zone} was not submitted: {result.message}")
        return result

    def turn_subject(self, zone, card, command):
        if self.mode not in QUEUES.values() or not 0 <= zone < 7 or not card or command not in TURN:
            return None
        me = self.room.me
        uid = self.room.at(me, zone, 0)
        if (uid and self.room.card(uid) == card and self.room.DuelGetCardFace(me, zone, 0)
                and self.room.DuelComGetCommandMask(me, zone, 0) & (1 << command)):
            return uid
        return None

    def told(self, p):
        confirmation = p.raw_data.get("confirmation") if p and p.kind == "DIALOG" else None
        return p and dict(
            kind=p.kind,
            dialog=p.dialog_type,
            list=p.list_type,
            act=p.act_type,
            min=p.min_select,
            max=p.max_select,
            cancelable=p.cancelable,
            summary=p.summary,
            dialog_source=p.raw_data.get("dialog_source") if p.kind=="DIALOG" else None,
            dialog_text=p.raw_data.get("text_id") if p.kind=="DIALOG" else None,
            worker_text=confirmation[1] if confirmation else None,
            dialog_view=confirmation[0] if confirmation else None,
            rendered=[bool(v) for v in confirmation[3:]] if confirmation else None,
            options=[] if p.list_type == "BlindSelect" else [
                dict(i=o.index, t=o.action_type, l=o.label, cid=o.cid, uid=o.uid, pos=o.pos_id, slot=o.slot_index, m=o.meta)
                for o in p.options
            ][:60],
        )

    def move(self, p, ask, plan):
        """What to do at a prompt for this answer: arguments of execute(), None where it is not one of the question's."""
        view, a, b, _ = ask
        o, me, kind = p.options, self.room.me, p.kind

        def one(matches):
            return next((dict(index=x.index) for x in o if matches(x)), None)

        def mine(x):
            return x.meta.get("is_mine") in (True, None)

        if kind == "DRAW_PHASE":
            return None  # tend() draws
        if kind == "DUEL_END":
            return None
        if kind in ("IDLE", "BATTLE") and view == "WaitInput" and a in (4, 5) and p.act_type != a:
            return None
        if not plan:
            if (view == "RunList" and a == me and d.display_list(b) and self.confirm_list(p, b)):
                return dict(display=b)
            return None
        answers = [r for r in plan if r["api"] != "pick"]
        row = answers[-1] if view == "RunDialog" else answers[0]
        api, args = row["api"], list(row["args"])
        if self.pending_dialog:
            if (view == "RunDialog" and a == 3 and api == "dialog" and args in ([0],[1])
                    and row.get("text_id") == b and self.bound_dialog(p,b)):
                return dict(index=1-args[0],confirm_text=b)
            return None
        if api == "blind" or view == "RunList" and b == 138:
            index = self.blind_control(p,ask,row)
            if index is None:
                return None
            if api == "pass":
                return dict(cancel=True) if p.cancelable else dict(indices=[])
            return dict(indices=[index])
        if kind == "SELECT_PLACE":
            source = None
            if api == "command" and args[1] == d.HAND and self.mode in QUEUES.values():
                source = [args[0], args[2], args[3], row["card_id"]]
                uid = self.hand_placement(p, source)
                if not uid or getattr(self, "placement_uid", None) not in (None, uid):
                    return None
                self.placement_uid = uid
            place = next((r["args"] for r in reversed(plan) if r["api"] == "target" and r["args"][1] < d.HAND), None)
            if (
                place is None
                and self.zone
                and (view == "WaitInput" and a <= 6 or view == "RunDialog" and a == 10)
                and (zones := sum(1 << x.pos_id + 16 * (me if mine(x) else 1 - me) for x in o))
            ):
                plan.append(self.zone(zones))
                place = plan[-1][
                    "args"
                ]  # before it sends the command; after another answer it is the server's next question, which is under way
            chosen = place and one(lambda x: x.pos_id == place[1] and mine(x) == (place[0] == me))
            if chosen and source:
                chosen["hand_source"] = source
            return chosen
        if kind == "SELECT_STAND":
            return dict(index=row.get("value", args[0])) if view == "RunDialog" and a == 10 else None
        if api == "phase":
            return one(lambda x: x.action_type == "phase" and x.meta.get("target_phase") == args[0])
        if kind == "SELECT_LIST":
            if api == "pass":
                return dict(cancel=True) if p.cancelable or p.min_select else dict(indices=[])
            if (api == "multi" and not args and view == "RunList" and 39 <= b < 140
                    and not p.min_select and p.cancelable and p.list_type == "Selectable"):
                # This panel requests *additional* cards. Select is disabled
                # with no ticks. Close delivers the same (result 0, index 0)
                # as submitting zero, leaving previously paid cards intact.
                # Use the panel-specific capture path, never a right click.
                return dict(empty=True)
            if view == "RunList" and b >= 140:
                source = p.raw_data.get("declaration_source")
                if (not p.raw_data.get("is_card_declare") or api != "list" or not row["card_id"]
                        or not source or source[2] != b or a != me):
                    return None
                cid = row["card_id"]
                return dict(declare_cid=artwork_names().get(cid,cid) if b in NAME_SEARCHES else cid)
            if api in ("list", "multi"):
                marks = materials.selected(plan)
                if marks:
                    positions = materials.visible_indices(self.room,o,args,marks,ask,api)
                    return None if positions is None else dict(indices=positions)
                at = [next((x.index for x in o if x.meta.get("eng_idx") == i), None) for i in args]
                if None in at:
                    uids = self.room.names["itemUids"]
                    at = [next((x.index for x in o if x.uid and x.uid == uids[i]), None) for i in args]
                return None if None in at else dict(indices=at)
            if api == "finish":
                return dict(finish=True) if p.min_select else dict(indices=[])
            if api not in ("command", "target"):
                return None
            if args[1] == d.NOWHERE:
                # An effect with no place can share a card with another
                # effect. Its engine index, not the card, distinguishes it.
                k = one(lambda x: x.meta.get("eng_idx") == args[2])
                return k and dict(indices=[k["index"]])
            uid = self.subject(args)
            at = (args[0], args[1], args[2] - (args[1] in d.PILES and args[3] != 12))
            field = [x for x in o if "field_at" in getattr(x, "meta", {})]
            if field:
                # The card status belongs to the displayed item. Even
                # matching names cannot override a conflicting location.
                exact = [x.index for x in field if x.meta["field_at"] == at and (not uid or not x.uid or x.uid == uid)]
                if len(exact) == 1:
                    return dict(indices=exact)
                if any(x.meta["field_at"] == at or uid and x.uid == uid and x.meta["field_at"] is not None for x in field):
                    return None
            by_uid = [x.index for x in o if uid and x.uid == uid]
            if len(by_uid) == 1:
                return dict(indices=by_uid)
            places = [] if field else self.places()
            if places.count(at) == 1 and len(places) == len(o):
                x = o[places.index(at)]
                if not uid or not x.uid or x.uid == uid:
                    return dict(indices=[x.index])
            # A second copy can have different summon history and effects.
            # Use a name alone only for a unique option with no conflicting UID.
            same = [x for x in o if x.cid and x.cid == row["card_id"]]
            if len(same) == 1 and not (uid and same[0].uid) and getattr(same[0], "meta", {}).get("field_at") is None:
                return dict(indices=[same[0].index])
            return None
        if kind == "SELECT_TARGET":
            if api in ("finish", "pass"):
                return one(lambda x: x.action_type == ("confirm" if api == "finish" else "cancel")) or (
                    dict(cancel=True) if api == "pass" else None
                )
            if (api == "target" and self.mode in QUEUES.values() and view == "WaitInput"
                    and a in (8, 9) and 0 <= args[1] < 7 and not args[2] and args[3] == BITS["Decide"]):
                if p.act_type != a:
                    return None
                uid = self.subject(args)
                if row["card_id"] and not uid:
                    return None  # A named field card cannot be selected by zone alone.
                if uid:
                    matches = [x.index for x in o if x.action_type == "target" and x.uid == uid and x.pos_id == args[1]
                               and not x.slot_index and x.meta.get("is_mine") == (args[0] == me)
                               and (not row["card_id"] or self.field_name(*args[:2], uid, row["card_id"], x.cid))]
                    move = dict(index=matches[0]) if len(matches) == 1 else None
                    if move and row["card_id"] and self.room.DuelGetCardFace(*args[:3]):
                        move["field_target"] = [args[0], args[1], uid, row["card_id"]]
                    return move
            return (
                one(lambda x: x.uid and x.uid == self.subject(args))
                or one(
                    lambda x: x.pos_id == args[1]
                    and mine(x) == (args[0] == me)
                    and (args[1] < d.HAND or x.slot_index == args[2])
                )
                if api == "target"
                else None
            )
        if api == "command":  # shown on the field: a free choice, or a window's
            if self.mode in QUEUES.values() and args[3] == BITS["Attack"]:
                if ((view, a, kind, p.act_type) != ("WaitInput", 3, "BATTLE", 3)
                        or self.target_act != 3 or args[0] != me or not 0 <= args[1] < 7 or args[2]):
                    return None
                uid = self.subject(args)
                name = row.get("card_id")
                matches = [x for x in o if x.action_type == "attack" and x.uid == uid]
                if not uid or len(matches) != 1 or not name:
                    return None
                opt = matches[0]
                if (opt.meta.get("cmd_bit") != "Attack" or opt.meta.get("is_mine") is not True
                        or opt.pos_id != args[1] or opt.slot_index or not self.room.DuelGetCardFace(*args[:3])
                        or self.room.card(uid) != name or not self.room.DuelComGetCommandMask(*args[:3]) & ATTACK_MASK
                        or not self.field_name(me, args[1], uid, name, opt.cid, ATTACK_MASK)):
                    return None
                return dict(index=opt.index, field_attack=[me, args[1], uid, name])
            if self.mode in QUEUES.values() and args[3] in TURN:
                if (view, a, kind, p.act_type) != ("WaitInput", 2, "IDLE", 2) or args[0] != me or args[2]:
                    return None
                uid = self.turn_subject(args[1], row["card_id"], args[3])
                return dict(reposition=[args[1], uid, row["card_id"], args[3]]) if uid else None
            uid = row.get("card") or self.subject(args)

            def does(x):
                return BITS.get(x.meta.get("cmd_bit")) == args[3]

            return (
                one(lambda x: does(x) and x.uid and x.uid == uid)
                or one(lambda x: does(x) and x.pos_id == args[1] and args[1] in d.PILES)
                or (
                    one(lambda x: x.action_type == "dialog" and x.index == 0)
                    if view == "WaitInput" and a in (4, 5)
                    else None
                )
            )
        if api in ("pass", "finish"):
            if api == "pass":
                return dict(cancel=True) if p.cancelable or p.act_type in (4, 5) else None
            return one(lambda x: x.action_type == "confirm")
        if api == "dialog" and view == "RunDialog":
            if a in (2, 3, 4):
                return one(lambda x: x.action_type == "dialog" and x.index == 1 - args[0]) or (
                    dict(cancel=True) if not args[0] else None
                )
            if a == 6:
                return one(lambda x: x.action_type == "dialog" and x.meta.get("raw_idx") == args[0])
            return (
                one(lambda x: x.action_type == "dialog" and x.meta.get("raw_idx", x.index) == self.rows.index(row))
                if row in self.rows
                else None
            )
        return None

    def places(self):
        """Where the cards of the open list lie, in its order: (player, zone, index)."""
        try:
            rows = self.a._get_live_roots()[2].get("cardSelectionList").get("m_GroupedDataList").as_list(200)
            return [list_place(x) for x in rows]
        except Exception as error:
            self.say("no places", repr(error)[:300])
            return []

    def subject(self, args):
        p, z, i = args[:3]
        return (
            self.room.list()["items"][i][1] if z == d.NOWHERE else self.room.at(p, z, i - (z in d.PILES and args[3] != 12))
        )
