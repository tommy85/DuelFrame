"""A public pair of LP events precedes the normal summon command interface."""
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock, patch

from duelframe.shadow.base import HAND
from duelframe.shadow.shadow import Shadow


class PaidSummon(TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,1,0
        s.waiting = ("WaitInput",2,0,2,1)
        s.e = Mock(waiting=s.waiting,return_value=7500)
        s.public = Obj(chain=[],activating=None,resolving=None,locked=[])
        s.uid = lambda p,z,i: 71 if z==HAND and i==3 else 0
        s.want = [None,["LifeDamage",1,-3750,1281,0],["LifeDamage",1,-3750,1280,0],
                  ["CardMove",3<<16,219,16385,77],["RunSpSummon",16385,0,0,77],["CutinSuccess",1,0,5,77]]
        s.asked = [dict(end=6)]

    def test_exact_slot_precedes_payment_without_a_phase_transition(self):
        s = self.s
        self.assertEqual(s.deed(True),((1,HAND,3),(2,),77,2))
        s.want[1][2] = s.want[2][2] = -3000
        s.want[5][3] = 0x4005
        self.assertEqual(s.deed(True),((1,HAND,3),(2,),77,2))
        self.assertIsNone(s.deed(False))

    def test_no_later_interval_or_unrelated_event(self):
        s = self.s
        for end in (1,2,3,4,5,7):
            with patch.dict(s.asked[0],end=end):
                self.assertIsNone(s.deed(True))
        for k,i,v in ((1,3,513),(2,2,-3700),(2,1,0),(3,2,27),(3,2,218),(3,3,31),
                      (4,1,16387),(4,4,88),(5,1,0),(5,3,132),(5,3,0x8005),(5,4,88)):
            row = s.want[k]
            old,row[i] = row[i],v
            self.assertIsNone(s.deed(True))
            row[i] = old
        with patch.dict(vars(s.public),chain=[{}]):
            self.assertIsNone(s.deed(True))
        s.e.return_value = 3750
        self.assertIsNone(s.deed(True))

    def test_never_redirect_the_original_slot_to_a_scale(self):
        s = self.s
        s.asked[0]["ask"] = ["RunDialog",4,1,3]
        s.stack = [Obj(why="idle",cursor=0)]
        s.previous_commands,s.owed = lambda *args:[],lambda:[]
        for code,mask in ((77,0),(88,4),(77,4)):
            s.card = lambda u:code
            def read(api,*args):
                if api == "DuelComGetCommandMask":
                    return mask if args[1] == HAND else 4
                return 7500 if api == "DuelGetLP" else 1<<5
            s.e.side_effect = read
            if code == 77 and mask:
                self.assertEqual(s.ways(),[[("DuelComDoCommand",1,HAND,3,2)]])
            else:
                self.assertEqual(s.ways(),[])
                self.assertEqual(s.missing,((1,HAND,3),(2,),77,2))
