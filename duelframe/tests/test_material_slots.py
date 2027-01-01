"""Overlay addresses are public. Instance handles remain on the desktop."""
from types import SimpleNamespace as Obj
import json
import unittest
from unittest.mock import patch

from duelframe.room import wire, xyz
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.shadow.engine import Seat


class Engine:
    def __init__(self):
        self.ids = (8001, 8021, 8051, 8077)
        self.titles = (11, 12, 13, 13)
        self.order = (3,1,2)
        self.visible = [True]*4
        self.limit = 1

    def __call__(self, method, *args):
        if method == "DuelGetCardNum":
            return 4 if args == (1,6) else 0
        if method == "DuelGetThisCardOverlayNum":
            return 3
        if method == "DuelGetCardFace":
            return int(self.visible[args[2]])
        if method == "DuelGetCardUniqueID":
            return self.ids[args[2]]
        return 0

    def card(self, uid):
        return self.titles[self.ids.index(uid)]

    def basic(self,*_):
        return [0]*12

    def list(self):
        return dict(min=1,max=self.limit,multi=self.limit>1,
                    items=[[self.titles[k],self.ids[k],6,0,0,0] for k in self.order])


class MaterialPositions(unittest.TestCase):
    def setUp(self):
        e = self.engine = Engine()
        self.seat = Seat(e,Obj(),1,"unit")
        self.seat.prompt = ("RunList",1,39,0)
        self.t = Teller(Obj(md={11:111,12:112,13:113},art={},stats={}))
        self.t.me,self.t.field,self.t.board = 1,Field(1),dict(turn_player=0)
        self.t.field.put(Card(111,under=[Card(112),Card(113),Card(113)]),1,6,1)
        self.facts = dict(ask=["RunList",1,39,0],log=[],log_at=8,field=[dict(at=[1,6],under=[12,13,13])])

    def menu(self):
        _,opts,bounds=self.seat.menu(self.seat.board())
        return [r for r in opts if r["api"] not in ("pass","multi")],bounds

    def question(self):
        opts,bounds=self.menu()
        q=Question.__new__(Question)
        q.tell,q.me,q.facts,q.actions=self.t,0,self.facts,opts
        q.now=Obj(data=dict(prompt="RunList",subtype=39,selection=bounds,actions=opts),
                  semantic=[(15,0,self.t.code(r["card_id"]),None,None,r["api"],tuple(r["args"])) for r in opts],
                  pendulum=None,chosen=[],before=0)
        q.frame=dict(msg=15,context=[0],aux=[0]*256)
        q.hint=lambda:519
        q.convert=Obj(going=False,limit=False,summon=False,picks=[])
        q.places,q.messages,q.asked={},[],False
        q.ops,q.leave,q.finish=[0]*len(opts),None,None
        q.read=q.cards()
        return q

    def test_distinct_list_rows_and_native_slots_survive_permutation(self):
        q=self.question()
        self.assertEqual([r["material_slot"] for r in q.actions],[[1,6,3],[1,6,1],[1,6,2]])
        self.assertIsNone(self.seat.copies)
        self.assertFalse(any(str(uid) in json.dumps(q.actions) for uid in self.engine.ids))
        expected=bytes([15,0,0,1,1,3])+b"".join(
            wire.pack("<I4B",code,0,wire.MZONE|wire.OVERLAY,6,depth)
            for depth,code in enumerate((112,113,113)))
        self.assertEqual(q.messages[-1],expected)
        for i,row in enumerate([1,2,0]):
            self.assertEqual(q.read(bytes([1,i])),(row,()))

    def test_all_same_name_and_multiple_picks_do_not_use_local_defaults(self):
        self.engine.order = (3,2)
        opts,_ = self.menu()
        self.assertEqual(len(opts),2)
        self.assertIsNone(self.seat.copies)
        self.engine.limit=2
        q=self.question()
        self.assertIsNone(self.seat.copies)
        index,steps=q.read(bytes([2,0,1]))
        self.assertEqual(index,1)
        self.assertEqual(steps,())
        plan=q.material_plan
        now=self.window(q,[1])
        self.assertEqual(plan.picks,(1,0))
        index,final=plan.advance(now,self.facts,self.t)
        self.assertEqual(index,0)
        finish=self.window(q,[1,0])
        self.assertEqual(final.advance(finish,self.facts,self.t),(0,None))
        finish.data["actions"][0]["args"]=[0,1]
        with self.assertRaises(ValueError):
            final.advance(finish,self.facts,self.t)
        now.data["actions"][0]["material_slot"]=[1,6,2]
        with self.assertRaises(ValueError):
            plan.advance(now,self.facts,self.t)

    @staticmethod
    def window(q,picks):
        sel=dict(q.now.data["selection"],picked=picks)
        remaining=[i for i in range(sel["count"]) if i not in picks and len(picks)<sel["max"]]
        actions=[dict(q.actions[i]) for i in remaining]
        semantic=[q.now.semantic[i] for i in remaining]
        if len(picks)>=sel["min"]:
            actions.append(dict(api="multi",args=list(picks),card_id=0,text_id=0))
            semantic.append((15,0,0,None,None,"multi",tuple(picks)))
        return Obj(data=dict(prompt="RunList",subtype=39,selection=sel,actions=actions),semantic=semantic)

    def test_changed_prefix_is_not_the_same_multiselect(self):
        self.engine.limit=2
        q=self.question()
        q.read(bytes([2,1,2]))
        self.assertEqual(q.material_plan.picks,(2,0))
        with self.assertRaises(ValueError):
            q.material_plan.advance(self.window(q,[1]),self.facts,self.t)
        self.assertEqual(q.material_plan.advance(self.window(q,[2]),self.facts,self.t)[0],0)
        self.assertEqual(q.places[0,None,113][-1],2)
        self.assertEqual(q.places[2,None,113][-1],1)

    def test_anonymous_materials_never_fill_titles_or_get_guessed_positions(self):
        self.engine.visible[3]=False
        private=self.engine.ids[3]
        def visible_only(uid):
            self.assertNotEqual(uid,private)
            return self.engine.titles[self.engine.ids.index(uid)]
        self.engine.card=visible_only
        for order in ((2,3),(3,2)):
            self.engine.order=order
            choices,_=self.menu()
            unknown=choices[order.index(3)]
            self.assertEqual(unknown["card_id"],0)
            self.assertIsNone(unknown.get("material_slot"))
            self.assertNotIn("candidate_pile",unknown)
            self.assertEqual(self.seat.public_stack(1,6,3),[12,13,0])
            self.t.field.on(1,6).under[2].code=0
            self.facts["field"][0]["under"]=[12,13,0]
            with self.assertRaises(ValueError):
                self.question()
            # A partially addressed or historical list can also supply only
            # the carrier's zone. Never resolve a zero code to the first back.
            unknown.pop("material_slot",None)
            unknown["candidate_pile"]=[1,6]
            with patch.object(self,"menu",return_value=(choices,{})),self.assertRaises(ValueError):
                self.question()
        with self.assertRaises(ValueError):
            Question.unplaced(Obj(tell=self.t),dict(candidate_pile=[1,6]),0,0,[])
        self.engine.visible[0]=False
        original=self.engine.card
        self.engine.card=lambda uid: original(uid) if uid==self.engine.ids[0] else self.fail("hidden carrier")
        self.assertEqual([r["card_id"] for r in self.menu()[0]],[0,13])
        self.assertEqual(self.seat.public_stack(1,6,3),[0,0,0])
        self.assertFalse(self.seat.under)

    def test_set_host_has_only_explicitly_listed_face_up_materials(self):
        self.engine.visible[0]=False
        self.engine.order=(3,2)
        options,_=self.menu()
        self.assertEqual([r["card_id"] for r in options],[13,13])
        self.assertEqual([r["material_slot"] for r in options],[[1,6,3],[1,6,2]])
        self.assertFalse(self.seat.under)
        self.assertEqual(self.seat.public_stack(1,6,3),[0,0,0])
        self.seat.material_disclosure(dict(choices=[dict(options[0],args=[1],card_id=0,material_slot=None),
                                                    dict(options[1],args=[0])]))
        replay,_=self.menu()
        self.assertEqual([r["card_id"] for r in replay],[0,13])
        self.assertIsNone(replay[0]["material_slot"])
        self.assertEqual(replay[1],options[1])
        self.seat.material_disclosure(dict(choices=[],selection={"picked":[1]}))
        self.seat.picks=[0]
        self.seat.met.clear()
        self.menu()
        self.assertNotIn(self.engine.ids[3],self.seat.met)
        host=self.t.field.on(1,6)
        host.position=8
        for c in host.under:
            c.position=wire.OPEN
        del self.facts["field"][0]["under"]
        for r,i in zip(options,(2,1)):
            self.assertEqual(xyz.material_place(self.t,self.facts,r,113),(0,132,6,i))
        self.t.me=0
        with self.assertRaises(ValueError):
            xyz.material_place(self.t,self.facts,options[0],113)

    def test_partial_name_only_and_explicit_rows_never_share_a_position(self):
        for order in ((2,3),(3,2)):
            self.engine.order=order
            q=self.question()
            for row in q.actions:
                with patch.dict(row):
                    del row["material_slot"]
                    with self.assertRaises(ValueError):
                        q.listing([0,1])

    def test_malformed_or_hidden_positions_are_not_bindings(self):
        q=self.question()
        for bad in ([1,6,0],[1,6,4],[1,7,1],[0,6,1],[1,6,True],[1,6,1],None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                xyz.material_place(self.t,self.facts,dict(q.actions[0],material_slot=bad),113)
        with patch.dict(q.actions[2],material_slot=[1,6,3]):
            with self.assertRaises(ValueError):
                q.listing([0,1,2])
        self.t.field.on(1,6).position=8
        with self.assertRaises(ValueError):
            q.listing([0])
        self.engine.visible[2]=False
        self.assertIsNone(self.menu()[0][2].get("material_slot"))

    def test_old_recording_keeps_its_original_row_indices(self):
        self.seat.legacy_materials=True
        opts,_=self.menu()
        self.assertEqual([x["args"] for x in opts], [[0],[1]])
        self.assertFalse(any("material_slot" in r for r in opts))

    def transfer(self, parent=112):
        t=self.t
        t.out=[]
        new=t.field.on(1,6)
        new.under.clear()
        new.md_under=None
        a,b=Card(113),Card(113)
        old=Card(parent,under=[a,b])
        t.field.put(old,1,3,1)
        t.under(old,new)
        self.assertEqual(new.under,[a,b,old])
        self.assertEqual([m[0] for m in t.out],[wire.MOVE]*3)
        return new,old,a,b

    def test_a_transferred_host_and_both_its_copies_keep_their_own_addresses(self):
        new,old,a,b=self.transfer()
        self.assertEqual(new.materials(),[old,a,b])
        q=self.question()
        self.assertEqual([q.read(bytes([1,k]))[0] for k in range(3)],[2,0,1])
        for i,card in enumerate([old,a,b],1):
            self.assertIs(self.t.field.find(1,6,i,card.code),card)
        self.assertEqual(self.t.field.take(b),(0,132,6,1))
        self.assertEqual(new.under,[a,old])
        self.assertEqual(new.materials(),[old,a])
        self.assertIs(self.t.field.find(1,6,2,113),a)
        self.t.field.take(old)
        self.assertIsNone(new.md_under)
        self.assertEqual(new.under,[a])

    def test_nested_transfers_do_not_need_distinct_names(self):
        carrier,old,a,b=self.transfer(113)
        last=Card(112)
        self.t.field.put(last,1,2,1)
        self.t.under(carrier,last)
        self.assertEqual(last.materials(),[carrier,old,a,b])
        self.assertEqual(last.under,[a,b,old,carrier])
        self.assertIs(self.t.field.find(1,2,4,113),b)
        self.t.under(Card(112),last)
        self.assertEqual([x.code for x in last.materials()],[111,113,113,113,112])
        self.assertEqual(self.t.field.take(b),(0,132,2,1))
        self.assertIs(self.t.field.find(1,2,3,113),a)

    def test_public_depth_is_binding_even_after_a_partial_snapshot(self):
        new,old,a,b=self.transfer()
        self.t.slots={}
        shown=dict(card_id=11,face_up=True,overlay=3)
        self.facts["field"][0]["under"]=[12,13,0]
        self.t.stands(1,6,shown,self.facts["field"][0])
        self.assertEqual(new.under,[a,b,old])
        self.assertEqual(new.materials(),[old,a,b])
        row = self.menu()[0][1]
        self.assertEqual(xyz.material_place(self.t,self.facts,row,112),(0,132,6,2))
        for depth in (1,4):
            with self.assertRaises(ValueError):
                self.t.leaving(1<<14 | depth<<6 | 13,113)
        self.assertEqual(new.materials(),[old,a,b])
        for expected in (a,b):
            card=self.t.leaving(1<<14 | 2<<6 | 13,113)
            self.assertIs(card,expected)
            self.t.field.take(card)
        self.assertEqual(new.under,[old])

    def test_a_contradictory_snapshot_does_not_partially_fill_titles(self):
        new,old,a,b=self.transfer()
        self.t.slots={}
        old.code=0
        with self.assertRaises(ValueError):
            self.t.stands(1,6,dict(card_id=11,face_up=True,overlay=3),dict(under=[12,13,12]))
        self.assertEqual([x.code for x in new.materials()],[0,113,113])

    def test_unproved_permutation_or_contradictory_snapshot_is_rejected(self):
        new,old,a,b=self.transfer()
        new.md_under=[old,a,a]
        with self.assertRaises(ValueError):
            self.question()
        new.md_under=[a,old,b]
        with self.assertRaises(ValueError):
            self.question()
        self.t.conversion_version=2
        new,old,a,b=self.transfer()
        self.assertIsNone(new.md_under)
        with self.assertRaises(ValueError):
            self.question()
