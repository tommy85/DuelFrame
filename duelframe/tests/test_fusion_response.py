"""Public evidence for a copied grave effect above an existing link."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.base import EXTRA, GRAVE, LARGE
from duelframe.shadow.shadow import Shadow


class FusionResponse(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 0,1,0,7
        s.battle_steps,s.excluded = {},{}
        s.loose,s.way = lambda u:u == 11, lambda u:0
        s.card = {2:41,3:51,5:61,7:71,9:72,11:LARGE}.get
        s.uid = lambda p,z,i: {(0,9,0):2,(1,1,0):3,(1,4,0):5}.get((p,z,i),0)
        s.pile = lambda p,z: {GRAVE:[7,9],EXTRA:[11]}[z]
        s.seat = SimpleNamespace(stays={7:(3,1,GRAVE,71),9:(4,1,GRAVE,72)},pile_entry={7:3,9:4})
        s.arrivals = SimpleNamespace(by_row={10:s.seat.stays[7]},movement={3:3,4:4})
        self.lower = dict(player=0,zone=9,number=1,card=41,effect=11,state=0)
        self.active = dict(player=1,zone=1,card=51,effect=13)
        self.previous = dict(self.lower,uid=2,targets=[dict(slot=(1,4,0),uid=5)])
        s.public = SimpleNamespace(activating=None,resolving=None,locked=[],chain=[self.previous],
                                   shown={EXTRA:[{},{}]})
        self.cells = [dict(player=p,locate=z,index=i,face_up=True,card_id=mid) for p,z,i,mid in
                      ((0,9,0,41),(1,1,0,51),(1,4,0,61),(1,GRAVE,0,72),(1,GRAVE,1,71))]
        counts = [[0]*18 for _ in range(2)]
        for cell in self.cells:
            counts[cell["player"]][cell["locate"]] += 1
        counts[1][EXTRA] = 1
        self.board = dict(my_player=0,counts=counts,cards=self.cells,turn=2,turn_player=0,phase=2,lp=[8000,7100])
        def engine(fn,*args):
            if fn == "DuelGetCardNum":
                return counts[args[0]][args[1]]
            if fn == "DuelGetCardFace":
                return int(args[1] != EXTRA)
            if fn == "DuelGetLP":
                return 7100 if args[0] == 1 and s.cursor >= 10 else 8000
            return {"DuelGetTurnNum":2,"DuelGetCurrentPhase":2,"DuelWhichTurnNow":0}[fn]
        s.e = Mock(side_effect=engine)
        face = 1 | 2 | 1 << 14
        s.want = [["ChainStep",257,9,0,71],["CardMove",0,27,35,70],
                  ["CardMove",3<<16,29,face,51],["RunSpSummon",face,0,0,51],
                  ["CutinSuccess",1,0,2053,51],["ChainEnd",257,9,1,71],
                  ["ChainSet",0,9,1,41],["CardHappen",face,51,13<<16,51],
                  ["LifeDamage",1,-900,513,0],["LifeDamage",1,-900,512,0],
                  ["CardLockon",1,GRAVE | 1<<8,0,0],["ChainSet",257,1,2,51]]
        s.uids = [0]*6+[2,3,0,0,7,3]
        lower = dict(self.lower,now=[0,9,0],targets=[[1,4,0]])
        reply = dict(self.active,now=[1,1,0],number=2,state=0,targets=[[1,GRAVE,1]])
        ask = ["RunDialog",4,1,3]
        self.facts = dict(ask=ask,chain=[lower,reply],activating=None,locked=[],resolving=None,extra=[],
                          happened=[dict(self.active,turn=2)],pile_refs=[[10,3]],
                          pile_names=[[1,GRAVE,0,72,72],[1,GRAVE,1,71,71]])
        packet = dict(facts=self.facts,frame=dict(board=self.board,window="RunDialog",subtype=4))
        s.asked = [dict(end=12,ask=ask,said=[packet])]
        printed = patch.dict(checks.CARD_TYPES,{71:2,72:2})
        printed.start()
        self.addCleanup(printed.stop)
        fusion = patch.dict(checks.PRINTED,{51:(0x61,1,1,8)})
        fusion.start()
        self.addCleanup(fusion.stop)

    def test_same_public_fusion_class_during_both_debits_and_the_lock(self):
        s = self.s
        for step in range(7,11):
            s.cursor = step
            if step > 7:
                s.public.activating = dict(self.active,uid=3)
            self.assertEqual(checks.constraints(s),{11:51})
            self.assertEqual(s.card(11),LARGE)
        s.cursor = 11
        self.assertIsNone(checks.prior_fusion(s,11,12))

    def test_the_earlier_spell_resolution_and_current_response_are_both_required(self):
        s = self.s
        for i,k in ((0,4),(2,2),(3,4),(4,3),(5,4),(6,2),(7,2),(8,2),(9,2),(10,2),(11,3)):
            with self.subTest(i=i,k=k):
                old = s.want[i][k]
                s.want[i][k] = old ^ (2048 if (i,k)==(4,3) else 1)
                self.assertIsNone(checks.prior_fusion(s,7,12))
                s.want[i][k] = old
        s.public.shown[EXTRA][1][11] = 1
        self.assertFalse(checks.constraints(s))

    def test_never_bind_a_missing_copy_a_stale_target_or_a_changed_chain(self):
        s = self.s
        for entry,changes in ((self.previous,dict(uid=4)), (self.previous["targets"][0],dict(uid=7)),
                              (self.facts["chain"][0],dict(state=1)), (self.facts["chain"][1],dict(number=1)),
                              (self.facts["chain"][0],dict(targets=[])), (self.facts["chain"][1],dict(targets=[])),
                              (self.facts,dict(pile_refs=[])), (self.facts,dict(locked=[[1,4,0]])),
                              (self.board,dict(lp=[8000,8000])), (self.board,dict(turn=3)),
                              (self.cells[0],dict(face_up=False)), (self.cells[2],dict(card_id=73)),
                              (s.arrivals.by_row,{10:s.seat.stays[9]})):
            with patch.dict(entry,changes):
                self.assertIsNone(checks.prior_fusion(s,7,12),changes)
        s.next = 1
        s.asked.insert(0,dict(end=7))
        self.assertIsNone(checks.prior_fusion(s,7,12))

    def test_a_summon_animation_does_not_prove_the_product_is_a_fusion(self):
        s = self.s
        with patch.dict(checks.PRINTED,{51:(0x4000021,1,1,0)}):
            self.assertFalse(checks.constraints(s))
        for bit in (64,1<<14):
            for row,k in ((2,3),(3,1)):
                s.want[row][k] ^= bit
            self.assertFalse(checks.constraints(s))
            for row,k in ((2,3),(3,1)):
                s.want[row][k] ^= bit
        s.want[2][2] |= 64
        self.assertFalse(checks.constraints(s))

    def test_never_fill_an_observed_or_missing_extra_slot(self):
        s = self.s
        for extra in ([[1,0,88]],[[1,1,88]],None,[[1,False,88]]):
            with patch.dict(self.facts,extra=extra):
                self.assertFalse(checks.constraints(s))
        self.board["counts"][1][EXTRA] = 0
        self.assertFalse(checks.constraints(s))
        self.board["counts"][1][EXTRA] = 1
        base = s.e.side_effect
        s.e.side_effect = lambda fn,*args: 1 if fn == "DuelGetCardFace" and args == (1,EXTRA,0) else base(fn,*args)
        self.assertFalse(checks.constraints(s))

    def test_changed_name_must_still_have_the_printed_copys_serial(self):
        self.facts["pile_names"][0] = [1,GRAVE,0,72,83,4]
        self.assertEqual(checks.constraints(self.s),{11:51})
        with patch.dict(self.s.arrivals.movement,{4:5}):
            self.assertFalse(checks.constraints(self.s))
        self.facts["pile_names"][0][-1] = 3
        self.assertFalse(checks.constraints(self.s))
