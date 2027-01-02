"""An alternative cost must not turn an unavailable card into an SDK action."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import ctypes

from duelframe.md.request import Reader
from duelframe.seat import Unclear
from duelframe.shadow import engine as d, needs, question_evidence


class Preview:
    def __init__(self,p):
        self.waiting = ("RunDialog",3,1,60,p)
        self.p = p
        self.events,self.busy,self.work = [],{},ctypes.create_string_buffer(16)
        self.targets = {(13,0)}
        self.mids = {60:40,61:41,62:42}

    def slots(self):
        return [(self.p,z,i) for z,i in self.targets]

    def dialog(self):
        return dict(mix=[[1,226],[5,40]])

    def __call__(self,key,p,z,i):
        if p!=self.p:
            raise AssertionError("the other seat cannot supply this menu")
        if key=="DuelGetCardUniqueID":
            return {12:60,8:61,13:62}[z]
        if key=="DuelComGetCommandMask":
            return d.TARGET if (z,i) in self.targets else 0
        raise AssertionError(key)

    def card(self,u):
        return self.mids[u]

    def after(self,e,calls,seen):
        if calls!=[("DuelDlgSetResult",0)]:
            raise AssertionError(calls)
        e.work[0]=1
        e.waiting = ("WaitInput",8,32,0,self.p)
        seen.extend([("RunDialog",0,347,1),e.waiting[:-1]])
        return e.waiting[:-1]


class CostSlots(TestCase):
    def sample(self,p):
        self.player = p
        cards = [dict(player=p,locate=z,index=0,card_id=mid,face_up=z!=13)
                 for z,mid in ((12,40),(8,41),(13,42))]
        cards.append(dict(player=1-p,locate=8,index=0,card_id=49,face_up=True))
        self.board = dict(my_player=p,cards=cards,counts=[[0]*18 for _ in range(2)])
        self.board["counts"][p][15] = 1
        self.choices = [dict(api="dialog",args=[n],card_id=40,text_id=1) for n in (1,0)]
        self.frame = dict(window="RunDialog",subtype=3,board=self.board,choices=self.choices)
        self.facts = dict(asking=dict(card=40,mix=[[1,226],[5,40]],text=1,effect=0,at=[p,12,0]),
                          activating=dict(card=43,player=p,effect=11),cost_prompt=True)
        return Preview(p)

    def test_only_own_visible_slots_and_the_original_state_survive(self):
        for p in (0,1):
            e=self.sample(p)
            before=e.waiting,bytes(e.work)
            req = dict(seq=3,frame=self.frame,facts=self.facts)
            self.assertEqual(needs(req),["cost_slots"])
            with patch.object(d,"after",e.after):
                self.assertEqual(d.cost_slots(e,p,self.frame,self.facts),[[13,0]])
                e.targets.add((8,0))
                self.assertEqual(d.cost_slots(e,p,self.frame,self.facts),[[8,0],[13,0]])
                for extra in ((12,0),(13,4),(6,0)):
                    with patch.object(e,"targets",e.targets|{extra}):
                        self.assertIsNone(d.cost_slots(e,p,self.frame,self.facts))
                e.mids[62] = 47
                self.assertIsNone(d.cost_slots(e,p,self.frame,self.facts))
            self.assertEqual((e.waiting,bytes(e.work)),before)
            with patch.dict(self.facts,cost_slots=[[13,0]]):
                with self.assertRaises(ValueError):
                    question_evidence(req,p)
                self.assertNotIn("cost_slots",question_evidence(req,p,recorded=True)["facts"])
            del self.facts["cost_prompt"]
            self.assertEqual(needs(req),[])

    def test_no_inference_across_an_event_or_a_different_player(self):
        e=self.sample(1)
        for wrong in ("event","side","menu"):
            def changed(e,calls,seen):
                a=e.after(e,calls,seen)
                if wrong=="event":
                    seen.insert(0,("CardMove",0,0,0))
                if wrong=="side":
                    e.waiting=(*a,0)
                return a if wrong!="menu" else ("WaitInput",8,34,0)
            with patch.object(d,"after",changed):
                self.assertIsNone(d.cost_slots(e,1,self.frame,self.facts))
        with patch.dict(self.facts["activating"],player=0):
            self.assertFalse(d.cost_prompt(self.frame,self.facts))

    def test_failed_preview_restores_the_live_dialog(self):
        e=self.sample(0)
        before=e.waiting,bytes(e.work)
        def failed(e,calls,seen):
            e.after(e,calls,seen)
            raise ValueError("changed window")
        with patch.object(d,"after",failed):
            self.assertIsNone(d.cost_slots(e,0,self.frame,self.facts))
        self.assertEqual((e.waiting,bytes(e.work)),before)

    def test_ordinary_payment_and_deck_alternative_have_distinct_receipts(self):
        self.sample(1)
        cards=SimpleNamespace(md={40:140,41:141,42:142,43:143,44:144},
                              stats={142:(2,)},idx=lambda c:c)
        reader=Reader(cards,instead={140:dict(by=[143],hand=2,field=[141],deck=[144])})
        state=SimpleNamespace(me=1,codes={(1,z,0):code for z,code in ((12,140),(8,141),(13,142))},down={})
        def menu():
            return reader.joins("RunDialog",3,self.choices,self.facts,state,self.board,[140,141,142,144])
        self.assertIsNone(menu())
        with patch.dict(self.facts,cost_prompt=False):
            self.assertEqual([c["card_id"]for c in menu()[0]],[41,42,44])
        self.facts["cost_slots"]=[[13,0]]
        rows,answers,options,_=menu()
        self.assertEqual([c["card_id"]for c in rows],[42,44])
        self.assertEqual(answers,[1,0])
        self.assertEqual(options[1],{(1,13,0):142})
        for bad in ([],[[13,False]],[[13,0],[13,0]],[[7,0]],[[13,1]]):
            self.facts["cost_slots"]=bad
            with self.assertRaises(Unclear):
                menu()
