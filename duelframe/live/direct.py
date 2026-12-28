"""The managed client sends decisions. The foreground mouse handles draws and idle movement."""

from __future__ import annotations

import time

from .events import QUEUES
from .focus import active, now
from .link import Link
from .simulation import simulation
from ..shadow.client import OutOfSync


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
        self.link = Link(hand.reader._pid, mode, "engine", folder)

    def __enter__(self):
        self.link.__enter__()
        try:
            self.link.connect(self.net.check)
        except BaseException:
            self.link.__exit__()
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
                self.bound = True
                self.say("attached", self.mode, "engine")
        if self.bound:
            self.hand.tend()

    def hold(self, ready, seconds):
        return self.hand.hold(ready, seconds, tend=self.tend)

    def notice(self, view, kind):
        self.hand.notice(view, kind)

    def automatic(self):
        return self.hand.automatic(tend=self.tend) if not self.seq else None

    def do(self, ask, rows, plan, want):
        self.delivered_row = None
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
                self.link.send("command", dict(seq=self.seq, view=view, a=a, b=b, c=c, row=action))
                self.say("engine issued", self.seq)
                issued = True
            self.net.pump(0.01)
