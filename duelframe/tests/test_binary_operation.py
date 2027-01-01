"""Map an optional operation to its own native yes/no text."""
from types import SimpleNamespace as Obj
import struct
from unittest import TestCase
from unittest.mock import patch

from duelframe import Cards
from duelframe.md.view import Converter, tables
from duelframe.room.ask import Question
from duelframe.room.scripts import scripts
from duelframe.room.tell import Teller
from duelframe.room import wire
from tools.mf_runtime_room_asks import asks, binary


class BinaryOperation(TestCase):
    def setUp(self):
        self.code = 5267507
        cards = Cards.load()
        self.mid = next(key for key,code in cards.md.items() if code==self.code)
        q = self.q = Question.__new__(Question)
        q.convert = Converter(cards,*tables())
        q.convert.me = 1
        q.now = Obj(data=dict(prompt="RunDialog",subtype=6))
        q.actions = [dict(api="dialog",args=[0],text_id=self.mid,option_code=self.code,md_effect=0),
                     dict(api="dialog",args=[2],text_id=452)]
        q.me,q.messages = 1,[]
        q.tell = Teller(cards)
        q.tell.me,q.tell.resolving,q.tell.running_link = 1,1,(1,13,self.code)
        q.tell.applied_link,q.tell.chain_cards = 1,{1:(1,13,self.code,12)}
        self.source = dict(number=1,player=1,zone=13,card=self.mid,state=1,effect=12)
        q.facts = dict(ask=["RunDialog",6,1,0],resolving=1,chain=[self.source],
                       asking=dict(text=1,mix=[[1,209],[5,self.mid]],card=0,at=None,effect=0))
        index = cards.idx(self.code)
        q.aux = [[0,0,0,index>>8,index&255,2,4],[0]*7]

    def test_native_question_and_both_directions(self):
        # Captured from the YGOPro operation after sending its chosen
        # monster to the grave. The question uses string 1, not 0.
        self.assertEqual(scripts()["binary"][str(self.code)],[0,84280113])
        accept = self.q.option()
        self.assertEqual(self.q.messages,[bytes.fromhex("0d0131030605")])
        for yes in (0,1):
            k,steps = accept(struct.pack("<I",yes))
            self.assertFalse(steps)
            self.assertEqual(self.q.actions[k]["args"],[0] if yes else [2])
        with self.assertRaises(ValueError):
            accept(bytes([2]))

    def test_ordinary_summon_first_in_protocol_and_original_answer_in_md(self):
        from duelframe.strings import system
        q = self.q
        q.now.data["subtype"] = 3
        q.actions = [dict(api="dialog", args=[v], text_id=1) for v in (1, 0)]
        q.aux[1][2], q.aux[1][6] = system(1), 2
        q.convert.fork = [(q.tell.cards.idx(self.code), 2), 1]
        q.facts = dict(ask=["RunDialog", 3, 1, 7])
        special = self.code * 16
        for version, fork, expected in [(7, q.convert.fork, [special, 1]),
                                        (8, None, [special, 1]),
                                        (8, q.convert.fork, [1, special])]:
            with patch.object(q.tell, "conversion_version", version), patch.object(q.convert, "fork", fork):
                q.messages.clear()
                read = q.option()
                self.assertEqual(q.messages, [struct.pack("<3B2I", wire.SELECT_OPTION, 1, 2, *expected)])
                for i, description in enumerate(expected):
                    row, steps = read(struct.pack("<I", i))
                    self.assertEqual(q.actions[row]["args"], [int(description == special)])
                    self.assertFalse(steps)
                with self.assertRaises(ValueError):
                    read(bytes([2]))

    def test_option_stop_is_not_generally_a_no(self):
        q = self.q
        for target,fields in ((q.actions[0],dict(md_effect=1)),(q.actions[1],dict(text_id=418)),
                              (q.actions[1],dict(args=[0])),(q.facts,dict(resolving=2)),
                              (q.facts,dict(asking=dict(mix=[[1,209],[5,self.mid+1]]))),
                              (q.facts["asking"],dict(text=99)),(self.source,dict(effect=0)),
                              (vars(q.tell),dict(applied_link=None)),(vars(q.tell),dict(chain_cards={})),
                              (vars(q.tell),dict(disabled={1})),(vars(q.tell),dict(negated={1})),
                              (vars(q.convert),dict(effects={})),
                              (self.source,dict(player=0)),(self.source,dict(state=2)),
                              (self.source,dict(card=self.mid+1)),(vars(q.tell),dict(resolving=2)),
                              (vars(q.tell),dict(running_link=(1,7,self.code)))):
            with patch.dict(target,fields):
                self.assertIsNone(q.binary_description([self.code*16,0]))
        for texts in ([0,0],[self.code*16+1,0],[self.code*16,1],[self.code*16,0,0]):
            self.assertIsNone(q.binary_description(texts))
        with patch.dict(scripts(),binary={}):
            accept = q.option()
            self.assertEqual(q.messages[0][0],wire.SELECT_OPTION)
            self.assertEqual(accept(bytes(4)),(0,()))

    def test_classifier_demands_a_single_scripted_resolution(self):
        script = """local s,id,o=GetID()
function s.initial_effect(c)
    local e1=Effect.CreateEffect(c)
    e1:SetDescription(aux.Stringid(id,0))
    e1:SetType(EFFECT_TYPE_QUICK_O)
    e1:SetOperation(s.op)
    c:RegisterEffect(e1)
end
function s.op(e,tp,eg,ep,ev,re,r,rp)
    if Duel.SelectYesNo(tp,aux.Stringid(id,1)) then return end
end"""
        classify = lambda text:binary(101,text,asks(101,text))
        self.assertEqual(classify(script),[0,1617])
        for other in (script+"\nDuel.SelectOption(tp,1,2)",
                      script.replace("if Duel","tp=1-tp\n    if Duel"),
                      script.replace("if Duel","local id=202\n    if Duel"),
                      script.replace("if Duel","if OtherDuel"),
                      script.replace("function s.op","function c202.op"),
                      script.replace("e,tp,eg","e,ep,eg"),
                      script.replace("c:RegisterEffect(e1)",""),
                      script.replace("local e1","local c=other\n    local e1"),
                      script.replace("e1:SetDescription(aux.Stringid(id,0))",
                                     "local other=202\n    e1:SetDescription(aux.Stringid(other,0))"),
                      script.replace("if Duel","local function extra()\n    if Duel"),
                      script.replace("SelectYesNo(tp","SelectYesNo(1-tp"),
                      script.replace("SetOperation","SetTarget"),
                      script.replace("Stringid(id,1)","Stringid(id,0)"),
                      script.replace("Stringid(id,1)","Stringid(102,1)"),
                      script.replace("s.op)","s.other)"),
                      script.replace("then return","then Duel.SelectYesNo(tp,1)"),
                      script.replace("Duel.SelectYesNo","Duel.SelectEffectYesNo")):
            self.assertIsNone(classify(other))
