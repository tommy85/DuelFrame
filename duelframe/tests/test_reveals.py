"""Ordered public group reveals followed by a blind choice."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow.ledger import DECK, HAND, Ledger, returned_top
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

    def test_duplicate_main_deck_rows_before_a_blind_choice(self):
        s = self.s
        s.cursor = 2
        s.want[:0] = [["ChainRun",0,9,1,21],["ChainStep",0,9,0,21]]
        s.asked[0]["end"] = 4
        s.public.chain = [dict(player=0,zone=9,card=21,number=1,state=1,effect=11)]
        s.public.resolving = 1
        self.frame["board"] = dict(my_player=1)
        facts = dict(ask=s.asked[0]["ask"][:],resolving=1,chain=[dict(s.public.chain[0])],
                     log_at=0,log=[row[:] for row in s.want])
        s.asked[0]["said"][0]["facts"] = facts
        s.waiting = ("RunList",0,6,0,0)
        s.real = lambda u:0
        s.seat = SimpleNamespace(stays={})
        s.shown,s.held,s.stay,s.binds,s.excluded = {},{12,14},{},{},set()
        self.frame["selection"].update(min=1,max=1,picked=[],multi=False)
        cards = [*self.entries,(33,14,DECK)]
        shown = [[*row,0,2052,0] for row in cards]
        self.assertEqual(s.before_blind_choice(cards,[],shown),1)
        self.assertEqual(s.before_blind_choice([cards[2],*cards[:2]],[],[shown[2],*shown[:2]]),2)
        self.assertIsNone(s.before_blind_choice(cards,[]))
        for key,bad in (("log_at",1),("log",facts["log"][1:]),("resolving",2),
                        ("chain",[dict(s.public.chain[0],zone=10)]),("chain",[dict(s.public.chain[0],effect=12)]),
                        ("chain",facts["chain"]+[dict(s.public.chain[0],number=3)])):
            old,facts[key] = facts[key],bad
            self.assertIsNone(s.before_blind_choice(cards,[],shown))
            facts[key] = old
        facts["log"][0][4] += 1
        self.assertIsNone(s.before_blind_choice(cards,[],shown))
        facts["log"][0][4] -= 1
        self.frame["selection"]["min"] = 0
        self.assertIsNone(s.before_blind_choice(cards,[],shown))
        self.frame["selection"]["min"] = 1
        self.choices[1]["candidate_slot"] = [0,DECK,1]
        self.assertIsNone(s.before_blind_choice(cards,[],shown))
        self.choices[1].pop("candidate_slot")
        s.shown[12] = 33
        self.assertIsNone(s.before_blind_choice(cards,[],shown))
        s.shown.clear()
        shown[-1][4] += 1
        self.assertIsNone(s.before_blind_choice(cards,[],shown))

    def test_a_split_group_is_identified_by_the_exits_of_all_displayed_cards(self):
        s = self.s
        s.want.extend([
            ["CardLockon", 0, 527, 2, 44], ["CardMove", 11 << 16, 30, 26, 0],
            ["CardLockon", 0, HAND, 2, 33], ["CardMove", 0, 30, 16418, 44],
            ["CardMove", 0, 30, 16416, 22], ["DeckShuffle", 0, 0, 0, 0], ["ChainEnd", 0, 12, 2, 11],
        ])
        s.public.resolving = 2
        s.e = lambda *_: 0
        s.asked = [dict(end=len(s.want))]
        s.card = {10: 22, 12: 33, 14: 44}.__getitem__
        group = [*self.entries, (44, 14, DECK)]
        self.assertEqual(s.split_deck_group(group, []), 2)
        self.assertEqual(s.split_deck_group(group[:2], [14]), 1)
        self.assertEqual(s.split_deck_group(group[:1], [14, 12]), 0)
        self.assertIsNone(s.split_deck_group(group, [10]))
        for i, k, mask in ((2, 2, 1), (4, 2, 1), (5, 4, 1), (6, 2, 1), (7, 1, 1), (8, 3, 1),
                           (5, 3, 2), (5, 3, 64), (6, 3, 64), (3, 3, 64)):
            with self.subTest(row=i, field=k):
                s.want[i][k] ^= mask
                self.assertIsNone(s.split_deck_group(group, []))
                s.want[i][k] ^= mask
        s.asked[0]["end"] -= 1
        self.assertIsNone(s.split_deck_group(group, []))

    def test_split_exits_allow_only_indistinguishable_local_main_deck_copies(self):
        s = self.s
        s.want = [["ChainRun",0,12,2,11],["ChainStep",0,12,0,11],*s.want,
                  ["CardLockon",0,527,2,44],["CardMove",11 << 16,30,26,0],
                  ["CardLockon",0,HAND,2,44],["CardMove",0,30,16418,22],
                  ["CardMove",0,30,16416,33],["DeckShuffle",0,0,0,0],["ChainEnd",0,12,2,11]]
        s.cursor = 2
        s.waiting = ("RunList",0,6,0,0)
        s.asked = [dict(end=len(s.want))]
        s.public.resolving = 2
        s.public.chain = [dict(player=0,state=1,number=2,zone=12,card=11)]
        s.e = lambda *_:0
        s.pile = lambda *_:[10,12,14,16]
        s.card = {10:22,12:33,14:44,16:33}.__getitem__
        s.shown,s.held,s.stay,s.binds,s.excluded = {},{12,16},{},{},set()
        s.real = lambda u:0
        s.seat = SimpleNamespace(stays={})
        remaining = [(22,10,DECK),(33,16,DECK),(33,12,DECK)]
        details = [[*r,0,2052,0] for r in remaining]
        self.assertEqual(s.split_deck_group(remaining,[14],details),2)
        self.assertEqual(s.split_deck_group(remaining[::-1],[14],details[::-1]),0)
        # UID 16, rather than the other copy with the same printed name,
        # is reserved both for the display and the grave departure.
        s.held = {10,14,16}
        s.held_by_row = {2:10,3:16,4:14,5:14,7:10,8:16}
        self.assertEqual(s.split_deck_group(remaining,[14],details),1)
        with patch.dict(s.shown,{16:77}):
            self.assertIsNone(s.split_deck_group(remaining,[14],details))
        with patch.object(s,"real",lambda u:77 if u==16 else 0):
            self.assertIsNone(s.split_deck_group(remaining,[14],details))
        with patch.dict(s.shown,{16:33}):
            self.assertEqual(s.split_deck_group(remaining,[14],details),1)
        for offset,wrong in ((2,12),(3,12),(4,10),(5,10),(7,16),(8,12)):
            with patch.dict(s.held_by_row,{offset:wrong}):
                self.assertIsNone(s.split_deck_group(remaining,[14],details))
        s.held,s.held_by_row = {12,16},{}
        self.assertIsNone(s.split_deck_group(remaining,[14]))
        for column in (1,3,4,5):
            changed = [r[:] for r in details]
            changed[1][column] += 1
            self.assertIsNone(s.split_deck_group(remaining,[14],changed))
        self.assertIsNone(s.disclosed_pick(remaining,[14],s.want[2:5]))
        self.assertIsNone(s.split_deck_group(remaining+remaining[:1],[14],details+details[:1]))
        for field,changed in (("held",{12}),("shown",{12:33}),("stay",{12:6}),("excluded",{(3,16)}),
                              ("binds",{12:{4}}),("seat",SimpleNamespace(stays={12:(5,0,16,33)}))):
            old = getattr(s,field)
            setattr(s,field,changed)
            self.assertIsNone(s.split_deck_group(remaining,[14],details))
            setattr(s,field,old)
        s.want[-1][2] += 1
        self.assertIsNone(s.split_deck_group(remaining,[14],details))

    def test_only_the_identified_hand_exit_can_gain_the_returned_name(self):
        rows = [["DeckShuffle", 0, 0, 0, 0], ["CardMove", 1 << 25, 90, 30, 0],
                ["CardLockon", 0, DECK, 2, 77], ["ChainEnd", 0, 9, 2, 44]]
        self.assertEqual(returned_top(rows), ((0, HAND, 1), 77))
        self.assertIsNone(returned_top(rows[:3]))
        self.assertIsNone(returned_top(rows[:3] + [["CardLockon", 0, 271, 2, 99], rows[3]]))
        for i, k in ((0, 1), (1, 1), (1, 2), (1, 3), (2, 2), (2, 3)):
            with self.subTest(row=i, field=k):
                rows[i][k] ^= 1
                self.assertIsNone(returned_top(rows))
                rows[i][k] ^= 1
        for split in (False, True):
            b = Ledger(lambda *_: True)
            b.read([["CardMove", 9 << 16, 30, dest, 0] for dest in (26, 90)])
            if split:
                b.read(rows[:2])
                b.read(rows[2:])
            else:
                b.read(rows)
            self.assertFalse(b.label(b.of[b.about[0]]))
            self.assertEqual(b.label(b.of[b.about[1]]), 0 if split else 77)
            self.assertEqual(b.rows[-3][-1], 0)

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
