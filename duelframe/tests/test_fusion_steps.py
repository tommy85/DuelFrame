"""Checks for one complete confirmed fusion selection and its native order."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from duelframe.md.request import FUSED
from duelframe.room import fusion, wire
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller


class FusionSteps(unittest.TestCase):
    def setUp(self):
        t = self.t = Teller(Obj(md={51:101,52:102,53:103,54:104},art={},stats={101:(64,),104:(64,)}))
        t.me,t.field,t.out = 0,Field(0),[]
        t.board = dict(turn=2)
        t.resolving = t.applied_link = 1
        t.running_link = (0,0,102)
        t.chain_cards = {1:(0,0,102,12)}
        self.series = dict(key=(1,FUSED),monster=101,picks=[])
        self.reader = Obj(series=self.series,turn=2,piece=dict(fusion=False,going=self.series))
        self.facts = dict(resolving=1,chain=[dict(state=1,number=1,player=0,zone=0,card=52,effect=12)],
                          said=dict(text=1,mix=[[1,12],[8,2]]))
        self.now = Obj(data=dict(me=0,actions=[dict(card_id=53)]),
                       semantic=[(15,0,103,None,(0,13,0),"target",(0,13,0,12))],chosen=[])
        t.fusion_proof = fusion.Proof(1,t.chain_cards[1],101,2,0,())
        t.system_description = lambda *_: fusion.SUMMON_DESCRIPTION

    def test_fixed_count_belongs_to_one_confirmed_summon(self):
        t = self.t
        check = lambda: fusion.step(t,self.reader,self.now,self.facts)
        self.assertEqual(check(),2)
        for key,value in (("link",2),("source",(0,1,102,12)),("turn",1),("monster",104),("size",3)):
            with patch.object(t,"fusion_proof",t.fusion_proof._replace(**{key:value})):
                self.assertIsNone(check())
        with patch.object(t,"fusion_proof",None):
            self.assertIsNone(check())
        with patch.object(t,"conversion_version",11):
            self.assertIsNone(check())
        with patch.dict(self.facts,log=[["ChainEnd",0,0,1,52]]):
            self.assertIsNone(check())
        with patch.dict(self.facts,said=dict(text=92)):
            self.assertIsNone(check())
        with patch.dict(self.now.data, actions=[dict(card_id=54)]):
            self.assertIsNone(check())
        self.now.data["fusion_size"] = 2
        self.series["picks"].append((0,(0,13,0),103))
        t.fusion_proof = fusion.accepted(t,self.now,self.reader,self.facts)
        self.assertEqual(t.fusion_proof.size,2)
        self.now.chosen = list(self.series["picks"])
        self.assertIsNone(check())  # the same slot is still offered
        self.now.semantic[0] = (15,0,103,None,(0,13,1),"target",(0,13,1,12))
        self.assertEqual(check(),2)

    def test_host_must_come_from_our_extra_deck(self):
        self.reader.piece = dict(fusion=True)
        self.facts["said"] = dict(text=91)
        self.now.data["actions"] = [dict(card_id=51)]
        for slot,expect in (((0,14,0),0),((1,14,0),None),((0,13,0),None),(None,None)):
            self.now.semantic = [(15,0,101,None,slot,"list",(0,))]
            self.assertEqual(fusion.step(self.t,self.reader,self.now,self.facts),expect)

    def test_other_players_field_is_eligible_only_when_public(self):
        seen = Card(103,1)
        self.t.field.zones[1,wire.MZONE,3] = seen
        self.now.semantic = [(15,0,103,None,(1,3,0),"target",(1,3,0,12))]
        self.assertEqual(fusion.step(self.t,self.reader,self.now,self.facts),2)
        seen.position = 8
        self.assertIsNone(fusion.step(self.t,self.reader,self.now,self.facts))
        self.now.semantic = [(15,0,103,None,(1,13,0),"target",(1,13,0,12))]
        self.assertIsNone(fusion.step(self.t,self.reader,self.now,self.facts))

    def test_public_opposing_monster_uses_native_seat_and_masked_code(self):
        for first in (0,1):
            t = self.t
            t.field = Field(first)
            q = Question.__new__(Question)
            q.me, q.tell, q.messages = t.player(0), t, []
            q.leave = q.finish = None
            q.now = Obj(data={"fusion_size":2},chosen=[])
            p = t.player(1)
            t.field.zones[p,wire.MZONE,3] = Card(103,1)
            t.field.zones[q.me,wire.MZONE,3] = Card(102,1)
            items = [(103,p,wire.MZONE,3,1),(102,q.me,wire.MZONE,3,1)]
            answer = fusion.materials(q,[1,0],items,{})
            self.assertEqual(q.messages[-1],bytes([26,q.me,0,0,2,2,2]) +
                             wire.pack("I4B",0,p,wire.MZONE,3,1) +
                             wire.pack("I4B",102,q.me,wire.MZONE,3,1) + b"\0")
            self.assertEqual(answer(b"\x01\x00"),(1,()))
            with self.assertRaises(ValueError):
                fusion.materials(q,[1,0],[items[0],items[0]],{})

    def test_public_grave_copies_keep_distinct_native_addresses(self):
        t = self.t
        t.field = Field(1)
        p = t.player(1)
        pile = t.field.pile(1,16)
        pile.extend([Card(103,1),Card(103,1)])
        slots = [(1,16,i) for i in range(2)]
        t.slots = {slot:t.field.place(card) for slot,card in zip(slots,reversed(pile))}
        self.now.data["actions"] = [dict(card_id=53),dict(card_id=53)]
        self.now.semantic = [(15,i,103,None,s,"list",(i,)) for i,s in enumerate(slots)]
        check = lambda: fusion.step(t,self.reader,self.now,self.facts)
        self.assertEqual(check(),2)
        q = Question.__new__(Question)
        q.me, q.tell, q.messages = t.player(0), t, []
        q.leave = q.finish = None
        q.now = Obj(data={"fusion_size":2},chosen=[])
        items = [(103,*t.slots[s]) for s in slots]
        answer = fusion.materials(q,[0,1],items,{})
        self.assertEqual(q.messages[-1],bytes([26,q.me,0,0,2,2,2]) +
                         wire.pack("I4B",0,p,wire.GRAVE,1,1) +
                         wire.pack("I4B",0,p,wire.GRAVE,0,1) + b"\0")
        self.assertEqual(answer(b"\x01\x01"),(1,()))
        pile[0].code = 102
        self.assertIsNone(check())
        with self.assertRaises(ValueError):
            fusion.materials(q,[0,1],items,{})

    def test_pile_visibility_and_ownership_are_checked_before_conversion(self):
        t = self.t
        for owner,zone,pos,expect in ((1,17,1,2),(1,17,8,None),(0,17,8,2),
                                      (0,14,8,2),(1,14,1,None)):
            with self.subTest(owner=owner,zone=zone,pos=pos):
                slot = (owner,zone,0)
                t.field = Field(1)
                obj = Card(103,pos)
                t.field.pile(owner,zone).append(obj)
                t.slots = {slot:t.field.place(obj)}
                self.now.semantic = [(15,0,103,None,slot,"list",(0,))]
                self.assertEqual(fusion.step(t,self.reader,self.now,self.facts),expect)
                t.slots.clear()
                self.assertIsNone(fusion.step(t,self.reader,self.now,self.facts))

    def test_payment_checks_every_card_and_preserves_public_arrival(self):
        t = self.t
        t.field.zones[0,wire.MZONE,0] = field = Card(102,1)
        t.field.pile(0,13).append(Card(103,wire.CLOSED))
        t.slots = {(0,13,0):(0,wire.HAND,0,wire.CLOSED),(0,0,0):(0,wire.MZONE,0,1)}
        t.facts = dict(placing=dict(at=[0,14,0],card=51,seen=True))
        t.rows = [("Idle",0,0,0,0),["CardMove",0,16384,16416,52],["CardMove",0,26,16480,53]]
        picks = ((0,(0,13,0),103),(0,(0,0,0),102))
        t.fusion_proof = t.fusion_proof._replace(size=2,picks=picks)
        with patch.object(fusion,"lookup",return_value=({"system":{"102":{"12":1169}}},)):
            for key,value in (("monster",104),("size",3),("source",(0,1,102,12)),("turn",3),
                              ("picks",(picks[1],picks[1]))):
                with patch.object(t,"fusion_proof",t.fusion_proof._replace(**{key:value})):
                    self.assertFalse(fusion.payment(t,1))
                    self.assertFalse(t.out)
            self.assertTrue(fusion.payment(t,1))
            self.assertIsNone(t.fusion_proof)
        self.assertEqual([x[0] for x in t.out],[31,83,50,50])
        self.assertEqual([x.code for x in t.field.pile(0,16)],[103,102])
        self.assertEqual([x.arrival for x in t.field.pile(0,16)],[2,1])
        self.assertEqual(t.observed_order(0,16)[0],field)

    def test_missing_hand_slot_is_not_a_concealed_deck_address(self):
        t = self.t
        t.slots = {}
        t.facts = dict(placing=dict(at=[0,14,0],card=51,seen=True))
        t.rows = [["CardMove",0,30,16416,53],["CardMove",0,30,16480,53]]
        t.field.pile(0,15).extend([Card(), Card()])
        picks = ((0,(0,13,0),103),(1,(0,13,1),103))
        t.fusion_proof = t.fusion_proof._replace(size=2,picks=picks)
        with patch.object(fusion,"lookup",return_value=({"system":{"102":{"12":1169}}},)):
            self.assertFalse(fusion.payment(t,0))
            self.assertFalse(t.out)
        t.calm()
        self.assertIsNone(t.fusion_proof)
