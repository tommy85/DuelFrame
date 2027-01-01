"""Opposing responses must be justified by the current public interval."""
from collections import Counter
from contextlib import nullcontext
import ctypes
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow.shadow import Shadow


class MainWindow(unittest.TestCase):
    def scene(self,p=1):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = p,1-p,0,2
        s.stats,s.stack,s.battle_steps = Counter(),[],{}
        s.public = SimpleNamespace(chain=[],activating=None,locked=[],resolving=None)
        s.waiting = ("RunDialog",4,1,3,p)
        uid,target = 10+p,20+1-p
        s.uid = lambda *_:uid
        s.card = {uid:55,target:66,41:66}.get
        s.whose = lambda k:[uid,target,uid][k-2]
        s.pile = lambda *_:[target,41]
        proof = (17,s.me,16,66)
        s.arrivals = SimpleNamespace(by_row={3:proof})
        s.seat = SimpleNamespace(stays={target:proof,41:(18,s.me,16,66)})
        spot = 16388+p
        s.want = [["ChainEnd",257*p,9,1,33],["CardMove",12<<16,16402+p,32+p,33],
                  ["CardHappen",spot,55,11<<16,55],["CardLockon",s.me,272,0,0],
                  ["ChainSet",257*p,2,1,55]]
        self.link = dict(player=p,zone=2,number=1,card=55,effect=11,state=0,now=[p,2,0],
                         targets=[[s.me,16,1]])
        ask = ["RunDialog",4,1,3]
        self.facts = dict(ask=ask,asking=dict(mix=[[1,7],[5,55]]),log_at=0,
                          log=s.want,pile_refs=[[3,17]],chain=[self.link])
        s.asked=[dict(ask=ask,end=5,said=[dict(facts=self.facts,frame=dict(board=dict(my_player=s.me)))])]
        self.act = ((p,2,0),(3,),55,0)
        s.deed = lambda free:self.act
        s.offered = lambda act:[("DuelComDoCommand",p,2,0,3)]
        s.e = Mock()
        s.e.waiting = s.waiting
        s.e.work = (ctypes.c_ubyte*8)(9,8,7)
        s.e.events = [("initial",3)]
        s.e.busy = {"initial":42}
        s.e.side_effect = lambda key,*args: dict(DuelGetCurrentPhase=2,DuelWhichTurnNow=p,
                                                  DuelGetCardFace=1,DuelGetCardNum=2)[key]
        s.e.list.return_value = dict(min=1,max=1,multi=0,items=[[66,41,16],[66,target,16]])
        notice = ("RunDialog",2,1,p<<16|uid)
        menu = ("RunList",p,6,0)
        empty = ("RunDialog",4,1,0)
        self.yes,self.no = [("DuelDlgSetResult",1)],[("DuelDlgSetResult",0)]
        self.path = [
            (self.yes,p,[("WaitInput",4,0,2)]),
            (s.offered(self.act),0,[("CutinActivate",p,uid,0),("CardHappen",spot,55,11<<16|uid),notice]),
            (self.yes,p,[("CardUpdate",0,0,0),("RunDialog",0,94,p),menu]),
            ([("DuelListSetCardExData",1,1),("DuelListSetIndex",1)],s.me,
             [("GraveTop",s.me,16,target),("CardLockon",s.me,272,0),("ChainSet",257*p,2,uid<<16|1),empty]),
            (self.no,p,[empty]),(self.no,None,[("ChainRun",257*p,2,uid<<16|1)])]
        return s

    def run_window(self, fail_at=None):
        steps = iter(self.path)
        number = 0
        def after(e,calls,events=None,*,stop_at=None):
            nonlocal number
            number += 1
            e.work[0] = number
            e.busy["progress"] = number
            e.events = []
            if number == fail_at:
                raise ValueError("notice repeated")
            want,side,rows = next(steps)
            self.assertEqual(calls,want)
            if events is not None:
                events.extend(rows)
            if side is None:
                self.assertEqual(stop_at,"ChainRun")
                return None
            e.waiting = (*rows[-1],side)
            return rows[-1]
        with patch("duelframe.shadow.rules.d.after",side_effect=after):
            return self.s.ways()

    def test_only_the_confirmed_grave_instance_is_used(self):
        for p in (0,1):
            s = self.scene(p)
            self.assertEqual(self.run_window(),[self.no])
            self.assertEqual(s.waiting,("RunDialog",4,1,3,p))

    def test_preview_failure_restores_the_pending_window_and_retains_both_answers(self):
        for index in range(1,7):
            with self.subTest(step=index):
                s = self.scene()
                before = s.waiting,bytes(s.e.work),s.e.events.copy(),s.e.busy.copy()
                if index < 3:
                    with self.assertRaisesRegex(ValueError,"notice repeated"):
                        self.run_window(index)
                else:
                    self.assertEqual(self.run_window(index),[self.yes,self.no])
                self.assertEqual((s.e.waiting,bytes(s.e.work),s.e.events,s.e.busy),before)
                self.assertEqual(s.waiting,before[0])

    def test_unproven_timing_keeps_the_general_response(self):
        for issue in ("link","boundary","copy","window","receipt","earlier","prompt","initial","seat"):
            with self.subTest(issue=issue):
                s=self.scene()
                if issue=="link":self.link["effect"]=12
                if issue=="boundary":s.asked[0]["end"]-=1
                if issue=="copy":s.e.list.return_value["items"][0][1]=s.pile()[0]
                if issue=="window":self.path[3][2][-1]=("RunDialog",4,1,3)
                if issue=="receipt":self.facts["pile_refs"]=[[3,18]]
                if issue=="earlier":s.want[0][3]=2
                if issue=="prompt":self.path[4][2][-1]=("WaitInput",5,0,2)
                if issue=="initial":s.e.waiting=(*s.waiting[:-1],s.me)
                if issue=="seat":self.path[0]=(self.yes,s.me,self.path[0][2])
                self.assertIn(self.yes,self.run_window())


class Priority(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.next, s.cursor = 0, 1, 0, 0
        s.stats, s.battle_steps, s.stack = Counter(), {}, []
        s.public = SimpleNamespace(chain=[], resolving=0)
        s.waiting = ("RunDialog", 4, 1, 1, 1)
        self.engine = dict(DuelWhichTurnNow=0, DuelGetCurrentPhase=2)
        s.e = self.engine.__getitem__
        s.asked = [dict(end=4, ask=["WaitInput", 2, 0, 2])]
        s.want = [["CardHappen", 1 << 14 | 5, 55, 12 << 16, 55],
                  ["LifeDamage", 1, -100, 513, 0], ["LifeDamage", 1, -100, 512, 0],
                  ["ChainSet", 1, 2, 1, 55]]
        s.uid = lambda p, z, i: 7 if (p, z, i) == (1, 2, 0) else 0
        s.whose = lambda n: 7
        s.card = lambda uid: 55 if uid == 7 else 0

    def test_paid_response_before_the_next_turn_player_input(self):
        self.assertEqual(self.s.paid_response_source(0), 7)
        self.assertEqual(self.s.ways(), [[("DuelDlgSetResult", 1)]])
        self.s.want[1:3] = [["CardMove", 1 << 24, 27, 33, 0]]
        self.s.asked[0]["end"] = 3
        self.assertEqual(self.s.paid_response_source(0), 7)
        self.s.want[1][2] = 26
        self.assertFalse(self.s.paid_response_source(0))

    def test_automatic_draw_trigger_is_not_a_second_command(self):
        s = self.s
        s.cursor = 1
        s.want = [["CardMove",9 << 16,30,26,88],["CardHappen",16389,55,2 << 16,55],
                  ["ChainSet",257,2,1,55]]
        s.asked[0]["end"] = 3
        self.engine["DuelGetCurrentPhase"] = 0
        s.e = lambda name,*args:1 if name=="DuelGetCardFace" else self.engine[name]
        mark = ("CardHappen",16389,55,(2 << 16) | 7)
        expected = [("CardUpdate",0,0,0),("CutinActivate",1,7,0x20204),mark,("RunDialog",2,1,65543)]
        out = list(expected)
        speaker = 0
        def after(engine,calls,events):
            self.assertEqual(calls,[("DuelDlgSetResult",0)])
            events.extend(out)
            engine.waiting = ("RunDialog",2,1,65543,speaker)
            return ("RunDialog",2,1,65543)
        with patch("duelframe.shadow.rules.d.aside",return_value=nullcontext()), \
             patch("duelframe.shadow.rules.d.after",side_effect=after):
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
            speaker = 1
            self.assertFalse(s.automatic_after_draw())
            speaker = 0
            out[2] = ("CardHappen",16389,55,(2 << 16) | 9)
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            for event in (("ChainStep",257,2,55),("PhaseChange",0,1,0)):
                out[:] = [event,*expected]
                self.assertFalse(s.automatic_after_draw())
            out[:] = expected
            s.want[1][3] |= 7
            self.assertFalse(s.automatic_after_draw())
            s.want[1][3] ^= 7
            s.asked[0]["end"] = 2
            self.assertFalse(s.automatic_after_draw())
            s.asked[0]["end"] = 3
            s.want[0][2] = 31
            self.assertFalse(s.automatic_after_draw())

    def test_no_prior_evidence_from_a_later_window_or_different_link(self):
        for phase in (1, 3, 5):
            self.engine["DuelGetCurrentPhase"] = phase
            self.assertFalse(self.s.immediate_response(0))
        self.engine.update(DuelGetCurrentPhase=2, DuelWhichTurnNow=1)
        self.assertFalse(self.s.immediate_response(0))
        self.engine["DuelWhichTurnNow"] = 0
        self.s.asked[0]["end"] = 3
        self.assertFalse(self.s.immediate_response(0))
        self.s.asked[0]["end"] = 4
        self.s.want[-1][3] = 2
        self.assertFalse(self.s.immediate_response(0))
        self.s.want[-1][3] = 1
        self.s.public.resolving = 1
        self.assertFalse(self.s.immediate_response(0))

    def test_source_must_be_visible_and_payment_belongs_to_that_activation(self):
        self.s.want[0][1] = 5
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want[0][1] |= 1 << 14
        self.s.want[0][2] = 44
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want[0][2] = 55
        self.s.want[-1][2] = 4
        self.assertFalse(self.s.immediate_response(0))
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want[-1][2] = 2
        self.s.want.insert(1, self.s.want.pop())
        self.assertFalse(self.s.paid_response_source(0))

    def test_battle_evidence_belongs_to_the_announcement_even_after_a_flip(self):
        self.s.battle_steps[0] = (3, 2)
        self.assertFalse(self.s.immediate_response(0))
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want.insert(0, ["CardFlipTurn", self.s.want[0][1], 1, 0, 55])
        self.s.asked[0]["end"] += 1
        self.s.battle_steps = {1: (3, 2)}
        self.assertFalse(self.s.immediate_response(0))
        self.s.battle_steps.clear()
        self.assertTrue(self.s.immediate_response(0))
        self.s.want[-1][2] = 3
        self.assertFalse(self.s.immediate_response(0))
