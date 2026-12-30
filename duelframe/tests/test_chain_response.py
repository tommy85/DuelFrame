"""An already announced response may need a hidden eligibility check."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.shadow import Shadow


@patch.dict(checks.CARD_TYPES,{90:4,91:1},clear=True)
class FieldResponse(unittest.TestCase):
    def prepare(self, paid=True):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = 1,0,1,0
        s.battle_steps = {}
        z,mid,effect = (9,90,0) if paid else (3,91,12)
        first = dict(number=1,uid=2,player=0,zone=7,card=89,effect=11,state=0,targets=[])
        s.public = SimpleNamespace(chain=[first],activating=None,resolving=None,locked=[])
        s.want = [["ChainSet",0,7,1,89]]
        s.uids = [2,0,3]
        if paid:
            s.want.append(["CardFlipTurn",16403,1,0,90])
        s.want.append(["CardHappen",1<<14 | z<<1 | 1,mid,effect<<16,mid])
        if paid:
            s.want.extend([["LifeDamage",1,-600,513,0],["LifeDamage",1,-600,512,0]])
        s.want.append(["ChainSet",257,z,2,mid])
        counts = [[0]*18 for _ in range(2)]
        counts[0][7],counts[1][z] = 1,1
        visible = [dict(player=p,locate=loc,index=0,card_id=c,face_up=True)
                   for p,loc,c in ((0,7,89),(1,z,mid))]
        self.board = dict(my_player=0,turn=2,turn_player=0,phase=2,lp=[8000,7400 if paid else 8000],
                          counts=counts,cards=visible)
        ask = ["RunDialog",4,1,3]
        self.chain = [dict(player=0,zone=7,number=1,card=89,effect=11,state=0,targets=[],now=[0,7,0]),
                      dict(player=1,zone=z,number=2,card=mid,effect=effect,state=0,targets=[],now=[1,z,0])]
        self.facts = dict(chain=self.chain,ask=ask,activating=None,locked=[],resolving=None,
                          happened=[dict(turn=2,player=1,zone=z,card=mid,effect=effect)])
        packet = dict(facts=self.facts,frame=dict(board=self.board,window="RunDialog",subtype=4))
        s.asked = [dict(end=len(s.want),ask=ask,said=[packet])]
        s.uid = lambda *slot:{(0,7,0):2,(1,z,0):3}.get(slot,0)
        s.card = {2:89,3:mid}.get
        s.e = Mock(side_effect=lambda fn,*args:{"DuelGetCardFace":int(not paid or s.cursor>=3 or args==(0,7,0)),
                 "DuelGetCardNum":1,"DuelGetTurnNum":2,"DuelGetCurrentPhase":2,"DuelWhichTurnNow":0,
                 "DuelGetLP":8000}[fn])
        s.whose = lambda n:0
        s.waiting = ("RunDialog",4,1,3,1)
        return s

    def tribute(self):
        s = self.prepare()
        self.chain[:] = [dict(self.chain[1],number=1)]
        s.public.chain,s.public.equips = [],{}
        s.want[0] = ["PhaseChange",0,2,0,0]
        s.want[3:] = [["CardMove",264<<16,49157,16481,91],["ChainSet",257,9,1,90]]
        s.uids = [0,0,3,0,0]
        s.asked[0]["end"] = len(s.want)
        self.board["lp"] = [8000,8000]
        self.board["counts"][1][16] = 2
        self.board["cards"].extend(dict(player=1,locate=16,index=i,face_up=True,card_id=mid)
                                   for i,mid in enumerate((92,91)))
        s.uid = lambda *slot:{(1,9,0):3,(1,2,0):5,(1,16,0):7}.get(slot,0)
        s.card = {3:90,5:91,7:92}.get
        s.pile = lambda p,z:[s.uid(p,z,0)]
        s.e = Mock(side_effect=lambda fn,*args:{"DuelGetCardFace":int(s.cursor>=3 or args==(1,2,0)),
                 "DuelGetCardNum":1,"DuelGetTurnNum":2,"DuelGetCurrentPhase":2,"DuelWhichTurnNow":0,
                 "DuelGetLP":8000}[fn])
        return s

    def test_tribute_on_initial_activation_proves_the_private_test_up_to_payment(self):
        s = self.tribute()
        self.assertTrue(checks.tribute_on_flip(s,1,5))
        s.cursor = 2
        self.assertTrue(checks.tribute_on_flip(s,2,5))
        s.cursor = 3
        self.assertFalse(checks.tribute_on_flip(s,3,5))
        s.public.activating = dict(uid=3,player=1,zone=9,card=90,effect=0)
        self.assertTrue(checks.tribute_on_flip(s,3,5))
        self.assertFalse(checks.tribute_on_flip(s,4,5))
        s.uids[2] = 5
        self.assertFalse(checks.tribute_on_flip(s,3,5))

    def test_tribute_on_flip_requires_the_announcement_and_exact_cost_instance(self):
        s = self.tribute()
        for i in range(1,5):
            for j in range(1,5):
                s.want[i][j] ^= 1
                self.assertFalse(checks.tribute_on_flip(s,1,5),(i,j))
                s.want[i][j] ^= 1
        for key,bad in (("number",2),("now",[1,10,0]),("targets",[[0,3,0]]),("effect",1)):
            with patch.dict(self.chain[0],{key:bad}):
                self.assertFalse(checks.tribute_on_flip(s,1,5))
        with patch.dict(s.public.equips,{7:5}):
            self.assertFalse(checks.tribute_on_flip(s,1,5))
        with patch.dict(self.board["cards"][-1],{"index":0}):
            self.assertFalse(checks.tribute_on_flip(s,1,5))
        with patch.dict(self.board["cards"][-1],{"card_id":92}):
            self.assertFalse(checks.tribute_on_flip(s,1,5))
        with patch.dict(self.board["cards"][1],{"face_up":False}):
            self.assertFalse(checks.tribute_on_flip(s,1,5))
        self.board["counts"][1][2] = 1
        self.assertFalse(checks.tribute_on_flip(s,1,5))
        self.board["counts"][1][2] = 0
        self.assertTrue(checks.tribute_on_flip(s,1,5))
        s.asked[0]["end"] = 4
        self.assertFalse(checks.tribute_on_flip(s,1,5))

    def test_flip_payment_respects_both_players_and_the_reported_subphase(self):
        s = self.tribute()
        for life in ([8000,7400],[7400,8000]):
            with patch.dict(self.board,lp=life):
                self.assertFalse(checks.tribute_on_flip(s,1,5))
        s.battle_steps = {2:(3,1)}
        self.assertFalse(checks.tribute_on_flip(s,1,5))
        self.board["phase"] = 3
        engine = s.e.side_effect
        s.e.side_effect = lambda fn,*args:3 if fn=="DuelGetCurrentPhase" else engine(fn,*args)
        for other in ((2,0),(3,2),(3,1)):
            with patch.object(checks.d,"battle_step",return_value=other):
                self.assertEqual(checks.tribute_on_flip(s,1,5),other==(3,1))
        s.battle_steps.clear()
        self.assertFalse(checks.tribute_on_flip(s,1,5))

    def test_only_unobserved_monsters_are_available_for_a_confirmed_tribute(self):
        s = self.tribute()
        s.force = SimpleNamespace(wild=SimpleNamespace(value=0),unknown=None)
        s.seat = SimpleNamespace(visible={11:object()},stays={13:object()})
        s.way = lambda u: 1 if u==15 else 0
        with patch.object(checks,"available",return_value=[9,10,11,13,15]):
            s.eligibility_at(1,near=True)
            self.assertEqual(s.force.unknown,{9})
            self.assertTrue(s.force.wild.value)
            s.seat.visible[9] = object()
            s.eligibility_at(1,near=True)
            self.assertFalse(s.force.unknown)
            self.assertFalse(s.force.wild.value)

    def response_tribute(self, zone):
        s = self.tribute()
        target = (1,zone,0)
        s.public.chain = [dict(player=0,zone=7,uid=2,number=1,card=89,effect=11,state=0,
                               targets=[dict(slot=target,uid=3 if zone==9 else 9)])]
        self.chain[0]["number"] = 2
        self.chain.insert(0, dict(player=0,zone=7,number=1,card=89,effect=11,state=0,
                                  now=[0,7,0],targets=[list(target)]))
        self.facts["happened"].insert(0,dict(turn=2,player=0,zone=7,card=89,effect=11))
        s.want[:1] = [["CardLockon",1,zone,0,0],["ChainSet",0,7,1,89]]
        s.want[-1][3] = 2
        s.uids[:1] = [3 if zone==9 else 9,2]
        s.cursor = 2
        s.asked[0]["end"] = len(s.want)
        s.uid = lambda *slot:{(0,7,0):2,(1,9,0):3,(1,2,0):5,(1,16,0):7,(1,3,0):9}.get(slot,0)
        s.card = {2:89,3:90,5:91,7:92,9:93}.get
        self.board["cards"].append(dict(player=1,locate=3,index=0,face_up=True,card_id=93))
        self.board["counts"][1][3] = 1
        get = s.e.side_effect
        s.e.side_effect = lambda op,*args:int(args!=(1,9,0) or s.cursor>=4) if op=="DuelGetCardFace" else get(op,*args)
        return s

    def test_an_existing_link_can_target_the_flipped_card_or_another_field_card(self):
        for zone in (9,3):
            s = self.response_tribute(zone)
            self.assertTrue(checks.tribute_on_flip(s,2,6))
            s.cursor = 3
            self.assertTrue(checks.tribute_on_flip(s,3,6))
            s.cursor = 4
            s.public.activating = dict(player=1,zone=9,card=90,effect=0,uid=3)
            self.assertTrue(checks.tribute_on_flip(s,4,6))

    def test_each_target_and_source_keeps_its_handle_through_the_response(self):
        for zone in (9,3):
            s = self.response_tribute(zone)
            for i in (0,1):
                s.uids[i] += 2
                self.assertFalse(checks.tribute_on_flip(s,2,6))
                s.uids[i] -= 2
            for row,k in ((0,1),(0,2),(0,3),(1,2),(1,3),(1,4),(5,3)):
                s.want[row][k] ^= 1
                self.assertFalse(checks.tribute_on_flip(s,2,6))
                s.want[row][k] ^= 1
            for key,bad in (("state",1),("card",91),("effect",0),("now",[0,8,0]),
                            ("number",2),("targets",[[1,2,0]]),("targets",[])):
                with patch.dict(self.chain[0],{key:bad}):
                    self.assertFalse(checks.tribute_on_flip(s,2,6))
            with patch.dict(s.public.chain[0]["targets"][0],uid=5):
                self.assertFalse(checks.tribute_on_flip(s,2,6))
            self.assertTrue(checks.tribute_on_flip(s,2,6))

    def test_missing_or_repeated_targets_cannot_hide_a_lock_before_the_link(self):
        s = self.response_tribute(9)
        with patch.dict(s.public.chain[0],targets=[]),patch.dict(self.chain[0],targets=[]):
            self.assertFalse(checks.tribute_on_flip(s,2,6))
        s.want.insert(0,["CardLockon",1,3,0,0])
        s.uids.insert(0,9)
        s.cursor,s.asked[0]["end"] = 3,7
        self.assertFalse(checks.tribute_on_flip(s,3,7))
        s.public.chain[0]["targets"].insert(0,dict(slot=(1,3,0),uid=9))
        self.chain[0]["targets"].insert(0,[1,3,0])
        self.assertTrue(checks.tribute_on_flip(s,3,7))
        s.want[0] = s.want[1]
        s.uids[0] = s.uids[1]
        for link in (s.public.chain[0],self.chain[0]):
            link["targets"][0] = link["targets"][1]
        self.assertFalse(checks.tribute_on_flip(s,3,7))

    def test_paid_response_has_one_activation_and_one_confirmation(self):
        s = self.prepare()
        self.assertEqual(checks.field_response(s,1,paid=True),3)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.cursor = 2
        self.assertEqual(checks.field_response(s,2,paid=True),3)
        s.cursor = 3
        s.public.activating = dict(uid=3,player=1,zone=9,card=90,effect=0)
        s.waiting = ("RunDialog",3,1,11<<24|3,1)
        s.e.dialog.return_value = dict(mix=[[1,270],[5,90],[5,90]])
        self.assertEqual(checks.field_response(s,3,paid=True),3)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.uids[2] = 5
        self.assertEqual(checks.field_response(s,3,paid=True),0)

    def test_payment_must_agree_with_the_link_and_both_lp_totals(self):
        s = self.prepare()
        for i,j in ((0,2),(0,3),(0,4),(1,1),(1,2),(2,3),(3,2),(3,3),(4,1),(4,2),(5,3)):
            s.want[i][j] ^= 1
            self.assertFalse(checks.field_response(s,1,paid=True),(i,j))
            s.want[i][j] ^= 1
        for lp in ([8000,8000],[7400,8000],[8001,7400]):
            with patch.dict(self.board,lp=lp):
                self.assertFalse(checks.field_response(s,1,paid=True))
        self.assertEqual(checks.field_response(s,1,paid=True),3)
        s.asked.insert(0,dict(end=1))
        s.next = 1
        self.assertFalse(checks.field_response(s,1,paid=True))

    def test_the_preceding_link_needs_a_public_slot_of_the_same_instance(self):
        for paid in (True,False):
            s = self.prepare(paid)
            self.assertEqual(checks.field_response(s,1,paid=paid),3)
            for value in ([0,7],[0,7,0,0],[2,7,0],[0,-1,0],[0,19,0],[0,13,0],[0,7,-1],[0,7,1],
                          [0,16,2],[False,7,0],None):
                with patch.dict(self.chain[0],now=value):
                    self.assertFalse(checks.field_response(s,1,paid=paid),value)
            for field,value in (("face_up",False),("card_id",999),("index",1)):
                with patch.dict(self.board["cards"][0],{field:value}):
                    self.assertFalse(checks.field_response(s,1,paid=paid))
            for size in (0,2):
                self.board["counts"][0][7] = size
                self.assertFalse(checks.field_response(s,1,paid=paid))

    def test_the_battle_timing_must_match_the_actual_activation(self):
        for paid in (False,True):
            s = self.prepare(paid)
            mark = 1+int(paid)
            s.battle_steps = {mark:(3,1)}
            self.assertFalse(checks.field_response(s,1,paid=paid))
            self.board["phase"] = 3
            engine = s.e.side_effect
            s.e.side_effect = lambda fn,*args:3 if fn=="DuelGetCurrentPhase" else engine(fn,*args)
            for other in ((2,0),(3,2)):
                with patch.object(checks.d,"battle_step",return_value=other):
                    self.assertFalse(checks.field_response(s,1,paid=paid))
            with patch.object(checks.d,"battle_step",return_value=(3,1)):
                self.assertEqual(checks.field_response(s,1,paid=paid),3)
                s.battle_steps.clear()
                self.assertFalse(checks.field_response(s,1,paid=paid))

    def test_exposed_monster_requires_the_same_lower_link_and_current_window(self):
        s = self.prepare(False)
        self.assertEqual(checks.field_response(s,1,paid=False),3)
        for obj,key,val in ((self.chain[0],"now",[0,9,0]),(self.chain[0],"effect",12),
                            (self.chain[1],"state",1),(self.chain[1],"targets",[[1,2,0]]),
                            (self.board,"my_player",1),(self.board["cards"][1],"face_up",False),
                            (self.facts,"happened",[]),(self.facts,"locked",[[0,9,0]]),
                            (s.asked[0],"end",2)):
            with patch.dict(obj,{key:val}):
                self.assertFalse(checks.field_response(s,1,paid=False),key)
        s.uids[0] = 4
        self.assertFalse(checks.field_response(s,1,paid=False))
