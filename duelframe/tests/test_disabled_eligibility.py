"""A public cost or targeting receipt can precede a disabled resolution."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.base import DECK, EXTRA, GRAVE, HAND, OUT, LARGE, MONSTER
from duelframe.shadow.shadow import Shadow


def at(p,z,index=0):
    return 1<<14 | index<<6 | z<<1 | p


class Disabled(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = 1,0,0,0
        s.public = SimpleNamespace(shown={DECK: ({},{}), EXTRA: ({},{})},
                                   activating=None,chain=[],resolving=None,locked=[])
        s.excluded,s.stats = {},Counter()
        self.cards = {3:51,5:52,7:53,9:54,11:MONSTER,13:MONSTER,15:LARGE,17:LARGE}
        self.fields = {(1,4,0):3,(1,3,0):5,(1,9,0):7}
        self.piles = {DECK:[11],HAND:[13],EXTRA:[15,17],GRAVE:[9],OUT:[]}
        s.pile = lambda p,z:self.piles[z]
        s.uid = lambda p,z,i:self.fields.get((p,z,i),0)
        s.card,s.loose,s.way,s.first = self.cards.get,lambda u:u in (11,13,15,17),lambda u:0,lambda mid:mid
        self.closed,self.open_hand = set(),set()
        def read(fn,p,z,*slot):
            if fn == "DuelGetCardNum":
                return len(self.piles[z]) if z in self.piles else int((p,z,0) in self.fields)
            if fn == "DuelGetCardFace":
                return int(z < HAND and z not in self.closed)
            if fn == "DuelGetHandCardOpen":
                return int(z in self.open_hand)
            self.fail(fn)
        s.e = Mock(side_effect=read)
        s.e.basic.return_value = [0]*10+[3]
        s.seat = SimpleNamespace(stays={9:(4,1,GRAVE,54)})
        s.arrivals = SimpleNamespace(by_row={})
        self.facts = dict(chain=[],pile_refs=[],hand=[],extra=[],pile_names=[])
        self.board = dict(my_player=0,counts=[[0]*18 for _ in range(2)],cards=[])
        packet = dict(frame=dict(board=self.board),facts=self.facts)
        s.asked = [dict(end=0,said=[packet])]
        maps = patch.multiple(checks,PRINTED={51:(33,1,2,3),53:(2,0,0,0)},CARD_TYPES={51:1,52:1,53:2,54:2},
                              SERIES={51:{7},53:{7},54:{7}},FUSION_GROUPS={7:{91,92}},
                              MONSTER_TRAITS={51:(1,2,3,0,0),52:(1,2,3,11,22)},
                              NORMAL_TRAITS={61:(1,2,3,0,0)},XYZ_PRODUCTS={(7,4):{81,82}},
                              XYZ_LISTED={},XYZ_RANKS={51:3})
        maps.start()
        self.addCleanup(maps.stop)

    def prepare(self,zone,mid,steps,prefix=(),tail=()):
        s = self.s
        n = len(prefix)
        link = [257,zone,1,mid]
        s.want = [*prefix,["CardHappen",at(1,zone),mid,11<<16,mid],*steps,["ChainSet",*link],
                  ["ChainRun",*link],["CardDisable",0,0,1,mid],["ChainEnd",*link],*tail]
        s.uids = [0]*len(s.want)
        s.uids[n] = s.uid(1,zone,0)
        s.asked[0]["end"] = len(s.want)
        counts = self.board["counts"][1]
        self.board["cards"] = []
        def place(z,i,card):
            self.board["cards"].append(dict(player=1,locate=z,index=i,card_id=card,face_up=True))
        for (_,z,i),u in self.fields.items():
            counts[z] = 1
            place(z,i,self.cards[u])
        for z,order in self.piles.items():
            counts[z] = len(order)
            if z in (GRAVE,OUT):
                for i,u in enumerate(order):
                    place(z,i,self.cards[u])
        if steps[-1][0]=="CardMove":
            _,_,old,new,card = steps[-1]
            src,dst = old>>1&31,new>>1&31
            self.board["cards"] = [c for c in self.board["cards"] if c["locate"]!=src]
            counts[src] -= 1
            place(dst,counts[dst],card)
            counts[dst] += 1
        s.cursor = n
        s.public.activating = None
        if steps[-1][0]=="CardLockon":
            marker = n+len(steps)
            s.arrivals.by_row[marker] = s.seat.stays[9]
            self.facts["pile_refs"] = [[marker,4]]
        return lambda: checks.disabled_classes(s,s.cursor,len(s.want))

    def test_paying_monster_and_recruit_need_no_specific_summon_prefix(self):
        for prefix in ([],[["ChainEnd",257,1,1,77],["CardHappen",36,88,0,88],["CardMove",9<<16,30,26,63]]):
            s = self.s
            read = self.prepare(4,51,[["CardMove",1<<24,at(1,3),at(1,OUT),52]],prefix,
                                [["PhaseChange",1,5,0,0],["TurnChange",0,0,0,0]])
            self.assertEqual(read(),{11:61})
            s.cursor += 1
            self.assertFalse(read())
            s.public.activating = dict(player=1,uid=3,zone=4,card=51,effect=11)
            self.assertEqual(read(),{11:61})
            with patch.dict(s.public.activating,uid=5):
                self.assertFalse(read())
            with patch.dict(s.public.shown[DECK][1],{11:0}):
                self.assertFalse(read())
            with patch.dict(s.excluded,{(s.cursor,11):True}):
                self.assertFalse(read())
            with patch.dict(checks.MONSTER_TRAITS,{52:(1,4,3,11,22)}):
                self.assertFalse(read())
            s.cursor += 1
            self.assertFalse(read())

    def test_no_extra_or_hand_identity_outside_proved_window(self):
        s = self.s
        read = self.prepare(4,51,[["CardMove",1<<24,at(1,9),at(1,GRAVE,1),53]])
        self.assertEqual(read(),{13:61})
        self.assertEqual(checks.constraints(s),{13:61})
        with patch.dict(self.facts,hand=[[0,77]]):
            self.assertFalse(checks.constraints(s))
        for zone in (4,HAND,GRAVE):
            self.board["counts"][1][zone] -= 1
            self.assertFalse(checks.constraints(s))
            self.board["counts"][1][zone] += 1
        with patch.dict(self.board["cards"][-1],card_id=91):
            self.assertFalse(checks.constraints(s))
        # The slot lookup can return a stale handle when the count is zero.
        reader = s.e.side_effect
        s.e.side_effect = lambda fn,*a: 0 if fn=="DuelGetCardNum" and a==(1,9) else reader(fn,*a)
        self.assertFalse(checks.constraints(s))
        s.e.side_effect = reader
        for i,k,v in ((0,2,50),(1,2,at(0,9)),(1,3,at(1,GRAVE,2)),(2,3,2),
                      (3,2,1),(4,0,"ChainStep"),(4,4,52),(5,3,2)):
            saved = s.want[i][k]
            s.want[i][k] = v
            self.assertFalse(read())
            s.want[i][k] = saved
        for zone in (4,9):
            self.closed.add(zone)
            self.assertFalse(read())
            self.closed.clear()
        self.open_hand.add(0)
        self.assertFalse(read())
        self.open_hand.clear()
        with patch.dict(self.cards,{13:61}):
            self.assertFalse(read())
        s.public.chain = [dict(number=1)]
        self.assertFalse(read())
        s.public.chain.clear()
        self.assertFalse(checks.disabled_classes(s,0,len(s.want)-1))

    def test_only_the_recorded_target_can_leave_before_the_next_question(self):
        s = self.s
        self.cards[19] = 54
        self.piles[GRAVE].append(19)
        s.seat.stays[19] = (6,1,GRAVE,54)
        with patch.dict(checks.PRINTED,{51:(97,1,2,3)}):
            self.prepare(4,51,[["LifeDamage",1,-500,513,0],["LifeDamage",1,-500,512,0],
                               ["CardLockon",1,GRAVE|1<<8,0,0]],
                         tail=[["CardMove",0,at(1,GRAVE,1),at(1,1),54]])
            self.board["counts"][1][GRAVE] -= 1
            self.board["cards"].pop()
            self.board["cards"].append(dict(player=1,locate=1,index=0,card_id=54,face_up=True))
            self.board["counts"][1][1] = 1
            for u in (9,19):
                s.arrivals.by_row[8] = s.seat.stays[u]
                self.facts["pile_refs"] = [[3,4],[8,s.seat.stays[u][0]]]
                self.assertEqual(checks.constraints(s),{15:91,17:92} if u==9 else {})

    def test_rank_and_fusion_use_the_exact_public_grave_stay(self):
        s = self.s
        lock = ["CardLockon",1,GRAVE,0,0]
        with patch.dict(checks.CARD_TYPES,{54:1}):
            read = self.prepare(9,53,[lock],[["CardFlipTurn",at(1,9),1,0,53]])
            self.assertEqual(read(),{15:81,17:82})
            self.closed.add(9)
            s.cursor = 0
            self.assertEqual(read(),{15:81,17:82})
            self.closed.clear()
            self.assertFalse(read())
        with patch.dict(checks.PRINTED,{51:(97,1,2,3)}):
            read = self.prepare(4,51,[["LifeDamage",1,-500,513,0],["LifeDamage",1,-500,512,0],lock])
            self.assertEqual(read(),{15:91,17:92})
            self.assertEqual(checks.constraints(s),{15:91,17:92})
            for z in (4,GRAVE,EXTRA):
                self.board["counts"][1][z] = 0
                self.assertFalse(checks.constraints(s))
                self.board["counts"][1][z] = len(self.piles.get(z,[0]))
            with patch.dict(self.facts,extra=[[1,0,91]]):
                self.assertFalse(checks.constraints(s))
            with patch.dict(self.facts,pile_names=[[1,GRAVE,0,54,55,77]]):
                self.assertFalse(checks.constraints(s))
            with patch.dict(self.board["cards"][-1],card_id=53):
                self.assertFalse(checks.constraints(s))
            with patch.dict(s.seat.stays,{9:(8,1,GRAVE,54)}):
                self.assertFalse(read())
            with patch.dict(s.public.shown[EXTRA][1],{15:0}):
                self.assertFalse(read())
            with patch.dict(self.facts,pile_refs=[[3,8]]):
                self.assertFalse(read())
            self.s.want[2][2] = -400
            self.assertFalse(read())
