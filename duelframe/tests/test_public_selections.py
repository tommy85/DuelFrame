"""Use confirmed actions and the order of visible survivors before trying other selections."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow.base import GRAVE, OUT
from duelframe.shadow.shadow import Shadow


class SettledSelection(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.next = s.cursor = 0
        s.him, s.me, s.stats = 1, 0, Counter()
        s.public = SimpleNamespace(chain=[], resolving=1, activating=dict(player=1, zone=3, card=9, uid=77))
        s.card = {10: 5, 20: 6, 30: 6, 40: 7, 50: 8}.__getitem__
        s.pile = lambda p, z: [10, 20, 30, 40, 50]
        s.uid = lambda p, z, i: s.pile(p, z)[i]
        self.items = [(5, 10, GRAVE), (6, 20, GRAVE), (6, 30, GRAVE)]
        s.want = [
            ["CardLockon", 0, 4 << 8 | GRAVE, 0, 0],
            ["ChainSet", 257, 3, 1, 9],
            ["ChainRun", 257, 3, 1, 9],
            ["ChainStep", 257, 3, 0, 9],
            ["ChainEnd", 257, 3, 1, 9],
            ["CardMove", 0, 4 << 6 | GRAVE << 1, OUT << 1, 5],
            ["CardMove", 3 << 16, 1 << 6 | GRAVE << 1, 2, 7],
        ]
        self.show([6, 8, 6])

    def show(self, names):
        cards = [dict(player=0, locate=GRAVE, index=i, card_id=c) for i, c in enumerate(names)]
        self.chain = [dict(number=1, player=1, zone=3, card=9, targets=[[0, GRAVE, 4]])]
        q = dict(frame=dict(board=dict(cards=cards)), facts=dict(chain=self.chain))
        self.s.asked = [dict(end=len(self.s.want), said=[q])]

    def test_the_only_visible_departure_already_accounts_for_the_paid_item(self):
        rows = [self.s.want[5], self.s.want[4]]
        selected = [(0, GRAVE, 1)]
        self.assertFalse(self.s.paid_grave_group(rows, selected))
        self.s.public.chain = [dict(number=1, state=1, card=9, player=1, zone=3)]
        self.assertTrue(self.s.paid_grave_group(rows, selected))
        self.assertFalse(self.s.paid_grave_group(rows, [(0, GRAVE, 2)]))
        self.assertFalse(self.s.paid_grave_group(rows, [(1, GRAVE, 1)]))
        self.assertFalse(self.s.paid_grave_group(rows[:-1], selected))
        self.s.public.resolving = 2
        self.assertFalse(self.s.paid_grave_group(rows, selected))

    def test_wrong_link_identity_or_departure_outside_the_pile_does_not_finish(self):
        rows = [self.s.want[5], self.s.want[4]]
        link = dict(number=1, state=1, card=9, player=1, zone=3)
        for invalid in (dict(zone=4), dict(card=8), dict(player=0), dict(number=2), dict(state=2)):
            self.s.public.chain = [{**link, **invalid}]
            self.assertFalse(self.s.paid_grave_group(rows, [(0, GRAVE, 1)]))
        self.s.public.chain = [link]
        self.assertFalse(self.s.paid_grave_group(rows, [(0, GRAVE, 6)]))
        rows[0][2] = 5 << 6 | GRAVE << 1
        self.assertFalse(self.s.paid_grave_group(rows, [(0, GRAVE, 1)]))

    def test_surviving_top_only_identifies_a_name(self):
        s = self.s
        self.assertEqual(s.surviving_target(self.items, s.want), 1)
        self.assertIsNone(s.surviving_target(self.items[:1], s.want))
        for names in ([6, 6, 8], [6, 8, 0], [8, 6, 6], [6, 8, 5]):
            self.show(names)
            self.assertIsNone(s.surviving_target(self.items, s.want))
        self.show([6, 8, 6])
        s.want[-1][3] = GRAVE << 1
        self.assertIsNone(s.surviving_target(self.items, s.want))

    def test_single_public_target_requires_a_unique_name_and_complete_order(self):
        s = self.s
        s.want = s.want[:2]
        offered = {(0, GRAVE, i) for i in range(5)}
        self.show([6, 6, 7, 8, 5])
        self.assertEqual(s.remaining_locks(offered), (0, GRAVE, 0))
        self.assertIsNone(s.remaining_locks(offered - {(0, GRAVE, 0)}))
        self.chain[0]["targets"] = []
        self.assertIsNone(s.remaining_locks(offered))
        for names in ([6, 7, 6, 8, 5], [5, 6, 7, 8, 6], [5, 6, 7, 8, 0]):
            self.show(names)
            self.assertIsNone(s.remaining_locks(offered))

    def test_public_flip_that_created_the_next_link_cannot_be_passed(self):
        s = self.s
        s.public.chain = [dict(number=1, state=0)]
        s.public.resolving = 0
        s.e = lambda key: 2
        s.battle_steps, s.stack = {}, []
        s.whose = lambda i: 3
        s.offers = lambda action: 0
        s.waiting = ("RunDialog", 4, 1, 2, 1)
        s.want = [["CardFlipTurn", 17, 1, 0, 9], ["CardHappen", 17, 9, 11 << 16, 9], ["ChainSet", 257, 8, 2, 9]]
        s.asked = [dict(end=3, ask=["RunDialog", 4, 1, 3])]
        self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])
        s.battle_steps[1] = (3, 2)
        self.assertEqual(s.ways()[0], [("DuelDlgSetResult", 0)])
        s.e = dict(DuelGetCurrentPhase=3, DuelGetCurrentStep=3, DuelGetCurrentDmgStep=2).__getitem__
        self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])
        s.public.chain[0]["state"] = 2
        self.assertEqual(s.ways()[0], [("DuelDlgSetResult", 0)])
        s.public.chain[0]["state"] = 0
        s.asked[0]["end"] = 2
        self.assertEqual(s.ways()[0], [("DuelDlgSetResult", 0)])
        s.asked[0]["end"] = 3
        s.want[-1][2] = 10
        self.assertEqual(s.ways()[0], [("DuelDlgSetResult", 0)])

    def test_a_single_target_must_preserve_previous_and_current_link_sources(self):
        s = self.s
        s.want = s.want[:2]
        offered = {(0, GRAVE, i) for i in range(5)}
        self.show([6, 6, 7, 8, 5])
        s.public.chain = [dict(number=1, uid=10, card=5)]
        self.assertIsNone(s.remaining_locks(offered))
        self.chain[0]["number"] = s.want[1][3] = 2
        self.chain.insert(0, dict(number=1, card=5, now=[0, GRAVE, 4]))
        self.assertEqual(s.remaining_locks(offered), (0, GRAVE, 0))
        for spot in (None, [1, GRAVE, 0], [0, GRAVE, 1]):
            self.chain[0]["now"] = spot
            self.assertIsNone(s.remaining_locks(offered))
        self.chain[0]["now"] = [0, GRAVE, 4]
        s.public.activating["uid"] = 20
        self.assertIsNone(s.remaining_locks(offered))
        s.public.activating = None
        self.assertIsNone(s.remaining_locks(offered))
