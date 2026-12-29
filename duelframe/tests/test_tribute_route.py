"""Replay a disclosed Tribute Set from the hand command that owns it."""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace
import unittest

from duelframe.shadow.base import GRAVE, HAND, Lost
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


def point(cursor, wait, call=None):
    return SimpleNamespace(cursor=cursor, waiting=(*wait, 1), n=int(call is not None),
                           ways=[[call]] if call else [], low=bytearray(256))


def command(zone, i=0, op=12):
    return ("DuelComDoCommand", 1, zone, i, op)


class DisclosedSet(unittest.TestCase):
    def setUp(self):
        self.uid, self.count, self.events = 79, 2, []
        self.prompt = ("WaitInput", 7, self.uid, -1, 1)
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor, s.waiting, s.say = 0, 1, 3, None, None
        s.stats, s.tributed, s.names = Counter(), [(0, self.uid)], []
        self.book = s.book = Ledger(lambda *_: True)
        s.uids = [19, 21, self.uid]
        s.want = [["CardMove", 8 << 16, 1+2*z, 1+2*GRAVE, 11] for z in (0, 2)]
        s.want.append(["CardMove", 5 << 16, 1+2*HAND+64, 5, 0])
        self.points = s.stack = [
            point(0, ("WaitInput", 2, 0, 2), command(HAND, 1, 6)),
            point(0, ("RunDialog", 3, 1, 0), ("DuelDlgSetResult", 1)),
            point(0, ("WaitInput", 8, 31, 2), command(0)),
            point(0, ("WaitInput", 8, 31, 2), command(2)),
            point(2, ("WaitInput", 7, 31, -1), command(2)),
            point(3, ("RunDialog", 4, 1, 0)),
        ]
        self.saved = s.stack[-1]
        self.saved.low[64:68] = bytes((11, 0, 1, self.uid >> 1))
        self.saved.low[32:36] = bytes((11, 0, 1, 15))
        s.keep, s.twig, s.back = lambda _: self.saved, deepcopy, self.restore
        self.materials = {0: 19, 2: 21}
        self.placed = self.uid
        s.uid = lambda p, z, i: (self.uid if (p, z, i) == (1, HAND, 1)
                                 else self.materials.get(z, 0) if s.cursor < 2 else self.placed)
        s.e = lambda api, p, z, i: 1 << (6 if z == HAND else 12)
        s.go, s.zone = self.go, lambda p, z: z*32
        s.word = self.read

    def restore(self, p):
        self.s.cursor, self.s.waiting = p.cursor, p.waiting

    def read(self, at):
        self.assertEqual(at, 76)
        return SimpleNamespace(value=self.count)

    def go(self, calls):
        i, s = len(self.events), self.s
        self.events.append(calls)
        self.assertIsNot(s.book, self.book)
        s.tributed.append((0, 99))
        s.book.changed = 1
        s.names.append((1, 11))
        self.restore(self.points[i+1])
        if i == 3:
            s.waiting = self.prompt

    def replay(self):
        s = self.s
        self.assertEqual(s.tributes(self.uid), 0)
        s.taken_down(0, self.uid)
        self.assertIs(s.book, self.book)
        self.assertIsNone(s.book.changed)
        self.assertEqual(s.tributed, [(0, self.uid)])
        self.assertEqual(s.names, [])
        self.assertIs(s.stack, self.points)
        self.assertEqual(s.cursor, 3)
        self.assertEqual(self.saved.low[44:46], b"\0\0")
        return int.from_bytes(self.saved.low[76:78], "little")

    def test_rebuilds_prompt_from_hand_and_uses_recorded_choices_once(self):
        self.points[2].ways.insert(0, [command(4)])
        self.points[2].n = 2
        self.assertEqual(self.replay(), 2)
        self.assertEqual(self.events, [p.ways[p.n-1] for p in self.points[:-1]])
        self.assertEqual(self.s.stats["Tributes counted afterwards"], 1)

    def test_zero_is_an_observed_result(self):
        self.saved.low[76:78] = b"\x02\0"
        self.count = 0
        self.assertEqual(self.replay(), 0)
        self.assertFalse(self.s.stats["Tributes not known any more"])

    def test_stale_placement_never_sent(self):
        self.prompt = self.points[4].waiting
        self.saved.low[76:78] = b"\x02\0"
        self.assertEqual(self.replay(), 2)
        self.assertEqual(len(self.events), 4)
        self.assertEqual(self.s.stats["Tributes not known any more"], 1)

    def test_another_destination_is_not_an_alternative(self):
        self.points[4].ways = [[command(0)]]
        self.assertEqual(self.replay(), 0)
        self.assertEqual(len(self.events), 4)

    def test_unanswered_material_and_unrelated_commands_are_not_replayed(self):
        for index, change in ((3, dict(n=0)), (0, dict(ways=[[command(HAND, 0, 6)]])),
                              (0, dict(ways=[[command(HAND, 1, 3)]])), (2, dict(waiting=None))):
            with self.subTest(change=change):
                p = self.points[index]
                original = vars(p).copy()
                vars(p).update(change)
                self.assertEqual(self.replay(), 0)
                self.assertFalse(self.events)
                vars(p).update(original)

    def test_unrelated_card_in_hand_or_on_field_cannot_donate_counters(self):
        self.placed = 31
        self.assertEqual(self.replay(), 0)
        self.assertEqual(len(self.events), 5)
        self.s.uid = lambda *_: 31
        self.assertEqual(self.replay(), 0)
        self.assertEqual(len(self.events), 5)

    def test_unchanged_material_prompt_with_different_occupant(self):
        self.materials[2] = 23
        self.assertEqual(self.replay(), 0)
        self.assertEqual(len(self.events), 3)

    def test_command_must_still_be_available_at_each_step(self):
        mask = self.s.e
        for stop in (0, 2, 3, 4):
            self.events.clear()
            self.s.e = lambda *args: 0 if len(self.events) == stop else mask(*args)
            self.assertEqual(self.replay(), 0)
            self.assertEqual(len(self.events), stop)

    def test_an_unverified_list_does_not_receive_recorded_indices(self):
        self.points[3].waiting = ("RunList", 1, 6, 0, 1)
        self.points[3].ways = [[("DuelListSetIndex", 1)]]
        self.assertEqual(self.replay(), 0)
        self.assertEqual(len(self.events), 3)

    def test_later_counter_change_survives(self):
        later = deepcopy(self.saved)
        later.low[76:78] = b"\x03\0"
        self.points.extend([later, deepcopy(self.saved)])
        self.assertEqual(self.replay(), 2)
        self.assertEqual(later.low[76:78], b"\x03\0")
        self.assertEqual(self.points[-1].low[76:78], b"\0\0")

    def test_contradiction_discards_temporary_state(self):
        def rejected(calls):
            self.go(calls)
            raise Lost("different public arrival")
        self.s.go = rejected
        self.assertEqual(self.replay(), 0)
        self.assertEqual(len(self.events), 1)

    def test_programming_errors_propagate_after_restoration(self):
        def broken(calls):
            self.go(calls)
            raise TypeError("check")
        self.s.go = broken
        with self.assertRaisesRegex(TypeError, "check"):
            self.s.taken_down(0, self.uid)
        self.assertEqual(self.s.cursor, 3)
        self.assertIs(self.s.book, self.book)
        self.assertEqual(self.s.names, [])
