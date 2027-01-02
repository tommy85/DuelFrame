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

    def test_the_same_target_can_require_opening_the_grave_menu_first(self):
        p = 1
        s = self.scene(p)
        s.waiting = s.e.waiting = ("RunDialog",4,1,1,p)
        s.want[3][1] = self.link["targets"][0][0] = p
        proof = (17,p,16,66)
        s.pile = lambda *_:[31,41]
        s.seat.stays = {31:proof}
        s.arrivals.by_row[3] = proof
        s.card = {31:66,41:66,11:55}.get
        s.e.list.return_value["items"] = [[66,41,16],[66,31,16]]
        command = s.e.side_effect
        s.e.side_effect = lambda op,*args:1<<12 if op=="DuelComGetCommandMask" else command(op,*args)
        self.path[2][2][1:] = [("RunDialog",0,274,2),("WaitInput",8,55,0)]
        self.path[3][0].insert(0,("DuelDlgSetResult",1))
        self.path[3][2][:2] = [("RunDialog",19,0,0),("GraveTop",p,16,31),("CardLockon",p,272,0)]
        self.path.insert(3,([("DuelComDoCommand",p,16,0,12)],p,[("RunList",p,39,0)]))
        self.assertEqual(self.run_window(),[self.no])
        self.path[4][2][1] = ("GraveTop",p,16,41)
        self.assertIn(self.yes,self.run_window())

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


    def test_response_window_for_a_target_in_the_turn_players_own_grave(self):
        for p in (0,1):
            s = self.scene(p)
            s.waiting = s.e.waiting = ("RunDialog",4,1,1,p)
            s.want[3][1] = self.link["targets"][0][0] = p
            uid = 30+p
            proof = (17,p,16,66)
            s.pile = lambda *_:[uid,40+p]
            s.seat.stays = {uid:proof}
            s.arrivals.by_row[3] = proof
            s.card = {uid:66,40+p:66,10+p:55}.get
            s.e.list.return_value["items"] = [[66,uid,16],[66,40+p,16]]
            self.path[2][2][1] = ("RunDialog",0,94,1-p)
            self.path[3][0][0] = ("DuelListSetCardExData",0,1)
            self.path[3][0][1] = ("DuelListSetIndex",0)
            self.path[3][2][:2] = [("GraveTop",p,16,uid),("CardLockon",p,272,0)]
            self.assertEqual(self.run_window(),[self.no])
            self.path[3][2][0] = ("GraveTop",1-p,16,uid)
            self.assertIn(self.yes,self.run_window())
            self.path[3][2][0] = ("GraveTop",p,16,uid)
            s.waiting = s.e.waiting = ("RunDialog",4,1,2,p)
            self.assertIn(self.yes,self.run_window())


class PublicLink(unittest.TestCase):
    def setup_link(self,p,*,protection=False):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = p,1-p,0,0
        top = dict(player=p,zone=3,card=55,number=1,uid=10+p,effect=11,state=int(protection),targets=[])
        s.public = SimpleNamespace(chain=[top],locked=[],activating=None,resolving=1 if protection else None)
        s.e = Mock(return_value=1)
        s.waiting = s.e.waiting = ("RunDialog",3,353,0,p) if protection else ("RunDialog",4,1,2,p)
        s.e.work = (ctypes.c_ubyte*5)(9,8,7)
        s.e.events,s.e.busy = [],{}
        self.by_slot = {(1-p,9,0):23-p,(p,2,0):14+p,(1-p,5,0):43-p}
        s.uid = lambda *slot:self.by_slot.get(slot)
        s.card = lambda uid:66
        self.act = ((p,2,0),(3,),66,0)
        self.upper = dict(player=p,zone=2,card=66,number=2,effect=12,state=0,targets=[],now=[p,2,0])
        if protection:
            top["targets"] = [dict(slot=(1-p,5,0),uid=43-p)]
            s.want = [["CardHappen",18+1-p,66,0,66],["ChainEnd",257*p,3,1,55]]
        else:
            s.want = [["CardHappen",16388+p,66,12<<16,66],["ChainSet",257*p,2,2,66]]
        ask = ["RunDialog",4,1,3]
        self.f = dict(ask=ask,log_at=0,log=s.want,chain=[] if protection else [top.copy(),self.upper],
                      asking=dict(mix=[[1,7],[5,66]]))
        s.asked = [dict(end=2,ask=ask,said=[dict(frame=dict(board=dict(my_player=1-p)),facts=self.f)])]
        self.event = ("ChainEnd" if protection else "ChainRun",257*p,3,(10+p)<<16 | 1)
        return s

    def after(self,e,calls,seen,*,stop_at):
        self.assertEqual(calls,[("DuelDlgSetResult",0)])
        self.assertEqual(stop_at,self.event[0])
        e.work[0] = 42
        seen.extend([("WaitFrame",30,0,0),self.event])

    def test_only_a_verified_pass_to_the_current_link_excludes_the_pass(self):
        with patch("duelframe.shadow.rules.d.after",side_effect=self.after):
            for p in (0,1):
                s = self.setup_link(p)
                self.assertTrue(s.disclosed_continuation(self.act))
                self.assertEqual(s.e.work[0],9)
                for data,k,bad in ((self.upper,"now",[p,3,0]),(self.upper,"effect",11),
                                   (self.f["chain"][0],"card",66),(s.want[1],3,3),
                                   (self.f,"log_at",1),(s.asked[0],"end",1)):
                    old,data[k] = data[k],bad
                    self.assertFalse(s.disclosed_continuation(self.act))
                    data[k] = old
                self.event = (*self.event[:3],1)
                self.assertFalse(s.disclosed_continuation(self.act))

    def test_protection_requires_the_same_target_and_matching_chain_end(self):
        with patch("duelframe.shadow.rules.d.after",side_effect=self.after):
            for p in (0,1):
                s = self.setup_link(p,protection=True)
                self.assertTrue(s.replacement_before_close())
                self.assertEqual(s.e.work[0],9)
                for data,k,bad in ((s.want[0],3,11<<16),(s.want[1],4,66),(s.want[0],4,0),
                                   (self.by_slot,(1-p,5,0),88),(s.asked[0],"end",1)):
                    old,data[k] = data[k],bad
                    self.assertFalse(s.replacement_before_close())
                    data[k] = old
                self.event = (*self.event[:3],1)
                self.assertFalse(s.replacement_before_close())

    def test_only_public_protection_without_a_competing_event_commits_the_menu(self):
        s = self.setup_link(1,protection=True)
        s.stats,s.whose,s.room = Counter(),lambda n:0,True
        s.stack,s.public.said = [],dict(text=210,mix=[])
        s.newly_negated = Mock(return_value=None)
        yes,no = [("DuelDlgSetResult",1)],[("DuelDlgSetResult",0)]
        with patch("duelframe.shadow.rules.d.after",side_effect=self.after):
            self.assertEqual(s.ways(),[yes])
            with patch.object(s,"card",return_value=77):
                self.assertCountEqual(s.ways(),[yes,no])
            s.e.return_value = 0
            self.assertCountEqual(s.ways(),[yes,no])
            s.e.return_value = 1
        def competing(e,calls,seen,*,stop_at):
            seen.extend([("CardHappen",18,66,22),self.event])
        with patch("duelframe.shadow.rules.d.after",side_effect=competing):
            self.assertCountEqual(s.ways(),[yes,no])

    def test_inconclusive_pass_does_not_bind_an_answer(self):
        for effect in (ValueError("unconfirmed"), lambda *a,**k: ("RunDialog",4,1,1)):
            with patch("duelframe.shadow.rules.d.after",side_effect=effect):
                s = self.setup_link(0)
                self.assertFalse(s.disclosed_continuation(self.act))
                self.assertFalse(self.setup_link(0,protection=True).replacement_before_close())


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
