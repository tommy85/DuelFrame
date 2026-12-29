"""An anonymous Level class is justified only by the complete public payment."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.piles import Arrivals
from duelframe.shadow.base import DECK, GRAVE, MONSTER
from duelframe.shadow.shadow import Shadow


class Levels(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = 0,1,0,0
        s.want = [["CardHappen",16392,71,12<<16,71],
                  ["CardMove",1<<24|8<<16,16384,16480,72],
                  ["CardMove",1<<24|8<<16,49160,16544,71],["ChainSet",0,4,1,71]]
        s.uids = [2,0,0,0]
        s.public = SimpleNamespace(chain=[],locked=[],resolving=None,activating=None,shown={DECK:[{},{}]})
        s.uid = lambda p,z,i:{(0,0,0):4,(0,4,0):2}.get((p,z,i),0)
        s.pile = lambda p,z:{GRAVE:[6],DECK:[8,10]}[z]
        s.loose,s.way,s.excluded = lambda u:u in (8,10),lambda u:0,set()
        s.card = {2:71,4:72,6:73,8:MONSTER,10:MONSTER}.get
        self.data = {0:[0]*6+[1,0,0,3],4:[0]*6+[1,0,0,2]}
        s.e = Mock(side_effect=lambda fn,*args:{"DuelWhichTurnNow":0,"DuelGetTurnNum":2,
                  "DuelGetCurrentPhase":2,"DuelGetCardFace":1,"DuelGetCardNum":1}[fn])
        s.e.basic.side_effect = lambda p,z,i:self.data[z]
        self.counts = [[0]*18,[0]*18]
        self.counts[0][DECK],self.counts[0][GRAVE] = 2,3
        self.cards = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=mid)
                      for i,mid in enumerate((73,72,71))]
        board = dict(my_player=1,turn=2,turn_player=0,phase=2,counts=self.counts,cards=self.cards)
        ask = ["RunDialog",4,1,3]
        self.chain = dict(number=1,player=0,zone=4,card=71,effect=12,state=0,now=[0,GRAVE,2],targets=[])
        self.facts = dict(ask=ask,chain=[self.chain],locked=[],activating=None,resolving=None,
                          happened=[dict(turn=2,player=0,zone=4,card=71,effect=12)])
        frame = dict(window="RunDialog",subtype=4,board=board)
        s.asked = [dict(ask=ask,end=4,said=[dict(frame=frame,facts=self.facts)])]
        catalogue = patch.multiple(checks,PRINTED={71:(33,1,4,1),72:(33,1,4,4)},
                                   RACES={1:4,2:8},NORMAL_TRAITS={81:(1,4,4,0,0),82:(1,4,5,0,0)})
        catalogue.start()
        self.addCleanup(catalogue.stop)

    def test_current_levels_and_visible_payments_determine_one_class(self):
        s = self.s
        self.assertEqual(checks.constraints(s),{8:82})
        s.cursor = 1
        self.assertFalse(checks.tribute_level(s,1,4))
        s.public.activating = dict(player=0,zone=4,uid=2,card=71,effect=12)
        self.assertEqual(checks.constraints(s),{8:82})
        self.data[0][9] = 2
        self.assertEqual(checks.constraints(s),{8:81})
        s.public.shown[DECK][0][8] = 0
        self.assertEqual(checks.constraints(s),{10:81})
        s.excluded.add((1,10))
        self.assertFalse(checks.constraints(s))
        s.uids[0] = 4
        self.assertFalse(checks.tribute_level(s,1,4))

    def test_each_tribute_has_its_own_movement_number_before_payment(self):
        s = self.s
        s.arrivals = Arrivals()
        s.arrivals.read(0, s.want, [])
        s.seat = SimpleNamespace(pile_serial=0, stays={}, pile_entry={})
        marks = self.facts["pile_names"] = [[0,GRAVE,1,72,99,1], [0,GRAVE,2,71,99,2]]
        self.assertEqual(checks.tribute_level(s,0,4),(4,5))
        marks[0][-1],marks[1][-1] = 2,1
        self.assertIsNone(checks.tribute_level(s,0,4))
        marks[0][-1],marks[1][-1] = 1,2
        self.assertEqual(checks.tribute_level(s,0,4),(4,5))
        self.assertEqual(s.seat.pile_serial,0)

    def test_anonymous_slots_cannot_overlap_the_field_or_grave(self):
        s = self.s
        for deck in ([0,8],[2,8],[4,8],[6,8],[8,8],[9,8]):
            with patch.object(s,"pile",lambda p,z:{GRAVE:[6],DECK:deck}[z]):
                self.assertIsNone(checks.tribute_level(s,0,4),deck)
                self.assertFalse(checks.constraints(s),deck)
        with patch.object(s,"pile",lambda p,z:{GRAVE:[8],DECK:[8,10]}[z]), \
                patch.dict(self.cards[0],card_id=MONSTER):
            self.assertFalse(checks.constraints(s))

    def test_wrong_group_zone_totals_and_old_observations_do_not_apply(self):
        s = self.s
        for i,j in ((0,1),(0,2),(0,3),(1,1),(1,2),(1,3),(2,3),(2,4),(3,1),(3,2),(3,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(checks.tribute_level(s,0,4),(i,j))
            s.want[i][j] ^= 1
        for obj,key,val in ((self.cards[1],"card_id",71),(self.cards[2],"face_up",False),
                            (self.facts,"happened",[]),(self.chain,"now",[0,GRAVE,1]),
                            (self.chain,"targets",[[0,GRAVE,2]])):
            with patch.dict(obj,{key:val}):
                self.assertIsNone(checks.tribute_level(s,0,4))
        for zone in (DECK,GRAVE,0,4):
            self.counts[0][zone] += 1
            self.assertIsNone(checks.tribute_level(s,0,4))
            self.counts[0][zone] -= 1
        for i,v in ((6,2),(9,0),(9,12)):
            before,self.data[0][i] = self.data[0][i],v
            self.assertIsNone(checks.tribute_level(s,0,4))
            self.data[0][i] = before
        self.data[0][6] = self.data[4][6] = 2
        self.assertIsNone(checks.tribute_level(s,0,4))
        self.data[0][6] = self.data[4][6] = 1
        self.assertIsNone(checks.tribute_level(s,0,3))
        self.assertEqual(checks.tribute_level(s,0,4),(4,5))
