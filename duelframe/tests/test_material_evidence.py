"""A fully disclosed material group cannot consume unrelated cards."""
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from duelframe.shadow import rules
from duelframe.shadow.base import EXTRA, GRAVE, HAND, OUT
from duelframe.shadow.shadow import Shadow


def slot(zone, index=0, face=True):
    return zone << 1 | index << 6 | int(face) << 14


class Materials(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.next = 0, 0, 0
        s.asked = [dict(end=7)]
        self.slots = {(0, 0, 0): 2, (0, 2, 0): 4, (0, 4, 0): 6, (0, 8, 0): 8,
                      (0, GRAVE, 0): 10, (0, GRAVE, 1): 12}
        s.uid = lambda *xyz: self.slots.get(xyz, 0)
        s.card = {0: 0, 2: 21, 4: 22, 6: 23, 8: 24, 10: 25, 12: 25}.__getitem__
        s.pile = lambda p, z: [10, 12] if (p, z) == (0, GRAVE) else []
        s.public = SimpleNamespace(equips={8: 6}, resolving=1, chain=[
            dict(number=1, card=30, player=0, zone=11, state=1)])
        self.pair = [
            ["CardMove", 0, slot(0), slot(GRAVE, 2), 21],
            ["CardMove", 0, slot(2), slot(GRAVE, 3), 22],
            ["CardMove", 3 << 16, slot(EXTRA, face=False), slot(0), 20],
            ["RunSpSummon", slot(0), 0, 0, 20],
            ["CutinSuccess", 0, 0, 2053, 20],
        ]
        self.ritual = [
            ["CardMove", 8 << 16, slot(4), slot(GRAVE, 2), 23],
            ["CardMove", 6 << 16, slot(8), slot(GRAVE, 3), 24],
            ["CardMove", 0, slot(GRAVE, 3), slot(OUT), 25],
            ["CardMove", 3 << 16, slot(HAND, face=False), slot(4), 31],
            ["RunSpSummon", slot(4), 0, 0, 31],
            ["CutinSuccess", 0, 0, 5, 31],
            ["ChainEnd", 0, 11, 1, 30],
        ]
        self.offered = [(0, GRAVE, -1), (0, GRAVE, 0), (0, GRAVE, 1), (0, 0, 0)]

    def synchro(self, zones, ends=()):
        with patch.object(rules, "SYNCHROS", {20}), patch.object(rules, "TUNERS", {21}):
            return self.s.synchro_group(20, self.pair, [(0, 2, 0), (0, 4, 0)], [(0, z, 0) for z in zones], list(ends))

    def test_synchro_roles_follow_live_tuners_and_the_complete_payment(self):
        s = self.s
        self.pair.insert(2, ["CardMove", 0, slot(4), slot(GRAVE, 4), 23])
        def pick(z):
            return [("DuelComDoCommand", 0, z, 0, 12)]
        def menu(available, taken=()):
            return s.synchro_group(20, self.pair, [(0,z,0) for z in available],
                                    [(0,z,0) for z in taken], [])
        with patch.object(rules, "SYNCHROS", {20}), patch.object(rules, "TUNERS", {22}):
            s.e = lambda op,p,z: int(op == "DuelIsThisTunerMonster" and z in (0, 2))
            self.assertEqual(menu([1, 2, 0]), [pick(0), pick(2)])
            self.assertEqual(menu([0, 1]), [pick(0)])
            self.assertEqual(menu([2, 3, 4], [0]), [pick(2)])
            self.assertEqual(menu([4], [2, 0]), [pick(4)])
            self.assertEqual(menu([1], [2]), [])
            self.assertEqual(menu([3], [4, 2, 0]), [])
            self.assertIsNone(menu([1], [1]))
            with patch.dict(s.asked[0], end=5):
                self.assertIsNone(menu([0, 1]))
            self.pair[1][4] = 21
            with patch.object(s, "card", lambda uid: 21 if uid in (2, 4) else 23):
                self.assertEqual(menu([0, 2]), [pick(0), pick(2)])
                with patch.dict(self.slots, {(0, 2, 0): 2}):
                    self.assertIsNone(menu([0, 2]))

    def test_an_extra_material_cannot_appear_after_both_known_cards_were_selected(self):
        self.assertEqual(self.synchro([0]), [[("DuelComDoCommand", 0, 2, 0, 12)]])
        self.assertEqual(self.synchro([2, 0]), [])
        end = [[("DuelComCancelCommand2", 1)]]
        self.assertEqual(self.synchro([2, 0], end), end)
        self.assertIsNone(self.synchro([4]))
        self.assertIsNone(self.synchro([0, 0]))

    def test_an_incomplete_or_unrelated_summon_does_not_fix_a_selection(self):
        for row, which, value in ((0, 2, 0), (1, 4, 23), (2, 4, 23), (3, 1, slot(4)), (4, 4, 21)):
            original = self.pair[row][which]
            self.pair[row][which] = value
            with self.subTest(row=row):
                self.assertIsNone(self.synchro([0]))
            self.pair[row][which] = original
        self.s.asked[0]["end"] = 4
        self.assertIsNone(self.synchro([0]))

    def test_an_ordinary_or_pendulum_summon_cannot_constrain_synchro_materials(self):
        for stamp in (4, 0x40):
            self.pair[4][3] = stamp
            with self.subTest(stamp=stamp):
                self.assertIsNone(self.synchro([0]))
                self.assertIsNone(self.synchro([2, 0]))

    def test_an_overlay_position_cannot_be_the_summoned_monster(self):
        self.pair[2][3] = self.pair[3][1] = slot(0, 1)
        self.assertIsNone(self.synchro([0]))
        self.assertIsNone(self.synchro([2, 0]))
        self.ritual[3][3] = self.ritual[4][1] = slot(4, 1)
        self.assertIsNone(self.header())

    def header(self, subject=30):
        with patch.object(rules, "RITUAL_MONSTERS", {31}):
            return self.s.ritual_pile(subject, self.ritual, self.offered, [(0, 4, 0)])

    def test_an_unknown_link_source_does_not_identify_the_ritual(self):
        self.ritual[6][4] = self.s.public.chain[0]["card"] = 0
        self.assertIsNone(self.header(0))

    def test_the_equipped_host_left_before_the_graveyard_payment(self):
        self.assertEqual(self.header(), (0, GRAVE, -1))
        self.s.public.equips[8] = 4
        self.assertIsNone(self.header())
        self.s.public.equips[8] = 6
        self.offered.pop(0)
        self.assertIsNone(self.header())

    def test_every_payment_and_the_resolving_link_must_match(self):
        for row, which, value in ((0, 1, 0), (1, 3, slot(GRAVE, 2)), (2, 4, 24), (2, 4, 27),
                                  (3, 4, 25), (4, 1, slot(2)), (5, 3, 4), (6, 2, 12), (6, 4, 31)):
            original = self.ritual[row][which]
            self.ritual[row][which] = value
            with self.subTest(row=row, value=value):
                self.assertIsNone(self.header())
            self.ritual[row][which] = original
        self.s.public.chain[0]["state"] = 2
        self.assertIsNone(self.header())
