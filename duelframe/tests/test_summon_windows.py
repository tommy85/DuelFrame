"""Do not use a later summon or attack to answer the preceding window."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from duelframe.shadow import piles
from duelframe.shadow.shadow import Shadow
from duelframe.shadow.base import EXTRA,HAND


def spot(z,i,face=0):
    return 1 | z<<1 | i<<6 | face<<14


class Windows(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,4,1
        s.stats,s.stack = Counter(),[]
        s.public = SimpleNamespace(chain=[],resolving=None,activating=None,said=dict(text=26,mix=[]))
        s.waiting = ("RunList",1,107,0,1)
        s.e = Mock(waiting=s.waiting,side_effect=lambda fn,*a:{"DuelGetCurrentPhase":3,"DuelGetCardNum":0}.get(fn,1))
        s.uid = lambda p,z,i:13 if z in (2,4) else 0
        self.extra,self.hand = [11,13,15],[17,19]
        s.pile = lambda p,z:{HAND:self.hand,EXTRA:self.extra}[z]
        self.names = {11:93,13:91,15:92,17:92,19:94}
        s.card,s.first = self.names.get,lambda mid:mid
        s.seat = SimpleNamespace(stays={13:(2,1,EXTRA,91),15:(3,1,EXTRA,92)})
        s.arrivals = SimpleNamespace(by_row={4:s.seat.stays[13],6:s.seat.stays[15]})
        s.whose = lambda n:{4:13,6:15,8:17,14:19}.get(n,0)
        s.want = [["Idle",0,0,0,0] for _ in range(4)]
        for z,i,m,dest in ((EXTRA,1,91,0),(EXTRA,1,92,2),(HAND,0,92,4)):
            pos = spot(dest,0,3)
            s.want.extend([["CardMove",3<<16,spot(z,i,int(z==EXTRA)),pos,m],["RunSpSummon",pos,0,0,m]])
        s.want.extend([["CutinSuccess",1,0,68,mid] for mid in (91,92,92)])
        s.want.extend([["CardHappen",37,97,0,0],["CardMove",3<<16,spot(HAND,0),spot(3,0,3),94],
                       ["RunSpSummon",spot(3,0,3),0,0,94],["CutinSuccess",1,0,68,94]])
        s.asked = [dict(end=4),dict(end=len(s.want))]
        self.menu = [[92,15,EXTRA,0],[91,13,EXTRA,0],[93,11,EXTRA,0]]
        s.e.list.return_value = dict(min=0,max=2,multi=1,items=self.menu)

    def test_bind_each_half_once_even_with_the_same_name_in_both(self):
        s = self.s
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",2),("DuelListSetCardExData",1,1),
                                    ("DuelListSetCardExData",0,2),("DuelListSetIndex",2)]])
        self.menu[:] = [[94,19,HAND,0],[92,17,HAND,0]]
        s.public.said = dict(text=151,mix=[])
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1),("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]])
        self.assertEqual(self.hand,[17,19])
        self.assertEqual(self.extra,[11,13,15])
        self.assertEqual(s.stats["pendulum candidates bound by summon group"],2)

    def test_inconsistent_receipts_do_not_select_a_namesake(self):
        s = self.s
        for i,j in ((4,2),(5,4),(6,2),(6,3),(8,2),(9,3),(10,1),(11,4)):
            s.want[i][j] ^= 1
            self.assertEqual(s.ways(),[],(i,j))
            s.want[i][j] ^= 1
        with patch.dict(s.arrivals.by_row,{6:s.seat.stays[13]}):
            self.assertEqual(s.ways(),[])
        s.arrivals.by_row.pop(6)
        self.assertEqual(s.ways(),[])
        s.arrivals.by_row.clear()
        self.assertIsNone(piles.pendulum_selection(s,self.menu,0,2))

    def test_the_success_group_must_have_been_received_in_this_window(self):
        s = self.s
        for end in range(5,13):
            s.asked[1]["end"] = end
            self.assertEqual(s.ways(),[],end)
        s.asked[1]["end"] = 13
        s.want[5][0] = "RunSummon"
        self.assertEqual(s.ways(),[])
        s.want[5][0] = "RunSpSummon"
        s.e.waiting = ("RunList",1,108,0,1)
        self.assertEqual(s.ways(),[])
        s.e.waiting = s.waiting
        with patch.object(s,"want",s.want[:4]+[["CardHappen",spot(EXTRA,1,1),91,11<<16,91]]+s.want[5:]):
            self.assertIsNone(piles.pendulum_selection(s,self.menu,0,2))
        self.assertEqual(piles.pendulum_selection(s,self.menu,0,2),[1,0])
        self.assertIs(piles.pendulum_selection(s,self.menu,0,1),False)
        read = s.e.side_effect
        with patch.object(s.e,"side_effect",lambda fn,*a:1 if fn=="DuelGetCardNum" and a[1]==0 else read(fn,*a)):
            self.assertEqual(s.ways(),[])
        self.menu[2][2] = 16
        self.assertEqual(s.ways(),[])
        self.menu[2][2] = EXTRA
        s.want[10][3] = 4
        self.assertEqual(s.ways(),[])

    def test_a_later_attack_cannot_open_an_earlier_optional_trigger(self):
        s = self.s
        s.waiting = s.e.waiting = ("RunList",1,39,0,1)
        s.public.said = dict(text=403,mix=[])
        s.e.list.return_value = dict(min=1,max=1,multi=0,items=[[91,13,EXTRA,10<<16|91,144,0]])
        s.want[4:] = [["BattleAttack",513,0,-1,0],["BattleAttack",513,0,4,0],
                      ["BattleRun",0,0,3,0],["CardHappen",spot(EXTRA,1,1),91,11<<16,91]]
        s.asked[1]["end"] = 6
        s.arrivals.by_row = {7:s.seat.stays[13]}
        with patch.object(piles,"extra_trigger",side_effect=AssertionError):
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
            s.asked[1]["end"] = 5
            self.assertEqual(s.ways(),[])
            s.asked[1]["end"] = 6
            s.waiting = s.e.waiting = ("RunList",1,6,0,1)
            self.assertEqual(s.ways(),[])
            s.waiting = ("RunList",1,39,0,1)
            self.assertEqual(s.ways(),[])
            s.e.waiting = s.waiting
            read = s.e.side_effect
            with patch.object(s.e,"side_effect",lambda fn,*a:0 if fn=="DuelWhichTurnNow" else read(fn,*a)):
                self.assertEqual(s.ways(),[])
                s.want[4][1] = s.want[5][1] = 512
                self.assertEqual(s.ways(),[])
                s.want[4][2] = s.want[5][2] = 1
                self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
                s.want[5][3] = 5
                self.assertEqual(s.ways(),[])
        self.assertEqual(s.stats["optional trigger closed by attack"],2)
        s.cursor = 7
        s.asked[1]["end"] = 8
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1),("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]])
