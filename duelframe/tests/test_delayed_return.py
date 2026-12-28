"""A return covering two players must not establish an unobserved second return."""
from collections import Counter
from types import SimpleNamespace
import struct
import unittest

from duelframe.shadow.base import IDS, LOW, NODES, OUT, SLOTS
from duelframe.shadow.shadow import Shadow


class ReturnAfterResponses(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.stats = 1, 0, Counter()
        s.want = [
            ["CardLockon", 0, 1 << 8 | OUT, 0, 0],
            ["ChainSet", 0, OUT, 2, 222],
            ["ChainRun", 0, OUT, 2, 222],
            ["ChainStep", 0, OUT, 0, 222],
            ["CardMove", 0, 16482, 26, 222],
            ["ChainEnd", 0, OUT, 2, 222],
            ["CardHappen", 37, 77, 0, 77],
            ["CardMove", 0, 16419, 16389, 77],
            ["CardMove", 0, 16418, 49160, 222],
        ]
        s.cursor, s.uids = 6, [14, 18, 18, 0, 14, 18]
        s.card = {0: 0, 14: 222, 18: 222, 21: 77}.__getitem__
        s.uid = lambda player, zone, i: {(0, OUT, 0): 18, (1, OUT, 0): 21}.get((player, zone, i), 0)
        s.next, s.asked = 0, [dict(end=6, ask=["WaitInput", 4]), dict(end=7, ask=["WaitInput", 7])]
        self.original = SimpleNamespace(cursor=0, why="RunList 0 6", offer=[14], low=bytearray(LOW),
                                        n=1, ways=[[("DuelListSetCardExData", 0, 1), ("DuelListSetIndex", 0)]])
        self.point = SimpleNamespace(cursor=6, why="mine", low=bytearray(LOW))
        s.stack = [self.original, SimpleNamespace(cursor=2, why="mine"), self.point]
        self.at = NODES + 16
        s.records = lambda head: [self.at] if head == s.players(1) else []
        for i, uid in enumerate((14, 18)):
            for at in (SLOTS[OUT][0]+4*i, IDS+8*uid):
                struct.pack_into("<HBB", self.original.low, at, 222, uid & 1, uid >> 1)
        struct.pack_into("<HHIHH", self.original.low, self.at, 77, 513, 14 << 4 | 3, 77, 149)
        struct.pack_into("<HHIHH", self.point.low, self.at, 77, 513, 1, 77, 149)

    def restore(self):
        return self.s.return_slot(self.point, 1, 77, 0, 222, 18)

    def test_only_the_publicly_returned_instance_is_rebound(self):
        expected = self.point.low.copy()
        struct.pack_into("<I", expected, self.at+4, 18 << 4 | 3)
        self.assertTrue(self.restore())
        self.assertEqual(self.point.low, expected)
        self.assertFalse(self.restore())

    def test_other_seat_only_or_wrong_link_and_slot(self):
        s = self.s
        original = self.point.low.copy()
        for row, col, wrong in ((0, 2, OUT), (2, 3, 1), (3, 3, 1), (4, 2, 98),
                                (6, 4, 88), (7, 4, 99), (7, 3, 16453),
                                (8, 2, 16482), (8, 3, 49161), (8, 3, 49224), (8, 4, 224)):
            with self.subTest(row=row, col=col):
                old = s.want[row][col]
                s.want[row][col] = wrong
                self.assertFalse(self.restore())
                s.want[row][col] = old
        s.uids[0] = 18
        self.assertFalse(self.restore())
        s.uids[0] = 14
        self.original.offer.clear()
        self.assertFalse(self.restore())
        self.original.offer.append(14)
        s.want.pop()
        self.assertFalse(self.restore())
        self.assertEqual(self.point.low, original)

    def test_history_must_also_prove_the_same_name_and_selection(self):
        for where in (IDS + 8 * 14, SLOTS[OUT][0]):
            struct.pack_into("<H", self.original.low, where, 333)
        self.assertFalse(self.restore())
        for where in (IDS + 8 * 14, SLOTS[OUT][0]):
            struct.pack_into("<H", self.original.low, where, 222)
        self.s.asked[-1]["ask"] = ["RunDialog", 6]
        self.assertFalse(self.restore())
        self.s.asked[-1]["ask"] = ["WaitInput", 7]
        self.original.offer.insert(0, 16)
        self.assertFalse(self.restore())

    def test_missing_intermediate_checkpoint_cannot_relax_return_evidence(self):
        self.s.stack = [self.original, self.point]
        original = self.point.low.copy()
        self.s.want.pop(7)
        self.assertFalse(self.restore())
        self.assertEqual(self.point.low, original)

    def test_first_material_selected_after_resolution_still_has_a_direct_exit(self):
        self.original.cursor = 4
        self.s.stack = [self.original, self.point]
        self.s.want.pop(7)
        self.assertTrue(self.restore())
