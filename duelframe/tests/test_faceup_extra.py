"""A face-up Extra Deck copy keeps its own identity across promotion."""
from types import SimpleNamespace
from unittest.mock import Mock
import unittest

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Standing
from duelframe.room.tell import Teller
from duelframe.shadow import piles
from duelframe.shadow.engine import EXTRA, GRAVE, HAND, NOWHERE, Seat
from duelframe.shadow.shadow import Shadow


def slot(z,i=0,up=True):
    return 1 | z<<1 | i<<6 | int(up)<<14


class PublicCopies(unittest.TestCase):
    def test_only_a_public_entrance_can_bind_a_card_and_a_new_move_resets_it(self):
        public = SimpleNamespace(told=[],locked=[])
        e = Mock(return_value=1)
        e.card.return_value = 77
        s = Seat(e,public,0,"test")
        s.event("CardMove",51,slot(0),slot(EXTRA,2),0)
        s.event("CardMove",53,slot(1),slot(EXTRA,3),0)
        s.event("CardMove",55,slot(2),slot(GRAVE),0)
        self.assertEqual(s.stays,{51:(1,1,EXTRA,77),53:(2,1,EXTRA,77),55:(1,1,GRAVE,77)})
        self.assertEqual(s.pile_entry,{55:1})
        public.locked.append(dict(uid=51,slot=(1,EXTRA,3)))
        s.event("CardLockon",1,3<<8|EXTRA,0,0)
        s.event("CardHappen",slot(EXTRA,3),77,12<<16|51,0)
        s.event("CardMove",51,slot(EXTRA,3),slot(HAND,up=False),0)
        s.event("CardMove",51,slot(HAND,up=False),slot(EXTRA,3),0)
        s.event("CardMove",51,slot(EXTRA,3),slot(GRAVE,1),0)
        self.assertEqual(s.pile_refs,[[3,1],[4,1],[5,1],[7,7]])
        self.assertEqual(s.pile_entry,{55:1,51:2})
        self.assertEqual(s.stays[51],(2,1,GRAVE,77))
        self.assertEqual(s.stays[53],(2,1,EXTRA,77))
        self.assertNotIn(51,{x for row in s.log for x in row[1:]})
        # An Extra Deck inspection has no entrance. Even a card
        # publicly shown as it leaves does not acquire a prior slot.
        s.event("CardMove",59,slot(EXTRA,1,False),slot(GRAVE,2),0)
        s.event("CardMove",61,slot(EXTRA,1),slot(GRAVE,3),0)
        self.assertEqual(len(s.pile_refs),4)

    def test_two_simultaneous_stays_can_share_a_serial_without_sharing_a_zone(self):
        state = Standing(Cards.load())
        add = ["CardMove",0,slot(1),slot(EXTRA,3),77]
        move = ["CardMove",0,slot(EXTRA,3),slot(GRAVE),77]
        rows = [add,move,["CardHappen",slot(GRAVE),77,11<<16,77]]
        state.hear(dict(log=rows,log_at=0,pile_refs=[[1,1],[2,1]]))
        first,second,third = state.convert.log
        self.assertEqual((first.extra_arrival,second.extra_entry,second.arrival,third.source_entry),(1,1,1,1))
        self.assertEqual((first.arrival,second.entry,third.extra_entry),(0,0,0))
        self.assertFalse(state.arrivals.faceup_extra)
        self.assertEqual(state.arrivals.visible,{1:(1,GRAVE,77)})

    def test_only_this_open_copy_may_supply_the_activation_or_departure(self):
        a = ["CardMove",0,slot(0),slot(EXTRA,2),77]
        b = ["CardMove",0,slot(1),slot(EXTRA,3),77]
        off = ["CardMove",0,slot(EXTRA,3),slot(HAND,up=False),77]
        state = Standing(Cards.load())
        state.hear(dict(log=[["DuelStart",0,0,0,0],a,b],log_at=0))
        for bad in (["CardMove",0,slot(EXTRA,3,False),slot(0),77],
                    ["CardMove",0,slot(EXTRA,3)^1,slot(0),77],
                    ["CardHappen",slot(EXTRA,3),88,11<<16,88]):
            with self.assertRaises(ValueError):
                state.hear(dict(log_at=3,log=[bad],pile_refs=[[3,2]]))
        receipt = dict(log_at=3,log=[off],pile_refs=[[3,2]])
        state.hear(receipt)
        state.hear(receipt)
        with self.assertRaises(ValueError):
            state.hear(dict(receipt,pile_refs=[[3,3]]))
        with self.assertRaises(ValueError):
            state.hear(dict(log_at=4,log=[off],pile_refs=[[4,2]]))
        self.assertEqual(state.arrivals.faceup_extra,{3:(1,EXTRA,77)})

    def test_the_promoted_copy_is_used_also_after_the_last_prompt(self):
        data = SimpleNamespace(md={7:70},art={},stats={70:(0x1000021,1,1,4,500,400)})
        t = Teller(data)
        t.me,t.field,t.facts,t.board,t.slots,t.out,t.moved = 0,Field(0),dict(pile_names=[]),dict(cards=[]),{},[],[]
        hidden = Card(70,8)
        a,b = Card(70,wire.OPEN,status=8,extra_stay=2),Card(70,wire.OPEN,extra_stay=3)
        pile = t.field.pile(1,EXTRA)
        pile.extend([hidden,a,b])
        state = Standing(Cards.load())
        state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0],
               ["CardMove",0,slot(0),slot(EXTRA,1),7],["CardMove",0,slot(1),slot(EXTRA,2),7]]))
        lock = ["CardLockon",1,2<<8|EXTRA,0,0]
        move = ["CardMove",0,slot(EXTRA,2),slot(HAND,up=False),7]
        state.hear(dict(log_at=3,log=[lock,move],pile_refs=[[3,2],[4,2]]))
        t.rows = state.convert.log
        t.CardLockon(3,*lock[1:])
        self.assertEqual(t.out,[wire.say(wire.BECOME_TARGET,"5B",1,1,wire.EXTRA,1,wire.OPEN)])
        t.lie(1,EXTRA,[0,70,70],{0})
        t.pile_identities()
        self.assertEqual([t.slots[1,EXTRA,i][2] for i in range(3)],[0,2,1])
        self.assertEqual(t.observed_order(1,EXTRA),[hidden,b,a])
        self.assertEqual(pile,[hidden,a,b])
        t.skip = 5
        t.CardMove(4,*move[1:])
        self.assertIs(t.field.pile(1,HAND)[0],a)
        self.assertFalse(a.extra_stay)
        self.assertEqual(pile,[hidden,b])
        self.assertEqual(t.out[-1][1:9],bytes([0,0,0,0,1,wire.EXTRA,1,wire.OPEN]))
        with self.assertRaises(ValueError):
            t.extra_copy(1,EXTRA,1,70,2)
        with self.assertRaises(ValueError):
            t.extra_copy(1,EXTRA,0,70,3)

    def test_shadow_uses_the_observed_entrance_even_when_both_printings_are_identical(self):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 0,1,0,5
        s.asked = [dict(end=6)]
        row = ["CardMove",0,slot(EXTRA,2),slot(HAND,up=False),77]
        s.want = [None]*5+[row]
        s.arrivals = SimpleNamespace(by_row={5:(2,1,EXTRA,77)})
        s.seat = SimpleNamespace(stays={11:(2,1,EXTRA,77),13:(3,1,EXTRA,77)})
        s.e = lambda fn,p,z,i:int(i>0)
        s.pile = lambda p,z:[9,11,13]
        s.uid = lambda p,z,i:s.pile(p,z)[i]
        s.card = lambda uid:77
        choices = [[77,13,EXTRA],[77,11,EXTRA]]
        self.assertEqual(piles.selection(s,choices,1,1,True,[]),[1])
        s.want[5] = ["CardMove",3<<16,slot(EXTRA,2),slot(2),77]
        self.assertEqual(s.extra_summon(s.want[5],choices),1)
        self.assertIsNone(s.extra_summon(s.want[5],choices[:1]))
        self.assertIsNone(s.extra_summon(s.want[5],choices+[[77,11,GRAVE]]))
        s.asked[0]["end"] = 5
        self.assertIsNone(piles.extra_source(s,5))
        self.assertIsNone(s.extra_summon(s.want[5],choices))
        s.asked[0]["end"] = 6
        s.e = lambda fn,p,z,i:int(i==2)
        self.assertIsNone(piles.extra_source(s,5))
        self.assertIsNone(s.extra_summon(s.want[5],choices))
        self.assertFalse(piles.selection(s,choices,1,1,True,[]))
        s.waiting = ("WaitInput",4,0,2,1)
        s.items = lambda:[[77,13,EXTRA,11<<16|77]]
        s.want[5] = ["CardHappen",slot(EXTRA,2),77,12<<16,77]
        self.assertIsNone(s.offered(((1,EXTRA,2),(3,),77,0)))
        self.assertIsNone(piles.extra_trigger(s,5,s.items()))
        s.e = lambda fn,p,z,i:int(i>0)
        self.assertIsNone(s.offered(((1,EXTRA,2),(3,),77,0)))
        self.assertIsNone(piles.extra_trigger(s,5,s.items()))
        rows = [*s.items(),[77,11,EXTRA,10<<16|77],[77,11,EXTRA,11<<16|77]]
        self.assertEqual(piles.extra_trigger(s,5,rows),2)
        self.assertIsNone(piles.extra_trigger(s,5,rows+rows))
        self.assertIsNone(piles.extra_trigger(s,5,rows+[[77,11,GRAVE,11<<16|77]]))
        for phase in (4,5):
            s.waiting = ("WaitInput",phase,0,2,1)
            act = (1,EXTRA,2),(3,),77,0
            s.items = lambda:rows
            self.assertEqual(s.offered(act),[("DuelComDoCommand",1,NOWHERE,2,3)])
            for conflicts in ([[77,11,EXTRA,11<<16|88]],[[77,11,EXTRA,0]],
                              rows+[[77,11,GRAVE,11<<16|77]],rows+rows):
                s.items = lambda:conflicts
                self.assertIsNone(s.offered(act))
        s.arrivals.by_row[5] = (3,1,EXTRA,77)
        for wrong in (["CardMove",0,slot(EXTRA,1),slot(HAND,up=False),77],
                      ["CardHappen",slot(EXTRA,1),77,12<<16,77],
                      ["CardLockon",1,EXTRA | 1<<8,0,0],
                      ["CardLockon",1,EXTRA | 3<<8,0,0],
                      ["CardLockon",1,EXTRA,0,0]):
            s.want[5] = wrong
            self.assertIsNone(piles.extra_source(s,5))
            self.assertFalse(piles.selection(s,choices,1,1,True,[]))
        s.want[5] = ["CardLockon",1,EXTRA | 2<<8,0,0]
        self.assertEqual(piles.selection(s,choices,1,1,True,[]),[0])
        self.assertFalse(piles.selection(s,choices+[[77,13,GRAVE]],1,1,True,[]))

    def test_one_batch_cannot_target_the_same_extra_copy_twice(self):
        t = Teller(SimpleNamespace(md={7:70},art={},stats={}))
        t.me,t.field,t.out,t.board,t.facts = 0,Field(0),[],dict(cards=[]),{}
        t.field.pile(1,EXTRA).append(Card(70,wire.OPEN,extra_stay=2))
        state = Standing(Cards.load())
        lock = ["CardLockon",1,EXTRA,0,0]
        state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0],["CardMove",0,slot(1),slot(EXTRA),7],lock,lock],
                        pile_refs=[[2,2],[3,2]]))
        t.rows = state.convert.log
        with self.assertRaisesRegex(ValueError,"repeated"):
            t.CardLockon(2,*lock[1:])
        self.assertEqual(t.out,[])
        t.rows = t.rows[:3]
        t.CardLockon(2,*lock[1:])
        t.CardLockon(2,*lock[1:])
        self.assertEqual(len(t.out),2)
