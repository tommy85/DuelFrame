"""Rebind monster shuffles when a later reveal settles a hidden departure."""
import collections
import struct
from types import SimpleNamespace
import unittest

from duelframe.shadow import base
from duelframe.shadow.shadow import Shadow


class ShuffledExit(unittest.TestCase):
    def test_late_monster_shuffle_replays_the_link_that_selected_the_departed_card(self):
        s = Shadow.__new__(Shadow)
        s.book = SimpleNamespace(first=[None, 0, 1], crossed=[(2, 1, 2)], changed=None)
        s.want = [
            ["CardMove", 0, 30, 0, 0], ["CardMove", 0, 30, 4, 0],
            ["MonstShuffle", 0, 5, 0, 0], ["ChainEnd", 0, 7, 1, 15],
            ["CardHappen", 5, 22, 1, 22], ["CardLockon", 0, 2, 0, 0],
            ["ChainSet", 1, 2, 1, 22], ["ChainRun", 1, 2, 1, 22],
            ["CardMove", 0, 4, base.OUT << 1, 0], ["ChainEnd", 1, 2, 1, 22],
        ]
        s.public = SimpleNamespace(chain=[])
        s.stats = collections.Counter()
        s.cursor = len(s.want)
        before = SimpleNamespace(cursor=4, low=bytearray(base.LOW), came=[2, 4, 0, 0], here={1: 2, 2: 4})
        last = SimpleNamespace(cursor=s.cursor, low=bytearray(base.LOW), came=before.came + [7, 4, 7, 7, 4, 7],
                               here={1: 2, 2: 4})
        s.stack = [before, last]
        for uid, name, index in [(2, 17, 0), (4, 28, 2)]:
            for point in s.stack:
                struct.pack_into("<H", point.low, base.IDS + 8 * uid, name)
                at = base.SLOTS[base.OUT][0] if point is last and uid == 4 else s.zone(0, index)
                struct.pack_into("<HH", point.low, at, name, uid << 7)
            before.low[s.zone(0, index) + 8] = name + 1
        self.assertIsNone(s.first_shuffled_exit(2, 2, 6))
        self.assertTrue(s.turn_about())
        self.assertEqual(s.book.changed, 4)
        self.assertEqual(before.low[s.zone(0, 0) + 8], 29)
        self.assertEqual(before.low[s.zone(0, 2) + 8], 18)
        self.assertFalse(s.turn_about())
