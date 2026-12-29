"""Banished card backs retain distinct addresses without disclosing a name."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from duelframe import Cards
from duelframe.live.player import Frames
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Standing
from duelframe.room.tell import Teller
from duelframe.room.verify import Observations
from duelframe.shadow.engine import BANISHED, DECK, Seat, closing_interval
from duelframe.shadow.piles import Arrivals, back_index


def slot(zone, index=0, p=1, face=False):
    return p | zone << 1 | index << 6 | int(face) << 14


def back(index, mid=0):
    return ["CardMove", 0, slot(DECK), slot(BANISHED,index), mid]


def target(index):
    return ["CardLockon", 1, index << 8 | BANISHED, 0, 0]


class Backs(unittest.TestCase):
    def test_client_describes_a_back_by_one_entrance_and_never_reads_its_name(self):
        e = Mock(return_value=0)
        e.card.side_effect = AssertionError("a hidden printing was requested")
        public = SimpleNamespace(told=[],locked=[])
        s = Seat(e,public,0,"test")
        for i,handle in enumerate((913,707,811)):
            s.event("CardMove",handle,slot(DECK,21-i),slot(BANISHED,i),0)
        self.assertEqual(s.log,[back(i) for i in range(3)])
        public.locked = [dict(uid=913,slot=(1,BANISHED,2))]
        s.event("CardLockon",*target(2)[1:4],0)
        s.event("CardMove",913,slot(BANISHED,2),slot(DECK),0)
        s.event("CardMove",913,slot(DECK),slot(BANISHED,2),0)
        s.event("CardLockon",*target(2)[1:4],0)
        self.assertEqual(s.back_refs,[[3,1],[4,1],[6,6]])
        self.assertFalse(s.pile_refs)
        self.assertFalse(s.stays)
        self.assertTrue(all(row[-1] == 0 for row in s.log))
        e.card.assert_not_called()

    def test_bind_callback_and_exit_to_the_same_back_in_both_seats(self):
        for me in (0,1):
            with self.subTest(me=me):
                cards = Cards.load()
                mid = next(iter(cards.md)) if me else 0
                log = [["DuelStart",0,0,0,0],back(0,mid),back(1,mid),back(2,mid),target(2)]
                state = Standing(cards)
                state.hear(dict(log_at=0,log=log,back_refs=[[4,2]]))
                leave = ["CardMove",0,slot(BANISHED,2),slot(DECK),mid]
                state.hear(dict(log_at=5,log=[leave],back_refs=[[5,2]]))
                t = Teller(cards)
                t.me,t.field,t.facts,t.out = me,Field(0),{},[]
                t.rows = state.convert.log
                t.field.pile(1,DECK).extend(Card() for _ in range(3))
                for n in (1,2,3):
                    t.skip = n+1
                    t.CardMove(n,*t.rows[n][1:])
                pile = t.field.pile(1,BANISHED)
                a,b,c = pile
                self.assertEqual([x.back for x in pile],[2,3,4])
                t.CardLockon(4,*t.rows[4][1:])
                self.assertEqual(t.out[-1],wire.say(wire.BECOME_TARGET,"5B",1,1,wire.REMOVED,0,wire.CLOSED))
                self.assertEqual(t.observed_order(1,BANISHED),[b,c,a])
                self.assertEqual(pile,[a,b,c])
                t.slots,t.moved,t.board = {},[],dict(cards=[])
                t.lie(1,BANISHED,[t.code(mid)]*3,{0,1,2})
                t.facts = dict(pile_names=[])
                t.pile_identities()
                self.assertEqual([t.slots[1,BANISHED,i][2] for i in range(3)],[1,2,0])
                self.assertEqual(t.observed_order(1,BANISHED),[b,c,a])
                t.skip = 6
                t.CardMove(5,*leave[1:])
                self.assertEqual(t.out[-1][5:9],bytes([1,wire.REMOVED,0,wire.CLOSED]))
                self.assertEqual(pile,[b,c])
                self.assertFalse(a.back)
                with self.assertRaises(ValueError):
                    t.banished_back(1,1,2)
                if not me:
                    self.assertFalse(any(x.code for x in (a,b,c)))

    def test_repeated_targets_in_mixed_pile_keep_individual_sdk_slots(self):
        cards = Cards.load()
        mid = next(iter(cards.md))
        state = Standing(cards)
        entrance = ["CardMove",0,slot(DECK),slot(BANISHED,1,face=True),mid]
        rows = [["DuelStart",0,0,0,0],back(0),entrance,back(2),target(2),target(2),target(2)]
        state.hear(dict(log_at=0,log=rows,pile_refs=[[5,1]],back_refs=[[4,4],[6,2]]))
        t = Teller(cards)
        t.field,t.out,t.facts,t.rows,t.board = Field(0),[],{},state.convert.log,{}
        a,b,c = Card(back=2),Card(t.code(mid),wire.OPEN,arrival=1),Card(back=4)
        t.field.pile(1,BANISHED).extend((a,b,c))
        t.CardLockon(4,*rows[4][1:])
        self.assertEqual([tuple(x[4:]) for x in t.out],[(2,wire.CLOSED),(1,wire.OPEN),(0,wire.CLOSED)])
        self.assertEqual(t.observed_order(1,BANISHED),[c,b,a])
        self.assertEqual(t.field.pile(1,BANISHED),[a,b,c])

    def test_cross_pile_reuse_forgery_and_retransmission(self):
        state = Standing(Cards.load())
        state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0],back(0),back(1)]))
        lock = target(1)
        batch = dict(log_at=3,log=[lock],back_refs=[[3,2]])
        for changes in (dict(back_refs=[[3,False]]),dict(back_refs=[[3,4]]),
                        dict(back_refs=[[3,2],[3,3]]),dict(pile_refs=[[3,1]]),
                        dict(log=[["CardLockon",0,BANISHED,0,0]]),
                        dict(log=[["CardLockon",1,BANISHED,0,7]]),
                        dict(log=[["CardMove",0,slot(BANISHED,1,face=True),slot(DECK),7]])):
            with self.assertRaises(ValueError):
                state.hear(dict(batch,**changes))
            self.assertEqual(state.heard,3)
        state.hear(batch)
        state.hear(batch)
        self.assertEqual(state.convert.log[-1].back,2)
        with self.assertRaises(ValueError):
            state.hear(dict(batch,back_refs=[[3,3]]))
        state.hear(dict(log_at=4,log=[["CardMove",0,slot(BANISHED,1),slot(DECK),0]],back_refs=[[4,2]]))
        with self.assertRaises(ValueError):
            state.hear(dict(log_at=5,log=[target(0)],back_refs=[[5,2]]))
        state.hear(dict(log_at=5,log=[target(0)],back_refs=[[5,3]]))

    def test_display_does_not_end_a_stay_and_a_real_flip_does(self):
        history = Arrivals()
        up,down = slot(BANISHED,face=True),slot(BANISHED)
        history.read(0,[back(0),["CardFlipTurn",up,1,4,7],target(0)],[],[[2,1]])
        history.read(3,[["CardFlipTurn",up,1,0,7],target(0)],[[4,1]],[[3,1]])
        self.assertFalse(history.backs)
        history.read(5,[["CardFlipTurn",down,0,0,0],target(0)],[[5,1]],[[6,6]])
        self.assertFalse(history.visible)
        self.assertEqual(history.backs,{6:1})
        with self.assertRaises(ValueError):
            history.read(7,[target(0)],[],[[7,1]])

    def test_flipped_copy_keeps_a_distinct_stay_in_a_mixed_selection(self):
        cards = Cards.load()
        mid = next(iter(cards.md))
        state = Standing(cards)
        flip = ["CardFlipTurn",slot(BANISHED,face=True),1,0,mid]
        rows = [["DuelStart",0,0,0,0],back(0),back(1),flip,target(1),target(1),
                ["CardMove",0,slot(BANISHED,1,face=True),slot(DECK),mid]]
        state.hear(dict(log_at=0,log=rows,back_refs=[[3,2],[4,3]],pile_refs=[[5,1],[6,1]]))
        t = Teller(cards)
        t.field,t.out,t.facts,t.rows,t.board = Field(0),[],{},state.convert.log,{}
        a,b = Card(back=2),Card(back=3)
        t.field.pile(1,BANISHED).extend([a,b])
        t.CardFlipTurn(3,*flip[1:])
        self.assertFalse(a.back)
        self.assertEqual(a.arrival,t.rows[5].target_entry)
        self.assertEqual(t.rows[6].entry,a.arrival)
        self.assertLess(a.arrival,0)
        self.assertEqual(state.arrivals.moves,0)
        t.CardLockon(4,*rows[4][1:])
        self.assertEqual([tuple(x[4:]) for x in t.out[1:]],[(1,wire.CLOSED),(0,wire.OPEN)])
        self.assertEqual(t.observed_order(1,BANISHED),[b,a])
        t.skip = len(rows)
        t.CardMove(6,*rows[6][1:])
        self.assertEqual(t.field.pile(1,BANISHED),[b])
        self.assertEqual(b.back,3)

    def test_shadow_uses_one_menu_object_and_no_printing(self):
        s = SimpleNamespace(arrivals=SimpleNamespace(back_by_row={8:(3,1)}),
                            want=[None]*8+[target(2)],
                            pile=lambda p,z:[11,17,13],up=lambda p,i:i==1,
                            seat=SimpleNamespace(backs={11:(4,1),13:(3,1)}))
        offered = [[0,13,BANISHED],[0,11,BANISHED]]
        self.assertEqual(back_index(s,offered,8),0)
        self.assertEqual(back_index(s,offered[::-1],8),1)
        self.assertIsNone(back_index(s,offered[1:],8))
        self.assertIsNone(back_index(s,offered*2,8))
        self.assertIsNone(back_index(s,[*offered,[0,13,DECK]],8))
        for bad in (target(0),target(3),["CardMove",0,slot(BANISHED),slot(DECK),0],
                    ["CardMove",0,slot(BANISHED,2,face=True),slot(DECK),1],
                    ["CardLockon",0,BANISHED | 2 << 8,0,0]):
            s.want[8] = bad
            self.assertIsNone(back_index(s,offered,8))
        s.want[8] = ["CardMove",0,slot(BANISHED,2),slot(DECK),0]
        self.assertEqual(back_index(s,offered,8),0)
        s.seat.backs[17] = (3,1)
        self.assertIsNone(back_index(s,[[0,17,BANISHED]],8))

    def test_automatic_questions_and_terminal_references(self):
        prefix = dict(log_at=0,log=[back(0),target(0)],back_refs=[[1,1]])
        end = dict(log_at=2,log=[["CardMove",0,slot(BANISHED),slot(DECK),0],
                                 ["DuelEnd",1,1,0,0]],back_refs=[[2,1]])
        sent = []
        frames = Frames(sent.append)
        frames.keep(dict(events=[],facts=prefix))
        frames.post(dict(events=[],facts=end))
        joined = closing_interval(2,end["log"],back_refs=end["back_refs"],prefix=prefix["log"],prefix_at=0,prefix_backs=prefix["back_refs"])
        self.assertEqual(sent[0]["facts"],joined)
        obs = Observations()
        obs.observe(dict(facts=prefix))
        obs.terminal = end
        obs.compare_tail(joined)
        with self.assertRaises(ValueError):
            obs.compare_tail(dict(joined,back_refs=[[2,1]]))
