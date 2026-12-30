"""A paid response is visible before any subsequent summon or choice."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow import eligibility as el
from duelframe.shadow.base import EXTRA,GRAVE,LARGE
from duelframe.shadow.shadow import Shadow


class MaterialResponse(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,11,1
        self.cards = {1:71,3:72,5:73,7:74,9:75,10:76,11:LARGE,13:LARGE}
        self.zones = {(1,GRAVE):[1,3,7],(1,EXTRA):[11,13],(1,6):[5],(0,10):[10],(1,9):[9]}
        s.card = self.cards.get
        s.pile = lambda p,z:list(self.zones.get((p,z),()))
        s.uid = lambda p,z,i:self.zones[p,z][i]
        s.way,s.loose,s.excluded = lambda uid:0,lambda uid:uid in (11,13),{}
        def engine(op,*args):
            if op=="DuelGetCardNum":
                return len(s.pile(*args))
            if op=="DuelGetCardFace":
                return int(args[:2] not in ((1,EXTRA),(1,9)))
            return {"DuelGetCurrentPhase":2,"DuelWhichTurnNow":1,"DuelGetTurnNum":3}[op]
        s.e = engine
        self.lower = [
            dict(number=1,player=1,uid=5,zone=6,card=73,effect=11,state=0,
                 targets=[dict(uid=7,slot=(1,GRAVE,2))]),
            dict(number=2,player=0,uid=10,zone=10,card=76,effect=11,state=0,
                 targets=[dict(uid=5,slot=(1,6,0))])]
        s.public = SimpleNamespace(chain=self.lower,activating=None,resolving=None,locked=[],shown={EXTRA:({},{})})
        s.want = [["CardMove",0,16393,16481,71],["CardMove",0,16397,16545,72],
                  ["CardMove",3<<16,29,16397,73],["RunSpSummon",16397,0,0,73],
                  ["CutinSuccess",1,0,2053,73],["CardHappen",16397,73,11<<16,73],
                  ["CardLockon",1,528,0,0],["ChainSet",257,6,1,73],
                  ["CardHappen",16404,76,11<<16,76],["CardLockon",1,6,0,0],["ChainSet",0,10,2,76],
                  ["CardHappen",16397,73,12<<16,73],["CardMove",1<<24,19,16609,75],["ChainSet",257,6,3,73]]
        s.uids = [1,3,5,5,5,5,7,5,10,5,10,0,0,0]
        s.arrivals = SimpleNamespace(entered={1:1,2:2},by_row={6:(3,1,GRAVE,74)})
        s.seat = SimpleNamespace(stays={1:(1,1,GRAVE,71),3:(2,1,GRAVE,72),7:(3,1,GRAVE,74)})
        self.cells = [dict(player=p,locate=z,index=i,card_id=self.cards[u],face_up=True)
                      for (p,z),group in self.zones.items() if (p,z) not in ((1,EXTRA),(1,9))
                      for i,u in enumerate(group)]
        self.cells.append(dict(player=1,locate=GRAVE,index=3,card_id=75,face_up=True))
        counts = [[0]*18 for _ in (0,1)]
        counts[1][6],counts[0][10],counts[1][GRAVE],counts[1][EXTRA] = 1,1,4,2
        self.board = dict(my_player=0,turn=3,phase=2,turn_player=1,counts=counts,cards=self.cells)
        self.frame = dict(board=self.board,window="RunDialog",subtype=4)
        self.chain = [dict(number=1,player=1,zone=6,card=73,effect=11,state=0,targets=[[1,16,2]],now=[1,6,0]),
                      dict(number=2,player=0,zone=10,card=76,effect=11,state=0,targets=[[1,6,0]],now=[0,10,0]),
                      dict(number=3,player=1,zone=6,card=73,effect=12,state=0,targets=[],now=[1,6,0])]
        ask = ["RunDialog",4,1,3]
        self.facts = dict(chain=self.chain,activating=None,resolving=None,locked=[],ask=ask,extra=[],
                          happened=[dict(player=1,zone=6,turn=3,card=73,effect=12)])
        s.asked = [dict(end=9),dict(ask=ask,end=14,said=[dict(frame=self.frame,facts=self.facts)])]
        classes = patch.multiple(el,SYNCHROS={72,73},TUNERS={72},CARD_TYPES={75:4,73:1,72:1})
        classes.start()
        self.addCleanup(classes.stop)

    def test_no_later_summon_name_or_choice_is_needed(self):
        s = self.s
        self.assertEqual(el.repeat_payment(s,11,14),{11:72})
        s.want.append(["ChainRun",257,6,3,73])
        self.assertEqual(el.repeat_payment(s,11,14),{11:72})
        self.assertFalse(el.repeat_payment(s,12,14))
        s.cursor,s.uids[11] = 12,5
        s.public.activating = dict(player=1,zone=6,card=73,effect=12,uid=5)
        self.assertEqual(el.repeat_payment(s,12,14),{11:72})
        self.assertFalse(el.repeat_payment(s,13,14))
        self.assertEqual(self.cards[11],LARGE)

    def test_no_material_or_prior_target_can_be_replaced(self):
        s = self.s
        for i,j in ((1,3),(2,4),(3,1),(4,4),(10,3),(11,3),(12,1),(12,2),(12,3),(13,3)):
            s.want[i][j] ^= 1
            self.assertFalse(el.repeat_payment(s,11,14),(i,j))
            s.want[i][j] ^= 1
        for table,changes in ((s.arrivals.entered,{2:4}),(self.chain[0],dict(effect=12)),
                              (self.lower[0]["targets"][0],dict(uid=3)),(self.chain[1],dict(targets=[])),
                              (self.chain[2],dict(zone=4)),(self.board,dict(turn=4)),(self.cells[-1],dict(card_id=91)),
                              (self.facts,dict(locked=[[1,6,0]])),(s.asked[0],dict(end=11))):
            with patch.dict(table,changes):
                self.assertFalse(el.repeat_payment(s,11,14),changes)
        s.excluded[11,11] = {72}
        s.public.shown[EXTRA][1][13] = 0
        self.assertFalse(el.repeat_payment(s,11,14))

    def test_all_materials_links_and_public_extra_slots_have_to_agree(self):
        s = self.s
        for i,j,delta in ((1,3,64*20),(0,3,64),(5,3,1<<16),(7,4,1)):
            s.want[i][j] += delta
            self.assertFalse(el.repeat_payment(s,11,14))
            s.want[i][j] -= delta
        old = s.want[0]
        s.want[0] = ["PhaseChange",1,2,0,0]
        self.assertFalse(el.repeat_payment(s,11,14))
        s.want[0] = old
        with patch.dict(self.lower[0],effect=0),patch.dict(self.chain[0],effect=0):
            self.assertFalse(el.repeat_payment(s,11,14))
        for zone in (EXTRA,9):
            self.cells.append(dict(player=1,locate=zone,index=0,card_id=99,face_up=zone==EXTRA))
            self.assertFalse(el.repeat_payment(s,11,14))
            self.cells.pop()
        with patch.dict(self.facts,extra=[[1,0,99]]):
            self.assertFalse(el.repeat_payment(s,11,14))
            self.assertFalse(el.constraints(s))
        with patch.dict(s.seat.stays,{11:(7,1,GRAVE,71),13:(8,1,GRAVE,72)}):
            self.assertFalse(el.repeat_payment(s,11,14))
            self.assertFalse(el.constraints(s))
        self.assertEqual(el.repeat_payment(s,11,14),{11:72})
        self.assertEqual(el.constraints(s),{11:72})
