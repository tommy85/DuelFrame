"""Counter payments with delayed public removal events."""
import unittest
from types import SimpleNamespace

from duelframe.shadow.rules import Rules


class CounterPayment(unittest.TestCase):
    def setUp(self):
        self.s = Rules()
        self.s.him = 1
        self.s.next = self.s.cursor = 0
        self.s.public = SimpleNamespace(said=dict(text=1, mix=[[1, 284], [8, 3]]))
        self.slot = 1, 11, 0
        self.there = {self.slot: self.slot, (1, 7, 0): (1, 7, 0)}
        self.pay = ["ManaSet", 1 | 11 << 8, -1, 70, 0]
        self.rows = [["BattleRun", 0, 0, 256, 0], self.pay, self.pay, self.pay]
        self.s.e = lambda key, *args: 3 if (key, *args) == ("DuelGetThisCardCounter", 1, 11, 70) else 0

    def payment(self, rows, taken=(), *, end=None, there=None):
        self.s.want = rows
        self.s.asked = [dict(end=len(rows) if end is None else end)]
        return self.s.counter_payment(self.there if there is None else there, taken)

    def test_same_legal_card_for_every_announced_unit(self):
        for rows in (self.rows, self.rows[1:]):
            for n in range(3):
                self.assertEqual(self.payment(rows, [self.slot] * n), self.slot)
            self.assertIsNone(self.payment(rows, [self.slot] * 3))

    def test_never_reads_past_the_next_question_and_has_no_fixed_row_limit(self):
        self.assertEqual(self.payment([*self.rows, self.pay], end=4), self.slot)
        self.assertIsNone(self.payment([*self.rows, self.pay]))
        self.s.public.said["mix"][1][1] = 81
        self.s.e = lambda *args: 81
        self.assertEqual(self.payment([self.pay]*81), self.slot)
        self.assertIsNone(self.payment([self.pay]*82))

    def test_requires_complete_matching_evidence(self):
        for replacement in (["ChainRun", 1, 3, 1, 0], ["ManaSet", 1 | 7 << 8, -1, 70, 0],
                            ["ManaSet", 1 | 11 << 8, 1, 70, 0], ["ManaSet", 1 | 11 << 8, -1, 16, 0]):
            self.assertIsNone(self.payment([*self.rows[:-1], replacement]))
        self.assertIsNone(self.payment(self.rows, there={}))
        self.assertIsNone(self.payment(self.rows, [(1, 7, 0)]))
        self.assertIsNone(self.payment(self.rows[:-1]))
        self.assertIsNone(self.payment(self.rows, end=3))
        self.s.e = lambda *args: 2
        self.assertIsNone(self.payment(self.rows))
        self.s.public.said = None
        self.assertIsNone(self.payment(self.rows, [self.slot]))
