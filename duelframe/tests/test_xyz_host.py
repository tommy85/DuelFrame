"""Selection of the host and of a material are separate native decisions."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from duelframe import Cards
from duelframe.md.view import ACTIVATE
from duelframe.room import wire, xyz
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.room.seat import Seat


class ChooseHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def setUp(self):
        t = self.t = Teller(self.cards)
        t.field, t.me, t.out = Field(1), 1, []
        t.field.put(Card(6798031),1,12,wire.OPEN)
        host = Card(7511613,under=[Card(8633261),Card(35844557)])
        t.field.put(host,1,6,1)
        t.resolving, t.running_link = 1,(0,13,1186447)
        t.chain_cards[1] = (*t.running_link,11)
        t.board = dict(turn_player=0)
        t.slots = {(1,6,0):t.field.place(host)}
        self.reader = Obj(yes=True)
        self.convert = Obj(last=(12,ACTIVATE,self.cards.idx(6798031),(1,12,0)),
                           about=6798031,applying={"6798031":[532,519]},going=False,limit=False)
        self.facts = dict(ask=["WaitInput",8,20580,-1],said=dict(text=386,mix=[]),locked=[],resolving=1,
                          chain=[dict(number=1,state=1,player=0,zone=13,card=22703,effect=11)],
                          log=[["CardHappen",25,20580,0,20580]], log_at=49,
                          field=[dict(at=[1,6],under=[20574,20572])])
        self.proof = xyz.Detach((1,12,0),20580,1,t.chain_cards[1],49)
        row = dict(api="target",args=[1,6,0,12],card_id=20577,text_id=0)
        self.data = dict(prompt="WaitInput",subtype=8,me=1,selection=None,actions=[row],
                         cards=[dict(player=1,locate=12,index=0,face_up=True,card_id=20580),
                                dict(player=1,locate=6,index=0,face_up=True,card_id=20577,overlay=2)])
        self.now = Obj(data=self.data,rule=None,menu=[[0]*6],pendulum=None,semantic=[
            (15,0,7511613,None,(1,6,0),"target",(1,6,0,12))])

    def matches(self):
        return xyz.choose_host(self.proof,self.now,self.facts,self.reader,self.convert,self.t)

    def test_native_host_prompt_and_reply(self):
        self.assertTrue(self.matches())
        q = Question(self.t,self.convert,self.now,dict(msg=15,menu_aux=[[]]),self.facts,{},choose_host=True)
        self.assertEqual([m.hex() for m in q.messages],["02030014020000","0f00000101013d9e720000040601"])
        self.assertEqual(q.read(bytes([1,0])),(0,()))
        with self.assertRaises(ValueError):
            q.read(bytes([1,1]))

    def test_host_is_checked_in_master_duel_addresses_after_transfer(self):
        host=self.t.field.on(1,6)
        host.md_under=list(reversed(host.under))
        self.assertFalse(self.matches())
        self.facts["field"][0]["under"].reverse()
        self.assertTrue(self.matches())

    def test_requires_the_accepted_source_and_same_resolving_link(self):
        for target,field,value in (
                (self.reader,"yes",False),(self.t,"conversion_version",1),(self.t,"disabled",{1}),
                (self.t,"negated",{1}),(self.t,"applied_link",1),(self.t,"running_link",(0,13,42)),
                (self.convert,"last",(12,ACTIVATE,1,(1,12,0))),(self.convert,"applying",{"6798031":[519]}),
                (self.now,"rule",0)):
            with self.subTest(field=field), patch.object(target,field,value):
                self.assertFalse(self.matches())
        for key,value in (("log",[]),("log",[["CardHappen",25,20580,0,20580]]*2),
                          ("ask",["WaitInput",8,20580,2]),("resolving",2),("chain",[]),
                          ("said",dict(text=385,mix=[]))):
            with self.subTest(key=key), patch.dict(self.facts,{key:value}):
                self.assertFalse(self.matches())

    def test_never_fabricate_a_host_from_a_list_or_unverified_stack(self):
        for key,value in (("prompt","RunList"),("actions",[]),("actions",self.data["actions"]*2),
                          ("subtype",9),("goes_on",True),("me",0)):
            with self.subTest(key=key), patch.dict(self.data,{key:value}):
                self.assertFalse(self.matches())
        for row,changes in ((0,dict(face_up=False)),(1,dict(face_up=False)), (1,dict(overlay=1)),
                            (1,dict(card_id=20580))):
            with patch.dict(self.data["cards"][row],changes):
                self.assertFalse(self.matches())
        self.t.field.on(1,6).under.clear()
        self.assertFalse(self.matches())

    def test_matching_receipt_required_even_if_a_later_frame_provisionally_accepts(self):
        ok = dict(name="Submitted",request=49,choice=0)
        for events,accepted in (([],True),([ok],False),([ok,ok],True),([dict(ok,choice=1)],True),
                                ([dict(ok,name="Picked")],True),([ok,{"name":"Gap"}],True)):
            seat = Seat(self.cards,[],[])
            seat.seq = 50
            seat.detach_request = (49,0), self.proof
            seat.confirm_detach((49,0),events,accepted)
            self.assertIsNone(seat.detach_confirmed)
        seat = Seat(self.cards,[],[])
        seat.seq = 50
        seat.detach_request = (49,0), self.proof
        seat.confirm_detach((49,0),[ok],True)
        seat.confirm_detach(None,[{"name":"CardUpdate"}],False)
        self.assertEqual(seat.detach_confirmed,self.proof)
        seat.confirm_detach(None,[{"name":"ManualInput"}],False)
        self.assertIsNone(seat.detach_confirmed)

    def test_reject_moved_source_changed_link_and_material_conflict(self):
        with patch.dict(self.facts["chain"][0],effect=12):
            self.assertFalse(self.matches())
        with patch.dict(self.facts["field"][0],under=[20572,20574]):
            self.assertFalse(self.matches())
        with patch.dict(self.facts["field"][0],under=[0,20572]):
            self.assertTrue(self.matches())
        with patch.dict(self.facts,log_at=50):
            self.assertFalse(self.matches())
        with patch.object(self,"proof",None):
            self.assertFalse(self.matches())
        self.proof = self.proof._replace(at=(1,8,0))
        self.t.field.put(Card(6798031),1,8,wire.OPEN)
        self.convert.last = (12,ACTIVATE,self.cards.idx(6798031),(1,8,0))
        self.data["cards"][0]["locate"] = 8
        self.facts["log"][0][1] = 17
        self.assertFalse(self.matches())

    def test_out_of_order_receipt_never_grants_a_host_selection(self):
        for seq in (50,51):
            with self.subTest(seq=seq):
                seat = Seat(self.cards,[],[])
                seat.seq, seat.given, seat.open = seq,(49,0),seat.stand()
                seat.detach_request = seat.given,self.proof
                seat.settle([dict(name="Submitted",request=49,choice=0)])
                self.assertEqual(seat.detach_confirmed,self.proof if seq==50 else None)

    def test_translated_row_must_agree_with_the_visible_action(self):
        for i,value in ((2,0),(4,(1,5,0)),(5,"pick"),(6,(1,5,0,12))):
            row = list(self.now.semantic[0])
            row[i] = value
            with patch.object(self.now,"semantic",[tuple(row)]):
                self.assertFalse(self.matches())

    def test_receipt_source_must_have_the_same_effect_at_both_questions(self):
        facts = dict(self.facts,log_at=44,log=[None]*5,asking=dict(card=20580))
        q = Obj(tell=self.t, facts=facts, convert=self.convert)
        self.assertEqual(xyz.from_effect(q,self.convert.about,self.proof.at),self.proof)
        facts["chain"][0]["effect"] = 12
        self.assertIsNone(xyz.from_effect(q,self.convert.about,self.proof.at))

    def test_unknown_link_identity_cannot_authorize_reusing_a_confirmation(self):
        self.t.chain_cards[1] = (*self.t.running_link,None)
        q = Obj(tell=self.t, facts=dict(self.facts,asking=dict(card=20580)), convert=self.convert)
        self.assertIsNone(xyz.from_effect(q,self.convert.about,self.proof.at))
        self.proof = self.proof._replace(origin=self.t.chain_cards[1])
        self.facts["chain"][0]["effect"] = 12
        self.assertFalse(self.matches())
