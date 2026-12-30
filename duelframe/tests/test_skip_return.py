"""A skipped Battle Phase followed by an automatic return before our response."""
from types import SimpleNamespace
from unittest.mock import Mock
import unittest

from duelframe.shadow.rules import Rules
from duelframe.shadow.base import OUT


class ReturnAfterSkip(unittest.TestCase):
    def setUp(self):
        s = self.s = Rules()
        s.me,s.him,s.cursor,s.next = 1,0,0,0
        self.skip = [0,77,1024,0]
        s.want = [["PhaseChange",0,5,0,0],["CardHappen",36,81,0,81],
                  ["CardMove",0,16418+128,16388,81]]
        s.seat = SimpleNamespace(stays={4:(1,0,OUT,81),6:(2,0,OUT,82),8:(3,0,OUT,81)})
        s.arrivals = SimpleNamespace(by_row={2:s.seat.stays[4]})
        self.order = [4,6,8]
        self.up = [True]*3
        s.card = {4:81,6:82,8:81}.get
        s.uid = lambda p,z,i:self.order[i] if (p,z)==(0,OUT) else 0
        s.pile = lambda p,z:self.order
        s.up = lambda p,i:self.up[i]
        self.occupied = 0
        def read(fn,*args):
            if fn == "DuelGetCardNum":
                return len(self.order) if args[1]==OUT else self.occupied
            return {"DuelGetTurnNum":4,"DuelWhichTurnNow":0,"DuelGetCurrentPhase":2}.get(fn,1)
        s.e = Mock(side_effect=read)
        s.e.ints.return_value = self.skip
        ask = ["RunDialog",4,1,1]
        self.facts = dict(ask=ask,players=[],chain=[],locked=[],resolving=None,activating=None,placing=None,pile_refs=[[2,1]])
        self.facts["happened"] = [dict(turn=4,player=0,zone=18,card=81,effect=0)]
        self.counts = [[0]*18,[0]*18]
        self.counts[0][2] = 1
        self.counts[0][OUT] = 2
        self.cells = [dict(player=0,locate=z,index=i,face_up=True,card_id=c) for z,i,c in
                      ((2,0,81),(OUT,0,82),(OUT,1,81))]
        self.board = dict(my_player=1,turn_player=0,turn=4,phase=5,counts=self.counts,cards=self.cells)
        self.frame = dict(window="RunDialog",subtype=4,board=self.board)
        s.asked = [dict(end=0,said=[dict(facts=dict(players=[self.skip]))]),
                   dict(end=3,ask=list(ask),said=[dict(frame=self.frame,facts=self.facts)])]

    def test_the_recorded_banished_stay_identifies_the_returning_copy(self):
        self.assertTrue(self.s.battle_skipped())
        self.s.arrivals.by_row[2] = self.s.seat.stays[8]
        self.facts["pile_refs"] = [[2,3]]
        self.assertFalse(self.s.battle_skipped())
        self.cells[1]["card_id"],self.cells[2]["card_id"] = 81,82
        self.assertTrue(self.s.battle_skipped())
        self.up[0] = False
        self.assertFalse(self.s.battle_skipped())

    def test_an_empty_pile_is_verified_too(self):
        self.order[:] = [4]
        self.s.want[2][2] = 16418
        self.counts[0][OUT] = 0
        del self.cells[1:]
        self.assertTrue(self.s.battle_skipped())
        self.occupied = 1
        self.assertFalse(self.s.battle_skipped())

    def test_a_promoted_return_precedes_the_other_players_placement(self):
        s = self.s
        q = s.asked[1]
        self.frame.update(window="WaitInput",subtype=7)
        self.facts.update(ask=["WaitInput",7,57,-1],placing=dict(at=[1,OUT,0],seen=True,card=90))
        q["ask"] = list(self.facts["ask"])
        self.counts[1][OUT] = 3
        self.cells.append(dict(player=1,locate=OUT,index=0,card_id=90,face_up=True))
        s.uid = lambda p,z,i: ([self.order,[57,59,61]][p][i] if z==OUT else 0)
        names = {4:81,6:82,8:83,57:90}
        s.card = names.get
        self.cells[2]["card_id"] = 83
        # The move names slot two only after the card in slot zero
        # became the top banished card. The other survivors retain order.
        self.assertTrue(s.battle_skipped())
        self.assertEqual(s.returning_stay(q,(0,OUT,2),81),(0,OUT,0))
        names[8] = self.cells[2]["card_id"] = 81
        self.assertTrue(s.battle_skipped())
        names[59] = 90
        s.seat.stays.update({57:(6,1,OUT,90),59:(7,1,OUT,90)})
        s.arrivals.movement = {6:41,7:42}
        s.seat.pile_entry = {57:41,59:42}
        label = [1,OUT,0,90,91,41]
        self.facts["pile_names"] = [label]
        self.assertTrue(s.battle_skipped())
        label[5] = 42
        self.assertFalse(s.battle_skipped())
        label[5] = 41
        s.seat.pile_entry[57] = 42
        self.assertFalse(s.battle_skipped())
        s.seat.pile_entry[57] = 41
        s.arrivals.movement[6] = 40
        self.assertFalse(s.battle_skipped())
        s.arrivals.movement[6] = 41
        self.facts["pile_names"] = [label,label]
        self.assertFalse(s.battle_skipped())
        self.facts["pile_names"] = [label]
        for obj,k,value in ((self.facts,"players",[self.skip]),(self.facts,"pile_refs",[]),
                            (self.facts,"pile_refs",[[2,3]]),(self.facts,"happened",[]),
                            (self.cells[1],"card_id",81),(self.cells[2],"face_up",False),
                            (self.cells[3],"card_id",81),(self.counts[0],OUT,3),
                            (self.facts["placing"],"seen",False),(s.want[2],2,16418+64)):
            with self.subTest(k=k,value=value):
                before = obj[k]
                obj[k] = value
                self.assertFalse(s.battle_skipped())
                obj[k] = before
        s.arrivals.by_row.clear()
        self.assertFalse(s.battle_skipped())

    def test_unrelated_closed_survivor_has_a_slot_but_no_readable_identity(self):
        s = self.s
        self.up[1] = False
        back = self.cells[1]
        back.update(face_up=False,card_id=0)
        # Reading a placeholder name would raise here.
        s.card = {4:81,8:81}.__getitem__
        self.assertTrue(s.battle_skipped())
        for key,value in (("face_up",True),("face_up",None),("card_id",82),("index",1)):
            saved = back[key]
            back[key] = value
            self.assertFalse(s.battle_skipped())
            back[key] = saved
        self.facts["pile_names"] = [[0,OUT,0,0,82]]
        self.assertFalse(s.battle_skipped())
        self.facts["pile_names"] = [[0,OUT,1,81,81]]
        self.assertTrue(s.battle_skipped())
        self.cells[2]["card_id"] = 82
        self.assertFalse(s.battle_skipped())

    def test_delayed_return_of_two_other_monsters_from_one_public_resolution(self):
        s = self.s
        prefix = [["ChainRun",0,4,2,92],["ChainStep",0,4,0,92],
                  ["CardMove",0,16384,16418,81],["CardMove",0,16389,16419,90],
                  ["ChainEnd",0,4,2,92]]
        s.want = prefix+s.want
        s.want[6] = ["CardHappen",36,92,0,92]
        s.uids = [20,0,4,57,20,0,0,4]
        s.cursor = 5
        s.seat.stays[57] = (6,1,OUT,90)
        s.arrivals.entered = {1:3,6:4}
        s.arrivals.by_row = {7:s.seat.stays[4]}
        s.asked[0]["end"],s.asked[1]["end"] = 5,8
        target = dict(api="target",args=[1,1,0,12])
        self.frame.update(window="WaitInput",subtype=7,choices=[target])
        self.facts.update(ask=["WaitInput",7,65,-1],placing=dict(at=[1,OUT,0],seen=True,card=90),
                          pile_refs=[[7,1]],happened=[dict(turn=4,player=0,zone=18,card=92,effect=0)])
        s.asked[1]["ask"] = list(self.facts["ask"])
        self.counts[1][OUT] = 3
        self.cells.append(dict(player=1,locate=OUT,index=0,card_id=90,face_up=True))
        s.uid = lambda p,z,i: ([self.order,[57,59,61]][p][i] if z==OUT else 0)
        s.card = {4:81,6:82,8:81,57:90}.get
        self.assertTrue(s.battle_skipped())
        for obj,key,value in ((prefix[0],4,81),(prefix[1],2,3),(prefix[2],2,0),(prefix[3],3,16418),
                              (prefix[4],3,1),(s.uids,2,8),(s.uids,3,59),(s.arrivals.entered,6,3),
                              (s.uids,0,22),(s.uids,4,0),(self.frame,"choices",[]),
                              (target,"args",[0,1,0,12]),(self.counts[1],1,1),
                              (self.facts["happened"][0],"card",81),(self.facts,"pile_refs",[]),
                              (s.seat.stays,57,(7,1,OUT,90))):
            with self.subTest(key=key,value=value):
                saved = obj[key]
                obj[key] = value
                self.assertFalse(s.battle_skipped())
                obj[key] = saved
        s.asked[1]["ask"][2] = self.facts["ask"][2] = 0
        self.assertFalse(s.battle_skipped())

    def test_no_later_question_or_other_card_can_prove_consumption(self):
        for obj,k,value in ((self.facts,"players",[self.skip]), (self.facts,"chain",[{}]),
                            (self.facts,"happened",[]), (self.facts["happened"][0],"card",82),
                            (self.facts["happened"][0],"zone",OUT), (self.facts["happened"][0],"turn",3),
                            (self.facts["happened"][0],"player",1), (self.facts["happened"][0],"effect",1),
                            (self.facts,"locked",[[0,2,0]]), (self.facts,"placing",dict(seen=True)),
                            (self.facts,"pile_refs",[]), (self.facts,"ask",["RunDialog",4,1,2]),
                            (self.frame,"subtype",1), (self.board,"turn",5),
                            (self.board,"phase",4), (self.board,"turn_player",1),
                            (self.counts[0],OUT,1), (self.counts[0],2,2), (self.cells[0],"card_id",82),
                            (self.cells[0],"face_up",False), (self.cells[2],"face_up",False),
                            (self.s.want[2],2,16418+64), (self.s.want[2],1,1<<16)):
            with self.subTest(k=k,value=value):
                before = obj[k]
                obj[k] = value
                self.assertFalse(self.s.battle_skipped())
                obj[k] = before
        self.s.asked.insert(1,dict(end=1,said=[dict(facts=dict(players=[self.skip]))]))
        self.assertFalse(self.s.battle_skipped())
