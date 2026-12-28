"""Arrival numbers distinguish copies with the same changed name."""
import unittest
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

from duelframe.shadow.base import GRAVE, OUT
from duelframe.shadow.rules import Rules


class ArrivalChoice(unittest.TestCase):
    def setUp(self):
        s = self.s = Rules()
        s.next, s.cursor = 0, 0
        self.pile = [7, 9, 11]
        s.card = {7: 100, 9: 100, 11: 300}.__getitem__
        s.seat = SimpleNamespace(pile_entry={7: 2, 9: 5, 11: 6})
        s.public = SimpleNamespace(chain=[])
        s.up = lambda p, i: 1
        s.stats = Counter()
        s.pile = lambda p, z: self.pile if p == 1 else []

    def observation(self, z, names, marks):
        cards = [dict(player=1, locate=z, index=i, card_id=m, face_up=True) for i, m in enumerate(names)]
        labels = [[1, z, i, 100, 101, entry] for i, entry in marks]
        link = dict(number=1, player=1, zone=16, card=44, state=0, targets=[[1, z, 2]])
        facts = dict(pile_names=labels, chain=[link])
        self.s.asked = [dict(end=2, said=[dict(frame=dict(board=dict(cards=cards)), facts=facts)])]
        return facts

    def test_only_missing_arrival_left_the_grave(self):
        self.s.want = [["CardMove", 0, 16545, 27, 100], ["ChainEnd", 257, 2, 1, 44]]
        for entry, expected in ((2, 9), (5, 7), (0, None), (3, None)):
            with self.subTest(entry=entry):
                self.observation(GRAVE, [100,300], [(0,entry)])
                self.assertEqual(self.s.entry_copy(1, GRAVE, 100, self.pile), expected)
        self.observation(GRAVE, [100,300], [])
        self.assertIsNone(self.s.entry_copy(1, GRAVE, 100, self.pile))

    def test_conflicting_evidence_across_prints(self):
        s = self.s
        s.want = [["CardMove", 0, 16545, 27, 100], ["ChainEnd", 257, 2, 1, 44]]
        rows = self.observation(GRAVE, [100, 300], [(0, 5)])["pile_names"]
        for i, entry in ((1, 5), (0, 6), (1, 2), (1, 0), (1., 6)):
            with self.subTest(i=i, entry=entry):
                rows.append([1, GRAVE, i, 300, 301, entry])
                self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))
                rows.pop()
        rows[0][2] = 0.
        self.assertIsNone(s.entry_copy(1, GRAVE, 100, self.pile))

    def test_only_one_pick_is_bound_to_the_departure(self):
        s = self.s
        s.want = [["CardMove", 0, 16545, 27, 100], ["ChainEnd", 257, 2, 1, 44]]
        self.observation(GRAVE, [100, 300], [(0, 5)])
        xs = [(100, 7, GRAVE), (100, 7, GRAVE), (100, 9, GRAVE)]
        self.assertEqual(s.copies(xs, [2]), [0])
        s.entry_copy = Mock(side_effect=AssertionError("cannot identify a group from one exit"))
        s.departed_copy = s.interrupted_target = s.shifted_grave_copy = lambda *a: None
        s.pending_sources = s.rows = lambda *a: []
        s.misplaced = lambda *a: 0
        self.assertEqual(s.copies(xs, [0, 2]), [0, 2])

    def test_check_chain_source_and_orientation(self):
        s = self.s
        s.want = [["CardLockon", 1, 2 << 8 | OUT, 0, 0], ["ChainSet", 257, 16, 1, 44]]
        for key, value in (("number", 2), ("state", 2), ("player", 0), ("zone", 7), ("card", 55)):
            self.observation(OUT, [100, 300, 100], [(0, 5), (2, 2)])["chain"][0][key] = value
            self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        self.observation(OUT, [100, 300, 100], [(0, 5), (2, 2)])
        s.want[0][-1] = 300
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        s.want[0] = ["CardMove", 0, 16547, 27, 100]
        self.observation(OUT, [100, 300], [(0, 5)])
        self.assertEqual(s.entry_copy(1, OUT, 100, self.pile), 7)
        s.up = lambda p, i: 0
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))

    def test_public_last_slot_identifies_the_promoted_target(self):
        s = self.s
        s.want = [["CardLockon", 1, 2 << 8 | OUT, 0, 0], ["ChainSet", 257, 16, 1, 44]]
        self.observation(OUT, [100,300,100], [(0,5),(2,2)])
        self.assertEqual(s.entry_copy(1, OUT, 100, self.pile), 7)
        s.asked[0]["said"][0]["facts"]["chain"][0]["targets"] = []
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        self.observation(OUT, [100,300,100], [(0,2),(2,2)])
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
        self.observation(OUT, [100,100,300], [(0,2),(1,5)])
        self.assertIsNone(s.entry_copy(1, OUT, 100, self.pile))
