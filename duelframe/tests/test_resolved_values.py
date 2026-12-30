"""Public values at the next observation can constrain a prior choice."""
from contextlib import nullcontext
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock,patch

from duelframe.shadow import values
from duelframe.shadow.rules import Rules


class LaterTargets(unittest.TestCase):
    def setUp(self):
        self.rows = [["ChainEnd",257,2,1,90], ["CardHappen",16391,91,12<<16,91],
                     ["CardLockon",1,2,0,0], ["ChainSet",257,3,1,91],
                     ["ChainRun",257,3,1,91], ["ChainStep",257,3,0,91], ["ChainEnd",257,3,1,91]]
        self.s = Rules()
        self.s.e = Mock()
        self.levels = {(1,2):(7,10),(1,4):(10,10),(1,6):(8,8)}
        self.s.shown_ = lambda _: self.levels

    def test_only_the_later_target_changed(self):
        self.assertEqual(self.s.yes([463], self.rows), 0)
        self.assertEqual(self.s.yes([472], self.rows), 1)
        self.levels[0,2] = 7,10
        self.assertEqual(self.s.yes([463], self.rows), 1)

    def test_only_resolution_of_the_exact_link_can_explain_the_change(self):
        for missing in range(len(self.rows)):
            rows = self.rows[:missing] + self.rows[missing+1:]
            self.assertEqual(self.s.yes([463], rows), 1)
        for event in (["CardLockon",1,2,1,0], ["CardLockon",1,258,0,0], ["CardLockon",0,2,0,0]):
            self.assertEqual(self.s.yes([463], self.rows[:2]+[event]+self.rows[3:]), 1)
        for i in (1,3,4,5,6):
            row = self.rows[i][:-1]+[92]
            self.assertEqual(self.s.yes([463], self.rows[:i]+[row]+self.rows[i+1:]), 1)
        for i in (3,4,5,6):
            row = [self.rows[i][0], 1, *self.rows[i][2:]]
            self.assertEqual(self.s.yes([463], self.rows[:i]+[row]+self.rows[i+1:]), 1)

    def test_delayed_choice_stops_at_next_public_observation(self):
        s = self.s
        s.me, s.him, s.next, s.cursor = 0,1,0,0
        s.want = self.rows[:1] + [["Idle",0,0,0,0]]*85 + self.rows[1:]
        s.asked = [dict(end=len(s.want)-1)]
        s.public = Obj(chain=[], activating=None, resolving=None, locked=[])
        s.whose = lambda i: self.assertLess(i, 80)
        s.e.waiting = s.waiting = ("RunDialog",3,463,0,1)
        respond = lambda n: [("DuelDlgSetResult",n)]
        self.assertEqual(s.ways(), [respond(1), respond(0)])
        s.asked[0]["end"] += 1
        self.assertEqual(s.ways(), [respond(0), respond(1)])

    def test_reject_incomplete_and_interrupted_chains(self):
        for split in (2,3,4,5,6):
            interrupted = self.rows[:split] + [["PhaseChange",1,3,0,0]] + self.rows[split:]
            self.assertEqual(self.s.yes([463], interrupted), 1)
        for marker in (["CardDisable",0,0,1,91], self.rows[5]):
            self.assertEqual(self.s.yes([463], self.rows[:5]+[marker]+self.rows[5:]), 1)
        self.rows[5][3] = 1
        self.assertEqual(self.s.yes([463], self.rows), 1)
        self.rows[5][3] = 0
        for index in (3,4,6):
            self.rows[index][3] = 2
        self.assertEqual(self.s.yes([463], self.rows + [["ChainEnd",257,3,1,91]]), 1)

    def test_wait_for_the_bottom_link_before_using_a_later_target(self):
        second = [r.copy() for r in self.rows[1:]]
        for i in (2,3,5):
            second[i][3] = 2
        rows = [self.rows[0], ["ChainSet",0,4,1,92], *second]
        self.assertEqual(self.s.yes([463], rows), 1)
        rows += [["ChainRun",0,4,1,92], ["ChainStep",0,4,0,92], ["ChainEnd",0,4,1,92]]
        self.assertEqual(self.s.yes([463], rows), 0)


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
        seen.extend([("CardUpdate",0,0,0),*self.extra,
                     ("ChainEnd",257,self.link["zone"],self.link["uid"]<<16 | self.link["number"])])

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

    def later_effect(self):
        s = self.scene(True)
        self.link["effect"] = 12
        self.append(["CardHappen",16389,90,11<<16,90],["ChainSet",257,2,1,90],
                    ["ChainRun",257,2,1,90],["ChainStep",257,2,0,90],["ChainEnd",257,2,1,90],
                    ["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0])
        s.asked[0]["ask"] = self.facts["ask"] = ["WaitInput",1,0,-1]
        self.board.update(turn_player=0,phase=0)
        return s

    def test_later_effect_on_a_survivor_only_orders_the_choices(self):
        s = self.later_effect()
        self.assertFalse(values.increase(s,5))
        calls = values.increase(s,5,delayed=True)
        choices = [[("DuelDlgSetResult",n)] for n in (0,1)]
        self.assertEqual(calls,choices[1])
        self.assertEqual(values.ordered(s,calls,choices),choices[::-1])

    def test_delayed_values_require_the_initial_chain_to_close_first(self):
        def setup(lower_zone=6, extra=()):
            s = self.later_effect()
            s.public.resolving = self.link["number"] = s.want[1][3] = 3
            s.public.chain[:0] = [dict(player=1,zone=lower_zone,uid=13,number=1,state=0,card=90,effect=12),
                                  dict(player=0,zone=13,uid=8,number=2,state=0,card=77,effect=11)]
            s.want[2:2] = [["ChainRun",0,13,2,77],["ChainEnd",0,13,2,77],
                           ["ChainRun",257,lower_zone,1,90],["ChainStep",257,lower_zone,0,90],
                           *extra,["ChainEnd",257,lower_zone,1,90]]
            self.facts["log"] = s.want.copy()
            s.asked[0]["end"] = len(s.want)
            return s
        self.assertTrue(values.increase(setup(),5,delayed=True))
        self.assertFalse(values.increase(setup(2),5,delayed=True))
        for zone in (6,2):
            s = setup(extra=[["ChainStep",257,zone,0,90]])
            self.assertFalse(values.increase(s,5,delayed=True))
            self.assertFalse(self.chosen)

    def test_wrong_link_replaced_instance_or_other_turn_never_orders_the_choices(self):
        for i,k,x in ((2,1,16387),(2,2,91),(2,3,12<<16),(2,4,99),(3,1,1),(3,2,3),
                      (4,4,91),(5,3,1),(6,3,2),(7,1,1),(8,2,1)):
            s = self.later_effect()
            s.want[i][k] = x
            self.assertFalse(values.increase(s,5,delayed=True),(i,k))
        for patch_rows in ([["CardMove",0,16389,16417,90],["CardMove",3<<16,27,16389,90]],
                           [["CardFlipTurn",5,0,0,0]], [["CardSwap",0,5,7,0]]):
            s = self.later_effect()
            s.want[2:2] = patch_rows
            self.facts["log"] = s.want.copy()
            s.asked[0]["end"] = len(s.want)
            self.assertFalse(values.increase(s,5,delayed=True))

    def pair(self):
        s = self.scene()
        s.public.equips = {}
        self.ids[1,9,0] = 9
        s.card = {5:90,7:91,9:92}.get
        s.waiting = s.e.waiting = ("WaitInput",9,92,0,1)
        self.link.update(zone=9,uid=9,card=92)
        self.link["targets"].append(dict(slot=self.actor,uid=5))
        s.want[0] = ["ChainStep",257,9,0,92]
        s.want[1] = ["ChainEnd",257,9,1,92]
        self.append(["CardMove",0,16389,16449,90],["CardMove",0,16391,16513,91],
                    ["CardMove",3<<16,29,16385,93],["RunSpSummon",16385,0,0,93],
                    ["CutinSuccess",1,0,0x805,93])
        return s

    def test_two_targets_can_use_the_later_material_group_for_order_only(self):
        with patch.dict(values.XYZ_RANKS,{93:4}),patch.dict(values.payments.CARD_TYPES,{90:1,91:1}):
            s = self.pair()
            choices = [[("DuelComDoCommand",1,z,0,12)] for z in (2,3)]
            preferred = values.paired_selection(s,self.offered)
            self.assertEqual(preferred,choices[1])
            self.assertEqual(values.ordered(s,preferred,choices),choices[::-1])
            self.assertEqual(self.chosen,[preferred])

    def test_incomplete_replaced_or_unrelated_materials_give_no_rank(self):
        with patch.dict(values.XYZ_RANKS,{93:4}),patch.dict(values.payments.CARD_TYPES,{90:1,91:1}):
            for index,field in ((2,2),(3,3),(4,1),(4,3),(5,4),(6,3)):
                s = self.pair()
                s.want[index][field] ^= 1
                self.assertFalse(values.paired_selection(s,self.offered))
                self.assertFalse(self.chosen)
            s = self.pair()
            self.link["targets"][1]["uid"] = 23
            self.assertFalse(values.paired_selection(s,self.offered))
            s = self.pair()
            s.want.insert(2,["CardMove",0,16389,16417,90])
            s.want.insert(3,["CardMove",3<<16,27,16389,90])
            self.append()
            self.assertIsNone(values.material_rank(s,self.actor,90,s.want[1:]))
            # The second, continuous material still provides its own
            # evidence. Replacing it too removes both witnesses.
            s.want.insert(4,["CardMove",0,16391,16481,91])
            s.want.insert(5,["CardMove",3<<16,27,16391,91])
            self.append()
            self.assertFalse(values.paired_selection(s,self.offered))
            self.assertFalse(self.chosen)
