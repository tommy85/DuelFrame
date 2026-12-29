"""An anonymous grave highlight can have a public instance witness."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from duelframe.shadow.engine import BANISHED, DECK, GRAVE, Seat, service_frame
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.piles import Arrivals, current


class Game:
    top = 902
    count = 2

    @staticmethod
    def card(uid):
        return 99

    def __call__(self, name, *args):
        if name == "DuelGetCardNum" and args == (0, GRAVE):
            return self.count
        if name == "DuelGetCardUniqueID" and args == (0, GRAVE, self.count-1):
            return self.top
        raise AssertionError((name, args))


class GraveMarks(unittest.TestCase):
    def setUp(self):
        self.game = Game()
        self.s = Seat(self.game, SimpleNamespace(told=[], locked=[]), 1, "test")
        self.grave = GRAVE << 1 | 1 << 14
        for i, uid in enumerate((902, 904)):
            self.s.event("CardMove", uid, DECK << 1, self.grave | i << 6, None)

    def test_promotions_bind_both_copies_and_stay_local(self):
        s = self.s
        for uid in (902, 904, 904):
            self.game.top = uid
            s.event("GraveTop", 0, GRAVE, uid, None)
            s.event("CardLockon", 0, GRAVE | 256, 1, None)
        self.assertEqual(s.grave_marks, [[2,1],[3,2],[4,2]])
        self.assertEqual(s.pile_refs, [])
        self.assertEqual(s.log[2:], [["CardLockon",0,GRAVE | 256,1,0]]*3)
        with patch.object(s, "board", return_value={}):
            tail = s.terminal(1, 1)
        self.assertEqual(tail["grave_marks"], s.grave_marks)
        sent = service_frame(dict(facts=dict(log=s.log, grave_marks=s.grave_marks)))
        self.assertEqual(sent["facts"], dict(log=s.log))
        self.assertNotIn("902", repr(tail))
        self.assertNotIn("904", repr(tail))
        a = Arrivals()
        a.read(0, s.log[:2], ())
        a.read(2, s.log[2:], (), grave_marks=s.grave_marks)
        self.assertEqual(a.copy().origin(2), (1,0,GRAVE))
        self.assertIsNone(current(SimpleNamespace(arrivals=a), 2))
        book = Ledger(lambda *_: True)
        book.read(s.log, arrivals=a)
        x,y = book.about[:2]
        self.assertNotEqual(x,y)
        self.assertEqual(book.about[2:], [x,y,y])
        self.assertEqual(book.at[0,GRAVE], [x,y])

    def test_only_an_immediate_live_public_match_is_accepted(self):
        s = self.s
        for args in ((0, GRAVE, 904), (1, GRAVE, 902), (0, BANISHED, 902), (0, GRAVE, 999)):
            s.event("GraveTop", *args, None)
            s.event("CardLockon", 0, GRAVE | 256, 1, None)
        s.event("GraveTop", 0, GRAVE, 902, None)
        s.event("CardLockon", 0, GRAVE, 1, None)
        s.event("CardLockon", 0, GRAVE | 256, 1, None)
        s.event("GraveTop", 0, GRAVE, 902, None)
        s.event("CardUpdate", 0, 0, 0, None)
        s.event("CardLockon", 0, GRAVE | 256, 1, None)
        with patch.object(self.game, "card", return_value=100):
            s.event("GraveTop", 0, GRAVE, 902, None)
            s.event("CardLockon", 0, GRAVE | 256, 1, None)
        s.event("CardMove", 902, self.grave, DECK << 1, None)
        s.event("GraveTop", 0, GRAVE, 902, None)
        s.event("CardLockon", 0, GRAVE | 256, 1, None)
        self.assertEqual(s.grave_marks, [])

    def test_grave_size_counts_moves_independently_of_known_prints(self):
        a = Arrivals()
        first, second = self.s.log
        a.read(0, [first, [*second[:4],0]], ())
        self.assertEqual(len(a.visible), 1)
        mark = ["CardLockon",0,GRAVE | 256,1,0]
        a.read(2, [mark], (), grave_marks=[[2,1]])
        self.assertEqual(a.origin(2), (1,0,GRAVE))
        fork = a.copy()
        fork.read(3, [["CardMove",0,self.grave,DECK<<1,0]], ())
        self.assertEqual(fork.grave_size, [1,0])
        self.assertEqual(a.grave_size, [2,0])
        with self.assertRaises(ValueError):
            fork.read(4, [["CardLockon",0,GRAVE,1,0]], (), grave_marks=[[4,1]])
        with self.assertRaises(ValueError):
            a.read(3, [mark], (), grave_marks=[[3,2]])

    def test_invalid_proofs_cannot_override_the_visible_stays(self):
        good = ["CardLockon",0,GRAVE | 256,1,0]
        a = Arrivals()
        a.read(0, self.s.log, ())
        for row in (["CardLockon",0,GRAVE,1,0], ["CardLockon",1,GRAVE | 256,1,0],
                    ["CardLockon",0,BANISHED | 256,1,0], ["CardLockon",0,GRAVE | 256,0,0],
                    ["CardLockon",0,GRAVE | 256,1,99], ["CardLockon",0,GRAVE | 256,True,0],
                    self.s.log[0]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                a.copy().read(2, [row], (), grave_marks=[[2,1]])
        for marks in ([[2,3]], [[1,1]], [[2,True]], [[2,1],[2,1]]):
            with self.subTest(marks=marks), self.assertRaises(ValueError):
                a.copy().read(2, [good], (), grave_marks=marks)
        with self.assertRaises(ValueError):
            a.copy().read(2, [good], [[2,1]], grave_marks=[[2,1]])
        a.read(2, [good], ())
        self.assertIsNone(a.origin(2))
