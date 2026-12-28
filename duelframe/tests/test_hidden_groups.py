"""Decisions constrained by counts, visible destinations and pile ordering."""
import struct
from types import SimpleNamespace
import unittest

from duelframe.shadow import base, pending
from duelframe.shadow.shadow import Shadow


class HiddenGroup(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.cursor, s.him = 1, 1
        s.public = SimpleNamespace(said={"text": 58}, shown={base.DECK: ({}, {}), base.EXTRA: ({}, {})},
                                   chain=[], activating=None)
        self.piles = {base.DECK: [3, 5, 7], base.GRAVE: [5, 3], base.OUT: [9, 11], base.EXTRA: []}
        s.e = lambda k, p, z, *a: 0 if a else len(self.piles[z])
        s.pile = lambda p, z: self.piles[z]
        s.card = {3: 10, 5: 20, 7: 30}.__getitem__
        s.real = lambda uid: 0

    def test_disclosed_deck_to_grave_group(self):
        cards = [(10, 3, base.DECK), (20, 5, base.DECK), (30, 7, base.DECK)]
        rows = [["CardMove", 0, 31, 33 | (i+2) << 6 | 1 << 14, name]
                for i, name in enumerate((30, 10, 20))] + [["DeckShuffle", 1, 0, 0, 0]]
        self.assertEqual(self.s.sent_from_deck(cards, rows, 1, 3), [1, 0, 2])
        for i, key, invalid in ((0, 1, 1), (0, 2, 30), (1, 3, 33), (2, 4, 0),
                                (2, 4, 11), (3, 1, 0)):
            old, rows[i][key] = rows[i][key], invalid
            self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))
            rows[i][key] = old
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 2))
        self.assertIsNone(self.s.sent_from_deck(cards, rows[:-1], 1, 3))
        self.piles[base.DECK].pop()
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))
        self.piles[base.DECK].append(11)
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))
        self.piles[base.DECK][-1] = 7
        self.s.real = lambda uid: 13
        self.assertIsNone(self.s.sent_from_deck(cards, rows, 1, 3))

    def test_hidden_extra_group_consumes_only_free_slots(self):
        cards = [(9, uid, base.EXTRA) for uid in (3, 5, 7, 9)]
        s = self.s
        s.public.said["text"] = 70
        self.piles[base.EXTRA] = [3, 5, 7, 9]
        s.held, s.stay = {5}, {}
        s.free = lambda uid: True
        rows = [["CardMove", 0, 29, 35 | (i+2) << 6, 0] for i in range(3)]
        rows.append(["CardMove", 0, 28, 34 | 1 << 14, 7])
        self.assertEqual(s.hidden_extra_group(cards, rows, 1, 4), [0, 2, 3])
        for i, key, invalid in ((0, 1, 1), (1, 2, 28), (1, 3, 35), (2, 4, 7)):
            old, rows[i][key] = rows[i][key], invalid
            self.assertIsNone(s.hidden_extra_group(cards, rows, 1, 4))
            rows[i][key] = old
        s.stay[7] = 10
        self.assertIsNone(s.hidden_extra_group(cards, rows, 1, 4))
        s.stay.clear()
        s.public.shown[base.EXTRA][1][7] = 0
        self.assertIsNone(s.hidden_extra_group(cards, rows, 1, 4))

    def test_two_anonymous_reveals_are_two_instances(self):
        s = self.s
        s.first = lambda k: k
        self.piles[base.GRAVE] = [11, 7, 5]
        self.piles[base.DECK] = [3, 9]
        s.card = {3: 8, 5: 8, 7: 8, 11: 9}.__getitem__
        cards = [(8, 3, base.DECK), (8, 5, base.GRAVE), (8, 7, base.GRAVE)]
        rows = [["CardLockon", 1, base.GRAVE | 2 << 8, 1, 0] for _ in range(2)]
        rows += [["CardLockon", 1, base.DECK, 2, 8], ["CardMove", 3 << 16, 31, 1, 8]]
        self.assertEqual(s.mixed_reveal(cards, rows, 3), [2, 1, 0])
        self.assertIsNone(s.mixed_reveal(cards + [(9, 11, base.GRAVE)], rows, 3))
        s.public.shown[base.DECK][1][9] = 0
        self.assertIsNone(s.mixed_reveal(cards, rows, 3))
        s.public.shown[base.DECK][1].clear()
        for j, field, value in ((0, 1, 0), (1, 2, base.GRAVE), (2, 4, 7), (2, 3, 1)):
            old, rows[j][field] = rows[j][field], value
            self.assertIsNone(s.mixed_reveal(cards, rows, 3))
            rows[j][field] = old

    def test_public_amount_can_include_the_activating_card(self):
        s = self.s
        s.waiting = ("RunDialog", 13, 97, 0x0313014B, 1)
        self.piles[base.OUT] = []
        s.card = {5: 8, 3: 7}.__getitem__
        s.public.activating = dict(uid=3, card=7, player=1, zone=base.GRAVE)
        s.want = [["CardHappen", 97 | 1 << 14, 7, 12 << 16, 7],
                  ["CardMove", 1 << 24, 97 | 1 << 14, 35 | 1 << 14, 7],
                  ["CardMove", 1 << 24, 33 | 1 << 14, 99 | 1 << 14, 8],
                  ["ChainSet", 257, base.GRAVE, 1, 7]]
        self.assertTrue(s.inclusive_payment(2))
        self.assertEqual(s.paid_count(), 2)
        s.want[-1][3] = 99
        self.assertFalse(s.inclusive_payment(2))
        s.want[-1][3] = 1
        s.want[1][3] += 40 << 6
        s.want[2][3] += 40 << 6
        self.assertFalse(s.inclusive_payment(2))
        s.want[1][3] -= 40 << 6
        s.want[2][3] -= 40 << 6
        s.want[-1][-1] = 99
        self.assertFalse(s.inclusive_payment(2))
        self.assertEqual(s.paid_count(), 1)
        s.want.pop()
        self.assertFalse(s.inclusive_payment(2))

    def test_amount_binding_preserves_verified_bits_and_requires_consistent_bounds(self):
        work = bytearray(base.LOW)
        prompt = ("RunDialog", 13, 97, 0x0313014B, 1)
        for offset, value in ((pending.OPERATION, 0x15), (pending.DIALOG_PLAYER, 1), (pending.DIALOG_KIND, 13),
                              (pending.STAGE, 2), (pending.COST_MASK, 8)):
            struct.pack_into("<I", work, offset, value)
        before = bytes(work)
        self.assertFalse(pending.payment(work, prompt, 1, 1))
        for offset, value in ((pending.DIALOG_KIND, 2), (pending.DIALOG_PLAYER, 0),
                              (pending.STAGE, 0), (pending.COST_MASK, 12), (pending.OPERATION, pending.BLIND_GROUP)):
            struct.pack_into("<I", work, offset, value)
            self.assertFalse(pending.payment(work, prompt, 1, 1, includes_source=True))
            work[:] = before
        self.assertTrue(pending.payment(work, prompt, 1, 1, includes_source=True))
        self.assertEqual(pending.word(work, pending.COST_MASK), 10)
        self.assertFalse(pending.payment(work, prompt, 1, 1, includes_source=True))
