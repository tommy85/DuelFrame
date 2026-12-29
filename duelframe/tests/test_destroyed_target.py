"""A public destruction and field trigger can require a lower Level in hand."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from duelframe.shadow import eligibility as check
from duelframe.shadow.base import GRAVE, HAND, MONSTER
from duelframe.shadow.shadow import Shadow


class FieldTrigger(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 0,1,0,2
        s.excluded = set()
        self.prints = {1:101,3:102,5:103,7:MONSTER,9:102}
        s.pile = lambda p,z: {GRAVE:[9,3,5],HAND:[7]}[z]
        s.uid = lambda p,z,i: 1 if (p,z,i) == (1,12,0) else 0
        s.card = self.prints.get
        s.loose,s.way = lambda u:u==7,lambda u:0
        s.public = SimpleNamespace(resolving=None,locked=[],chain=[],activating=None)
        self.active = dict(player=1,zone=12,uid=1,card=101,effect=12)
        s.want = [["CardMove",6<<16,16393,16481,102],["CardMove",12<<16,16403,16545,103],
                  ["CardHappen",16409,101,12<<16,101],["CardLockon",1,528,0,0],["ChainSet",257,12,1,101]]
        s.uids = [3,5,1,0,0]
        s.seat = SimpleNamespace(stays={9:(4,1,GRAVE,102),3:(6,1,GRAVE,102),5:(7,1,GRAVE,103)})
        s.arrivals = SimpleNamespace(by_row={3:s.seat.stays[3]})
        self.lock = dict(number=1,player=1,zone=12,card=101,state=0,effect=12,now=[1,12,0],targets=[[1,GRAVE,2]])
        ask = ["RunDialog",4,1,3]
        self.facts = dict(ask=ask,hand=[],locked=[],chain=[self.lock],resolving=None,activating=None,
                          happened=[dict(player=1,zone=12,card=101,effect=12,turn=1)],pile_refs=[[3,6]])
        self.cells = [dict(player=1,locate=GRAVE,index=i,card_id=mid,face_up=True)
                      for i,mid in enumerate((102,103,102))]
        self.cells.append(dict(player=1,locate=12,index=0,card_id=101,face_up=True))
        counts = [[0]*18 for _ in range(2)]
        counts[1][12],counts[1][GRAVE],counts[1][HAND] = 1,3,1
        self.board = dict(my_player=0,turn=1,turn_player=1,phase=2,cards=self.cells,counts=counts)
        frame = dict(board=self.board,window="RunDialog",subtype=4)
        s.asked = [dict(ask=ask,end=5,said=[dict(frame=frame,facts=self.facts)])]
        def engine(fn,*args):
            if fn == "DuelGetCardNum":
                return {12:1,GRAVE:3,HAND:1}[args[1]]
            return {"DuelGetTurnNum":1,"DuelWhichTurnNow":1,"DuelGetCurrentPhase":2,
                    "DuelGetHandCardOpen":0,"DuelGetCardFace":1}[fn]
        s.e = engine
        self.types = {101:(0x80002,0,0,0),102:(33,1,1,2),104:(33,1,1,1),105:(33,1,1,4)}
        catalogue = patch.multiple(check,PRINTED=self.types,SERIES={k:{20} for k in self.types},
                                   MONSTER_TRAITS={k:(1,1,self.types[k][3],900,0) for k in (102,104,105)})
        catalogue.start()
        self.addCleanup(catalogue.stop)

    def test_proof_applies_only_during_the_activation_and_target_menu(self):
        s = self.s
        self.assertEqual(check.destroyed_target(s,2,5),{7:104})
        self.assertEqual(check.constraints(s),{7:104})
        self.assertEqual(s.card(7),MONSTER)
        self.assertEqual(s.asked[0]["said"][0]["facts"]["hand"],[])
        self.assertFalse(check.destroyed_target(s,3,5))
        s.public.activating = self.active
        s.cursor = 3
        self.assertEqual(check.constraints(s),{7:104})
        self.assertFalse(check.destroyed_target(s,4,5))
        self.assertFalse(check.destroyed_target(s,3,4))

    def test_another_copy_or_an_earlier_destruction_is_not_the_target(self):
        s = self.s
        with patch.dict(s.arrivals.by_row,{3:s.seat.stays[9]}),patch.dict(self.facts,pile_refs=[[3,4]]):
            self.assertFalse(check.destroyed_target(s,2,5))
        for i,j in ((0,1),(0,2),(0,3),(0,4),(1,4),(2,1),(2,2),(3,1),(3,2),(4,2)):
            with self.subTest(i=i,j=j):
                s.want[i][j] ^= 1
                self.assertFalse(check.destroyed_target(s,2,5))
                s.want[i][j] ^= 1
        s.next = 1
        s.asked.insert(0,dict(end=1))
        self.assertFalse(check.destroyed_target(s,2,5))

    def test_each_intervening_grave_arrival_must_match_the_entire_suffix(self):
        s = self.s
        for offset,uid,mid in ((64,5,103),(-64,5,103),(0,9,103),(0,9,102),(0,5,102)):
            with self.subTest(offset=offset,uid=uid,mid=mid):
                s.want[1][3:] = [16545+offset,mid]
                s.uids[1] = uid
                self.assertFalse(check.destroyed_target(s,2,5))

    def test_only_a_free_unseen_hand_slot_and_a_known_lower_class_are_eligible(self):
        s = self.s
        for entry,changes in ((self.facts,dict(hand=[[0,104]])),(self.facts,dict(pile_refs=[])),
                              (self.lock,dict(targets=[])),(self.cells[-1],dict(face_up=False)),
                              (self.board,dict(turn=3)),(self.prints,{7:104}),(check.SERIES,{102:{35}}),
                              (check.SERIES,{104:{30}}),(self.types,{102:(33,1,1,1)})):
            with patch.dict(entry,changes):
                self.assertFalse(check.destroyed_target(s,2,5),changes)
        base = s.e
        s.e = lambda fn,*args: 1 if fn == "DuelGetHandCardOpen" else base(fn,*args)
        self.assertFalse(check.destroyed_target(s,2,5))
        s.e = base
        s.excluded.add((2,7))
        self.assertFalse(check.destroyed_target(s,2,5))
        s.excluded.clear()
        s.loose = lambda u:False
        self.assertFalse(check.destroyed_target(s,2,5))
