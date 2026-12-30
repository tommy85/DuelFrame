"""Eligibility and Levels derived only from the seat's published chain."""
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks, engine as d
from duelframe.shadow.base import DECK,EXTRA,HAND,GRAVE,LARGE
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

    def check_level(self,extra=()):
        def run(engine,calls,seen,*,stop_at):
            self.assertEqual(stop_at,"ChainEnd")
            self.projecting = True
            seen.append(("ChainEnd",0,HAND,34<<16 | 1))
            seen.extend(extra)
        self.projecting = False
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=run):
            return self.s.summoned_level(34,self.s.want[3:])

    def test_the_public_group_and_isolated_level_change_must_agree(self):
        self.assertEqual(self.check_level(),[("DuelDlgSetResult",1)])
        for event in (("CardHappen",0,54,0),("ChainStep",0,0,53),("CardMove",34,16390,16416)):
            self.assertIsNone(self.check_level([event]))
        self.changed = 5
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
