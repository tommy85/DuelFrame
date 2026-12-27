"""Resolve public Graveyard copies from later events within a single observation."""
from collections import Counter
from unittest.mock import patch
import unittest

from duelframe.shadow import rules
from duelframe.shadow.base import DECK, GRAVE, OUT
from duelframe.shadow.shadow import Shadow


def grave(index):
    return index << 6 | GRAVE << 1


def clear(names):
    return [["CardMove", 0, grave(len(names) - i - 1), i << 6 | OUT << 1, c]
            for i, c in enumerate(reversed(names))]


class RevivedSource(unittest.TestCase):
    def setUp(self):
        self.pile = [8, 7, 9, 2, 7, 5]
        self.events = [
            ["CardHappen", grave(5), 7, 12 << 16, 7],
            ["ChainSet", 0, GRAVE, 1, 7],
            ["ChainRun", 0, GRAVE, 1, 7],
            ["ChainStep", 0, GRAVE, 0, 7],
            ["CardMove", 3 << 16, grave(5), 4, 7],
            ["RunSpSummon", 4, 0, 0, 7],
            ["ChainEnd", 0, GRAVE, 1, 7],
            ["CardLockon", 0, 4 << 8 | GRAVE, 1, 0],
            ["CardMove", 0, grave(4), 28, 9],
            ["CardMove", 0, 2, grave(4), 10],
        ]

    def index(self, end):
        return Shadow.revived_before_clear(0, 7, self.pile, self.events + end)

    def test_the_surviving_order_identifies_the_copy_before_other_cards_leave_and_enter(self):
        self.assertEqual(self.index(clear([8, 2, 7, 5, 10])), 1)
        self.assertEqual(self.index(clear([8, 7, 2, 5, 10])), 4)
        self.pile = [8, 7, 9, 7, 2, 5]
        self.assertIsNone(self.index(clear([8, 7, 2, 5, 10])))

    def test_a_partial_transfer_or_inconsistent_entry_cannot_identify_the_copy(self):
        end = clear([8, 7, 2, 5, 10])
        self.assertIsNone(self.index(end[:-1]))
        for i, field, invalid in ((1, 3, 2), (2, 4, 5), (4, 4, 8), (5, 1, 6),
                                  (7, 3, 0), (8, 4, 7), (9, 3, grave(3)),
                                  (9, 4, 7), (10, 2, grave(3)), (11, 4, 0)):
            with self.subTest(i=i, field=field):
                rows = [list(r) for r in self.events + end]
                rows[i][field] = invalid
                self.assertIsNone(Shadow.revived_before_clear(0, 7, self.pile, rows))

    def test_a_second_graveyard_activation_invalidates_the_order(self):
        self.events.append(["CardHappen", grave(4), 7, 12 << 16, 7])
        self.assertIsNone(self.index(clear([8, 2, 7, 5, 10])))


class RitualCopies(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.cursor, s.stats = 4, Counter()
        s.uids = [18, 18, 18, 20]
        s.card = {18: 7, 20: 7}.__getitem__
        s.paired = lambda n: 6 if n == 4 else None
        s.want = [
            ["RunSpSummon", 2, 0, 0, 7],
            ["CutinSuccess", 0, 0, 5, 7],
            ["CardMove", 0, 2, grave(0), 7],
            ["CardMove", 8 << 16, DECK << 1, grave(1), 7],
            ["CardLockon", 0, 1 << 8 | GRAVE, 1, 0],
            ["CardMove", 8 << 16, 26, grave(2), 8],
            ["CardMove", 3 << 16, grave(1), 4, 7],
            ["RunSpSummon", 4, 0, 0, 7],
            ["CutinSuccess", 0, 0, 5, 7],
            ["PhaseChange", 0, 3, 0, 0],
            ["CardMove", 3 << 16, grave(0), 2, 7],
            ["RunSpSummon", 2, 0, 0, 7],
            ["CutinSuccess", 0, 0, 4, 7],
        ]

    def candidate(self):
        with patch.object(rules, "RITUAL_MONSTERS", {7}):
            return self.s.ritual_copy(0, 7, [18, 20])

    def test_the_ritual_summon_leaves_the_previously_summoned_copy_eligible(self):
        self.assertEqual(self.candidate(), 20)

    def test_the_success_callback_must_belong_to_that_same_instance(self):
        for uid in (20, 0):
            with self.subTest(uid=uid):
                self.s.uids[1] = uid
                self.assertIsNone(self.candidate())

    def test_a_replacement_or_two_ordinary_revivals_do_not_identify_the_source(self):
        for i, field, value in ((1, 3, 4), (3, 2, 26), (6, 2, grave(0)), (8, 3, 4), (12, 3, 5)):
            old = self.s.want[i][field]
            self.s.want[i][field] = value
            with self.subTest(i=i):
                self.assertIsNone(self.candidate())
            self.s.want[i][field] = old
        self.s.want.insert(9, ["CardMove", 0, 4, grave(2), 7])
        self.assertIsNone(self.candidate())
        self.s.want[9][-1] = 0
        self.assertIsNone(self.candidate())
