"""A published graveyard target can establish a temporary Synchro class."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.base import EXTRA, GRAVE, LARGE


class PublicMaterials(unittest.TestCase):
    def setUp(self):
        self.engine = Mock(return_value=0)
        self.engine.basic.return_value = [0] * 6 + [2]
        self.link = dict(number=1, state=0, card=42, zone=GRAVE, player=1, effect=11,
                         now=[1,GRAVE,1], targets=[[1,GRAVE,2]])
        self.visible = [dict(player=1,locate=GRAVE,index=i,face_up=True,card_id=mid)
                        for i,mid in enumerate((41,42,43))]
        self.counts = [[0]*18 for _ in range(2)]
        self.counts[1][GRAVE] = 3
        packet = dict(frame=dict(board=dict(cards=self.visible,counts=self.counts,my_player=0)),
                      facts=dict(chain=[self.link]))
        public = SimpleNamespace(activating=None,chain=[],resolving=None,shown={EXTRA:({}, {})})
        self.cards = {11:41, 13:42, 15:43, 17:LARGE}
        self.pile = {GRAVE:[11,15,13],EXTRA:[17]}
        self.s = SimpleNamespace(e=self.engine,me=0,him=1,public=public,next=0,cursor=0,excluded={},
                                 way=lambda uid:0,loose=lambda uid:uid==17,activation_at=lambda at:None,
                                 pile=lambda p,z:self.pile[z],card=self.cards.get,asked=[dict(end=3,said=[packet])],
                                 want=[["CardHappen",16545,42,11 << 16,42], ["CardLockon",1,528,0,0],
                                       ["ChainSet",257,GRAVE,1,42]])
        for name, value in dict(PRINTED={42:(0x1021, 1, 16, 2),43:(33, 1, 4, 6),44:(0x2021, 2, 16, 8)},
                                TUNERS={42},SYNCHROS={44}).items():
            fixed = patch.object(checks,name,value)
            fixed.start()
            self.addCleanup(fixed.stop)

    def test_changed_race_requires_same_visible_pair_and_total_levels(self):
        self.assertEqual(checks.constraints(self.s), {17:44})
        self.s.cursor, self.s.public.activating = 1, dict(uid=13)
        self.assertEqual(checks.constraints(self.s), {17:44})
        self.s.public.activating = dict(uid=11)
        self.assertFalse(checks.constraints(self.s))
        self.s.public.activating = None
        self.engine.basic.return_value[-1] = 1
        self.assertFalse(checks.constraints(self.s))
        self.engine.basic.return_value[-1] = 2
        checks.PRINTED[44] = (0x2021, 2, 16, 7)
        self.assertFalse(checks.constraints(self.s))

    def test_visible_pile_and_current_race_must_be_complete(self):
        self.visible.append(dict(self.visible[1], face_up=False))
        self.assertFalse(checks.constraints(self.s))
        self.visible.pop()
        board = self.s.asked[0]["said"][0]["frame"]["board"]
        for wrong in (None, [], [[],[0]], [[], [0]*16+[3.0]]):
            board["counts"] = wrong
            self.assertFalse(checks.constraints(self.s))
        board["counts"] = self.counts
        for wrong in (None, [], [0]*6, [0]*6+[999], [0]*6+[2.0]):
            self.engine.basic.side_effect = lambda p,z,i: wrong if i == 2 else [0]*6+[2]
            self.assertFalse(checks.constraints(self.s))

    def test_no_eligibility_with_broken_observation_or_unavailable_slot(self):
        for obj, key, replacement in ((self.link,"targets",[]), (self.link,"now",[1,GRAVE,2]),
                                      (self.link,"player",0), (self.link,"state",1), (self.link,"effect",12),
                                      (self.visible[2],"face_up",False), (self.visible[0],"card_id",0),
                                      (self.counts[1],GRAVE,4), (self.s.want[0],2,55), (self.s.want[1],3,1),
                                      (self.s.asked[0],"end",2), (self.pile[GRAVE],0,15), (self.cards,17,44)):
            with self.subTest(key=key, value=replacement):
                old, obj[key] = obj[key], replacement
                self.assertFalse(checks.constraints(self.s))
                obj[key] = old
        self.s.public.shown[EXTRA][1][17] = 0
        self.assertFalse(checks.constraints(self.s))
