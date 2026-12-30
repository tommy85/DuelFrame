"""A disclosed choice can include both public stays and private deck cards."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock

import numpy as np

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.seat import Disclosure, Seat, Standing, mandatory_disclosure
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

    def forced(self):
        slot = [0,GRAVE,1]
        actions = [dict(api="pick",args=[0],card_id=4027,text_id=0,own_deck_candidate=True),
                   dict(api="pick",args=[1],card_id=4027,text_id=0,candidate_slot=slot)]
        data = dict(me=0,prompt="RunList",subtype=9,actions=actions,
                    selection=dict(min=2,max=2,count=2,multi=True,picked=[]),counts=[[0]*18,[0]*18],
                    cards=[dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=mid)
                           for i,mid in enumerate((4024,4027))])
        data["counts"][0][DECK],data["counts"][0][GRAVE] = 30,2
        t = Teller(self.cards)
        t.me,t.resolving,t.applied_link = 0,1,1
        t.running_link = (0,2,t.code(20232))
        rows = [(15,0,t.code(4027),None,loc,"pick",(i,)) for i,loc in enumerate((None,tuple(slot)))]
        facts = dict(log_at=4,resolving=1,activating=None,locked=[],ask=["RunList",0,9,0],
                     said=dict(text=754,mix=[]),log=self.prefix[-2:],
                     chain=[dict(player=0,zone=2,number=1,card=20232,state=1,targets=[])])
        return Obj(now=Obj(data=data,semantic=rows),facts=facts,tell=t,
                   convert=Obj(going=False),leave=None,finish=None)

    def test_only_a_compulsory_display_of_every_copy_is_automatic(self):
        q = self.forced()
        self.assertEqual(mandatory_disclosure(q),[1,0])
        for obj,changes in ((q,dict(leave=2)),(q,dict(finish=3)),(q.convert,dict(going=True)),
                            (q.tell,dict(applied_link=2)),(q.tell,dict(disabled={1}))):
            before = vars(obj).copy()
            vars(obj).update(changes)
            self.assertIsNone(mandatory_disclosure(q))
            vars(obj).update(before)
        for obj,changes in ((q.facts,dict(said=dict(text=285,mix=[]))),(q.facts,dict(log=[])),
                            (q.facts["chain"][0],dict(player=1)),(q.facts["chain"][0],dict(targets=[[0,2,0]])),
                            (q.now.data["selection"],dict(min=1)),(q.now.data["selection"],dict(count=3)),
                            (q.now.data["selection"],dict(picked=[0])),(q.now.data,dict(typed_group=(2,7))),
                            (q.now.data["actions"][0],dict(own_deck_candidate=False)),
                            (q.now.data["actions"][1],dict(candidate_slot=[1,GRAVE,1])),
                            (q.now.data["cards"][1],dict(card_id=4024)),(q.now.data["cards"][1],dict(face_up=False))):
            before = obj.copy()
            obj.update(changes)
            self.assertIsNone(mandatory_disclosure(q),changes)
            obj.clear()
            obj.update(before)

    def test_no_missing_target_evidence_or_duplicate_grave_positions(self):
        for key in ("locked","targets"):
            q = self.forced()
            del (q.facts if key=="locked" else q.facts["chain"][0])[key]
            self.assertIsNone(mandatory_disclosure(q))
        for change in (dict(face_up=False),dict(card_id=4024)):
            q = self.forced()
            cards = q.now.data["cards"]
            cards.insert(0,dict(cards[-1],**change))
            self.assertIsNone(mandatory_disclosure(q))

    def test_changed_menu_cannot_consume_the_next_pick_or_confirmation(self):
        q = self.forced()
        progress = Disclosure.begin(q,[1,0])
        q.facts.update(log_at=6,log=[])
        q.now.data["selection"]["picked"] = [1]
        q.now.data["actions"] = q.now.data["actions"][:1]
        q.now.semantic = q.now.semantic[:1]
        picked,final = progress.advance(q.now,q.facts,q.tell)
        self.assertEqual(picked,0)
        for obj,change in ((q.facts,dict(log_at=7)),(q.facts,dict(log=[["Idle",0,0,0,0]])),
                           (q.facts["chain"][0],dict(card=20233)),(q.now.data,dict(subtype=6)),
                           (q.now.data["actions"][0],dict(args=[1])),(q.now.data["actions"][0],dict(card_id=4024)),
                           (q.now.data["selection"],dict(picked=[0])),(q.now.data["cards"][1],dict(index=0))):
            before = obj.copy()
            obj.update(change)
            self.assertIsNone(progress.advance(q.now,q.facts,q.tell),change)
            obj.clear()
            obj.update(before)
        q.now.data["actions"] = [dict(api="multi",args=[1,0],card_id=0,text_id=0)]
        q.now.data["selection"]["picked"] = [1,0]
        q.now.semantic = [(15,0,0,None,None,"multi",(1,0))]
        self.assertEqual(final.advance(q.now,q.facts,q.tell),(0,None))
        q.now.data["actions"][0]["args"] = [0,1]
        self.assertIsNone(final.advance(q.now,q.facts,q.tell))

    def test_seat_confirms_only_the_group_then_asks_for_the_summon(self):
        q = self.forced()
        t = q.tell
        t.field,t.board,t.slots = Field(0),dict(turn_player=0),{}
        t.hear = Mock(return_value=[])
        s = Seat(self.cards,[])
        s.teller,s.open,s.said,s.facts = t,s.standing,dict(seq=1),q.facts
        reader = s.open.reader = Mock()
        reader.read.return_value = now = q.now
        reader.answered.return_value = False
        q.facts["field"] = []
        now.parts,now.seen,now.rule = lambda:{},[0,1],None
        now.board,now.pendulum,now.chosen = Obj(),None,[]
        now.menu = np.zeros((2,6),dtype=int)
        now.menu[:,0] = 3
        cv = s.open.convert = Mock(done=[],going=False,limit=False,summon=False)
        cv.frame.return_value = dict(msg=15,context=[0]*8,aux=[0]*256,menu_aux=[])
        cv.settled.return_value = None
        choices = now.data["actions"]
        semantic = now.semantic
        self.assertEqual(s.ask(),1)
        self.assertTrue(s.open.disclosure)
        self.assertEqual(s.news(),[])
        q.facts.update(log_at=6,log=[])
        now.data["actions"],now.semantic = choices[:1],semantic[:1]
        now.data["selection"]["picked"] = [1]
        cv.settled.return_value = 0
        now.data["actions"][0]["card_id"] = 4024
        with self.assertRaisesRegex(ValueError,"inconsistent disclosure"):
            s.ask()
        now.data["actions"][0]["card_id"] = 4027
        self.assertEqual(s.ask(),0)
        now.data["actions"] = [dict(api="multi",args=[1,0],card_id=0,text_id=0)]
        now.data["selection"]["picked"] = [1,0]
        now.semantic = [(15,0,0,None,None,"multi",(1,0))]
        now.data["actions"][0]["args"] = [0,1]
        now.rule = 0
        with self.assertRaisesRegex(ValueError,"inconsistent disclosure"):
            s.ask()
        now.data["actions"][0]["args"] = [1,0]
        now.rule = None
        self.assertEqual(s.ask(),0)
        self.assertIsNone(s.open.disclosure)
        self.assertEqual(s.news(),[])
        cv.settled.return_value = None
        now.data.update(actions=choices,subtype=6,selection=dict(min=1,max=1,count=2,multi=False,picked=[]))
        now.semantic = [(v[0],v[1],v[2],v[3],v[4],"list",v[6]) for v in semantic]
        for a in choices:
            a["api"] = "list"
        q.facts.update(ask=["RunList",0,6,0],said=dict(text=285,mix=[]))
        s.given = None
        self.assertIsInstance(s.ask(),Question)
        self.assertEqual(s.news()[-1][:6],bytes([15,0,0,1,1,2]))
        self.assertEqual(s.answer(bytes([1,1])),1)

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

    def test_deck_and_grave_callbacks_can_be_interleaved(self):
        for where in (0,1,2):
            q = MixedDisclosures()
            q.setUp()
            q.rows.insert(where,q.rows.pop())
            q.s.want = q.prefix+q.rows
            q.s.uids.insert(6+where,q.s.uids.pop())
            order = [2,1]
            order.insert(where,0)
            q.calls[:] = [("DuelListSetCardExData",i,j+1) for j,i in enumerate(order)]+[("DuelListSetIndex",3)]
            q.s.arrivals = Arrivals()
            q.s.arrivals.read(0,q.s.want,(),grave_marks=[[8 if where<2 else 7,1]])
            q.s.stack.append(Obj(cursor=9,n=1,waiting=("RunList",1,138,0,1)))
            self.assertEqual(q.identified(),[q.marker])
            s = q.receive()
            t = Teller(self.cards)
            t.me,t.field,t.rows,t.out = 1,Field(0),s.convert.log,[]
            t.resolving = t.applied_link = 1
            t.running_link = (0,2,t.code(20232))
            a,b = t.code(4027),t.code(4024)
            t.field.pile(0,GRAVE).extend(Card(code,1,arrival=j)for j,code in enumerate((a,b,a),1))
            t.field.pile(0,DECK).append(Card())
            t.CardLockon(6,*q.rows[0][1:])
            self.assertEqual([m[0]for m in t.out],[83,83,31])
            self.assertEqual([m[4]for m in t.out[:2]],[0,2])
            self.assertEqual(t.field.pile(0,DECK)[0].code,0)
            self.assertEqual([x.arrival for x in t.observed_order(0,GRAVE)],[2,3,1])
            q.s.uids[6+where] = 84
            self.assertFalse(q.identified())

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
            mixed = (6,0,1,size+1,1)
            raw = dict(marker,name="BlindDisplay")
            self.assertTrue(display.independent_blind(self.prefix+rows,mixed,[raw]))
            split = [rows[1],rows[0],*rows[2:]]
            self.assertFalse(display.independent_blind(self.prefix+split,mixed,[raw]))
            state = Standing(self.cards)
            state.hear(dict(log_at=0,log=self.prefix))
            state.blind_display(marker)
            state.hear(dict(log_at=6,log=rows))
            self.assertFalse(getattr(state.convert.log[6],"blind_display",None))
            for row in state.convert.log[7:]:
                self.assertEqual(row.blind_display,(7,0,1,size))
                self.assertIsNone(row.selected_display)
            for bad in (dict(link=2),dict(player=1),dict(log_at=8),dict(count=size+1)):
                self.assertFalse(display.independent_blind(self.prefix+rows,mixed,[{**raw,**bad}]))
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
