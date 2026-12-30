"""Eligibility and Levels derived only from the seat's published chain."""
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks, engine as d
from duelframe.shadow.base import EXTRA,HAND,GRAVE,LARGE
from duelframe.shadow.shadow import Shadow


def zone(p,z,face=1):
    return p | z<<1 | face<<14


class FlipResponse(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = 1,0,0,7
        first = dict(player=0,zone=8,number=1,card=54,state=0,effect=11,targets=[])
        active = dict(player=1,zone=9,uid=13,card=55,effect=0)
        s.public = Obj(chain=[dict(first,uid=12)],activating=active,resolving=None,locked=[],
                       shown={EXTRA:[{},{}]})
        s.seat = Obj(stays={},visible={})
        s.want = [
            ["CardMove",3<<16,29,zone(1,5),99],["RunSpSummon",zone(1,5),0,0,99],
            ["CutinSuccess",1,0,0x805,99],["TurnChange",0,0,0,0],
            ["ChainSet",0,8,1,54],["CardFlipTurn",zone(1,9),1,0,55],
            ["CardHappen",zone(1,9),55,0,55],["ChainSet",257,9,2,55]]
        s.uids = [17,17,17,0,12,0,13,0]
        s.first = lambda name:name
        s.card = {12:54,13:55,17:99,21:LARGE,23:LARGE}.get
        s.uid = lambda *pos:{(0,8,0):12,(1,9,0):13}.get(pos,0)
        s.pile = lambda p,z:[21,23]
        s.way,s.loose,s.excluded = lambda u:0,lambda u:True,set()
        s.e = lambda op,*args: ({"DuelGetCurrentPhase":2,"DuelGetTurnNum":3,"DuelWhichTurnNow":0}.get(op,
                               (0 if op=="DuelGetCardFace" else 2) if len(args)>1 and args[1]==EXTRA else 1))
        counts = [[0]*18 for _ in range(2)]
        counts[1][EXTRA],counts[0][8],counts[1][9] = 2,1,1
        self.board = dict(my_player=0,phase=2,turn=3,turn_player=0,counts=counts,
                          cards=[dict(player=p,locate=8+p,index=0,face_up=True,card_id=54+p) for p in (0,1)])
        self.frame = dict(board=self.board,window="RunDialog",subtype=4,
                          choices=[dict(api="dialog",args=[i],card_id=55) for i in (1,0)])
        self.chain = [dict(first,now=[0,8,0]),dict(player=1,zone=9,number=2,card=55,state=0,effect=0,
                                                 targets=[],now=[1,9,0])]
        self.facts = dict(ask=["RunDialog",4,1,3],chain=self.chain,resolving=None,locked=[],activating=None,
                          log_at=4,log=deepcopy(s.want[4:]),extra=[])
        s.asked = [dict(end=8,ask=self.facts["ask"],said=[dict(frame=self.frame,facts=self.facts)])]
        for key,mapping in (("SERIES",{55:{7}}),("FUSION_GROUPS",{7:{99,98}}),("PRINTED",{55:(0x20004,)})):
            guard = patch.dict(getattr(checks,key),mapping)
            guard.start()
            self.addCleanup(guard.stop)

    def test_only_prior_public_fusion_products_can_supply_a_class(self):
        s = self.s
        self.assertEqual(checks.fusion_on_flip(s,7,8),{21:99})
        self.assertEqual(s.card(21),LARGE)
        self.assertEqual(s.public.shown[EXTRA][1],{})
        self.assertEqual(checks.fusion_on_flip(s,6,8),{})
        s.seat.stays[21] = (5,1,GRAVE,99)
        self.assertEqual(checks.fusion_on_flip(s,7,8),{23:99})
        s.seat.visible[23] = {}
        self.assertEqual(checks.fusion_on_flip(s,7,8),{})

    def test_unrelated_retained_or_hidden_sources_cannot_add_a_prompt(self):
        s = self.s
        for obj,key,value in ((s.want[0],2,31),(s.want[2],2,3),(s.want[2],3,4),(s.uids,1,19),(s.uids,5,11),
                              (s.uids,6,15),(s.want[6],3,1<<16),(self.facts,"extra",[[1,0,99]]),
                              (self.facts,"log_at",5),(self.chain[-1],"effect",11),
                              (self.chain[0],"now",[0,9,0]),(self.chain[-1],"targets",[[1,2,0]]),
                              (self.board,"turn",4),(self.board["cards"][1],"face_up",False),
                              (self.frame["choices"][1],"card_id",0)):
            with self.subTest(key=key,value=value):
                old,obj[key] = obj[key],value
                self.assertEqual(checks.fusion_on_flip(s,7,8),{})
                obj[key] = old


class PaidBattleTiming(unittest.TestCase):
    def test_a_start_step_can_offer_unrelated_responses_before_the_declared_source(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next,s.stack = 0,1,0,0,[]
        s.public = Obj(chain=[],resolving=None,activating=None,said=dict(text=235,mix=[]))
        s.want = [["CardHappen",zone(0,2),76,12<<16,76],["ChainSet",0,2,1,76]]
        s.asked,s.battle_steps = [dict(end=2)],{0:(1,0)}
        s.whose = lambda n:14 if n==0 else 0
        s.uid = lambda p,z,i:14 if (p,z,i)==(0,2,0) else 0
        s.card = lambda u:76
        menu = ("RunDialog",4,1,1,0)
        s.e = Mock(waiting=menu)
        s.waiting = menu
        mask = 0
        s.e.side_effect = lambda op,*args:{"DuelGetCurrentPhase":3,"DuelGetCurrentStep":1,
                                           "DuelGetCardFace":1,"DuelComGetCommandMask":mask}.get(op,0)
        events = [("RunDialog",0,275,3),("WaitInput",4,0,2)]
        @contextmanager
        def isolated(e):
            try:
                yield
            finally:
                e.waiting = menu
        def after(e,calls,seen):
            self.assertEqual(calls,[("DuelDlgSetResult",1)])
            seen.extend(events)
            e.waiting = (*events[-1],0)
            return events[-1]
        with patch.object(d,"aside",side_effect=isolated),patch.object(d,"after",side_effect=after):
            self.assertFalse(s.start_step_response())
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
            self.assertIs(s.e.waiting,menu)
            mask = 1<<3
            self.assertTrue(s.start_step_response())
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            mask = 0
            events.insert(0,("CardMove",0,16388,16416))
            self.assertTrue(s.start_step_response())
            self.assertIs(s.e.waiting,menu)
            events.pop(0)
            self.assertFalse(s.start_step_response())
            s.asked[0]["end"] = 1
            self.assertTrue(s.start_step_response())

    def test_tax_between_flip_and_action_does_not_start_an_earlier_window(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = 1,0,0,0
        s.public = Obj(chain=[],resolving=None)
        s.uid = lambda p,z,i:{(0,3):14,(1,10):17}.get((p,z))
        s.card = {14:75,17:76}.get
        s.e = Mock(side_effect=lambda op,*args: int(args[0]==0) if op=="DuelGetCardFace" else 1000)
        s.want = [["CardFlipTurn",zone(1,10),1,0,76],["CardHappen",6,75,0,75],
                  ["LifeDamage",1,-300,513,0],["LifeDamage",1,-300,512,0],
                  ["CardHappen",zone(1,10),76,11<<16,76],["CardLockon",0,3,0,0],
                  ["ChainSet",257,10,1,76]]
        s.asked = [dict(end=7)]
        s.battle_steps = {1:(3,1),4:(3,1)}
        with patch.object(d,"battle_step",return_value=(2,0)):
            self.assertTrue(s.later_battle_window(0))
            for i,k in ((0,4),(1,2),(2,2),(3,1),(4,2),(6,2)):
                s.want[i][k] ^= 1
                self.assertFalse(s.later_battle_window(0))
                s.want[i][k] ^= 1
            with patch.dict(s.battle_steps,{4:(3,2)}):
                self.assertFalse(s.later_battle_window(0))
            with patch.dict(s.asked[0],end=6):
                self.assertFalse(s.later_battle_window(0))
        with patch.object(d,"battle_step",return_value=(3,1)):
            self.assertFalse(s.later_battle_window(0))


class SynchroLevel(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = 0,1,0,3
        s.waiting = ("RunDialog",3,1,34,0)
        source = dict(player=0,zone=HAND,card=55,number=1,state=1,uid=34,effect=11,targets=[])
        s.public = Obj(resolving=1,chain=[source])
        s.uids = [34]*3
        s.uid = lambda p,z,i:{0:30,3:34}.get(z,0)
        s.card = {30:53,34:55}.get
        s.e = Mock(waiting=s.waiting,return_value=1)
        s.e.side_effect = lambda op,*args:0 if op=="DuelGetCardNum" else 1
        s.e.dialog.return_value = dict(mix=[[1,463],[5,55]])
        s.e.d.DLL_CardGetLevel.side_effect = {76:10,54:3}.get
        self.changed = 4
        self.projecting = False
        s.e.basic.side_effect = lambda p,z,i:[0]*9+[self.changed if z==3 and self.projecting else 3]
        s.want = [["CardMove",3<<16,26,zone(0,3),55],["RunSpSummon",zone(0,3),0,0,55],
                  ["CutinSuccess",0,0,4,55],["ChainEnd",0,HAND,1,55],
                  ["CardMove",3<<16,30,zone(0,1),54],["RunSpSummon",zone(0,1),0,0,54],
                  ["CutinSuccess",0,0,4,54],["CardMove",0,zone(0,0),zone(0,GRAVE),53],
                  ["CardMove",0,zone(0,1),zone(0,GRAVE)+64,54],
                  ["CardMove",0,zone(0,3),zone(0,GRAVE)+128,55],
                  ["CardMove",3<<16,28,zone(0,5),76],["RunSpSummon",zone(0,5),0,0,76],
                  ["CutinSuccess",0,0,0x805,76]]
        s.asked = [dict(end=len(s.want))]
        guard = patch("duelframe.shadow.rules.SYNCHROS",{76})
        guard.start()
        self.addCleanup(guard.stop)

    def check_level(self,extra=(),*,menu=False):
        def run(engine,calls,seen,*,stop_at):
            self.assertEqual(stop_at,"ChainEnd")
            self.projecting = True
            source = self.s.public.chain[self.s.public.resolving-1]
            seen.append(("ChainEnd",0,source["zone"],34<<16 | self.s.public.resolving))
            seen.extend(extra)
        self.projecting = False
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=run):
            if menu:
                return self.s.ways()
            return self.s.summoned_level(34,self.s.want[self.s.cursor:])

    def test_the_public_group_and_isolated_level_change_must_agree(self):
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])
        for event in (("CardHappen",0,54,0),("ChainStep",0,0,53),("CardMove",34,16390,16416)):
            self.assertIsNone(self.check_level([event]))
        self.changed = 5
        self.assertIsNone(self.check_level())

    def test_a_lower_link_supplies_its_public_grave_target_as_material(self):
        s = self.s
        old = zone(0,GRAVE)
        s.public.chain[0]["number"] = s.public.resolving = s.want[3][3] = 2
        target = dict(slot=(0,GRAVE,0),uid=44)
        s.public.chain.insert(0,dict(number=1,state=0,player=0,zone=0,card=53,uid=30,effect=11,targets=[target]))
        s.want[4][2] = old
        s.want[7:7] = [["ChainEnd",0,0,1,53]]
        s.want[4:4] = [["ChainRun",0,0,1,53],["ChainStep",0,0,0,53]]
        s.asked[0]["end"] = len(s.want)
        s.pile = lambda p,z:[44] if (p,z)==(0,GRAVE) else []
        s.uid = lambda p,z,i:{0:30,3:34,GRAVE:44}.get(z,0)
        s.card = {30:53,34:55,44:54,46:54}.get
        s.seat = Obj(stays={44:(7,0,GRAVE,54)})
        s.arrivals = Obj(by_row={6:s.seat.stays[44]})
        s.e.side_effect = lambda *args:1
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])
        s.want.insert(4,["CardDisable",0,0,1,53])
        s.asked[0]["end"] += 1
        s.arrivals.by_row[7] = s.seat.stays[44]
        self.assertIsNone(self.check_level())
        s.want.pop(4)
        s.asked[0]["end"] -= 1
        del s.arrivals.by_row[7]
        for obj,k,v in ((target,"uid",46),(target,"slot",(0,GRAVE,1)),
                        (s.arrivals.by_row,6,(9,0,GRAVE,54)),(s.public.chain[0],"state",2)):
            with patch.dict(obj,{k:v}):
                self.assertIsNone(self.check_level())
        s.public.chain.insert(1,dict(number=2,state=0,player=1,zone=3,card=57,uid=39))
        s.public.chain[-1]["number"] = s.public.resolving = s.want[3][3] = 3
        self.assertIsNone(self.check_level())
        s.public.chain.pop(1)
        s.public.chain[-1]["number"] = s.public.resolving = s.want[3][3] = 2
        previous = s.want[:]
        s.want[4:4] = [["ChainRun",0,0,1,53],["ChainEnd",0,0,1,53],["ChainSet",0,0,1,53]]
        s.asked[0]["end"] = len(s.want)
        s.arrivals.by_row[9] = s.seat.stays[44]
        self.assertIsNone(self.check_level())
        s.want = previous
        s.asked[0]["end"] = len(s.want)
        s.want[9][4] = 54
        self.assertIsNone(self.check_level())

    def support_links(self):
        s = self.s
        s.public.chain[0].update(zone=8,number=2)
        s.public.resolving = 2
        s.public.chain.insert(0,dict(number=1,state=0,player=0,zone=10,card=54,uid=44,targets=[]))
        s.uid = lambda p,z,i:{0:30,3:34,10:44}.get(z,0)
        s.card = {30:53,34:55,44:54,46:54}.get
        s.want[0][2] = zone(0,8)
        s.want[3][2:4] = 8,2
        s.want[4][2] = zone(0,10)
        s.want[7:7] = [["ChainEnd",0,10,1,54]]
        s.want[4:4] = [["ChainRun",0,10,1,54],["ChainStep",0,10,0,54]]
        s.asked[0]["end"] = len(s.want)
        return s

    def test_two_face_up_supports_become_materials_on_separate_links(self):
        s = self.support_links()
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])
        for obj,key,value in ((s.public.chain[0],"uid",46),(s.public.chain[0],"zone",8),
                              (s.public.chain[0],"targets",[dict(uid=34)]),
                              (s.public.chain[1],"uid",46),(s.uids,2,46),
                              (s.want[0],2,zone(0,8,0)),(s.want[6],2,zone(0,10)+64),
                              (s.want[6],2,zone(0,10,0)),(s.want[6],2,zone(1,10)),
                              (s.want[5],3,1),(s.want[9],3,2),(s.want[10],3,zone(0,GRAVE)+64),
                              (s.asked[0],"end",len(s.want)-1)):
            with self.subTest(key=key,value=value):
                old,obj[key] = obj[key],value
                self.assertIsNone(self.check_level())
                obj[key] = old

    def test_a_later_normal_summon_names_the_material_only_on_arrival(self):
        s = self.s
        s.e.side_effect = lambda name,*args: (4 if args[-1]==HAND else 0) if name=="DuelGetCardNum" else 1
        cell = zone(0,1)
        origin = zone(0,HAND,0) | 3<<6
        s.want[4:7] = [["CardMove",2<<16,origin,cell,54],["RunSummon",cell,0,0,54],
                       ["CutinSuccess",0,0,0,54]]
        s.want[7:7] = [["CardHappen",cell,54,11<<16,54],["ChainSet",0,1,1,54],
                       ["ChainRun",0,1,1,54],["ChainStep",0,1,0,54],["ChainEnd",0,1,1,54]]
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])
        s.stats,s.room = {"summoned level confirmed by public materials":0},True
        s.public.activating,s.public.locked = None,[]
        s.whose = lambda i:0
        s.shown_draw_slot = lambda:None
        s.own_activation_cost = lambda *args:None
        self.assertEqual(self.check_level(menu=True),[[("DuelDlgSetResult",1)],[("DuelDlgSetResult",0)]])
        for i,k,value in ((4,2,origin+64),(4,2,origin+1),(4,2,30),(4,4,56),(5,0,"RunSpSummon"),
                          (5,1,zone(0,2)),(6,3,4),(6,4,55),(11,3,2),(13,4,55)):
            with self.subTest(i=i,k=k):
                old,s.want[i][k] = s.want[i][k],value
                self.assertIsNone(self.check_level())
                s.want[i][k] = old
        s.want.insert(12,["CardFlipTurn",cell,1,0,54])
        s.asked[0]["end"] += 1
        self.assertIsNone(self.check_level())

    def test_support_must_be_the_same_active_instance_until_summon(self):
        s = self.support_links()
        for event in (["CardDisable",0,0,1,54],["CardFlipTurn",zone(0,10),1,0,54],
                      ["CardSwap",0,zone(0,10),zone(0,9),0],
                      ["CardMove",0,zone(0,10),zone(0,GRAVE),54]):
            s.want.insert(4,event)
            s.asked[0]["end"] += 1
            self.assertIsNone(self.check_level())
            s.want.pop(4)
            s.asked[0]["end"] -= 1

    def test_no_materials_while_a_lower_link_is_still_waiting(self):
        s = self.support_links()
        s.public.resolving = 3
        s.public.chain.insert(0,dict(number=1,state=0,player=0,zone=9,card=56,uid=48,targets=[]))
        s.public.chain[1]["number"],s.public.chain[2]["number"] = 2,3
        s.want[3][3],s.want[4][3],s.want[9][3] = 3,2,2
        self.assertIsNone(self.check_level())
        s.want.insert(10,["ChainRun",0,9,1,56])
        s.asked[0]["end"] += 1
        self.assertIsNone(self.check_level())
        s.want.insert(11,["ChainStep",0,9,0,56])
        s.asked[0]["end"] += 1
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])
        s.want[11] = ["ChainEnd",0,9,1,56]
        s.want.insert(0,["CardDisable",0,0,1,56])
        s.cursor += 1
        s.uids.insert(0,0)
        s.asked[0]["end"] += 1
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])
        for n,mid in ((2,54),(3,55)):
            s.want[0][3:] = n,mid
            self.assertIsNone(self.check_level())

    def test_the_new_monster_requires_a_free_or_released_zone(self):
        s = self.s
        with patch.object(s,"uid",lambda p,z,i:{0:30,3:34,5:38}.get(z,0)):
            self.assertIsNone(self.check_level())
        with patch.object(s,"uid",lambda p,z,i:{0:30,3:34,6:40}.get(z,0)):
            self.assertIsNone(self.check_level())
        s.want[10][3] = s.want[11][1] = zone(0,3)
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])

    def test_a_replacement_or_unseen_material_never_establishes_a_level(self):
        s = self.s
        for obj,key,value in ((s.uids,2,32),(s.want[4],2,26),(s.want[4],3,zone(0,2)),
                              (s.want[5],4,66),(s.want[6],3,0x805),(s.want[7],4,55),
                              (s.want[8],2,2),(s.want[8],3,s.want[7][3]),(s.want[10],2,30),
                              (s.want[12],3,4),(s.asked[0],"end",12)):
            with self.subTest(key=key,value=value):
                old,obj[key] = obj[key],value
                self.assertIsNone(self.check_level())
                obj[key] = old
        for event in (["CardLockon",0,3,0,0],["CardSwap",0,6,2,0],["PhaseChange",0,5,0,0]):
            s.want.insert(7,event)
            s.asked[0]["end"] += 1
            self.assertIsNone(self.check_level())
            s.want.pop(7)
            s.asked[0]["end"] -= 1
