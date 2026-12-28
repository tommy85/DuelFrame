"""Several selections can promote to the same public pile position."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow import piles
from duelframe.shadow.base import DECK,GRAVE,HAND,OUT


def source(zone,index):
    return 1 << 14 | index << 6 | zone << 1


@patch.dict(piles.CARD_TYPES,{101:1,102:1})
@patch.object(piles,"EXTRA_MONSTERS",frozenset())
class Collected(unittest.TestCase):
    def prepare(self, kind):
        z = OUT if kind==44 else GRAVE
        menu = [(101,14,z),(102,12,z),(101,10,z)]
        labels = {10:(1,0,z,101),12:(2,0,z,102),14:(3,0,z,101)}
        lock = ["CardLockon",0,2<<8|z,1,0]
        flags = 0 if kind==44 else 1<<26
        rows = [lock.copy(),lock.copy(),["CardMove",flags,source(z,2),2*DECK,101],
                ["CardMove",flags,source(z,1),2*DECK,102]]
        if not flags:
            rows.append(["DeckShuffle",0,0,0,0])
        rows += [["CardMove",3<<16,2*HAND,source(2,0),100],
                 ["RunSpSummon",source(2,0),0,0,100],["CutinSuccess",0,0,5,100]]
        state = {HAND:[20],z:[10,12,14]}
        def scalar(name,*args):
            if name=="DuelGetCardNum":
                return len(state.get(args[1],[]))
            return 2 if name=="DuelGetCurrentPhase" else 0
        s = SimpleNamespace(him=0,cursor=0,next=0,asked=[dict(end=len(rows))],want=rows,
            seat=SimpleNamespace(stays=labels),waiting=("RunList",0,kind,0,0),
            arrivals=SimpleNamespace(by_row={2:labels[10],3:labels[12]}),
            up=lambda p,i:True, pile=lambda p,z:state.get(z,[]),e=scalar,
            card=lambda u:100 if u==20 else labels[u][3],
            public=SimpleNamespace(resolving=None,activating=None,locked=[],chain=[],
                                   said=dict(text=76 if kind==44 else 78,mix=[])))
        return s,menu

    def test_return_the_highlighted_copies_in_receipt_order(self):
        s,menu = self.prepare(44)
        self.assertEqual(piles.selection(s,menu,2,2,True,[]),[2,1])
        self.assertEqual(piles.selection(s,menu[::-1],2,2,True,[]),[0,1])
        self.assertIsNone(piles.selection(s,menu,1,2,True,[]))
        self.assertIsNone(piles.selection(s,menu+[menu[2]],2,2,True,[]))
        s.up = lambda p,i:i!=0
        self.assertIsNone(piles.selection(s,menu,2,2,True,[]))

    def test_one_at_a_time_must_follow_the_proven_prefix(self):
        s,menu = self.prepare(39)
        self.assertEqual(piles.selection(s,menu,1,1,False,[]),[2])
        self.assertEqual(piles.selection(s,menu[:2],1,1,False,[10]),[1])
        self.assertIsNone(piles.selection(s,menu,1,1,False,[14]))
        self.assertIsNone(piles.selection(s,menu,1,1,False,[10,12]))
        s.asked[0]["end"] -= 1
        self.assertIsNone(piles.selection(s,menu,1,1,False,[]))
        s.asked[0]["end"] += 1
        for i,j in ((0,1),(1,2),(2,1),(2,2),(3,3),(3,4),(4,3),(5,4),(6,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(piles.selection(s,menu,1,1,False,[]))
            s.want[i][j] ^= 1
        s.arrivals.by_row.pop(3)
        self.assertIsNone(piles.selection(s,menu,1,1,False,[]))

    def test_summon_from_hand_requires_a_distinct_and_valid_source(self):
        for kind in (39,44):
            s, menu = self.prepare(kind)
            n = 2 if kind==44 else 1
            hand = s.pile(0,HAND)
            for invalid in ([],[20,20],[20,0],[20,10]):
                hand[:] = invalid
                self.assertIsNone(piles.selection(s,menu,n,n,kind==44,[]))
            hand[:] = [20]
            with patch.object(piles,"EXTRA_MONSTERS",frozenset({100})):
                self.assertIsNone(piles.selection(s,menu,n,n,kind==44,[]))
            self.assertIsNotNone(piles.selection(s,menu,n,n,kind==44,[]))

    def test_single_return_from_the_other_grave_ends_the_current_link(self):
        s,menu = self.prepare(7)
        s.waiting = ("RunList",1,7,0,1)
        s.him = 1
        s.public.resolving = 1
        s.public.chain = [dict(player=1,zone=GRAVE,card=130,number=1,state=1)]
        s.cursor = 2
        s.want = [["ChainRun",257,GRAVE,1,130],["ChainStep",257,GRAVE,0,130],
                  s.want[0],s.want[2],["ChainEnd",257,GRAVE,1,130]]
        s.asked[0]["end"] = 5
        s.arrivals.by_row = {3:s.seat.stays[10]}
        self.assertEqual(piles.selection(s,menu,1,1,True,[]),[2])
        s.want[-1][3] = 2
        self.assertIsNone(piles.selection(s,menu,1,1,True,[]))

    def test_the_summon_can_be_a_different_departure_from_the_same_pile(self):
        s,menu = self.prepare(39)
        s.want[4][2] = source(GRAVE,0)
        s.want[4][4] = s.want[5][4] = s.want[6][4] = 101
        s.arrivals.by_row[4] = s.seat.stays[14]
        self.assertEqual(piles.selection(s,menu,1,1,False,[]),[2])
        self.assertEqual(piles.selection(s,menu,1,1,False,[10]),[1])
        with patch.dict(piles.CARD_TYPES,{101:2}):
            self.assertIsNone(piles.selection(s,menu,1,1,False,[]))
        s.want[4][2] = source(GRAVE,1)
        self.assertIsNone(piles.selection(s,menu,1,1,False,[]))
        s.want[4][2] = source(GRAVE,0)
        s.arrivals.by_row[4] = s.seat.stays[10]
        self.assertIsNone(piles.selection(s,menu,1,1,False,[]))

    def test_a_fixed_grave_cost_must_match_its_size_and_leave_the_source(self):
        s,menu = self.prepare(39)
        uids = list(range(10,28,2))
        s.pile = lambda p,z:uids if z==GRAVE else []
        s.card = lambda u:101 if u!=26 else 102
        s.seat.stays = {u:(u,0,GRAVE,s.card(u)) for u in uids}
        s.arrivals.by_row = {i+1:s.seat.stays[u] for i,u in enumerate(uids[:7])}
        s.arrivals.by_row[0] = s.seat.stays[26]
        s.cursor = 1
        s.waiting = ("RunList",0,13,0,0)
        s.public.said = dict(text=70,mix=[])
        s.public.activating = dict(player=0,zone=GRAVE,uid=26,card=102,effect=12)
        s.want = [["CardHappen",source(GRAVE,8),102,12<<16,102]]
        s.want.extend(["CardMove",1<<24,source(GRAVE,8-i),source(OUT,i),101] for i in range(7))
        s.want.append(["ChainSet",0,GRAVE,1,102])
        s.asked[0]["end"] = len(s.want)
        menu = [(101,u,GRAVE)for u in reversed(uids[:-1])]
        self.assertEqual(piles.selection(s,menu,7,7,True,[]),[7,6,5,4,3,2,1])
        self.assertIsNone(piles.selection(s,menu,6,7,True,[]))
        for kind in (8,9,76):
            s.waiting = ("RunList",0,kind,0,0)
            self.assertIsNone(piles.selection(s,menu,7,7,True,[]))
        s.waiting = ("RunList",0,13,0,0)
        uids[-1] = s.public.activating["uid"] = 27
        s.seat.stays[27] = s.seat.stays[26]
        s.card = lambda u:101 if u<26 else 102
        self.assertIsNone(piles.selection(s,menu,7,7,True,[]))
        uids[-1] = s.public.activating["uid"] = 26
        del s.seat.stays[27]
        s.arrivals.by_row[4] = s.seat.stays[26]
        self.assertIsNone(piles.selection(s,menu,7,7,True,[]))
