"""Public values at the next observation can constrain a prior choice."""
from contextlib import nullcontext
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock,patch

from duelframe.shadow import values
from duelframe.shadow.rules import Rules


class Resolution(unittest.TestCase):
    def scene(self,stats=False):
        s = Rules()
        s.me,s.him,s.cursor,s.next = 0,1,1,0
        s.want = [["ChainStep",257,2,0,90],["ChainEnd",257,2,1,90]]
        self.actor,self.other = (1,2,0),(1,3,0)
        ids = {self.actor:5,self.other:7}
        self.ids = ids
        s.uid = lambda *slot:ids.get(slot)
        s.card = {5:90,7:91}.get
        self.link = dict(number=1,player=1,zone=2,card=90,state=1,uid=5,
                         targets=[] if stats else [dict(slot=self.other,uid=7)])
        s.public = Obj(resolving=1,chain=[self.link],locked=[],activating=None,said=dict(text=392,mix=[]))
        self.table = {self.actor:[0,0,1200,900,0,0,0,0,0,4,0],self.other:[0]*9+[2,0]}
        s.e = Mock(return_value=1)
        s.e.basic.side_effect = lambda *slot:self.table[slot]
        s.waiting = s.e.waiting = ("RunDialog",3,1,5,1) if stats else ("WaitInput",9,90,0,1)
        s.e.dialog.return_value = dict(mix=[[1,445],[5,90]])
        counts = [[0]*18 for _ in (0,1)]
        counts[1][2:4] = [1,1]
        cards = [dict(player=1,locate=z,index=0,card_id=mid,face_up=True,rank=0,level=4)
                 for z,mid in ((2,90),(3,91))]
        if stats:
            cards[0].update(atk=1800,**{"def":1500})
        self.board = dict(my_player=0,counts=counts,cards=cards)
        self.facts = dict(ask=["WaitInput",2,0,2],log_at=0,log=s.want.copy(),chain=[],resolving=None)
        packet = dict(facts=self.facts,frame=dict(board=self.board))
        s.asked = [dict(end=2,ask=self.facts["ask"],said=[packet])]
        self.sh = s
        self.offered = {self.actor:self.actor,self.other:self.other}
        self.extra = []
        self.chosen = []
        self.applied = 4
        return s

    def apply(self,e,calls,seen,*,stop_at):
        self.assertEqual(stop_at,"ChainEnd")
        self.chosen.append(calls)
        if self.sh.waiting[0]=="RunDialog":
            self.table[self.actor][2:4] = [1800,1500]
        else:
            self.table[tuple(calls[0][1:4])][9] = self.applied
        seen.extend([("CardUpdate",0,0,0),*self.extra,("ChainEnd",257,2,5<<16 | 1)])

    def setUp(self):
        a = patch.object(values.d,"aside",return_value=nullcontext())
        b = patch.object(values.d,"after",side_effect=self.apply)
        a.start()
        b.start()
        self.addCleanup(a.stop)
        self.addCleanup(b.stop)

    def test_either_survivor_can_establish_the_common_level(self):
        for z in (2,3):
            s = self.scene()
            moved = ["CardMove",0,16385 | z<<1,16417,88+z]
            s.want.append(moved)
            self.facts["log"].append(moved)
            s.asked[0]["end"] += 1
            self.board["cards"] = [x for x in self.board["cards"] if x["locate"]!=z]
            self.board["counts"][1][z] = 0
            expected = [("DuelComDoCommand",1,3,0,12)]
            self.assertEqual(values.level_transfer(s,self.offered),expected)
            self.assertEqual(self.chosen,[expected])

    def test_both_visible_levels_agree_or_the_choice_is_not_proved(self):
        s = self.scene()
        self.board["cards"][1]["level"] = 2
        self.assertFalse(values.level_transfer(s,self.offered))
        self.assertFalse(self.chosen)
        self.board["cards"][0]["level"] = self.applied = 2
        expected = [("DuelComDoCommand",1,2,0,12)]
        self.assertEqual(values.level_transfer(s,self.offered),expected)
        self.assertEqual(self.chosen,[expected])

    def test_same_name_replacement_is_not_a_witness(self):
        s = self.scene()
        s.want.extend([["CardMove",0,16389,16417,90],["CardMove",3<<16,27,16389,90],
                       ["CardFlipTurn",7,0,0,91]])
        self.facts["log"] = s.want.copy()
        s.asked[0]["end"] = len(s.want)
        self.assertFalse(values.level_transfer(s,self.offered))
        self.assertFalse(self.chosen)

    def test_reject_conflicting_observations_before_advancing(self):
        s = self.scene()
        for obj,k,v in ((self.facts,"log_at",1),(self.facts,"log",s.want[1:]),
                        (self.board,"my_player",1),(self.board["cards"][0],"level",1),
                        (self.board["cards"][1],"face_up",False),(self.link,"uid",7),
                        (self.link["targets"][0],"uid",5),(self.offered,self.actor,self.other),
                        (s.asked[0],"level_changes",{1:(1,2,1,90,4,2)})):
            with patch.dict(obj,{k:v}):
                self.assertFalse(values.level_transfer(s,self.offered))
        self.assertFalse(self.chosen)

    def test_exact_result_is_required_before_the_next_link(self):
        s = self.scene()
        self.applied = 7
        self.assertFalse(values.level_transfer(s,self.offered))
        s = self.scene()
        self.extra = [("CardMove",0,16389,16417)]
        self.assertFalse(values.level_transfer(s,self.offered))

    def test_one_confirmed_self_increase(self):
        s = self.scene(True)
        self.assertFalse(values.increase(s,7))
        self.assertFalse(self.chosen)
        self.assertEqual(values.increase(s,5),[("DuelDlgSetResult",1)])
        self.assertEqual(self.chosen,[[("DuelDlgSetResult",1)]])
        for name,value in (("atk",1200),("def",900),("def",1400),("card_id",91),("face_up",False)):
            s = self.scene(True)
            self.board["cards"][0][name] = value
            self.assertFalse(values.increase(s,5))

    def append(self,*rows):
        self.sh.want.extend(rows)
        self.sh.asked[0]["end"] = len(self.sh.want)
        self.facts["log"] = self.sh.want.copy()

    def test_other_public_link_or_conflicting_departure_cannot_prove_transfer(self):
        s = self.scene()
        self.board["counts"][1][2] = 2
        self.assertFalse(values.level_transfer(s,self.offered))
        self.board["counts"][1][2] = 1
        self.facts["chain"] = [self.link]
        self.assertFalse(values.level_transfer(s,self.offered))
        self.facts["chain"].clear()
        self.append(["CardMove",0,16389,16417,99])
        self.board["cards"].pop(0)
        self.board["counts"][1][2] = 0
        self.assertFalse(values.level_transfer(s,self.offered))
        s.want[2][4] = 90
        self.append(["CardHappen",16391,91,11<<16,91],["ChainSet",257,3,1,91],
                    ["ChainRun",257,3,1,91],["ChainStep",257,3,0,91],["ChainEnd",257,3,1,91])
        s.asked[0]["level_changes"] = {7:(1,3,1,91,2,4)}
        self.assertFalse(values.level_transfer(s,self.offered))
        self.assertFalse(self.chosen)

    def test_next_turn_is_never_a_unique_result(self):
        s = self.scene(True)
        self.append(["TurnChange",0,0,0,0])
        self.assertFalse(values.increase(s,5))
        s = self.scene()
        self.append(["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0])
        self.assertFalse(values.level_transfer(s,self.offered))
        self.assertFalse(values.level_transfer(s,self.offered,delayed=True))
        s.asked[0]["ask"] = self.facts["ask"] = ["WaitInput",1,0,-1]
        self.board.update(turn_player=0,phase=0)
        calls = values.level_transfer(s,self.offered,delayed=True)
        choices = [[("DuelComDoCommand",1,z,0,12)] for z in (2,3)]
        self.assertEqual(calls,choices[1])
        self.assertEqual(values.ordered(s,calls,choices),choices[::-1])

    def test_later_use_of_the_same_monster_can_change_its_attack(self):
        s = self.scene(True)
        self.append(["CardHappen",16389,90,11<<16,90],["ChainSet",257,2,1,90],
                    ["ChainRun",257,2,1,90],["ChainStep",257,2,0,90],["ChainEnd",257,2,1,90])
        self.assertFalse(values.increase(s,5))
        self.assertFalse(self.chosen)
