"""A later hand disclosure must not change an unresolved chain's source."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow.shadow import Shadow


class PendingSource(unittest.TestCase):
    def prepare(self, row, uid=7, changed=None, *, continuous=False, unnumbered=False, number=1):
        s = self.s = Shadow.__new__(Shadow)
        s.want = [
            ["ChainEnd", 0, 2, 1, 2],
            ["HandShuffle", 1, 0, 0, 0],
            ["CardHappen", 27, 31, 11 << 16, 31],
            ["ChainSet", 1, 13, 1, 31],
            ["HandShuffle", 1, 0, 0, 0],
            ["CardHappen", 3, 33, 11 << 16, 33],
            ["ChainSet", 1, 1, 2, 33],
        ]
        came = [0, 0, 7, 7, 0, 11, 11]
        if continuous:
            s.want.insert(5, ["CardHappen", 27, 31, 0, 31])
            came.insert(5, 7)
        if unnumbered:
            s.want[2:4] = [["CardMove", 4 << 16, 27, 17, 31],
                           ["CardHappen", 17, 31, 0, 31], ["ChainSet", 1, 8, 1, 31]]
            came.insert(2, 7)
        s.stats, s.cursor = Counter(), len(s.want)
        s.public = SimpleNamespace(chain=[dict(uid=uid, number=number), dict(uid=11, number=2)])
        s.book = SimpleNamespace(first=[None, 0, 0], crossed=[(row, 1, 2)], changed=changed)
        s.crossing_owner = lambda at, w: 5 + 2*w
        s.stack = [SimpleNamespace(cursor=s.cursor, came=came, low=[], here={})]
        s.cross = lambda *args: None
        self.assertTrue(s.turn_about())
        self.assertFalse(s.turn_about())
        return s

    def test_shuffle_after_previous_link_precedes_the_pending_activation(self):
        s = self.prepare(1)
        self.assertEqual(s.book.changed, 1)
        self.assertEqual(s.stack[-1].came[2], 9)
        self.assertEqual(s.stack[-1].came[5], 11)

    def test_earlier_rebuild_point_is_preserved(self):
        self.assertEqual(self.prepare(1, changed=0).book.changed, 0)

    def test_later_shuffle_cannot_reassign_an_earlier_source(self):
        s = self.prepare(4)
        self.assertIsNone(s.book.changed)
        self.assertEqual(s.stack[-1].came[2], 7)

    def test_an_unrelated_pending_activation_needs_no_replay(self):
        self.assertIsNone(self.prepare(1, uid=13).book.changed)
        self.assertIsNone(self.prepare(1, number=3).book.changed)

    def test_a_continuous_effect_does_not_reopen_an_earlier_link(self):
        self.assertIsNone(self.prepare(4, continuous=True).book.changed)

    def test_unnumbered_spell_activation_still_has_a_matching_link(self):
        self.assertEqual(self.prepare(1, unnumbered=True).book.changed, 1)
