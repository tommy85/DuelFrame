"""A public Tribute followed by a summon onto the other side."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from duelframe.shadow.base import GRAVE,HAND
from duelframe.shadow.shadow import Shadow


class OpposingTribute(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him = 0,1
        s.cursor,s.next = 0,0
        s.asked = [dict(end=4)]
        s.public = SimpleNamespace(activating=None,resolving=None,chain=[])
        s.stack = [SimpleNamespace(next=0,cursor=0,n=1,waiting=("WaitInput",2,0,2,1),
                                   ways=[[("DuelComDoCommand",1,HAND,1,2)]])]
        s.pile = lambda p,z:[] if z==GRAVE else [11,13]
        s.uid = lambda p,z,i:{(1,HAND,1):13,(0,3,0):20}.get((p,z,i),0)
        s.card = lambda uid:{13:71,20:80}.get(uid,0)
        s.e = lambda fn,*args:{"DuelWhichTurnNow":1,"DuelGetCurrentPhase":2,
                               "DuelGetCardFace":1,"DuelGetCardNum":0}[fn]
        s.want = [["CardMove",8<<16,16390,16416,80],["CardMove",3<<16,91,16388,71],
                  ["RunSpSummon",16388,0,1,71],["CutinSuccess",1,0,0x4015,71]]
        self.question = [[1,337],[8,1]]

    def test_require_the_full_payment_and_the_same_command(self):
        s = self.s
        self.assertTrue(s.opposing_tribute(self.question))
        for i,j in ((0,1),(0,2),(0,3),(0,4),(1,1),(1,2),(1,3),(1,4),(2,1),(2,3),(3,1),(3,4)):
            s.want[i][j] ^= 1
            self.assertFalse(s.opposing_tribute(self.question))
            s.want[i][j] ^= 1
        s.asked[0]["end"] = 3
        self.assertFalse(s.opposing_tribute(self.question))
        s.asked[0]["end"] = 4
        s.stack[0].ways[0] = [("DuelComDoCommand",1,HAND,0,2)]
        self.assertFalse(s.opposing_tribute(self.question))

    def test_no_effect_or_unrelated_question_supplies_the_answer(self):
        for question in ([],[[1,337]],[[1,337],[8,2]],[[1,337],[4,1]],[[1,338],[8,1]]):
            self.assertFalse(self.s.opposing_tribute(question))
        self.s.public.chain = [dict(number=1)]
        self.assertFalse(self.s.opposing_tribute(self.question))

    def test_observed_tribute_produces_only_one_response(self):
        s = self.s
        s.waiting = ("RunDialog",3,1,0,1)
        s.room,s.stats,s.whose = True,Counter(),lambda n:0
        s.e = Mock(side_effect=s.e)
        s.e.dialog.return_value = dict(mix=self.question)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.stack[0].next = 1
        self.assertFalse(s.opposing_tribute(self.question))
        s.stack[0].next = 0
        s.want[3][3] = 0x805
        self.assertFalse(s.opposing_tribute(self.question))
        s.want[3][3] = 0x4015
        with patch("duelframe.shadow.rules.EXTRA_MONSTERS",frozenset({71})):
            self.assertFalse(s.opposing_tribute(self.question))
        for hand,grave in (([13,13],[]),([11,13],[13]),([11,13],[20])):
            s.pile = lambda p,z:grave if z==GRAVE else hand
            self.assertFalse(s.opposing_tribute(self.question))
