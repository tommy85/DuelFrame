"""The plugin handles decisions and draw animation. Idle movement uses the mouse."""

from __future__ import annotations

import time

from .events import QUEUES
from .focus import active, now
from .link import Link
from . import materials
from .press import binary_dialog, bind_display
from .simulation import simulation
from ..shadow.client import OutOfSync
from ..shadow.engine import HAND, INS_CARD, TARGET


class ConfirmationMismatch(OutOfSync):
    """The local confirmation did not describe the requested output."""


def confirmation(hand, ask, row, *, callbacks=False):
    """The local, rendered question binds a binary answer across both
    adapters. None means the active dialog has not been identified yet.
    Never add this text to the service's request or its recording.
    """
    if ask[:3] != ("RunDialog", 3, 1) or row.get("api") != "dialog" or not (callbacks or row.get("card_id")):
        return {}
    if (row.get("args") not in ([0], [1]) or type(row["args"][0]) is not int
            or type(row.get("card_id")) is not int or row["card_id"] < 0
            or row.get("value") is not None or row.get("text_id") != 1):
        raise ConfirmationMismatch("unexpected confirmation row")
    mix = hand.room.dialog(1)["mix"]
    # A name in the question may have no visible card on the board.
    # Keep that row anonymous and match the rendered message instead.
    # For a visible card, repeated substitutions must all agree.
    labels = [v for t, v in mix if t == INS_CARD]
    if row["card_id"] and (not labels or any(type(v) is not int or v != row["card_id"] for v in labels)):
        raise ConfirmationMismatch("the displayed card no longer matches the question")
    prompt = hand.prompt()
    if (not prompt or prompt.kind != "DIALOG" or prompt.dialog_type not in ("Confirm","YesNo")
            or prompt.raw_data.get("dialog_source") != "confirmDialog"
            or [(o.index,o.action_type) for o in prompt.options] != [(0,"dialog"),(1,"dialog")]):
        return None
    text = prompt.raw_data.get("ui_msg")
    if isinstance(text,str) and 0 < len(text.strip()) <= 2048:
        return {"question": text}
    return None


def command(room, seq, ask, row):
    """Bind a revealed hand selection only in this local plugin exchange."""
    view, a, b, c = ask
    order = dict(seq=seq, view=view, a=a, b=b, c=c, row=row)
    args = row.get("args") or []
    if (row.get("api") != "target" or len(args) != 4
            or args[1] != HAND or args[0] == room.me):
        return order
    p, _, i, op = args
    if (view != "WaitInput" or a != 8 or not all(type(x) is int for x in args)
            or p != 1-room.me or op != 12 or not 0 <= i < room("DuelGetCardNum", p, HAND)
            or not room("DuelGetHandCardOpen", p, i)
            or not room("DuelComGetCommandMask", p, HAND, i) & TARGET
            or not (uid := room.at(p, HAND, i)) or not row.get("card_id")
            or room.card(uid) != row["card_id"]):
        raise OutOfSync("opponent hand selection is no longer visible or available")
    order["hand_uid"] = uid
    return order


class Direct:
    def __init__(self, hand, folder=None, mode="room"):
        if mode not in QUEUES or hand.mode != QUEUES[mode]:
            raise ValueError("the input and event modes must agree")
        self.mode = mode
        self.hand, self.net, self.reader = hand, hand.net, hand.reader
        self.say = hand.say
        self.simulation = simulation(hand)
        self.hand.engine = True
        self.hand.moved = time.monotonic()
        self.counts, self.seq = hand.counts, 0
        self.bound = False
        self.material_slots = False
        self.confirm_callbacks = False
        self.draw_event = 1
        self.link = Link(hand.reader._pid, mode, "engine", folder)

    def __enter__(self):
        self.link.__enter__()
        try:
            self.link.connect(self.net.check)
        except BaseException as error:
            self.link.__exit__(type(error), error, error.__traceback__)
            raise
        return self

    def __exit__(self, *args):
        self.link.__exit__(*args)

    @property
    def room(self):
        return self.hand.room

    @room.setter
    def room(self, value):
        self.hand.room = value

    def tend(self):
        self.link.check()
        if not self.bound and self.room is not None:
            ready = self.link.read("ready")
            if ready is not None:
                if ready.get("mode") != self.mode or ready.get("me") != self.room.me:
                    raise OutOfSync("the desktop plugin is attached to another seat")
                self.material_slots = ready.get("material_slots") is True
                self.confirm_callbacks = ready.get("confirm_callbacks") is True
                self.bound = True
                self.say("attached", self.mode, "engine")
        if self.bound:
            self.draw_event = draw_progress(self.link, self.hand, self.draw_event)
            self.hand.tend()

    def hold(self, ready, seconds):
        return self.hand.hold(ready, seconds, tend=self.tend)

    def notice(self, view, kind):
        self.hand.notice(view, kind)

    def automatic(self):
        return self.hand.automatic(tend=self.tend) if not self.seq else None

    def blind_reply(self, count, bounds=(1,1)):
        return self.hand.blind_reply(count, bounds, tend=self.tend)

    def do(self, ask, rows, plan, want):
        self.delivered_row = None
        bind_display(self.hand, ask, rows, plan, want)
        # This panel has no engine command. Use the same UID-bound
        # confirmation as mouse output and await its real receipt.
        if self.hand.pending_display is not None:
            return self.hand.do(ask,rows,plan,want)
        marks = materials.selected(plan)
        if marks and (not self.material_slots or any(
                not self.room.DuelGetCardFace(p,z,0) for _,p,z,_,_ in marks)):
            # Old plugins de-duplicate a material list before matching it.
            # Only use the independently verified foreground controls.
            self.say("material mouse")
            return self.hand.do(ask,rows,plan,want)
        self.hand.pending_dialog = binary_dialog(self.hand,ask,rows,plan,want)
        try:
            return self._drive(ask,plan)
        finally:
            self.hand.pending_dialog = False

    def _drive(self,ask,plan):
        view, a, b, c = ask
        answers = [row for row in plan if row["api"] != "pick"]
        action = (answers[-1] if view == "RunDialog" else answers[0]) if answers else None
        start = now(self.hand)
        self.seq += 1
        issued = False
        accepted = False
        while True:
            self.tend()
            receipt = self.hand.answer()
            if receipt is not None:
                if issued:
                    # The client event can reach us on the same tick as
                    # the managed call's return, in either order.
                    if not accepted:
                        ack = self.hold(lambda: self.link.read(f"accepted-{self.seq}"), 1)
                        if not ack or ack.get("seq") != self.seq:
                            raise OutOfSync("engine command was not acknowledged")
                        self.counts["submitted"] += 1
                        self.say("engine accepted", self.seq)
                    self.delivered_row = action
                    self.link.read("command")
                self.counts["answered" if receipt else "answered unseen"] += 1
                return receipt
            if not active(self.hand):
                self.net.pump(0.05)
                continue
            if now(self.hand) - start > self.hand.patience:
                raise TimeoutError(f"the client did not complete {ask}")
            if issued and not accepted:
                detail = self.link.read(f"waiting-{self.seq}")
                if detail and detail.get("seq") == self.seq:
                    self.say("engine waiting", detail)
                ack = self.link.read(f"accepted-{self.seq}")
                if ack is not None:
                    if ack.get("seq") != self.seq:
                        raise OutOfSync("stale engine acknowledgement")
                    self.counts["submitted"] += 1
                    accepted = True
                    self.say("engine accepted", self.seq)
            elif (
                not issued
                and self.bound
                and action is not None
                and action["api"] != "draw"
                and not (view == "RunDialog" and a == 4 and c == 0)
                and (self.net.shown or now(self.hand) - start > 0.5 and self.hand.prompt() is not None)
            ):
                if self.simulation and self.simulation.wait(self.hand):
                    continue
                self.hand.ours()
                blind = view == "RunList" and b == 138
                if blind and self.hand.blind_control(self.hand.prompt(),ask,action) is None:
                    self.net.pump(0.01)
                    continue
                extra = confirmation(self.hand, ask, action, callbacks=self.confirm_callbacks)
                if extra is None:
                    self.net.pump(0.01)
                    continue
                order = command(self.room, self.seq, ask, action)
                marks = materials.selected(plan)
                if marks:
                    materials.current(self.room,marks,ask,action["api"],action["args"])
                    order["materials"] = marks
                if (marks or extra or blind or self.hand.pending_dialog) and self.hand.advanced():
                    # Re-reading the visible question can overlap the
                    # receipt. Consume it before publishing any command.
                    continue
                self.link.send("command", dict(order, **extra))
                self.say("engine issued", self.seq)
                issued = True
            self.net.pump(0.01)


def draw_progress(link, hand, number):
    report = link.read(f"draw-{number}")
    if report is None:
        return number
    phase = report.get("phase")
    if type(phase) is not int or phase not in (1, 6):
        raise OutOfSync("invalid draw animation stage")
    hand.say("engine draw", phase)
    hand.counts["draw animations"] += 1
    return number+1
