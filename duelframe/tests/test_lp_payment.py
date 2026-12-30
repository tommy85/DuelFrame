"""The public LP debit can answer a numeric prompt once."""
from collections import Counter
from contextlib import contextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import engine, payments
from duelframe.shadow.shadow import Shadow


class NumericLP(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = 1,0,0,1
        s.waiting = ("RunDialog",13,301,0x1411012f,1)
        s.want = [["CardHappen",16403,75,0,75],["LifeDamage",1,-700,513,0],
                  ["LifeDamage",1,-700,512,0],["CardLockon",0,2,0,0],["ChainSet",257,9,1,75]]
        ask = ["RunDialog",4,1,3]
        self.board = dict(my_player=0,lp=[4000,7300])
        self.facts = dict(log_at=0,log=s.want,ask=ask)
        s.asked = [dict(end=5,ask=ask,said=[dict(facts=self.facts,frame=dict(board=self.board))])]
        s.public = SimpleNamespace(activating=dict(player=1,zone=9,card=75,uid=11,effect=0),resolving=None)
        s.uids = [11]
        s.uid = lambda p,z,i:11 if (p,z,i)==(1,9,0) else 13
        s.whose = lambda n:0
        s.card = lambda uid:75
        s.stats,s.room = Counter(),True
        self.lp = [4000,8000]
        s.e = Mock(waiting=s.waiting,side_effect=lambda op,p,*a:self.lp[p] if op=="DuelGetLP" else 1)
        self.cost = -700
        self.changes = []
        self.intervening = []
        self.tried = []
        for key,fn in (("aside",self.aside),("after",self.apply)):
            handle = patch.object(engine,key,side_effect=fn)
            handle.start()
            self.addCleanup(handle.stop)

    @contextmanager
    def aside(self,e):
        old = self.lp.copy()
        try:
            yield
        finally:
            self.lp[:] = old

    def apply(self,e,calls,seen):
        self.tried.append(calls)
        self.lp[1] += self.cost
        seen.extend([("LifeDamage",1,self.cost,513),*self.intervening,("CutinDamage",1,self.cost,2),
                     ("LifeDamage",1,self.cost,512),*self.changes])

    def test_only_the_derived_amount_is_checked_and_the_snapshot_is_restored(self):
        self.assertEqual(self.s.ways(),[[("DuelDlgSetResult",7)]])
        self.assertEqual(self.tried,[[("DuelDlgSetResult",7)]])
        self.assertEqual(self.lp,[4000,8000])

    def test_different_source_stale_menu_or_incomplete_debit_is_not_evidence(self):
        s = self.s
        for obj,k,bad in ((s.want[0],1,16401),(s.want[1],1,0),(s.want[2],3,256),
                          (s.want[1],2,-700.0),(s.want[2],2,-700.0),
                          (s.want[1],2,-500),(s.asked[0],"end",2),(s.uids,0,13),
                          (s.public.activating,"uid",13),(self.board,"my_player",1),
                          (self.facts,"log_at",1),(self.lp,1,700),(self.facts,"ask",["RunDialog",4,1,0]),
                          (self.board,"lp",[4000,8000]),(self.board,"lp",[3000,7300])):
            original,obj[k] = obj[k],bad
            self.assertIsNone(payments.lp_units(s))
            obj[k] = original
        for spec in (0x0611012f,0x1422012f,0x14110130):
            s.e.waiting = s.waiting = ("RunDialog",13,301,spec,1)
            self.assertIsNone(payments.lp_units(s))
        self.assertEqual(self.tried,[])

    def test_no_broadening_or_pruning_with_a_conflicting_payment(self):
        self.board["lp"] = [4000,8000]
        self.assertCountEqual(self.s.ways(),[[("DuelDlgSetResult",i)] for i in range(1,21)])
        self.assertEqual(self.tried,[])

    def test_modified_cost_or_unrelated_lp_change_rejects_the_numeric_answer(self):
        self.cost = -350
        self.assertIsNone(payments.lp_units(self.s))
        self.cost = -700
        self.changes.append(("LifeSet",0,3000,0))
        self.assertIsNone(payments.lp_units(self.s))
        self.assertEqual(self.lp,[4000,8000])

    def test_early_or_intervening_events_cannot_stand_for_a_direct_payment(self):
        for name in ("CardHappen","ChainSet","CardMove"):
            self.intervening = [(name,1,9,1)]
            self.assertIsNone(payments.lp_units(self.s))
        self.intervening = [("CardUpdate",0,0,0)]
        self.assertEqual(payments.lp_units(self.s),7)
        self.s.want.insert(3,["LifeDamage",0,-100,513,0])
        self.s.asked[0]["end"] += 1
        self.assertIsNone(payments.lp_units(self.s))
