"""Ordering evidence across multiple public graveyard selections."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow.base import DECK, EXTRA, GRAVE, HAND, OUT
from duelframe.shadow.shadow import Shadow


def grave(i, player=0):
    return player | GRAVE << 1 | i << 6 | 1 << 14


def target(top):
    return ["CardLockon", 0, GRAVE | top << 8, 0, 0]


class GraveEvidence(unittest.TestCase):
    def setUp(self):
        self.shadow = Shadow.__new__(Shadow)
        self.shadow.next, self.shadow.cursor, self.shadow.asked = 0, 0, []
        self.shadow.pile = lambda p, z: [2, 4, 6, 8] if (p, z) == (0, GRAVE) else []
        self.items = [(11, 2, GRAVE), (12, 4, GRAVE), (13, 6, GRAVE), (14, 8, GRAVE)]
        self.shadow.card = {u: n for n, u, _ in self.items}.__getitem__
        self.overlap = [
            target(3), target(3), ["ChainSet", 1, GRAVE, 2, 21],
            ["CardHappen", grave(4, 1), 22, 0, 22],
            ["CardMove", 1 << 24, grave(4, 1), OUT << 1 | 1, 22],
            target(3), target(3), target(3), ["ChainSet", 1, GRAVE, 3, 22],
            ["ChainRun", 1, GRAVE, 3, 22], ["ChainStep", 1, GRAVE, 0, 22],
            ["CardMove", 0, grave(3), DECK << 1, 13],
            ["CardMove", 0, grave(2), DECK << 1, 14],
            ["CardMove", 0, grave(1), DECK << 1, 12],
            ["DeckShuffle", 0, 0, 0, 0], ["ChainEnd", 1, GRAVE, 3, 22],
            ["ChainRun", 1, GRAVE, 2, 21], ["ChainStep", 1, GRAVE, 0, 21],
            ["ChainEnd", 1, GRAVE, 2, 21],
        ]

    def test_higher_link_has_taken_the_entire_group(self):
        def choose():
            return self.shadow.covered_targets(self.items, self.overlap[:2], self.overlap)

        self.assertEqual(choose(), [1, 3])
        for boundary in (3, 4, 5):
            self.shadow.asked = [dict(end=boundary)]
            self.assertIsNone(choose())
        self.shadow.asked = [dict(end=6)]
        self.assertEqual(choose(), [1, 3])
        self.shadow.asked = [dict(end=len(self.overlap))]
        for i, field, change in [(5, 1, 1), (9, 3, 4), (9, 4, 99), (18, 1, 0),
                                 (10, 2, 0), (11, 3, HAND << 1),
                                 (12, 2, grave(1)), (13, 4, 0), (15, 3, 1),
                                 (17, 0, "CardDisable"), (18, 3, 1)]:
            with self.subTest(i=i):
                before = self.overlap[i][field]
                self.overlap[i][field] = change
                self.assertIsNone(choose())
                self.overlap[i][field] = before
        self.items[0] = self.items[1]
        self.assertIsNone(choose())
        self.items[0] = (11, 2, GRAVE)
        self.overlap.pop()
        self.assertIsNone(choose())

    def test_non_top_summon_identifies_two_different_earlier_departures(self):
        names = [11, 12, 13, 14, 12, 11, 13, 15]
        rows = [
            target(7), ["CardMove", 1 << 26, grave(7), DECK << 1, 15],
            ["CardMove", 0, grave(6), EXTRA << 1, 11],
            ["CardMove", 0, 8, grave(6), 16],
            ["CardHappen", grave(6), 16, 0, 16], target(6),
            ["CardMove", 1 << 26, grave(6), DECK << 1, 16],
            ["CardMove", 0, grave(5), DECK << 1, 12],
            ["CardMove", 3 << 16, grave(0), 4, 13],
        ]
        self.shadow.paired = {0: 2, 5: 7}.get
        bind = self.shadow.shifted_grave_copy
        self.assertEqual(bind(0, 11, names, rows), 0)
        self.assertEqual(bind(0, 12, names, rows), 1)
        self.assertIsNone(bind(0, 11, names, rows[:-1]))
        rows[-1][2] = grave(1)  # either return can have shifted this slot
        self.assertIsNone(bind(0, 11, names, rows))
        rows[-1][2] = grave(0)
        for i, field, change in [(0, 1, 1), (1, 4, 0), (2, 3, HAND << 1),
                                 (3, 3, grave(2)), (4, 0, "TurnChange"),
                                 (5, 2, GRAVE), (8, 2, grave(4)), (8, 3, GRAVE << 1)]:
            with self.subTest(i=i):
                before = rows[i][field]
                rows[i][field] = change
                self.assertIsNone(bind(0, 11, names, rows))
                rows[i][field] = before

    def test_new_arrival_cannot_clear_a_promoted_source(self):
        self.shadow.paired = {0: 1}.get
        rows = [
            target(4), ["CardMove", 0, grave(4), DECK << 1, 11],
            ["CardHappen", grave(3), 14, 0, 14],
            ["CardMove", 0, 8, grave(4), 16],
            ["CardMove", 0, grave(4), DECK << 1, 16],
            ["CardMove", 3 << 16, grave(1), 4, 13],
        ]
        self.assertIsNone(self.shadow.shifted_grave_copy(0, 11, [14, 11, 13, 11, 15], rows))

    def test_later_evidence_cannot_reserve_the_only_matching_copy(self):
        s = self.shadow
        s.cursor, s.want, s.uids, s.him = 0, [], [], 0
        s.card = {2: 11, 4: 12, 6: 13, 8: 14, 10: 11}.__getitem__
        s.e = lambda *a: 4
        s.pile = lambda *a: [8, 4, 6, 2]
        s.uid = lambda p, z, i: s.pile(p, z)[i]
        rows = [["CardMove", 0, grave(3), HAND << 1, 11],
                ["ChainEnd", 0, 0, 1, 23]]
        self.assertEqual(s.chosen(self.items, rows, [10, 2]), [0])
        self.assertEqual(s.chosen(self.items, rows, [10, 2], taken=[2]), [])
        for index in (1, 4):
            rows[0][2] = grave(index)
            self.assertEqual(s.chosen(self.items, rows, [10, 2]), [])
        rows[0][2] = grave(3)
        rows[0][3] |= 1
        self.assertEqual(s.chosen(self.items, rows, [10, 2]), [])
        rows[0][3] &= ~1
        s.pile = lambda *a: [10]
        self.assertEqual(s.chosen(self.items, rows, [10, 2]), [])

    def test_tribute_appended_after_the_lock_does_not_hide_the_departing_copy(self):
        s = self.shadow
        names = [15, 31, 15, 24]
        s.want = [
            ["CardLockon", 0, GRAVE | 3 << 8, 1, 0],
            ["CardMove", 8 << 16, 2, grave(4), 8],
            ["CardMove", 3 << 16, grave(3), 2, 15],
            ["RunSpSummon", 2, 0, 0, 15],
            ["CutinSuccess", 0, 0, 5, 15],
            ["ChainEnd", 0, 9, 1, 12],
            ["CardMove", 12 << 16, 18, grave(4), 12],
        ]
        public = [dict(player=0, locate=GRAVE, index=i, card_id=v) for i, v in enumerate([31, 15, 24, 8, 12])]
        s.asked = [dict(end=len(s.want), said=[dict(frame=dict(board=dict(cards=public)))])]
        self.assertEqual(s.departed_copy(0, GRAVE, 15, names), 0)
        public[0]["card_id"], public[1]["card_id"] = 15, 31
        self.assertEqual(s.departed_copy(0, GRAVE, 15, names), 2)
        for i, k, bad in ((0, 1, 1), (0, 2, GRAVE), (0, 3, 0), (1, 4, 0),
                          (1, 3, grave(2)), (2, 2, grave(1)), (6, 4, 16)):
            original = s.want[i][k]
            s.want[i][k] = bad
            self.assertIsNone(s.departed_copy(0, GRAVE, 15, names))
            s.want[i][k] = original
        s.want[2][3] = s.want[3][1] = 2 | 1 << 6
        self.assertIsNone(s.departed_copy(0, GRAVE, 15, names))

    def test_field_target_between_two_locks_keeps_the_lower_source_bound(self):
        s = self.shadow
        pile = [2, 4, 6, 8, 10, 12]
        s.pile = lambda p, z: pile if (p, z) == (0, GRAVE) else []
        s.card = dict(zip(pile, (7, 8, 9, 10, 11, 8))).__getitem__
        s.public = SimpleNamespace(chain=[dict(number=1, uid=10, card=11), dict(number=2, uid=12, card=8)],
                                   activating=dict(player=0, zone=6, uid=14, card=12))
        links = [
            dict(number=1, card=11, now=[0, 16, 2]),
            dict(number=2, card=8, now=[0, 16, 3]),
            dict(number=3, player=0, zone=6, card=12, targets=[[1, 4, 0], [0, 16, 5]]),
        ]
        public = [dict(player=0, locate=GRAVE, index=i, card_id=v) for i, v in enumerate([9, 10, 11, 8, 8, 7])]
        s.want = [target(5), ["CardLockon", 1, 4, 0, 0], target(5), ["ChainSet", 0, 6, 3, 12]]
        s.asked = [dict(end=4, said=[dict(frame=dict(board=dict(cards=public)), facts=dict(chain=links))])]
        options = {(0, GRAVE, i) for i in (0, 1, 3, 4, 5)}
        self.assertEqual(s.remaining_locks(options), (0, GRAVE, 1))
        self.assertIsNone(s.remaining_locks(options - {(0, GRAVE, 1)}))
        s.him, s.me, s.stack, s.stats, s.say = 0, 1, [], Counter(), None
        s.public.said = dict(text=94)
        s.waiting = ("RunList", 0, 39, 0, 0)
        s.whose = lambda n: 0
        s.items = lambda: [[s.card(u), u, GRAVE] for u in [2, 8, 10, 4, 12]]
        s.e = SimpleNamespace(list=lambda: dict(min=1, max=1, multi=False))
        self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1), ("DuelListSetCardExData", 3, 1),
                                     ("DuelListSetIndex", 3)]])
        for i, field, change in ((1, 0, "CardMove"), (1, 2, OUT), (1, 3, 2),
                                 (2, 2, GRAVE), (3, 4, 4)):
            original = s.want[i][field]
            s.want[i][field] = change
            self.assertIsNone(s.remaining_locks(options))
            s.want[i][field] = original
        links[1]["now"] = [0, 16, 0]
        self.assertIsNone(s.remaining_locks(options))
