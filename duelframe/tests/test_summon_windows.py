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

    def test_the_attempt_can_be_answered_before_any_summon_succeeds(self):
        s = self.s
        counts = [[0]*18 for _ in range(2)]
        counts[1][HAND],counts[1][EXTRA],counts[1][0] = 2,2,1
        board = dict(my_player=0,turn_player=1,turn=3,phase=2,counts=counts,
                     cards=[dict(player=1,locate=0,index=0,card_id=91,face_up=True)])
        frame = dict(board=board,window="RunDialog",subtype=4)
        ask = ["RunDialog",4,1,3]
        facts = dict(asking=dict(text=1,mix=[[1,174],[2,0],[1,269]]),
                     ask=ask,locked=[],chain=[],activating=None,resolving=None)
        s.asked[1] = dict(end=6,said=[dict(frame=frame,facts=facts)],ask=ask)
        original = s.whose
        def observed(n):
            self.assertLess(n,s.asked[s.next]["end"])
            return original(n)
        s.whose = observed
        def read(fn,*args):
            if fn=="DuelGetCardNum":
                return {HAND:2,EXTRA:3}.get(args[1],0)
            return {"DuelWhichTurnNow":1,"DuelGetCurrentPhase":2,"DuelGetTurnNum":3}.get(fn,1)
        s.e.side_effect = read
        only = [[("DuelDlgSetResult",1),("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]]
        for next_row in (["CardFlipTurn",16403,1,0,41],["CutinSuccess",1,0,68,91]):
            s.want[6] = next_row
            self.assertEqual(s.ways(),only)
        for table,change in ((board,dict(turn=2)),(board,dict(my_player=1)),
                             (facts["asking"],dict(mix=[[1,183],[2,0],[1,269]])),
                             (facts,dict(chain=[{}])),(board["cards"][0],dict(face_up=False)),
                             (board["cards"][0],dict(card_id=92)),(frame,dict(subtype=6))):
            with patch.dict(table,change):
                self.assertEqual(s.ways(),[],change)
        counts[1][EXTRA] += 1
        self.assertEqual(s.ways(),[])
        counts[1][EXTRA] -= 1
        with patch.dict(facts,extra=[[1,1,92]],hand=[[1,94]]):
            self.assertEqual(s.ways(),only)
        with patch.dict(facts,extra=[[1,1,91]]):
            self.assertEqual(s.ways(),[])
        with patch.dict(facts,hand=[[2,94]]):
            self.assertEqual(s.ways(),[])
        s.want[5][4] = 99
        self.assertEqual(s.ways(),[])

    def test_open_hand_receipt_uses_the_original_index_after_an_earlier_exit(self):
        s = self.s
        s.real = self.names.get
        s.want[10:10] = [["CardMove",3<<16,spot(HAND,0,1),spot(1,0,3),94],
                         ["RunSpSummon",spot(1,0,3),0,0,94]]
        s.want.insert(15,["CutinSuccess",1,0,68,94])
        s.whose = lambda n:{8:17,10:19}.get(n,0)
        s.asked[1]["end"] = len(s.want)
        self.menu[:] = [[94,19,HAND,0],[92,17,HAND,0]]
        native = s.e.side_effect
        def read(fn,*a):
            if fn=="DuelGetHandCardOpen" or fn=="DuelGetCardFace" and a[1]==HAND:
                return int(a[-1]==1)
            return native(fn,*a)
        s.e.side_effect = read
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",2),("DuelListSetCardExData",1,1),
                                    ("DuelListSetCardExData",0,2),("DuelListSetIndex",2)]])
        s.e.side_effect = lambda fn,*a:0 if fn=="DuelGetHandCardOpen" else read(fn,*a)
        self.assertEqual(s.ways(),[])
        s.e.side_effect = lambda fn,*a:0 if fn=="DuelGetCardFace" and a[1]==HAND else read(fn,*a)
        self.assertEqual(s.ways(),[])
        s.e.side_effect = read
        s.real = lambda uid:0
        self.assertEqual(s.ways(),[])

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

    def trigger(self):
        s = self.s
        s.waiting = s.e.waiting = ("RunList",1,39,0,1)
        s.public.said = dict(text=403,mix=[])
        s.e.list.return_value = dict(min=1,max=1,multi=0,items=[[91,13,EXTRA,10<<16|91,144,0]])
        s.want[4:] = [["BattleAttack",512,1,-1,0],["BattleAttack",512,1,4,0],
                      ["BattleRun",0,0,3,0],["CardHappen",spot(EXTRA,1,1),91,11<<16,91]]
        s.arrivals.by_row = {7:s.seat.stays[13]}
        s.e.side_effect = lambda fn,*a:{"DuelGetCurrentPhase":3,"DuelWhichTurnNow":0}.get(fn,1)
        return s

    def test_an_earlier_priority_window_does_not_read_the_following_attack(self):
        s = self.trigger()
        def none_after_window(n):
            self.fail("a later card is outside the current observation")
        s.whose = none_after_window
        for ask in (["WaitInput",3,0,2],["RunDialog",4,1,1]):
            board = dict(my_player=0,turn_player=0,turn=1,phase=3)
            frame = dict(window=ask[0],subtype=ask[1],board=board)
            facts = dict(ask=ask,asking=dict(text=1) if ask[0]=="RunDialog" else None,
                         chain=[],locked=[],activating=None,resolving=None)
            s.asked[1] = dict(end=4,ask=ask,said=[dict(frame=frame,facts=facts)])
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
            for table,change in ((s.asked[1],dict(ask=ask[:2])),(s.asked[1],dict(said=[])),
                                 (board,dict(phase=2)),(board,dict(my_player=1)),
                                 (frame,dict(window="RunList")),(facts,dict(ask=[]))):
                with patch.dict(table,change):
                    self.assertEqual(s.ways(),[],change)
        prior = dict(player=1,zone=4,card=12,effect=11,number=1,state=0,targets=[])
        s.public.chain = [dict(prior,uid=9)]
        self.assertEqual(s.ways(),[])
        facts["chain"] = [dict(prior,now=[1,4,0])]
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
        with patch.dict(facts["chain"][0],effect=12):
            self.assertEqual(s.ways(),[])
        s.waiting = s.e.waiting = ("RunList",1,6,0,1)
        self.assertEqual(s.ways(),[])

    def test_placement_during_resolution_is_not_an_extra_trigger(self):
        s = self.trigger()
        s.want[:4] = [["ChainRun",0,10,1,92],["ChainStep",0,10,0,92],
                      ["CardMove",0,30,16402,91],["CardHappen",16402,91,0,91],
                      ["DeckShuffle",0,0,0,0],["ChainEnd",0,10,1,92]]
        s.uids = [15,0,13,13,0,15]
        s.cursor = 6
        previous = ["WaitInput",7,13,-1]
        link = dict(player=0,number=1,state=1,zone=10,card=92)
        prior = dict(facts=dict(ask=previous,chain=[link],resolving=1),
                     frame=dict(board=dict(my_player=0),choices=[dict(api="target",args=[0,9,0,12])]))
        s.asked[0] = dict(end=2,ask=previous,said=[prior])
        s.uid = lambda p,z,i:13 if (p,z,i)==(0,9,0) else 0
        ask = ["RunDialog",4,1,3]
        counts = [[0]*18 for _ in range(2)]
        counts[0][9] = 1
        board = dict(my_player=0,turn_player=0,turn=1,phase=3,counts=counts,
                     cards=[dict(player=0,locate=9,index=0,card_id=91,face_up=True)])
        active = dict(player=0,zone=9,card=91,effect=0)
        s.public.activating = dict(active,uid=13)
        facts = dict(log_at=2,log=s.want[2:6],ask=ask,asking=dict(text=1),chain=[],locked=[],
                     activating=dict(active,now=[0,9,0]),resolving=None)
        frame = dict(board=board,window="RunDialog",subtype=4)
        s.asked[1] = dict(end=6,ask=ask,said=[dict(frame=frame,facts=facts)])
        stop = [[("DuelDlgSetResult",0),("DuelListSetIndex",0)]]
        self.assertEqual(s.ways(),stop)
        facts["activating"] = None
        self.assertEqual(s.ways(),stop)
        with patch.dict(prior,row=1):
            self.assertEqual(s.ways(),[])
        prior["row"] = 0
        for obj,change in ((s.public.activating,dict(effect=11)),(s.public.activating,dict(uid=15)),
                            (facts,dict(log_at=1)),(facts,dict(activating=dict(active,now=[0,8,0]))),
                            (board["cards"][0],dict(card_id=92)),(s.asked[0],dict(end=6)),
                            (link,dict(card=91)),(link,dict(state=0))):
            with patch.dict(obj,change):
                self.assertEqual(s.ways(),[])
        s.want[5][3] = 2
        self.assertEqual(s.ways(),[])
        s.want[5][3] = 1
        s.uid = lambda p,z,i:{(0,9,0):13,(0,16,0):15}.get((p,z,i),0)
        s.uids.append(15)
        counts[0][16] = 1
        board["cards"].append(dict(player=0,locate=16,index=0,card_id=92,face_up=True))
        s.want[6] = ["CardMove",12<<16,16404,16416,92]
        facts["log"] = s.want[2:7]
        s.asked[1]["end"] = s.cursor = 7
        self.assertEqual(s.ways(),stop)
        for k,v in ((2,26),(2,16406),(3,30),(3,16480),(4,0)):
            old,s.want[6][k] = s.want[6][k],v
            self.assertEqual(s.ways(),[])
            s.want[6][k] = old
        s.uids[6] = 13
        self.assertEqual(s.ways(),[])
        s.uids[6] = 17
        with patch.object(s,"uid",lambda p,z,i:{(0,9,0):13,(0,16,0):17}.get((p,z,i),0)):
            self.assertEqual(s.ways(),[])
        s.uids[6] = 15
        s.want[6][1] = 0
        self.assertEqual(s.ways(),[])

    def test_target_prompt_after_a_declaration_also_closes_an_optional_list(self):
        s = self.trigger()
        s.uid = lambda p,z,i:13 if p else 14
        self.names[14] = 91
        ask = ["WaitInput",8,49,-1]
        counts = [[0]*18 for _ in range(2)]
        counts[0][2] = counts[1][4] = 1
        board = dict(my_player=0,turn_player=0,turn=1,phase=3,counts=counts,
                     cards=[dict(player=p,locate=z,index=0,card_id=91,face_up=True) for p,z in ((0,2),(1,4))])
        facts = dict(ask=ask,said=dict(text=222,mix=[]),chain=[],locked=[],activating=None,resolving=None,
                     log_at=4,log=s.want[4:5])
        target = dict(api="target",args=[1,4,0,12],card_id=91)
        frame = dict(board=board,window="WaitInput",subtype=8,choices=[target])
        s.asked[1] = dict(end=5,ask=ask,said=[dict(frame=frame,facts=facts)])
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
        for table,change in ((board,dict(turn=2)),(board,dict(turn_player=1)),(target,dict(card_id=92)),
                             (target,dict(args=[0,2,0,12])),(facts,dict(said=dict(text=221,mix=[]))),
                             (facts,dict(log_at=3)),(facts,dict(chain=[{}])),(frame,dict(choices=[])),
                             (frame,dict(choices=[target,target]))):
            with patch.dict(table,change):
                self.assertEqual(s.ways(),[],change)
        s.uid = lambda *args:13
        self.assertEqual(s.ways(),[])

    def test_damage_before_a_new_extra_deck_activation_ends_the_previous_window(self):
        s = self.trigger()
        s.cursor = 6
        s.asked[1]["end"] = 8
        with patch.object(piles,"extra_trigger",side_effect=AssertionError):
            for view in ("BattleRun","RunSummon","RunSpSummon"):
                s.want[6][0] = view
                self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
                with patch.object(s.e,"waiting",None):
                    self.assertEqual(s.ways(),[])
                with patch.object(s,"waiting",("RunList",1,39,0,0)):
                    self.assertEqual(s.ways(),[])
        s.cursor = 7
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1),("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]])

    def test_attack_replay_confirmation_precedes_the_new_target(self):
        s = self.trigger()
        ask = ["RunDialog",3,223,0]
        counts = [[0]*18 for _ in range(2)]
        counts[0][2] = 1
        board = dict(my_player=0,turn_player=0,turn=1,phase=3,counts=counts,
                     cards=[dict(player=0,locate=2,index=0,card_id=91,face_up=True)])
        facts = dict(ask=ask,asking=dict(text=223),chain=[],locked=[],activating=None,resolving=None)
        frame = dict(board=board,window="RunDialog",subtype=3)
        s.asked[1] = dict(end=5,ask=ask,said=[dict(frame=frame,facts=facts)])
        s.whose = lambda n:self.assertEqual(n,4) or 0
        for future in (["BattleAttack",512,1,6,0],["PhaseChange",0,4,0,0]):
            s.want[5] = future
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
        for table,change in ((board,dict(turn=2)),(board,dict(phase=4)),(board,dict(turn_player=1)),
                             (board["cards"][0],dict(card_id=92)),(facts,dict(asking=dict(text=222))),
                             (facts,dict(chain=[{}])),(s.asked[1],dict(ask=["RunDialog",3,1,0]))):
            with patch.dict(table,change):
                self.assertEqual(s.ways(),[],change)

    def test_withdrawal_allows_a_different_attacking_monster(self):
        s = self.trigger()
        s.e.side_effect = lambda fn,*a:3 if fn=="DuelGetCurrentPhase" else 1
        s.uid = lambda p,z,i:{(1,2):13,(1,0):11,(0,4):10}.get((p,z),0)
        s.want[1:] = [["BattleAttack",513,0,-1,0],["BattleAttack",513,0,7,0],["ChainEnd",0,13,1,74],
                      ["BattleAttack",513,0,-1,0],["BattleAttack",1,0,-1,0],["BattleAttack",1,0,4,0]]
        s.asked[1]["end"] = 7
        passed = [[("DuelDlgSetResult",0),("DuelListSetIndex",0)]]
        self.assertEqual(s.ways(),passed)
        s.want[6][3] = 7
        self.assertEqual(s.ways(),passed)
        for index,change in ((3,["BattleEnd",0,0,0,0]),(5,["BattleAttack",513,0,-1,0]),
                             (5,["BattleAttack",0,1,-1,0]),(6,["BattleAttack",1,0,6,0]),
                             (6,["BattleAttack",513,0,7,0]),(6,["BattleAttack",1,0,-1,0])):
            old,s.want[index] = s.want[index],change
            self.assertEqual(s.ways(),[],change)
            s.want[index] = old
        with patch.object(s,"uid",lambda p,z,i:13):
            self.assertEqual(s.ways(),[])
        s.asked[1]["end"] = 6
        s.whose = lambda n:self.assertLess(n,6) or 0
        self.assertEqual(s.ways(),[])

    def test_replayed_attack_withdrawn_before_targeting(self):
        s = self.trigger()
        s.e.side_effect = lambda fn,*a:3 if fn=="DuelGetCurrentPhase" else 1
        s.want[1:4] = [["BattleAttack",513,0,-1,0],["BattleAttack",513,0,7,0],["ChainEnd",0,13,1,74]]
        s.want[4:] = [["BattleAttack",513,0,-1,0],["PhaseChange",1,4,0,0]]
        s.asked[1]["end"] = 6
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
        s.want[5][1] = 0
        self.assertEqual(s.ways(),[])
        s.want[5][1] = 1
        for change in (["CardMove",0,spot(2,0,1),spot(16,0,1),77],
                       ["CardMove",0,spot(16,0,1),spot(2,0,1),77],
                       ["CardSwap",0,spot(2,0,1),spot(1,0,1),0],
                       ["MonstShuffle",1,4,0,0],["CardFlipTurn",spot(2,0,1),0,1,77]):
            s.want[3] = change
            self.assertEqual(s.ways(),[],change)
        s.want[3] = ["CardMove",0,16416,16388,72]
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",0),("DuelListSetIndex",0)]])
        s.want[1][3] = 4
        self.assertEqual(s.ways(),[])
        s.want[1][3] = -1
        s.want[2][1] = 769
        self.assertEqual(s.ways(),[])
        s.want[2] = ["BattleEnd",0,0,0,0]
        self.assertEqual(s.ways(),[])
