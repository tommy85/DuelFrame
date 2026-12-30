"""A Tribute selector and destination still belong to the hand command."""
import unittest
from collections import Counter
from types import SimpleNamespace as Obj
from unittest.mock import Mock

from duelframe.shadow import engine as d
from duelframe.shadow.base import Lost
from duelframe.shadow.shadow import Shadow


def point(at,prompt,call):
    return Obj(cursor=at,waiting=prompt,n=1,ways=[[call]],next=0)


class PendingSummon(unittest.TestCase):
    def scenario(self,setting=False):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 1,0,0,3
        s.public = Obj(chain=[],resolving=None,activating=None,said=dict(text=18,mix=[]))
        s.want = [["PhaseChange",0,2,0,0],["CardMove",8<<16,16384,16416,43],
                  ["CardMove",8<<16,16390,16480,44],
                  ["CardMove",(5 if setting else 2)<<16,218,32772 if setting else 16388,0 if setting else 55]]
        s.asked = [dict(end=4)]
        s.e = Mock()
        s.waiting = s.e.waiting = ("WaitInput",7,18,-1,0)
        s.e.side_effect = lambda fn,p,z,*args:d.TARGET if fn=="DuelComGetCommandMask" else 4 if z==13 else 0
        s.e.slots.return_value = [(0,i,0) for i in range(5)]
        s.uid = lambda p,z,i:18 if (p,z,i)==(0,13,3) else 0
        s.card = lambda u:55
        s.whose,s.stats,s.room,s.seat = lambda n:18,Counter(),True,Obj()
        s.announced_option = lambda calls:0
        s.stack = [
            point(1,("RunDialog",4,1,0,1),("DuelDlgSetResult",0)),
            point(1,("WaitInput",2,0,2,0),("DuelComDoCommand",0,13,3,6 if setting else 4)),
            point(1,("RunDialog",3,1,0,0),("DuelDlgSetResult",1)),
            point(1,("WaitInput",8,31,2,0),("DuelComDoCommand",0,0,0,12)),
            point(1,("WaitInput",8,31,2,0),("DuelComDoCommand",0,3,0,12)),
            point(3,s.waiting,("DuelComDoCommand",0,2,0,12))]
        return s

    def test_rebind_restarts_at_the_command_before_the_dialog_and_both_releases(self):
        for setting in (True,False):
            s = self.scenario(setting)
            for at in (1,2,3):
                self.assertEqual(s.entry_before(at),1)
            self.assertEqual(s.ways(),[[("DuelComDoCommand",0,2,0,12)]])
            s.e.slots.return_value = [(0,0,0)]
            self.assertEqual(s.ways(),[])

    def test_special_summon_can_use_the_other_field_without_changing_the_hand_owner(self):
        s = self.scenario()
        s.want[1:3] = [["CardMove",8<<16,16385,16417,43],["CardMove",8<<16,16391,16481,44]]
        s.stack[3].ways = [[("DuelComDoCommand",1,0,0,12)]]
        s.stack[4].ways = [[("DuelComDoCommand",1,3,0,12)]]
        s.want[3] = ["CardMove",3<<16,218,16391,55]
        s.stack[1].ways = [[("DuelComDoCommand",0,13,3,2)]]
        s.stack[5].ways = [[("DuelComDoCommand",1,3,0,12)]]
        s.e.slots.return_value = [(0,3,0),(1,3,0)]
        self.assertEqual(s.entry_before(1),1)
        self.assertEqual(s.entry_before(3),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,3,0,12)]])
        with self.assertRaisesRegex(Lost,"pending hand command"):
            s.run([("DuelComDoCommand",0,3,0,12)])
        s.stack[3].ways = [[("DuelComDoCommand",0,0,0,12)]]
        self.assertEqual(s.entry_before(1),4)
        s.stack[3].ways = [[("DuelComDoCommand",1,0,0,12)]]
        for flags,old in ((3<<16,219),(2<<16,218),(5<<16,218)):
            s.want[3][1:3] = [flags,old]
            self.assertEqual(s.entry_before(1),4)
            self.assertIs(s.tribute_placement(),False)
            self.assertEqual(s.ways(),[])
            with self.assertRaisesRegex(Lost,"pending hand command"):
                s.run([("DuelComDoCommand",1,3,0,12)])
            s.e.respond.assert_not_called()

    def test_normal_summon_to_the_other_field_is_proved_by_the_same_summon(self):
        s = self.scenario()
        s.want[1:4] = [["CardMove",8<<16,16385,16417,43],
                      ["CardMove",8<<16,16391,16481,44],
                      ["CardMove",8<<16,16393,16545,45],
                      ["CardMove",2<<16,218,16391,55],
                      ["RunSummon",16391,0,0,55],["CutinSuccess",0,0,16,55]]
        s.stack[3:] = [point(1,("WaitInput",8,31,2,0),("DuelComDoCommand",1,z,0,12))
                      for z in (0,3,4)]
        s.stack.append(point(4,s.waiting,("DuelComDoCommand",1,3,0,12)))
        s.cursor,s.asked[0]["end"] = 4,7
        s.e.slots.return_value = [(0,3,0),(1,3,0)]
        self.assertEqual(s.entry_before(1),1)
        self.assertEqual(s.entry_before(4),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,3,0,12)]])
        for i,k in ((5,1),(5,4),(6,1),(6,3),(6,4)):
            s.want[i][k] ^= 1
            self.assertEqual(s.entry_before(1),5)
            self.assertEqual(s.ways(),[])
            s.want[i][k] ^= 1
        s.asked[0]["end"] = 6
        self.assertEqual(s.ways(),[])
        with self.assertRaisesRegex(Lost,"pending hand command"):
            s.run([("DuelComDoCommand",1,3,0,12)])
        s.e.respond.assert_not_called()

    def test_do_not_cross_a_different_player_command_or_payment(self):
        for wrong in (("DuelComDoCommand",1,13,3,4),("DuelComDoCommand",0,13,3,6),
                      ("DuelComDoCommand",0,13,2,4),("DuelComDoCommand",0,15,3,4)):
            s = self.scenario()
            s.stack[1].ways = [[wrong]]
            self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.stack[2].waiting = ("RunDialog",3,1,0,1)
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.want[2][1] = 0
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.stack[4].ways = [[("DuelComDoCommand",0,5,0,12)]]
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.stack[2].next = 1
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.asked[0]["end"] = 3
        self.assertEqual(s.entry_before(1),4)

    def test_cached_destination_loses_its_target_mask(self):
        s = self.scenario()
        calls, = s.ways()
        s.e.side_effect = lambda *args:0
        with self.assertRaisesRegex(Lost,"pending hand command"):
            s.run(calls)
        s.e.respond.assert_not_called()
        s.e.step.assert_not_called()

    def test_cached_placement_cannot_bind_a_different_copy_with_the_same_name(self):
        for setting in (True,False):
            s = self.scenario(setting)
            s.uid = lambda *args:20
            self.assertEqual(s.ways(),[])
            with self.assertRaisesRegex(Lost,"pending hand command"):
                s.run([("DuelComDoCommand",0,2,0,12)])
            s.e.respond.assert_not_called()
            s.e.step.assert_not_called()

    def test_cached_destination_must_still_match_the_current_interval(self):
        s = self.scenario()
        with self.assertRaisesRegex(Lost,"pending hand command"):
            s.run([("DuelComDoCommand",0,0,0,12)])
        s.e.respond.assert_not_called()
        s.asked[0]["end"] = 3
        self.assertIs(s.tribute_placement(),False)
        self.assertEqual(s.ways(),[])
        s.asked[0]["end"] = 4
        s.public.resolving = 1
        self.assertIsNone(s.tribute_placement())
