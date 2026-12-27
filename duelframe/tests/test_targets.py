"""Public pile ordering for targets and intervening chain links."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow.shadow import Shadow


class InterveningCopy(unittest.TestCase):
    def setUp(self):
        s = self.shadow = Shadow.__new__(Shadow)
        s.cursor = 0
        s.stats = Counter()
        s.pile = lambda p, z: [60, 80, 90] if (p, z) == (0, 16) else []
        s.want = [
            ["CardLockon", 0, 2 << 8 | 16, 0, 0],
            ["CardLockon", 0, 2 << 8 | 16, 0, 0],
            ["ChainSet", 0, 9, 1, 7],
            ["CardMove", 0, 6 << 1, 3 << 6 | 16 << 1, 6],
            ["CardMove", 0, 2 << 6 | 16 << 1, 15 << 1, 6],
            ["CardMove", 0, 1 << 6 | 16 << 1, 15 << 1, 6],
        ]
        s.whose = lambda i: 98 if i == 3 else 0
        s.pairs = {0: 4, 1: 5}
        self.cards = [(6, 60, 16), (6, 90, 16), (8, 80, 16)]

    def test_anchor_reserves_the_other_target_even_when_it_is_listed_first(self):
        s = self.shadow
        for cards in (self.cards, self.cards[::-1]):
            for order in ([98, 60], [60, 98]):
                expected = [90 if u == 98 else u for u in order]
                s.bind_promoted_copies(cards, [4, 5], order)
                self.assertEqual(order, expected)
                indices = s.chosen(cards, s.want[:2], order)
                self.assertEqual([cards[i][1] for i in indices], expected)

    def test_other_pile_incomplete_exit_or_extra_candidate_cannot_identify_a_copy(self):
        s = self.shadow
        for cards, moves in ((self.cards, [4, None]), (self.cards, [4, 4]),
                             (self.cards[:1], [4, 5]), (self.cards[:2] + [(6, 80, 16)], [4, 5])):
            ids = [98, 60]
            s.bind_promoted_copies(cards, moves, ids)
            self.assertEqual(ids, [98, 60])
        s.want[3][3] |= 1
        ids = [98, 60]
        s.bind_promoted_copies(self.cards, [4, 5], ids)
        self.assertEqual(ids, [98, 60])

    def test_an_unknown_or_unrelated_arrival_does_not_bind_an_instance(self):
        for order in ([0, 60], [88, 60], [98, 88], [98, 0], [80, 60]):
            ids = list(order)
            self.shadow.bind_promoted_copies(self.cards, [4, 5], ids)
            self.assertEqual(ids, order)
        self.assertFalse(self.shadow.stats)

    def test_another_named_target_reserves_its_instance_for_the_whole_list(self):
        s = self.shadow
        s.want.insert(2, s.want[0].copy())
        s.want.append(["CardMove", 0, 16 << 1, 15 << 1, 8])
        s.whose = lambda i: 98 if i == 4 else 0
        for order in ([98, 60, 90], [98, 60, 60], [98, 60, 98]):
            ids = list(order)
            s.bind_promoted_copies(self.cards, [5, 6, 7], ids)
            self.assertEqual(ids, order)
        self.assertFalse(s.stats)
        ids = [98, 60, 80]
        s.bind_promoted_copies(self.cards, [5, 6, 7], ids)
        self.assertEqual(ids, [90, 60, 80])

    def test_reordering_a_pile_is_not_an_exit(self):
        s = self.shadow
        s.want[4][3] = 16 << 1
        ids = [98, 60]
        s.bind_promoted_copies(self.cards, [4, 5], ids)
        self.assertEqual(ids, [98, 60])
        self.assertFalse(s.stats)


class TargetGroup(unittest.TestCase):
    def setUp(self):
        s = self.shadow = Shadow.__new__(Shadow)
        s.next = s.cursor = 0
        self.pile = [50, 60, 70, 80, 90]
        s.pile = lambda p, z: self.pile
        s.card = {50: 5, 60: 6, 70: 7, 80: 8, 90: 6}.__getitem__
        self.links = [
            dict(number=1, card=8, now=[1, 16, 1]),
            dict(number=2, card=6, now=[1, 16, 3]),
            dict(number=3, player=1, zone=2, card=9, targets=[[1, 16, 4]]),
        ]
        s.public = SimpleNamespace(chain=[dict(number=1, uid=80, card=8), dict(number=2, uid=90, card=6)])
        self.cards = [dict(player=1, locate=16, index=i, card_id=name) for i, name in enumerate([7, 8, 6, 6, 5])]
        s.asked = [dict(end=4, said=[dict(frame=dict(board=dict(cards=self.cards)), facts=dict(chain=self.links))])]
        s.want = [["CardLockon", 1, 4 << 8 | 16, 0, 0] for _ in range(3)] + [["ChainSet", 257, 2, 3, 9]]
        self.offered = {(1, 16, i) for i in range(5)}

    def test_an_earlier_link_identifies_which_copy_was_chosen_second(self):
        for n, expected in enumerate([60, 90, 50]):
            self.shadow.cursor = n
            slot = self.shadow.remaining_locks(self.offered)
            self.assertEqual(slot, (1, 16, self.pile.index(expected)))
            self.pile.remove(expected)
            self.pile.append(expected)

    def test_no_inferred_target_from_missing_or_ambiguous_evidence(self):
        s = self.shadow
        self.assertIsNone(s.remaining_locks(self.offered - {(1, 16, 1)}))
        for field, wrong in (("card", 7), ("zone", 1), ("player", 0), ("targets", [])):
            original, self.links[-1][field] = self.links[-1][field], wrong
            self.assertIsNone(s.remaining_locks(self.offered))
            self.links[-1][field] = original
        self.cards[0]["card_id"] = 0
        self.assertIsNone(s.remaining_locks(self.offered))
        self.cards[0]["card_id"] = 7
        for invalid in ([1, 16], [1, 16, 0], [1, 16, 9], [1, 16, -1], [1, 16, "3"]):
            self.links[1]["now"] = invalid
            self.assertIsNone(s.remaining_locks(self.offered))
        self.links[1].pop("now")
        self.assertIsNone(s.remaining_locks(self.offered))

    def test_duplicate_or_unavailable_anchors_do_not_force_the_other_copy(self):
        s = self.shadow
        old = self.links[1]
        self.links.insert(0, dict(old))
        self.assertIsNone(s.remaining_locks(self.offered))
        self.links.pop(0)
        s.public.chain[1]["uid"] = 55
        self.assertIsNone(s.remaining_locks(self.offered))
        s.public.chain[1]["uid"] = 90
        self.links.append(dict(old, number=0))
        s.public.chain.append(dict(number=0, uid=60, card=6))
        self.assertIsNone(s.remaining_locks(self.offered))
        self.links[-1]["now"] = [1, 16, 2]
        s.public.chain[-1]["uid"] = 90
        self.assertIsNone(s.remaining_locks(self.offered))

    def test_unselected_cards_cannot_reverse_while_the_targets_are_promoted(self):
        self.cards[0]["card_id"], self.cards[1]["card_id"] = 8, 7
        self.links[0]["now"] = [1, 16, 0]
        self.assertIsNone(self.shadow.remaining_locks(self.offered))
