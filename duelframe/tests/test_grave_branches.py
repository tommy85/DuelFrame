"""A public branch can precede several sequential graveyard locks."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.base import EXTRA, GRAVE, LARGE
from duelframe.shadow.shadow import Shadow


class GraveBranches(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him, s.me, s.next, s.cursor = 1,0,0,0
        s.excluded = set()
        s.loose, s.way, s.first = lambda u: u in (13,15,17), lambda u:0, lambda mid:mid
        def engine(fn,*args):
            if fn == "DuelGetTurnNum":
                return 2
            if fn == "DuelGetCardNum":
                return int(args == (1,9))
            if fn == "DuelGetCardFace":
                return int(args == (1,9,0) and s.cursor >= 2)
            return 0
        s.e = Mock(side_effect=engine)
        self.cards = {3:41, 5:51, 7:52, 9:53, 11:54, 13:LARGE, 15:LARGE, 17:LARGE}
        self.pile = [5,7,9,11]
        self.extra = [13,15,17]
        s.pile = lambda p,z: {GRAVE:self.pile,EXTRA:self.extra}[z]
        s.uid = lambda p,z,i: 3 if (p,z,i) == (1,9,0) else 0
        s.card = self.cards.get
        s.public = SimpleNamespace(shown={EXTRA:[{},{}]},activating=None,resolving=None,chain=[],locked=[])
        s.seat = SimpleNamespace(stays={u:(u,1,GRAVE,self.cards[u]) for u in self.pile})
        s.arrivals = SimpleNamespace(by_row={k:s.seat.stays[u] for k,u in enumerate((11,5,7),3)})
        s.want = [["CardFlipTurn",16403,1,0,41],["CardHappen",16403,41,11<<16,41],
                  ["RunDialog",1,4,1<<16|41,0],*[["CardLockon",1,784,0,0] for _ in range(3)],
                  ["ChainSet",257,9,1,41]]
        s.uids = [0,3,0,11,5,7,3]
        ask = ["RunDialog",4,1,3]
        link = dict(number=1,player=1,zone=9,effect=11,card=41,state=0,targets=[[1,GRAVE,3]],now=[1,9,0])
        self.facts = dict(ask=ask,chain=[link],locked=[],activating=None,resolving=None,extra=[],
                          happened=[dict(turn=2,player=1,zone=9,card=41,effect=11)],
                          pile_refs=[[3,11],[4,5],[5,7]])
        self.visible = [dict(player=1,locate=GRAVE,index=i,face_up=True,card_id=mid)
                        for i,mid in enumerate((53,54,51,52))]
        self.visible.append(dict(player=1,locate=9,index=0,face_up=True,card_id=41))
        counts = [[0]*18,[0]*18]
        counts[1][9],counts[1][EXTRA],counts[1][GRAVE] = 1,3,4
        board = dict(my_player=0,turn=2,cards=self.visible,counts=counts)
        packet = dict(frame=dict(board=board,window="RunDialog",subtype=4),facts=self.facts)
        s.asked = [dict(end=7,ask=ask,said=[packet])]
        self.active = dict(player=1,zone=9,uid=3,card=41,effect=11)
        catalogue = patch.multiple(checks,CARD_TYPES={41:4},PRINTED={51:(1,1,1,3),52:(1,1,1,3),
                                  54:(1,1,1,3),62:(0x2001,1,1,6),63:(0x2001,1,1,9)},
                                  SERIES={k:{25} for k in (41,51,52,54,62,63)},
                                  XYZ_PRODUCTS={(25,3):{61,64}},SYNCHROS={62,63},TUNERS={51,52})
        catalogue.start()
        self.addCleanup(catalogue.stop)

    def test_the_public_branch_stays_available_through_all_three_selections(self):
        s = self.s
        for i in range(6):
            s.cursor = i
            if i == 2:
                s.public.activating = self.active
            if i > 3:
                u = s.uids[i-1]
                s.public.locked.append(dict(slot=(1,GRAVE,3),uid=u))
                self.pile.remove(u)
                self.pile.append(u)
            self.assertEqual(checks.constraints(s),{13:61,15:62,17:64},i)
        s.uids[4] = 7
        self.assertFalse(checks.grave_branches(s,5,7))
        s.uids[4] = 5
        s.public.locked.reverse()
        self.assertFalse(checks.grave_branches(s,5,7))
        s.public.locked.reverse()
        s.cursor = 6
        self.assertFalse(checks.grave_branches(s,6,7))

    def test_sequential_locks_in_response_to_a_targeting_link(self):
        s = self.s
        earlier = dict(number=1,player=0,zone=6,effect=11,card=42,state=0)
        target = dict(slot=(1,6,0),uid=21)
        s.public.chain = [dict(earlier,uid=20,targets=[target])]
        self.facts["chain"][0]["number"] = 2
        shown = dict(earlier,now=[0,6,0],targets=[[1,6,0]])
        self.facts["chain"].insert(0,shown)
        s.want[-1][3] = 2
        s.want.insert(0,["ChainSet",0,6,1,42])
        s.uids.insert(0,20)
        s.asked[0]["end"] += 1
        s.arrivals.by_row = {k+1:v for k,v in s.arrivals.by_row.items()}
        for row in self.facts["pile_refs"]:
            row[0] += 1
        board = s.asked[0]["said"][0]["frame"]["board"]
        self.cards.update({20:42,21:43})
        for p in (0,1):
            board["counts"][p][6] = 1
            self.visible.append(dict(player=p,locate=6,index=0,face_up=True,card_id=42+p))
        base,slot = s.e.side_effect,s.uid
        s.e.side_effect = lambda fn,*args: (1 if fn in ("DuelGetCardNum","DuelGetCardFace")
                                           and args[1] == 6 else base(fn,*args))
        s.uid = lambda p,z,i: 20+p if z==6 else slot(p,z,i)
        s.cursor = 1
        self.assertEqual(checks.constraints(s),{13:61,15:62,17:64})
        s.cursor,s.public.activating = 3,self.active
        self.assertEqual(checks.constraints(s),{13:61,15:62,17:64})
        def protected(uid):
            if uid in (21,23):
                self.fail("read a hidden or stale target")
            return self.cards.get(uid)
        with patch.object(s,"card",protected):
            with patch.dict(target,uid=23):
                self.assertFalse(checks.constraints(s))
            with patch.dict(self.visible[-1],face_up=False):
                self.assertFalse(checks.constraints(s))
            with patch.dict(self.visible[-1],card_id=0):
                self.assertFalse(checks.constraints(s))
            current = s.e.side_effect
            s.e.side_effect = lambda fn,*a: 0 if fn=="DuelGetCardFace" and a==(1,6,0) else current(fn,*a)
            self.assertFalse(checks.constraints(s))
            s.e.side_effect = current
        for obj,change in ((shown,dict(effect=12)),(shown,dict(state=1)),(shown,dict(targets=[])),
                           (target,dict(uid=23)),(s.public.chain[0],dict(uid=22))):
            with patch.dict(obj,change):
                self.assertFalse(checks.constraints(s))
        for i in (5,6):
            s.cursor = i
            previous = s.uids[i-1]
            s.public.locked.append(dict(slot=(1,GRAVE,3),uid=previous))
            self.pile.remove(previous)
            self.pile.append(previous)
            self.assertEqual(checks.constraints(s),{13:61,15:62,17:64})
        s.uids[0] = 22
        self.assertFalse(checks.constraints(s))

    def test_existing_products_are_kept_and_protected_slots_are_never_replaced(self):
        s = self.s
        self.cards[13] = 61
        self.assertEqual(checks.grave_branches(s,0,7),{15:62,17:64})
        s.public.shown[EXTRA][1][17] = 2
        self.assertFalse(checks.grave_branches(s,0,7))
        s.public.shown[EXTRA][1].clear()
        s.excluded.add((0,15))
        self.assertFalse(checks.grave_branches(s,0,7))

    def test_an_announced_trap_must_have_turned_face_up(self):
        s = self.s
        s.cursor, s.public.activating = 2,self.active
        board = s.asked[0]["said"][0]["frame"]["board"]
        self.assertTrue(checks.grave_branches(s,2,7))
        board["counts"][1][9] = 0
        self.assertFalse(checks.grave_branches(s,2,7))
        board["counts"][1][9] = 1
        old = s.e.side_effect
        for fn in ("DuelGetCardNum","DuelGetCardFace","DuelGetTurnNum"):
            s.e.side_effect = lambda name,*args: 0 if name == fn else old(name,*args)
            self.assertFalse(checks.grave_branches(s,2,7))
        s.e.side_effect = old
        s.cursor, s.public.activating = 1,None
        self.assertTrue(checks.grave_branches(s,1,7))
        s.e.side_effect = lambda name,*args: 1 if name=="DuelGetCardFace" and args==(1,9,0) else old(name,*args)
        self.assertTrue(checks.grave_branches(s,1,7))
        s.cursor = 0
        self.assertFalse(checks.grave_branches(s,0,7))

    def test_visible_extra_slots_must_agree_and_are_not_available(self):
        s = self.s
        self.facts["extra"] = [[1,0,88]]
        self.assertFalse(checks.grave_branches(s,0,7))
        self.extra.insert(0,19)
        self.cards[19] = 88
        s.asked[0]["said"][0]["frame"]["board"]["counts"][1][EXTRA] = 4
        old = s.e.side_effect
        s.e.side_effect = lambda name,*args: 1 if name=="DuelGetCardFace" and args==(1,EXTRA,0) else old(name,*args)
        self.assertEqual(checks.grave_branches(s,0,7),{13:61,15:62,17:64})
        for wrong in (None,[],[[1,1,88]],[[1,0,89]],[[1,0,88],[1,0,88]],[[1,0]]):
            with patch.dict(self.facts,extra=wrong):
                self.assertFalse(checks.grave_branches(s,0,7))

    def test_require_public_order_chain_and_class_agreement(self):
        s = self.s
        for i,j in ((0,1),(0,2),(1,2),(2,1),(2,3),(3,2),(4,3),(5,2),(6,2),(6,3),(6,4)):
            s.want[i][j] ^= 1
            self.assertFalse(checks.grave_branches(s,0,7),(i,j))
            s.want[i][j] ^= 1
        with patch.dict(self.facts,pile_refs=[[3,5],[4,11],[5,7]]):
            self.assertFalse(checks.grave_branches(s,0,7))
        with patch.dict(self.facts["chain"][0],targets=[[1,GRAVE,1]]):
            self.assertFalse(checks.grave_branches(s,0,7))
        with patch.dict(self.visible[2],card_id=52):
            self.assertFalse(checks.grave_branches(s,0,7))
        with patch.dict(checks.SERIES,{52:{27}}):
            self.assertFalse(checks.grave_branches(s,0,7))
        with patch.dict(checks.PRINTED,{51:(1,1,1,4)}):
            self.assertFalse(checks.grave_branches(s,0,7))
        s.public.activating = self.active
        self.assertFalse(checks.grave_branches(s,0,7))
        s.public.activating = None
        self.assertTrue(checks.grave_branches(s,0,7))
        s.asked[0]["end"] = 6
        self.assertFalse(checks.grave_branches(s,0,6))
