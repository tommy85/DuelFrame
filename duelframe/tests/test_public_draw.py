"""The draw order is public to the drawing seat alone."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import patch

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

    def test_shuffle_deferred_until_the_effect_finishes(self):
        s = self.s
        s.cursor = 4
        s.want = [["ChainRun",257,16,1,71],["ChainStep",257,16,0,71],s.want[0],
                  ["ChainEnd",257,16,1,71],s.want[1]]
        s.uids = [27,0,11,27,0]
        s.book.shuffles = [(4,[1,2,3])]
        s.public.placed = None
        self.board["phase"] = 2
        self.board["counts"][1][DECK] = 20
        for row in self.board["cards"]:
            row["face_up"] = False
        s.e = lambda op,*a: (2 if op=="DuelGetCurrentPhase" else 1 if op=="DuelWhichTurnNow"
                            else 0 if op=="DuelGetHandCardOpen" else 20 if a==(1,DECK) else 3)
        s.card = {11:8,13:6,15:6,27:71}.__getitem__
        s.uid = lambda p,z,i:[13,15,11][i]
        asked = ("WaitInput",2,0,2,1)
        facts = dict(ask=list(asked[:-1]),locked=[],chain=[],resolving=None,activating=None)
        packet = dict(frame=dict(window="WaitInput",subtype=2,board=self.board),facts=facts)
        s.asked = [dict(ask=list(asked[:-1]),end=5,said=[packet])]
        for bad in ([13,13,11],[11,15,13],[13,0,11],[13,15,11,27]):
            with patch.object(s,"pile",lambda *_:bad):
                s.drawn_hand(asked,asked)
            self.assertEqual((s.cursor,s.due,s.trail),(4,None,[]))
        s.uids[0] = s.uids[3] = 11
        s.drawn_hand(asked,asked)
        self.assertEqual((s.cursor,s.due,s.trail),(4,None,[]))
        s.uids[0] = s.uids[3] = 27
        for end in (1,2,3,4):
            s.next = 1
            s.asked.insert(0,dict(end=end))
            s.drawn_hand(asked,asked)
            self.assertEqual((s.cursor,s.due,s.trail),(4,None,[]))
            s.asked.pop(0)
        s.next = 0
        for obj,key,wrong in ((s.uids,0,29),(s.uids,2,15),(s.want[1],2,15),(s.want[3],3,2),
                              (self.board,"turn_player",0),(self.board["counts"][1],DECK,19),
                              (facts,"locked",[[1,3,0]]),(self.board["cards"][0],"face_up",True)):
            old = obj[key]
            obj[key] = wrong
            s.drawn_hand(asked,asked)
            self.assertEqual((s.cursor,s.due,s.trail),(4,None,[]))
            obj[key] = old
        s.drawn_hand(asked,asked)
        self.assertEqual((s.cursor,s.due),(5,0))
        self.assertEqual(s.trail,[("HandShuffle",1,0,0)])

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


class PreservedDraw(unittest.TestCase):
    def test_an_extra_private_shuffle_preserves_opaque_sequence_without_reading_names(self):
        for prior in ([],[4,6]):
            s = Shadow.__new__(Shadow)
            s.me,s.him,s.cursor,s.next,s.due = 1,0,3,0,None
            s.stats,s.uids = Counter(),[0,0,8]
            count = len(prior)+1
            dest = 26+64*len(prior)
            s.want = [["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0],["CardMove",9<<16,30,dest,0]]
            hand = [8,*prior]
            s.card = lambda uid:self.fail("read a private card")
            s.pile = lambda p,z:hand[:]
            def exchange(p,z,i,j):
                hand[i],hand[j] = hand[j],hand[i]
            s.exchange = exchange
            s.e = lambda op,*a:{"DuelGetTurnNum":4,"DuelGetCardNum":22}.get(op,0)
            s.public = Public(s.e)
            s.public.placed = dest
            counts = [[0]*18,[0]*18]
            counts[0][HAND],counts[0][DECK] = count,22
            board = dict(my_player=1,turn_player=0,turn=4,phase=0,counts=counts,cards=[])
            facts = dict(ask=["RunDialog",4,1,1],chain=[],hand=[],locked=[])
            packet = dict(frame=dict(window="RunDialog",subtype=4,board=board),facts=facts)
            s.asked = [dict(end=3,ask=facts["ask"],said=[packet])]
            args = ((2,tuple(prior)),("HandShuffle",0,0,0))
            for obj,change in ((facts,dict(hand=[[0,99]])),(facts,dict(chain=[{}])),(board,dict(phase=1)),
                               (board,dict(turn=5)),(s.asked[0],dict(end=4))):
                with patch.dict(obj,change):
                    self.assertFalse(s.unreported_draw_order(*args))
                    self.assertEqual(hand,[8,*prior])
            self.assertFalse(s.unreported_draw_order((2,(*prior,8)),args[1]))
            self.assertTrue(s.unreported_draw_order(*args))
            self.assertEqual(hand,[*prior,8])
            self.assertEqual(s.cursor,3)
