"""A public Tribute cost follows the selected slot through a hand shuffle."""
from collections import Counter
import unittest

from duelframe.shadow.base import FILLER, HAND, MONSTER
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class TributeAfterShuffle(unittest.TestCase):
    def prepare(self, count, sample=MONSTER, *, shown=False, named=False, legal=True):
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor = 1, 0, 3
        s.shown, s.stats = ({4: sample} if shown else {}), Counter()
        b = s.book = Ledger(lambda *_: True)
        old = [b.new(0), b.new(1)]
        b.learn(old[0], 31)
        if named:
            b.learn(old[1], sample)
        mixed = b.mix(2, old)
        b.at[0, HAND] = mixed[:]
        b.rows = [None, None, ["HandShuffle", 0, 0, 0, 0]]
        b.about = [*old, 0]
        cost = [["CardMove", 8 << 16, i << 1, 16 << 1, i + 23] for i in range(count)]
        b.read(cost + [["CardMove", 5 << 16, HAND << 1, 4, 0]])
        self.pile = [2, 4]
        self.names = {2: 31, 4: sample}
        s.way = lambda u, n=None: u // 2
        s.uid = lambda p, z, i: self.pile[i]
        s.card, s.name = self.names.__getitem__, self.names.__setitem__
        s.e = lambda api, *args: 2 if api == "DuelGetCardNum" else (1 << 6 if legal and args[-1] == 1 else 0)
        s.exchange = lambda p, z, i, j: self.pile.reverse()
        return ((0, HAND, 0), (6,), 0, count)

    def test_anonymous_legal_replacement_takes_the_observed_cost_but_no_name(self):
        for cost in (1, 2):
            with self.subTest(cost=cost):
                act = self.prepare(cost)
                self.assertTrue(self.s.twin(act))
                self.assertEqual(self.pile, [4, 2])
                self.assertEqual(self.names, {2: 31, 4: FILLER["m" + str(cost)]})
                self.assertEqual(self.s.book.card(3 + cost), (0, 2))
                self.assertEqual(self.s.book.label(1), 31)

    def test_do_not_replace_a_known_card_or_an_existing_material_constraint(self):
        for opts in ({"named": True}, {"shown": True}, {"sample": FILLER["m1"]}):
            with self.subTest(opts=opts):
                act = self.prepare(2, **opts)
                before = self.names.copy()
                self.assertTrue(self.s.twin(act))
                self.assertEqual(self.names, before)

    def test_no_tribute_or_no_legal_command(self):
        act = self.prepare(0)
        self.assertTrue(self.s.twin(act))
        self.assertEqual(self.names[4], MONSTER)
        act = self.prepare(2, legal=False)
        self.assertFalse(self.s.twin(act))
        self.assertEqual(self.pile, [2, 4])
        self.assertEqual(self.names[4], MONSTER)

    def test_a_conflicting_pre_shuffle_history_rolls_back_the_exchange(self):
        act = self.prepare(2)
        book = self.s.book
        book.kind[book.ways[2][0]] = "b"
        ways = [list(path) for path in book.ways]
        owners = list(book.of)
        self.assertFalse(self.s.twin(act))
        self.assertEqual(book.ways, ways)
        self.assertEqual(book.of, owners)
        self.assertEqual(self.pile, [2, 4])
        self.assertEqual(self.names[4], MONSTER)
        self.assertFalse(self.s.stats)
