"""The draw order is public to the drawing seat alone."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow.engine import DECK, HAND, Public, Seat
from duelframe.shadow.shadow import Shadow


class OwnDraw(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor, s.next, s.due = 1, 0, 1, 0, None
        s.stats, s.trail, s.uids = Counter(), [], [11, 0]
        s.want = [["CardMove", 9 << 16, 1 | DECK << 1, 1 | HAND << 1 | 2 << 6, 8],
                  ["HandShuffle", 1, 0, 0, 0]]
        s.e = lambda which, *args: {"DuelWhichTurnNow": 1, "DuelGetCurrentPhase": 0,
                                    "DuelGetTurnNum": 3, "DuelGetCardNum": 3}[which]
        s.public = Public(s.e)
        s.public.placed = s.want[0][3]
        s.seat = Seat(s.e, s.public, 1, "draw")
        s.book = SimpleNamespace(shuffles=[(1, [1, 2, 3])])
        s.card = {11: 8, 13: 6, 15: 6}.__getitem__
        s.pile = lambda p, z: [13, 15, 11]
        self.ask = ("RunDialog", 4, 1, 0, 1)
        self.board = dict(my_player=1, turn=3, turn_player=1, phase=0, counts=[[0]*18, [0]*18],
                          cards=[dict(player=1, locate=HAND, index=i, card_id=mid)
                                 for i, mid in enumerate((6, 8, 6))])
        self.board["counts"][1][HAND] = 3
        s.asked = [dict(ask=list(self.ask[:-1]), end=2, said=[dict(frame=dict(board=self.board))])]

    def test_replay_exactly_one_hand_order_at_the_same_question(self):
        s = self.s
        s.drawn_hand(self.ask, self.ask)
        s.drawn_hand(self.ask, self.ask)
        self.assertEqual((s.cursor, s.due), (2, 0))
        self.assertEqual(s.seat.log, s.want[1:])
        self.assertEqual(s.trail, [("HandShuffle", 1, 0, 0)])

    def test_another_question_or_an_incomplete_hand_is_not_evidence(self):
        for change in (
            lambda: self.board.update(phase=1),
            lambda: self.board.update(turn_player=0),
            lambda: setattr(self.s.public, "placed", None),
            lambda: self.board["cards"][0].update(card_id=9),
            lambda: self.board["cards"][0].update(card_id=0),
            lambda: self.board["cards"][0].update(index=2),
            lambda: self.s.asked[0].update(end=1),
            lambda: self.s.asked[0].update(ask=["RunDialog", 4, 2, 0]),
            lambda: self.s.want[1].__setitem__(1, 0),
            lambda: self.s.want[0].__setitem__(1, 11 << 16),
            lambda: self.s.public.chain.append({"number": 1}),
        ):
            with self.subTest(change=change):
                self.setUp()
                change()
                self.s.drawn_hand(self.ask, self.ask)
                self.assertEqual((self.s.cursor, self.s.due, self.s.seat.log), (1, None, []))

    def test_an_earlier_callback_cannot_borrow_the_last_prompt(self):
        s = self.s
        for other in [(*self.ask[:4], 0), ("RunDialog", 4, 2, 0, 1), ("WaitInput", 4, 1, 0, 1)]:
            s.drawn_hand(other, self.ask)
            self.assertEqual((s.cursor, s.due, s.seat.log), (1, None, []))
        s.drawn_hand(self.ask, self.ask)
        self.assertEqual((s.cursor, s.due), (2, 0))

    def test_opposite_seat_sees_only_the_public_draw_and_count(self):
        s = self.s
        s.him, s.me, s.seat.me, self.board["my_player"] = 1, 0, 0, 0
        self.board["cards"] = []
        s.asked[0]["said"][0]["facts"] = dict(hand=[])
        s.want[0][4] = 0
        s.card = lambda uid: self.fail("cannot read the opponent's hand")
        s.pile = lambda *args: self.fail("cannot read hidden instances")
        asked = (*self.ask[:4], 0)
        s.drawn_hand(asked, asked)
        self.assertEqual((s.cursor, s.due), (2, 0))
        self.assertEqual(s.seat.log, [["HandShuffle", 1, 0, 0, 0]])
