"""Rule-engine confirmations and command order from matched public menus."""
from types import SimpleNamespace as Obj
import struct
import unittest
from unittest.mock import patch

from duelframe import Cards
from duelframe.md.view import ACTIVATE
from duelframe.room import wire
from duelframe.room.ask import Question, Step
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from tools.mf_runtime_room_asks import solving


class SolvingQuestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def question(self,mid,zone,source=4895,origin=7):
        t = Teller(self.cards)
        t.field,t.me,t.out = Field(1),1,[]
        code = t.code(mid)
        t.field.put(Card(code),1,zone,wire.OPEN)
        at = [1,zone,0]
        t.slots = {tuple(at):t.field.place(t.field.on(1,zone))}
        t.chain_cards[1] = (0,origin,t.code(source),11)
        t.ChainRun(0,0,origin,1,source)
        q = Question.__new__(Question)
        q.tell,q.me,q.messages,q.actions = t,0,[],[]
        q.convert=Obj(about=code,links={1:{}})
        q.now=Obj(data=dict(prompt="RunDialog"))
        q.facts=dict(resolving=1,ask=["RunDialog",3,1,3],
                     asking=dict(at=at,card=mid,effect=0,text=1,mix=[[1,226],[5,mid]]),
                     chain=[dict(number=1,state=1,player=0,card=source,zone=origin)])
        return q,code,at

    def test_effect_queries_are_the_native_resolution_descriptions(self):
        cases = [(22703,7,4895,7,"0c008f1a120000080005f4a82101"),
                 (20580,12,22703,13,"0c00cfba670000080505f3ac7b06")]
        from duelframe.md.view import system_id
        for mid,zone,source,origin,expected in cases:
            q,code,at = self.question(mid,zone,source,origin)
            q.ops,q.aux,q.leave=[ACTIVATE,0],[[0,0,system_id(95),0,0,0,2]],1
            reply=q.effect()
            self.assertEqual(q.messages,[bytes.fromhex(expected)])
            self.assertEqual(reply(bytes([1])),(0,()))
            self.assertEqual(reply(bytes([0])),(1,()))
            self.assertEqual(q.resolving_description(code,at),int.from_bytes(q.messages[0][-4:],"little"))

    def test_wrong_timing_or_another_card_cannot_supply_a_description(self):
        q,code,at=self.question(22703,11)
        self.assertEqual(q.resolving_description(code,at),code*16+4)
        for zone in (0,8,12):
            z,n,slot = self.question(22703,zone)
            self.assertIsNone(z.resolving_description(n,slot))
        for key,value in (("disabled",{1}), ("negated",{1}), ("applied_link",1),
                          ("running_link",None), ("resolving",2)):
            with patch.object(q.tell,key,value):
                self.assertIsNone(q.resolving_description(code,at))
        for key,value in (("card",20580), ("at",[0,11,0]), ("effect",11), ("text",270)):
            with patch.dict(q.facts["asking"],{key:value}):
                self.assertIsNone(q.resolving_description(code,at))
        with patch.dict(q.facts["chain"][0],state=0):
            self.assertIsNone(q.resolving_description(code,at))
        with patch.dict(q.convert.links[1],works=True):
            self.assertIsNone(q.resolving_description(code,at))
        for ask in (["RunDialog",3,270,3],["RunDialog",3,1,1<<24|3],["RunDialog",3,1,0]):
            with patch.dict(q.facts,ask=ask):
                self.assertIsNone(q.resolving_description(code,at))
        for mix in ([[1,226],[5,20580]],[[1,226],[5,22703],[5,20580]],[[1,226]]):
            with patch.dict(q.facts["asking"],mix=mix):
                self.assertIsNone(q.resolving_description(code,at))
        for other in (dict(number=1,state=0),dict(number=2,state=1)):
            with patch.dict(q.facts,chain=q.facts["chain"]+[other]):
                self.assertIsNone(q.resolving_description(code,at))
        q.tell.field.on(1,11).position=wire.CLOSED
        self.assertIsNone(q.resolving_description(code,at))

    def test_only_a_unique_registered_continuous_self_question_is_mapped(self):
        lua = """function s.initial_effect(c)
 local e=Effect.CreateEffect(c)
 e:SetType(EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS)
 e:SetRange(LOCATION_PZONE)
 e:SetCode(EVENT_CHAIN_SOLVING)
 e:SetOperation(s.ask)
 c:RegisterEffect(e)
end
function s.ask(e,tp,eg,ep,ev,re,r,rp)
 local c=e:GetHandler()
 return Duel.SelectEffectYesNo(tp,c,aux.Stringid(id,5))
end
"""
        self.assertEqual(solving(18,lua),["PZONE",5])
        for old,new in (("PZONE","GRAVE"),("CHAIN_SOLVING","CHAINING"),("CONTINUOUS","TRIGGER_F"),
                        ("tp,c,aux","tp,other,aux"),("tp,c,aux","1-tp,c,aux"),("id,5","19,5"),
                        ("id,5","id,17"),("e:GetHandler()","e:GetOwner()"),("s.ask)","s.other)"),
                        ("c:RegisterEffect(e)",""),("c:RegisterEffect(e)","c:RegisterEffect(e2)"),
                        ("local e=","c,other=other,c\n local e="),
                        ("local e=","local other,c=other,c\n local e="),
                        ("s.ask(e,tp","other.ask(e,tp"),("s.ask(e,tp","s.ask(tp,e"),
                        ("local c=e:GetHandler()","local c=e:GetHandler():GetEquipTarget()"),
                        ("local c=e:GetHandler()","tp=1-tp\n local c=e:GetHandler()"),
                        ("e,tp,eg","e,tp,tp"),("e,tp,eg","e,tp,c"),
                        ("local c=","tp,unused=1-tp,nil\n local c="),
                        ("return Duel","c,unused=re:GetHandler(),nil\n return Duel"),
                        ("return Duel","local c\n return Duel"),
                        ("return Duel","local c=e:GetHandler()\n return Duel"),
                        ("return Duel","local unused,tp=nil,1-tp\n return Duel"),
                        ("return Duel","for c in iter() do\n return Duel")):
            self.assertIsNone(solving(18,lua.replace(old,new)))
        self.assertIsNone(solving(18,lua+lua))

    def test_only_the_same_handler_reorders_and_keeps_its_original_index(self):
        q = Question.__new__(Question)
        q.tell = Teller(self.cards)
        q.ops = [ACTIVATE]*4
        q.now=Obj(semantic=[(0,0,1186447,slot)for slot in ([0,13,0],[0,13,1],[0,13,0],None)])
        q.lines=lambda i:[((18983152,18983152,1160,1)[i],(Step("option",i),))]
        rows=q.commands(ACTIVATE)
        self.assertEqual([r[0]for r in rows],[2,1,0,3])
        for i,r in enumerate(rows):
            self.assertEqual(q.command(struct.pack("<I",i<<16|5),[[]]*5+[rows],{}),(r[0],r[2]))
            self.assertEqual(r[2][0].value,r[0])
