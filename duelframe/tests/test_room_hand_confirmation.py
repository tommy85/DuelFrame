"""One public hand reveal across room packets and the engine's native notice."""

import struct
import unittest

from duelframe.live.packets import EFFECT, FLIPS
from duelframe.live.roomstate import FACE, OPEN, Room
from duelframe.live.table import Table, Seat
from duelframe.shadow import engine as d


def effect(view, a, b, c):
    return struct.pack(">B4i", EFFECT, d.VIEWS.index(view), a, b, c)


class HandConfirmation(unittest.TestCase):
    @staticmethod
    def table(me, owner):
        t = Table("one")
        t.room, t.me = Room(me), me
        t.public = d.Public(t.room)
        t.seat = Seat(t.room, t.public, me, "one")
        t.room.s.place[owner, d.HAND]["count"] = 2
        for index in (0, 1):
            uid = 24 + index * 2 + owner
            t.room.s.order.append(dict(pos=owner | d.HAND << 8 | index << 16, uid=uid))
            t.room.s.cards.append(dict(uid=uid, id=83, flags=FACE | OPEN))
        return t

    def test_same_visible_instance_has_one_reveal_on_both_paths(self):
        for me in (0, 1):
            for p in (0, 1):
                for index in (0, 1):
                    slot, uid = d.HAND | index << 8, 24 + index * 2 + p
                    shown = effect("HandOpen", p, 3, uid)
                    lock = effect("CardLockon", p, slot, 2)
                    flip = struct.pack(">B4i", FLIPS, 0, uid, 83, 0)
                    closed = effect("HandOpen", p, 0, uid)
                    expected = [["CardLockon", p, slot, 2, 83]]
                    for parts in ((shown+lock+closed,), (shown, lock, closed), (shown+flip, lock+closed)):
                        table = self.table(me, p)
                        for packet in parts:
                            self.assertEqual(list(table.packet(packet)), [])
                        self.assertEqual(table.seat.log, expected)
                        self.assertIsNone(table.seat.prompt)
                    native = self.table(me, p)
                    for event in (("HandOpen",p,3,uid), ("CardLockon",p,slot,2),
                                  ("RunDialog",2,590,uid | p << 16), ("HandOpen",p,0,uid)):
                        native.happen(*event, 1-me)
                    self.assertEqual(native.seat.log, expected)

    def test_same_name_different_copy_and_separate_displays_are_retained(self):
        for change in ("slot", "instance", "printing", "gap", "separate", "unmarked"):
            t = self.table(1, 0)
            shown = effect("HandOpen", 0, 3, 24)
            list(t.packet(shown))
            if change == "instance":
                t.room.s.order[0]["uid"] = t.room.s.cards[0]["uid"] = 28
                t.room.changed()
            elif change == "printing":
                t.room.s.cards[0]["id"] = 84
            elif change == "gap":
                list(t.packet(effect("CardUpdate", 0, 0, 0)))
            elif change == "separate":
                list(t.packet(effect("HandOpen", 0, 0, 24)+shown))
            if change == "unmarked":
                t.happen("CardLockon", 0, d.HAND, 2, 1)
                t.happen("RunDialog", 2, 0, 24, 0)
            else:
                list(t.packet(effect("CardLockon", 0, d.HAND + (256 if change=="slot" else 0), 2)))
            self.assertEqual(len(t.seat.log), 2, change)

    def test_lock_without_an_open_callback_still_discloses_the_card(self):
        t = self.table(1, 0)
        list(t.packet(effect("CardLockon", 0, d.HAND, 2)))
        self.assertEqual(t.seat.log, [["CardLockon", 0, d.HAND, 2, 83]])
