"""A disclosed choice can include both public stays and private deck cards."""
from types import SimpleNamespace as Obj
import unittest

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Standing
from duelframe.room.tell import Teller
from duelframe.shadow import display
from duelframe.shadow.engine import DECK, GRAVE
from duelframe.shadow.piles import Arrivals


class MixedDisclosures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def setUp(self):
        self.prefix = [["DuelStart",0,0,0,0],["CardMove",0,30,16416,4027],
                       ["CardMove",0,30,16480,4024],["CardMove",0,30,16544,4027],
                       ["ChainRun",0,2,1,20232],["ChainStep",0,2,0,20232]]
        lock = ["CardLockon",0,2<<8|GRAVE,1,0]
        self.rows = [lock,lock[:],["CardLockon",0,DECK,2,4027]]
        history = self.prefix+self.rows
        self.calls = [("DuelListSetCardExData",i,j+1) for j,i in enumerate((2,1,0))]+[("DuelListSetIndex",3)]
        point = Obj(cursor=6,n=1,waiting=("RunList",0,9,0,0),ways=[self.calls])
        point.disclosure = (1,3,3,((42,DECK),(80,GRAVE),(84,GRAVE)))
        self.history = Arrivals()
        self.history.read(0,history,(),grave_marks=[[7,1]])
        self.s = Obj(stack=[point],cursor=9,want=history,arrivals=self.history,
                     uids=[0,80,82,84,50,0,84,80,42])
        self.marker = dict(name="SelectedDisplay",log_at=6,player=0,link=1,count=3,grave_entries=[3,1])

    def identified(self,first=6):
        out = {}
        display.confirmed(self.s,list(display.mixed_candidates(self.s.want,first)),out)
        return display.events(out)

    def test_only_public_arrivals_leave_the_local_follower(self):
        self.assertEqual(self.identified(0),[self.marker])
        self.assertEqual(self.identified(),[self.marker])
        self.assertEqual(self.identified(7),[])
        self.history.raised[6] = (3,0,GRAVE,4027)
        self.assertEqual(self.identified(),[self.marker])
        self.assertEqual(display.events(dict(through_end=False,mixed_displays=[[6,0,1,3,[3,1]]])),[])
        self.s.uids[6] = 80
        self.assertEqual(self.identified(),[])

    def test_incomplete_or_unrelated_evidence_is_not_a_grave_group(self):
        for row,j,bad in ((self.prefix[5],4,17),(self.rows[0],3,0),(self.rows[0],2,GRAVE),
                          (self.rows[2],4,0),(self.rows[2],2,DECK+256),(self.rows[1],1,1)):
            old,row[j] = row[j],bad
            self.assertEqual(self.identified(),[])
            row[j] = old
        self.s.cursor = 8
        self.assertEqual(self.identified(),[])
        self.s.cursor = 9
        self.s.stack[0].waiting = ("RunList",0,11,0,0)
        self.assertEqual(self.identified(),[])
        self.s.stack[0].waiting = ("RunList",0,9,0,0)
        self.history.raised.clear()
        self.assertEqual(self.identified(),[])

    def test_both_seats_require_exact_selected_handles_and_zones(self):
        point = self.s.stack[0]
        for mode,offer in (("mine",None),("RunList 0 9",[42,80,84])):
            point.why,point.offer = mode,offer
            self.assertEqual(self.identified(),[self.marker])
            saved = point.disclosure
            for bad in (None,(1,2,2,saved[3]),(2,*saved[1:]),
                        (1,3,3,((42,DECK),(84,GRAVE),(80,GRAVE))),
                        (1,3,3,((42,GRAVE),(80,GRAVE),(84,GRAVE)))):
                point.disclosure = bad
                self.assertEqual(self.identified(),[])
            point.disclosure = saved
            old,self.calls[0] = self.calls[0],("DuelListSetCardExData",999,1)
            self.assertEqual(self.identified(),[])
            self.calls[0] = old

    def test_unverified_grave_disclosure_cannot_become_a_deck_top(self):
        state = Standing(self.cards)
        state.hear(dict(log_at=0,log=self.prefix))
        with self.assertRaisesRegex(ValueError,"missing audit"):
            state.hear(dict(log_at=6,log=self.rows))
        self.assertFalse(any(r[0]=="CardLockon" for r in state.convert.log))

    def test_an_independent_blind_selection_authenticates_only_its_deck_rows(self):
        for size in (2,3,5):
            rows = [self.rows[0]]+[["CardLockon",0,DECK|i<<8,2,4027] for i in range(size)]
            marker = dict(log_at=7,player=0,link=1,count=size)
            state = Standing(self.cards)
            state.hear(dict(log_at=0,log=self.prefix))
            state.blind_display(marker)
            state.hear(dict(log_at=6,log=rows))
            self.assertFalse(getattr(state.convert.log[6],"blind_display",None))
            for row in state.convert.log[7:]:
                self.assertEqual(row.blind_display,(7,0,1,size))
                self.assertIsNone(row.selected_display)
            for bad in (dict(link=2),dict(player=1),dict(log_at=8),dict(count=size+1)):
                other = Standing(self.cards)
                other.blind_display({**marker,**bad})
                with self.assertRaises(ValueError):
                    other.hear(dict(log_at=0,log=self.prefix+rows))

    def receive(self):
        state = Standing(self.cards)
        state.hear(dict(log_at=0,log=self.prefix))
        state.selected_display(self.marker)
        state.selected_display(self.marker)
        state.hear(dict(log_at=6,log=self.rows))
        self.assertTrue(all(type(row) is list for row in self.rows))
        return state

    def test_visible_slots_are_highlighted_and_only_the_viewer_gets_deck_names(self):
        for first in (0,1):
            for me in (0,1):
                state = self.receive()
                t = Teller(self.cards)
                t.me,t.field,t.rows,t.out = me,Field(first),state.convert.log,[]
                t.running_link = (0,2,t.code(20232))
                t.resolving = t.applied_link = 1
                pile = t.field.pile(0,GRAVE)
                a,b = t.code(4027),t.code(4024)
                pile.extend(Card(code,1,arrival=j) for j,code in enumerate((a,b,a),1))
                top = Card(101)
                t.field.pile(0,DECK).extend([Card(),top])
                t.CardLockon(6,*self.rows[0][1:])
                expected = [wire.say(83,"5B",1,first,wire.GRAVE,i,1)for i in (0,2)]
                if me:
                    expected.append(wire.say(31,"3BI3B",1-first,0,1,a,first,wire.DECK,0))
                self.assertEqual(t.out,expected)
                self.assertEqual(t.skip,9)
                self.assertEqual(top.code,101)
                self.assertEqual([x.arrival for x in pile],[1,2,3])
                self.assertEqual([x.arrival for x in t.observed_order(0,GRAVE)],[2,3,1])
                t.resolving = 2
                with self.assertRaisesRegex(ValueError,"link"):
                    t.CardLockon(6,*self.rows[0][1:])

    def test_no_conflicting_stays_late_events_or_forged_reveals(self):
        state = self.receive()
        with self.assertRaisesRegex(ValueError,"conflicting"):
            state.selected_display(dict(self.marker,grave_entries=[1,3]))
        for bad in (None,False,[1,1],[1,2,3],[1,0],[True,2],[-1],[]):
            with self.assertRaises(ValueError):
                Standing(self.cards).selected_display(dict(self.marker,grave_entries=bad))
        for bad in ([3],[3,5]):
            state = Standing(self.cards)
            state.selected_display(dict(self.marker,grave_entries=bad))
            with self.assertRaises(ValueError):
                state.hear(dict(log_at=0,log=self.prefix+self.rows))
        state = Standing(self.cards)
        state.selected_display(self.marker)
        with self.assertRaisesRegex(ValueError,"overlap"):
            state.blind_display(dict(log_at=7,player=0,link=1,count=3))
