"""Link numbers and resolution events are the same for both participants."""
import unittest

from duelframe.cards import Cards
from duelframe.room.field import Field
from duelframe.room.tell import Teller
from duelframe.room import wire


class NegatedLinks(unittest.TestCase):
    @staticmethod
    def start(side):
        t = Teller(Cards.load())
        t.field, t.me, t.out, t.made = Field(0), side, [], [None]
        return t

    def test_activation_and_effect_negation_have_different_native_packets(self):
        for mid, wanted in (
                (4861, "4701 4702 4802 4b01 4902 4801 4a"),
                (12950, "4701 4702 4802 4c01 4902 4801 4901 4a")):
            for side in (0, 1):
                with self.subTest(mid=mid, side=side):
                    t = self.start(side)
                    t.ChainSet(0, 257, 7, 1, 4844)
                    t.CardHappen(0, 16398, mid, 11 << 16, mid)
                    t.ChainSet(0, 0, 7, 2, mid)
                    t.ChainRun(0, 0, 7, 2, mid)
                    t.ChainStep(0, 0, 7, 0, mid)
                    t.CardDisable(0, 0, 0, 1, 4844)
                    t.ChainEnd(0, 0, 7, 2, mid)
                    t.ChainRun(0, 257, 7, 1, 4844)
                    t.ChainEnd(0, 257, 7, 1, 4844)
                    t.close()
                    self.assertEqual([m.hex() for m in t.out], wanted.split())
                    self.assertFalse(t.negated or t.chain_cards)
                    t.ChainSet(0, 257, 7, 1, 4844)
                    t.ChainRun(0, 257, 7, 1, 4844)
                    t.ChainEnd(0, 257, 7, 1, 4844)
                    t.close()
                    self.assertEqual(t.out[-2:], [bytes.fromhex("4901"), bytes.fromhex("4a")])

    def test_wrong_link_or_changed_source_cannot_mark_an_activation_negated(self):
        for link, source, target in ((3, 4861, 4844), (2, 12950, 4844), (2, 4861, 4861)):
            t = self.start(0)
            t.ChainSet(0, 257, 7, 1, 4844)
            t.CardHappen(0, 16398, 4861, 11 << 16, 4861)
            t.ChainSet(0, 0, 7, link, 4861)
            t.ChainRun(0, 0, 7, link, source)
            t.ChainStep(0, 0, 7, 0, source)
            t.CardDisable(0, 0, 0, 1, target)
            self.assertEqual(t.out[-1][0], wire.CHAIN_DISABLED)
            self.assertFalse(t.negated)

    def test_only_the_exact_active_effect_can_negate_a_link(self):
        for case in ("wrong zone", "wrong player", "other operation", "copied", "missing step", "already negated", "disabled"):
            with self.subTest(case=case):
                t = self.start(0)
                t.ChainSet(0, 1, 7, 1, 4844)
                t.CardHappen(0, 16398, 12950 if case == "copied" else 4861,
                             (12 if case == "other operation" else 11) << 16, 4861)
                t.ChainSet(0, 0, 7, 2, 4861)
                if case in ("already negated", "disabled"):
                    mid = 4861 if case == "already negated" else 12950
                    t.CardHappen(0, 16401, mid, 11 << 16, mid)
                    t.ChainSet(0, 1, 8, 3, mid)
                    t.ChainRun(0, 1, 8, 3, mid)
                    t.ChainStep(0, 1, 8, 0, mid)
                    t.CardDisable(0, 0, 0, 2, 4861)
                    self.assertEqual(t.out[-1][0], wire.CHAIN_NEGATED if mid == 4861 else wire.CHAIN_DISABLED)
                    t.ChainEnd(0, 1, 8, 3, mid)
                t.ChainRun(0, int(case == "wrong player"), 8 if case == "wrong zone" else 7, 2, 4861)
                if case != "missing step":
                    t.ChainStep(0, 0, 7, 0, 4861)
                t.CardDisable(0, 0, 0, 1, 4844)
                self.assertEqual(t.out[-1][0], wire.CHAIN_DISABLED)
                self.assertNotIn(1, t.negated)
