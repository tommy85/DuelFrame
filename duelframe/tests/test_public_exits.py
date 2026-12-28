"""Disclosures that bind an earlier action without another choice."""
import collections
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow import pending
from duelframe.shadow.base import DECK, GRAVE, HAND, LOW
from duelframe.shadow.shadow import Shadow


class PublicExits(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.cursor, s.next, s.me, s.him = 0, 0, 0, 1
        s.stats = collections.Counter()
        s.excluded = set()
        s.e = Mock(return_value=2)
        s.uid, s.name = Mock(return_value=7), Mock()
        s.card, s.loose = Mock(return_value=11), Mock(return_value=True)
        s.public = SimpleNamespace(shown={DECK: ({}, {})})
        self.hand = 1 | HAND << 1 | 2 << 6
        self.grave = 1 | GRAVE << 1 | 2 << 6 | 1 << 14
        s.asked = [dict(end=2)]
        s.want = [["CardMove", 9 << 16, 1 | DECK << 1, self.hand, 0],
                  ["CardHappen", self.hand, 77, 0, 77]]

    def test_an_immediate_disclosure_precedes_the_draw_trigger(self):
        s = self.s
        s.disclose_draw()
        s.uid.assert_called_once_with(1, DECK, 0)
        s.name.assert_called_once_with(7, 77)

    def test_no_private_or_ambiguous_draw_is_named(self):
        s = self.s
        for change in ("not known yet", "old hand card", "other slot", "other player", "copied", "separate event", "already shown", "reserved"):
            with self.subTest(change=change):
                s.asked = [dict(end=1 if change == "not known yet" else 2)]
                draw, trigger = [list(x) for x in s.want]
                if change == "old hand card":
                    draw[3] = trigger[1] = self.hand - 64
                if change == "other slot":
                    trigger[1] -= 64
                if change == "other player":
                    draw[2] ^= 1
                if change == "copied":
                    trigger[2] += 1
                if change == "separate event":
                    trigger[3] = 1 << 16
                original = s.want
                s.want = [draw, trigger]
                s.public.shown[DECK][1].clear()
                if change == "already shown":
                    s.public.shown[DECK][1][7] = 0
                s.loose.return_value = change != "reserved"
                s.disclose_draw()
                s.name.assert_not_called()
                s.want = original

    def test_a_face_down_summon_requires_the_same_public_flip_and_confirmation(self):
        dest = 3 << 1 | 1 << 15
        rows = [["CardMove", 3 << 16, 31, dest, 0], ["RunSpSummon", dest, 0, 1, 0],
                ["CardFlipTurn", dest | 1 << 14, 1, 4, 12], ["CardLockon", 0, 3, 2, 12]]
        self.s.asked = [dict(end=3), dict(end=4)]
        self.assertIsNone(self.s.blind_exit(rows))
        self.s.asked = [dict(end=4)]
        self.assertEqual(self.s.blind_exit(rows), 12)
        self.assertIsNone(self.s.blind_exit(rows[:3]))
        for i, j in ((1, 1), (2, 1), (2, 4), (3, 1), (3, 2), (3, 4)):
            with self.subTest(i=i, j=j):
                copy = [r[:] for r in rows]
                copy[i][j] ^= 1
                self.assertIsNone(self.s.blind_exit(copy))

    def test_a_placement_can_only_refer_to_the_owners_published_group(self):
        s = self.s
        s.cursor = 2
        s.want = [["CardLockon", 0, DECK, 2, 77], ["CardLockon", 0, 256 | DECK, 2, 88]]
        placing = dict(card=88, at=None)
        s.asked = [dict(end=2, ask=["WaitInput", 7, 99, -1], said=[dict(facts=dict(placing=placing))])]
        self.assertEqual(s.blind_placement(2), 88)
        placing["card"] = 99
        self.assertIsNone(s.blind_placement(2))
        placing["card"] = 88
        s.want[0][1] = 1
        self.assertIsNone(s.blind_placement(2))

    def test_future_moves_cannot_override_the_observed_placement(self):
        s = self.s
        s.cursor, s.waiting = 2, ("RunList", 1, 138, 0, 1)
        s.want = [["CardLockon", 0, DECK, 2, 77], ["CardLockon", 0, 256 | DECK, 2, 88]]
        placing = dict(card=88, at=None)
        s.asked = [dict(end=2, ask=["WaitInput", 7, 99, -1], said=[dict(facts=dict(placing=placing))])]
        s.e = SimpleNamespace(work=bytearray(LOW), list=lambda: dict(min=1, max=1, multi=False))
        struct.pack_into("<IIH2H", s.e.work, pending.OPERATION, pending.BLIND_GROUP, 2, 99, 18, 4)
        s.public.shown[DECK][0].update({18: 0, 4: 1})
        s.card = {18: 77, 4: 88}.__getitem__
        s.items = lambda: [[0, 0, DECK, 0, 0, 0]] * 2
        s.whose = lambda _: 0
        expected = [[("DuelDlgSetResult", 1), ("DuelListSetIndex", 1)]]
        self.assertEqual(s.ways(), expected)
        s.want.append(["CardMove", 0, DECK << 1, HAND << 1, 77])
        self.assertEqual(s.ways(), expected)
        placing["card"] = 0
        self.assertEqual(s.ways(), [])

    def test_a_discarded_summon_uses_the_original_hand_slot(self):
        s = self.s
        s.want = [["CardMove", 10 << 16, self.hand-64, self.grave, 12],
                  ["CardMove", 10 << 16, self.hand, self.grave+64, 11],
                  ["CardMove", 3 << 16, self.grave+64, 1 | 1 << 14, 11]]
        s.asked = [dict(end=2), dict(end=3)]
        self.assertIsNone(s.discarded_source(s.want, (1, GRAVE, 3), 11, 2))
        s.asked = [dict(end=3)]
        s.e.side_effect = lambda api, p, z, *args: 2 if api == "DuelGetCardNum" else (4 if z == HAND else 0)
        self.assertEqual(s.deed(True), ((1, HAND, 3), (2,), 11, 2))
        for change in ("different copy", "gap", "effect moved it", "already in grave"):
            with self.subTest(change=change):
                rows = [r[:] for r in s.want]
                if change == "different copy":
                    rows[1][4] += 1
                if change == "gap":
                    rows[0][3] += 64
                if change == "effect moved it":
                    rows[1][1] = 0
                index = 1 if change == "already in grave" else 3
                self.assertIsNone(s.discarded_source(rows, (1, GRAVE, index), 11, 2))
        for hand_mask in (0, 4):
            with self.subTest(hand_mask=hand_mask):
                s.e.side_effect = lambda api, p, z, *args: 2 if api == "DuelGetCardNum" else (hand_mask if z == HAND else 4)
                self.assertIsNone(s.discarded_source(s.want, (1, GRAVE, 3), 11, 2))
