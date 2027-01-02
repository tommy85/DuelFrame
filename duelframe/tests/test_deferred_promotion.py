"""A grave highlight can precede an automatic reply and later promotions."""
import unittest
from types import SimpleNamespace

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Field,Card
from duelframe.room.seat import Standing,grave_highlights
from duelframe.room.tell import Teller
from duelframe.shadow.engine import GRAVE


class DeferredPromotion(unittest.TestCase):
    def setUp(self):
        self.names = [11,12,11,13]
        self.t = Teller(SimpleNamespace(md={k:k+100 for k in self.names+[14]},art={}))
        self.t.field,self.t.out,self.t.me = Field(1),[],1
        self.pile = self.t.field.pile(0,GRAVE)
        self.pile.extend(Card(v+100,wire.OPEN,arrival=i+1) for i,v in enumerate(self.names))
        self.mark = ["CardLockon",0,GRAVE | 3<<8,1,0]
        self.append = ["CardMove",12<<16,16398,16384 | GRAVE<<1 | 4<<6,14]
        self.names_after = [[0,GRAVE,i,v,v] for i,v in enumerate([11,12,13,11,14])]

    def test_delayed_conversion_preserves_the_unique_promoted_copy_without_changing_sdk_order(self):
        state = Standing(Cards.load())
        begin = [["DuelStart",0,0,0,0]] + [
            ["CardMove",0,30,16384 | GRAVE<<1 | i<<6,v] for i,v in enumerate(self.names)]
        state.hear(dict(log_at=0,log=begin))
        incoming = dict(log_at=5,log=[self.mark,self.append],pile_names=self.names_after)
        state.hear(incoming)
        state.hear(incoming)
        state.hear(dict(log_at=7,log=[["PhaseChange",0,5,0,0]]))
        self.assertEqual(type(incoming["log"][0]),list)
        t = self.t
        t.rows = state.convert.log
        t.skip = 6
        t.CardLockon(5,*self.mark[1:])
        self.assertEqual([x.arrival for x in t.observed_order(0,GRAVE)],[1,2,4,3])
        self.assertEqual([x.arrival for x in self.pile],[1,2,3,4])
        self.assertEqual(t.out,[])
        t.facts = {}
        # A later activation can promote the other namesake independently.
        self.assertIs(t.public_promotion(0,GRAVE,3,111,1),self.pile[0])
        self.assertEqual([x.arrival for x in t.observed_order(0,GRAVE)],[2,4,3,1])
        self.assertEqual([x.arrival for x in self.pile],[1,2,3,4])

    def test_missing_or_unrelated_positions_are_not_evidence(self):
        rows,names = [self.mark,self.append],self.names_after
        def check(events,pile=names):
            return list(grave_highlights(events,dict(pile_names=pile),[5,0]))
        self.assertEqual(check(rows),[(0,((11,0),(12,0),(13,0),(11,0)),())])
        self.assertEqual(check(rows,names[:-1]),[])
        self.assertEqual(check(rows,names[:-1]+[names[0]]),[])
        self.assertEqual(check(rows,names[:-1]+[[0,GRAVE,4,13,13]]),[])
        self.assertEqual(check([self.mark,*rows]),[])
        self.assertEqual(check([self.mark,["CardHappen",16608,11,0,11],self.append]),[])
        self.assertEqual(check([self.mark,["CardMove",0,16608,30,11],self.append]),[])
        self.assertEqual(check([self.mark,["CardMove",0,30,16416,14]]),[])
        self.assertEqual(check([["CardLockon",0,GRAVE | 2<<8,1,0],self.append]),[])
        self.assertEqual(check([["CardLockon",0,GRAVE | 3<<8,0,0],self.append]),[])

    def test_an_automatic_answer_cannot_hide_an_incorrect_arrival(self):
        for stamp,duplicate,accepted in ((5,False,True),(1,False,False),(5,True,False)):
            with self.subTest(stamp=stamp,duplicate=duplicate):
                state = Standing(Cards.load())
                start = [["DuelStart",0,0,0,0]] + [
                    ["CardMove",0,30,16384 | GRAVE<<1 | i<<6,v] for i,v in enumerate(self.names)]
                state.hear(dict(log_at=0,log=start))
                entries = [*self.names_after[:-1],[0,GRAVE,4,14,77,stamp]]
                if duplicate:
                    entries[2] = [0,GRAVE,2,13,78,stamp]
                state.hear(dict(log_at=5,log=[self.mark,self.append],pile_names=entries))
                state.hear(dict(log_at=7,log=[["PhaseChange",0,5,0,0]]))
                self.assertEqual(bool(getattr(state.convert.log[5],"grave_order",None)),accepted)

    def test_ambiguous_or_conflicting_namesakes_do_not_reorder(self):
        t = self.t
        for rows in (((11,0),(12,0),(13,0),(11,1)), ((11,0),(12,0),(13,0),(14,0))):
            t.raised_grave(0,rows)
            self.assertEqual(t.field.promoted,{})
        self.pile[1].code = 111
        after = ((11,0),(11,0),(13,0),(11,0))
        t.raised_grave(0,after)
        self.assertEqual(t.field.promoted,{})
        t.raised_grave(0,(*after[:3],(11,2)))
        self.assertEqual([x.arrival for x in t.observed_order(0,GRAVE)],[1,3,4,2])

    def test_numbered_departure_exposes_which_namesake_survived_after_a_highlight(self):
        def grave(i):
            return 1<<14 | GRAVE<<1 | i<<6
        for left,target in ((1,3),(3,1)):
            with self.subTest(left=left):
                state = Standing(Cards.load())
                state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0]] + [
                    ["CardMove",0,30,grave(i),v] for i,v in enumerate(self.names)]))
                rows = [self.mark,self.append,["CardHappen",grave(4),11,12<<16,11],
                        ["CardMove",0,30,grave(5),12],["CardMove",0,grave(5),30,11]]
                facts = dict(log_at=5,log=rows,pile_refs=[[7,left],[9,left]],
                             pile_names=[[0,GRAVE,i,v,v] for i,v in enumerate([12,13,11,14,12])])
                state.hear(facts)
                state.hear(facts)
                state.hear(dict(log_at=10,log=[["PhaseChange",0,5,0,0]]))
                t = self.t
                t.field.promoted.clear()
                t.rows, t.skip = state.convert.log, 6
                self.assertEqual(t.rows[5].grave_exits, ((left,11),))
                self.assertEqual(t.rows[5].grave_order, ((12,0),(13,0),(11,0)))
                t.CardLockon(5,*self.mark[1:])
                self.assertEqual(t.observed_order(0,GRAVE)[-1].arrival,target)
                self.assertEqual([x.arrival for x in self.pile],[1,2,3,4])
                self.assertEqual(t.out, [])
                for bad in (dict(pile_refs=[[7,left]]), dict(pile_refs=[[9,left]]),
                            dict(pile_refs=[[7,left],[9,target]]),
                            dict(pile_names=facts["pile_names"][:-1]+[[0,GRAVE,4,13,13]])):
                    with self.subTest(bad=bad):
                        trial = Standing(Cards.load())
                        trial.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0]] + [
                            ["CardMove",0,30,grave(i),v] for i,v in enumerate(self.names)]))
                        trial.hear(dict(facts, **bad))
                        self.assertFalse(getattr(trial.convert.log[5],"grave_order",None))

    def test_targeted_exit_then_a_new_deposit_activates_and_leaves(self):
        def grave(i):
            return 1<<14 | GRAVE<<1 | i<<6
        def convert(refs,tail=11,top=3):
            state = Standing(Cards.load())
            state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0]] + [
                ["CardMove",0,30,grave(i),v] for i,v in enumerate(self.names)]))
            rows = [self.mark,["CardLockon",0,GRAVE | top<<8,0,0],
                    ["CardMove",0,grave(3),30,11],
                    ["CardMove",0,30,grave(3),14],["CardMove",0,30,grave(4),11],
                    ["CardHappen",grave(4),14,12<<16,14],["CardMove",0,grave(4),26,14]]
            facts = dict(log_at=5,log=rows,pile_refs=refs,
                         pile_names=[[0,GRAVE,i,v,v] for i,v in enumerate([11,13,12,tail])])
            state.hear(facts)
            state.hear(facts)
            return state.convert.log
        refs = [[6,1],[7,1],[10,5],[11,5]]
        t = self.t
        t.rows,t.skip = convert(refs),6
        self.assertEqual(t.rows[5].grave_exits,((1,11),))
        self.assertEqual(t.rows[5].grave_order,((11,0),(13,0),(12,0)))
        t.CardLockon(5,*self.mark[1:])
        self.assertEqual([x.arrival for x in t.observed_order(0,GRAVE)],[1,3,4,2])
        self.assertEqual([x.arrival for x in self.pile],[1,2,3,4])
        self.assertEqual(t.out,[])
        for bad in (refs[1:],refs[:2]+refs[3:],refs[:-1],[[6,3],*refs[1:]]):
            self.assertFalse(getattr(convert(bad)[5],"grave_order",None))
        self.assertFalse(getattr(convert(refs,tail=14)[5],"grave_order",None))
        self.assertFalse(getattr(convert(refs,top=2)[5],"grave_order",None))

    def test_departure_alone_cannot_identify_the_highlight(self):
        for survivor,exits in (
            (((12,0),(11,0),(13,0)), ((1,11),)),  # remaining order never changed
            (((12,0),(13,0),(11,0)), ((1,13),)),  # wrong departure name
            (((12,0),(13,0),(11,0)), ((8,11),)),  # unknown stay
            (((12,0),(13,0),(11,1)), ((1,11),)),  # departed stay claimed again
        ):
            self.t.raised_grave(0,survivor,exits)
            self.assertEqual(self.t.field.promoted,{})
