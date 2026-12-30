"""An anonymous Level class is justified only by the complete public payment."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.piles import Arrivals
from duelframe.shadow.base import DECK, EXTRA, GRAVE, HAND, MONSTER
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

    def test_public_pendulum_and_grave_payments_use_independent_orders(self):
        s = self.s
        self.extra = [12,14]
        original = s.pile
        s.pile = lambda p,z:self.extra if z==EXTRA else original(p,z)
        s.card = {2:71,4:72,6:73,8:MONSTER,10:MONSTER,12:80,14:74}.get
        s.e.side_effect = lambda fn,*args:(
            len(self.extra) if fn=="DuelGetCardNum" and args[1]==EXTRA else
            int(args[2]==1) if fn=="DuelGetCardFace" and args[1]==EXTRA else
            {"DuelWhichTurnNow":0,"DuelGetTurnNum":2,"DuelGetCurrentPhase":2,"DuelGetCardFace":1,"DuelGetCardNum":1}[fn])
        self.facts["extra"] = [[0,1,74],[0,2,72]]
        self.counts[0][EXTRA] = 3
        self.counts[0][GRAVE] = 2
        self.cards.pop(1)
        self.cards[-1]["index"] = 1
        self.chain["now"] = [0,GRAVE,1]
        s.want[1][3] = 1<<14 | 2<<6 | EXTRA<<1
        s.want[2][3] = 1<<14 | 1<<6 | GRAVE<<1
        self.assertIsNone(checks.tribute_level(s,0,4))
        checks.PRINTED[72] = (0x1000021,1,4,4)
        self.assertEqual(checks.tribute_level(s,0,4),(4,5))
        for obj,key,value in ((self.extra,0,2),(self.extra,0,14),(self.extra,0,10),
                              (self.facts["extra"][0],2,72),(self.facts["extra"][1],2,71),
                              (self.facts["extra"][1],1,1),(self.counts[0],EXTRA,4),
                              (self.chain,"now",[0,GRAVE,2]),(s.want[1],3,2<<6 | EXTRA<<1),
                              (s.want[2],3,1<<14 | 2<<6 | GRAVE<<1)):
            old,obj[key] = obj[key],value
            self.assertIsNone(checks.tribute_level(s,0,4))
            obj[key] = old

    def sent(self):
        s = self.s
        s.cursor = 1
        s.public.activating = dict(player=0,zone=4,uid=2,card=71,effect=12)
        s.want[1:3] = [["CardMove",1<<24,26,16480,71],["CardMove",1<<24,49160,16544,71]]
        self.zone = {GRAVE:[6],HAND:[4],DECK:[8,10]}
        s.pile = lambda p,z:self.zone[z]
        s.card = {2:71,4:71,6:73,8:MONSTER,10:MONSTER}.get
        s.real = s.card
        self.cards[1]["card_id"] = 71
        self.facts["said"] = dict(text=58,mix=[])
        s.uid = lambda p,z,i:2 if z==4 else self.zone[z][i]
        s.e.side_effect = lambda fn,*args: (len(self.zone.get(args[1],[2])) if fn=="DuelGetCardNum" else
            {"DuelWhichTurnNow":0,"DuelGetTurnNum":2,"DuelGetCurrentPhase":2,"DuelGetCardFace":1}[fn])
        change = patch.multiple(checks,MONSTER_TRAITS={71:(1,4,2,0,0)},NORMAL_TRAITS={82:(1,4,4,0,0),83:(1,4,2,0,0)})
        change.start()
        self.addCleanup(change.stop)
        return s

    def test_hand_and_field_namesakes_contribute_their_own_printed_levels(self):
        s = self.sent()
        self.assertEqual(checks.original_level_payment(s,1,4),{8:82})
        self.zone[GRAVE].append(self.zone[HAND].pop())
        s.uids[1],s.cursor = 4,2
        self.assertEqual(checks.original_level_payment(s,2,4),{8:82})
        s.uids[1] = 2
        self.assertFalse(checks.original_level_payment(s,2,4))

    def test_source_alone_and_no_public_evidence_beyond_the_link(self):
        s = self.sent()
        del s.want[1]
        del self.cards[1]
        self.cards[1]["index"] = 1
        self.counts[0][HAND],self.counts[0][GRAVE] = 1,2
        self.chain["now"][-1] = 1
        s.want[1][3] = 16480
        s.asked[0]["end"] = 3
        self.assertEqual(checks.original_level_payment(s,1,3),{8:83})
        self.assertFalse(checks.original_level_payment(s,1,2))
        s.public.shown[DECK][0][8] = 0
        self.assertEqual(checks.original_level_payment(s,1,3),{10:83})
        s.excluded.add((1,10))
        self.assertFalse(checks.original_level_payment(s,1,3))

    def test_two_copies_from_hand_zero_keep_distinct_public_stays(self):
        s = self.sent()
        self.zone[HAND].append(12)
        s.card = {2:71,4:71,6:73,8:MONSTER,10:MONSTER,12:71}.get
        s.real = s.card
        s.want.insert(2,["CardMove",1<<24,26,16544,71])
        s.want[3][3] += 64
        self.cards.append(dict(player=0,locate=GRAVE,index=3,face_up=True,card_id=71))
        self.counts[0][GRAVE] += 1
        self.chain["now"][-1] = 3
        s.asked[0]["end"] = 5
        s.arrivals = Arrivals()
        s.arrivals.read(0,s.want,[])
        s.seat = SimpleNamespace(pile_serial=0,stays={},pile_entry={})
        marks = self.facts["pile_names"] = [[0,GRAVE,k,71,77,k] for k in (1,2,3)]
        with patch.dict(checks.NORMAL_TRAITS,{84:(1,4,6,0,0)}):
            self.assertEqual(checks.original_level_payment(s,1,5),{8:84})
            marks[1][-1] = 1
            self.assertFalse(checks.original_level_payment(s,1,5))
            marks[1][-1] = 2
            self.zone[GRAVE].append(self.zone[HAND].pop(0))
            s.uids[1],s.cursor = 4,2
            s.seat.pile_serial,s.seat.stays,s.seat.pile_entry = 1,{4:(1,0,GRAVE,71)},{4:1}
            self.assertEqual(checks.original_level_payment(s,2,5),{8:84})
            marks[0][-1],marks[1][-1] = 2,1
            self.assertFalse(checks.original_level_payment(s,2,5))

    def test_payment_has_one_origin_per_public_card_and_an_independent_deck(self):
        s = self.sent()
        for i,k in ((0,1),(1,1),(1,2),(2,4),(2,2),(2,3),(3,3)):
            s.want[i][k] ^= 2
            self.assertFalse(checks.original_level_payment(s,1,4))
            s.want[i][k] ^= 2
        for obj,change in ((self.chain,dict(targets=[[0,4,0]])),(self.chain,dict(now=[0,GRAVE,1])),
                           (self.facts,dict(happened=[])),(self.facts,dict(said=None)),
                           (self.cards[1],dict(face_up=False)),(self.zone,{DECK:[2,8]}),
                           (self.zone,{DECK:[4,8]}),(self.zone,{DECK:[8,8]})):
            with patch.dict(obj,change):
                self.assertFalse(checks.original_level_payment(s,1,4))
        with patch.object(s,"real",lambda u:0):
            self.assertFalse(checks.original_level_payment(s,1,4))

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
