"""Ordered public group reveals followed by a blind choice."""
from types import SimpleNamespace
import unittest

from duelframe.shadow.ledger import DECK, HAND
from duelframe.shadow.shadow import Shadow


class Reveals(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.me, s.him, s.next, s.cursor = 1, 0, 0, 0
        s.want = [["CardLockon", 0, DECK, 2, 22], ["CardLockon", 0, 256 | DECK, 2, 33]]
        s.public = SimpleNamespace(shown={DECK: [{}, {}]})
        self.choices = [dict(api="blind", card_id=0, args=[i]) for i in range(2)]
        self.frame = dict(window="RunList", subtype=138, selection=dict(count=2), choices=self.choices)
        s.asked = [dict(ask=["RunList", 1, 138, 0], end=2, said=[dict(frame=self.frame)])]
        s.pile = lambda p, z: [10, 12, 14]
        s.card = {10: 22, 12: 33, 14: 33}.__getitem__
        self.entries = [(22, 10, DECK), (33, 12, DECK)]

    def test_public_reveal_follows_the_last_single_selection_first(self):
        for slots in ([0, 1], [1, 0]):
            for c, n in zip(self.choices, slots):
                c["args"] = [n]
            self.assertEqual(self.s.before_blind_choice(self.entries, []), 1)
            self.assertEqual(self.s.before_blind_choice(self.entries[:1], [12]), 0)
            self.assertIsNone(self.s.before_blind_choice(self.entries, [10]))

    def test_only_complete_unambiguous_public_evidence_binds_the_selection(self):
        pick = self.s.before_blind_choice
        self.assertIsNone(pick(self.entries + [(33, 14, DECK)], []))
        self.assertIsNone(pick(self.entries[1:], []))
        self.assertIsNone(pick([self.entries[0], (33, 12, HAND)], []))
        self.s.public.shown[DECK][0] = {10: 0}
        self.assertIsNone(pick(self.entries, []))
        self.s.public.shown[DECK][0] = {}
        for key, value in [(0, "CardMove"), (1, 1), (2, DECK), (3, 1), (4, 22), (4, 0)]:
            original = self.s.want[1][key]
            self.s.want[1][key] = value
            self.assertIsNone(pick(self.entries, []))
            self.s.want[1][key] = original
        self.s.asked[0]["ask"][2] = 6
        self.assertIsNone(pick(self.entries, []))
        self.s.asked[0]["ask"][2] = 138
        self.choices[0]["card_id"] = 33
        self.assertIsNone(pick(self.entries, []))

    def test_the_window_and_deck_instances_must_agree(self):
        for key, value in [("selection", dict(count=3)), ("window", "WaitInput"), ("subtype", 6)]:
            original, self.frame[key] = self.frame[key], value
            self.assertIsNone(self.s.before_blind_choice(self.entries, []))
            self.frame[key] = original
        self.s.pile = lambda *_: [10, 12, 12]
        self.assertIsNone(self.s.before_blind_choice(self.entries, []))
