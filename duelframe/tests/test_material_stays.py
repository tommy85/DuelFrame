"""Successive prompts must use the copies that actually left the pile."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow import piles
from duelframe.shadow.base import DECK, EXTRA, GRAVE, HAND, OUT
from duelframe.shadow.shadow import Shadow


def slot(zone, index=0, up=True):
    return (zone << 1) | (index << 6) | (int(up) << 14)


@patch.dict(piles.CARD_TYPES,{101:1,102:1,103:1,104:1},clear=True)
@patch.object(piles,"EXTRA_MONSTERS",frozenset({102,104}))
class MaterialStays(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = 0,1,0,0
        s.public = SimpleNamespace(resolving=None,chain=[],said=dict(text=78,mix=[]))
        labels = {10:(1,0,GRAVE,101),20:(2,0,GRAVE,101),30:(3,0,GRAVE,102),40:(4,0,GRAVE,103)}
        s.seat = SimpleNamespace(stays=labels)
        s.arrivals = SimpleNamespace(by_row={3:labels[10],5:labels[30],7:labels[40]})
        self.zones = {GRAVE:[10,20,30,40],HAND:[50],OUT:[]}
        s.pile = lambda p,z:self.zones[z]
        s.card = lambda u:labels[u][3] if u in labels else 100
        s.free = lambda u:u==50
        s.held,s.stay = set(),{}
        s.way = lambda u:0
        s.excluded = {}
        s.e = lambda *args:0
        mark = ["CardLockon",0,GRAVE | 3 << 8,1,0]
        s.want = [mark.copy(),["CardLockon",0,HAND,1,0],mark.copy(),
                  ["CardMove",0,slot(GRAVE,3),slot(DECK,up=False),101],
                  ["CardMove",0,slot(HAND),slot(DECK,up=False),0],
                  ["CardMove",0,slot(GRAVE,2),slot(EXTRA,up=False),102],
                  ["DeckShuffle",0,0,0,0],["CardMove",3 << 16,slot(GRAVE,1),slot(2),103],
                  ["RunSpSummon",slot(2),0,0,103],["CutinSuccess",0,0,5,103]]
        s.asked = [dict(end=len(s.want))]
        self.menu = [(101,20,GRAVE),(102,30,GRAVE),(101,10,GRAVE),(100,50,HAND)]

    def test_hidden_hand_between_two_grave_exits_has_no_assigned_name(self):
        s = self.s
        self.assertEqual(piles.material(s,self.menu,[]),2)
        self.assertEqual(piles.material(s,self.menu,[10]),3)
        self.assertEqual(piles.material(s,self.menu,[10,50]),1)
        self.assertIsNone(piles.material(s,self.menu,[20]))
        self.assertIsNone(piles.material(s,self.menu+self.menu,[]))
        s.public.said = None
        self.assertEqual(s.anonymous_materials(0),(50,))
        self.assertEqual(s.want[4][-1],0)
        s.public.said = dict(text=1,mix=[])
        self.assertIsNone(s.anonymous_materials(0))
        s.public.said = None
        self.zones[HAND].append(50)
        self.assertIsNone(s.anonymous_materials(0))
        self.zones[HAND].pop()
        s.held.add(50)
        self.assertEqual(s.anonymous_materials(0),())
        s.held.clear()
        s.e = lambda *args:1
        self.assertEqual(s.anonymous_materials(0),())
        s.e = lambda *args:0
        s.excluded[0,50] = 1
        self.assertEqual(s.anonymous_materials(0),())

    def test_hidden_hand_moves_use_compacted_indices_and_unique_anonymous_classes(self):
        s = self.s
        self.zones[HAND] = [50,52,54]
        s.free = lambda u:u in self.zones[HAND]
        s.first = lambda mid:202 if mid==201 else mid
        s.card = lambda u:piles.MONSTER if u in self.zones[HAND] else s.seat.stays[u][-1]
        s.want.insert(3,["CardLockon",0,1 << 8 | HAND,1,0])
        s.want.insert(7,["CardMove",0,slot(HAND,0),slot(DECK,up=False),0])
        s.arrivals.by_row = {4:s.seat.stays[10],6:s.seat.stays[30],9:s.seat.stays[40]}
        s.asked = [dict(end=12)]
        self.assertEqual(piles.material_group(s),([10,50,30,52],{50:0,52:1}))
        self.assertEqual(s.anonymous_materials(0),(50,52))
        with patch.dict(piles.LEVEL_CLASSES,{piles.MONSTER:{1:201}},clear=True):
            self.assertEqual(piles.material_classes(s,0),{52:202})
            self.assertEqual(piles.material(s,[(202,52,HAND)],[10,50,30]),0)
            self.assertIsNone(piles.material(s,[(203,52,HAND)],[10,50,30]))
            s.held.add(52)
            self.assertFalse(piles.material_classes(s,0))
        s.held.clear()
        s.want[7][2] = slot(HAND,1)
        self.assertIsNone(piles.material_group(s))
        s.want[7][2] = slot(HAND,0)
        s.want[3][2] = HAND
        self.assertIsNone(piles.material_group(s))

    def test_require_every_exit_and_the_actual_summon_in_this_interval(self):
        s = self.s
        for i,j in ((0,1),(0,2),(1,3),(2,4),(3,4),(4,2),(4,4),(5,3),(6,1),(7,4),(8,1),(9,1)):
            with self.subTest(i=i,j=j):
                s.want[i][j] ^= 1
                self.assertIsNone(piles.material(s,self.menu,[]))
                s.want[i][j] ^= 1
        s.asked[0]["end"] -= 1
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.asked[0]["end"] += 1
        s.arrivals.by_row.pop(5)
        self.assertIsNone(piles.material(s,self.menu,[]))

    def test_two_same_name_materials_in_a_resolving_link(self):
        s = self.s
        s.public.resolving = 1
        s.public.chain = [dict(number=1,state=1,player=0)]
        s.public.said = dict(text=1,mix=[[1,12],[8,2]])
        s.arrivals.by_row = {0:s.seat.stays[20],1:s.seat.stays[10]}
        s.want = [["CardMove",0,slot(GRAVE,3),slot(OUT),101],
                  ["CardMove",0,slot(GRAVE,2),slot(OUT,1),101],
                  ["CardMove",3 << 16,slot(EXTRA,up=False),slot(4),104],
                  ["RunSpSummon",slot(4),0,0,104],["CutinSuccess",0,0,2053,104]]
        s.asked = [dict(end=5)]
        self.assertEqual(piles.material(s,self.menu,[]),0)
        self.assertEqual(piles.material(s,self.menu,[20]),2)
        self.assertIsNone(piles.material(s,self.menu,[10]))
        s.public.resolving = 2
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.public.resolving = 1
        s.public.said["text"] = 78
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.public.said["text"] = 1
        s.want[1][3] = slot(OUT,0)
        self.assertIsNone(piles.material(s,self.menu,[]))
        s.want[0][3] = s.want[1][3] = slot(DECK,up=False)
        self.assertEqual(piles.material(s,self.menu,[20]),2)
        s.arrivals.by_row[0] = s.arrivals.by_row[1]
        self.assertIsNone(piles.material(s,self.menu,[]))

    def test_source_and_all_additional_costs_need_their_own_public_references(self):
        s = self.s
        s.cursor = 1
        s.stack = [SimpleNamespace()]
        s.waiting = ("RunList",0,9,0,0)
        s.public.activating = dict(uid=40,player=0,zone=GRAVE,card=103,effect=12)
        s.public.said = dict(text=86,mix=[])
        s.want = [["CardHappen",slot(GRAVE,3),103,12 << 16,103],
                  ["CardMove",1 << 24,slot(GRAVE,3),slot(OUT,0),103],
                  ["CardMove",1 << 24,slot(GRAVE,2),slot(OUT,1),101],
                  ["CardMove",1 << 24,slot(GRAVE,1),slot(OUT,2),102],
                  ["ChainSet",0,GRAVE,1,103]]
        s.asked = [dict(end=5)]
        refs = s.arrivals.by_row = {i:s.seat.stays[u] for i,u in enumerate((40,40,10,30))}
        self.assertEqual(s.payment_members(self.menu,2,[]),[2,1])
        self.assertIsNone(s.payment_members(self.menu+[(103,40,GRAVE)],2,[]))
        self.assertIsNone(s.payment_members(self.menu+self.menu,2,[]))
        for conflict in ((102,10,GRAVE),(101,10,HAND)):
            self.assertIsNone(s.payment_members(self.menu+[conflict],2,[]))
        s.arrivals.by_row = {0:refs[0]}
        self.assertIsNone(s.payment_members(self.menu,2,[]))
        s.arrivals.by_row = refs
        for i in range(4):
            ref = refs.pop(i)
            self.assertIsNone(s.payment_members(self.menu,2,[]))
            refs[i] = ref
        s.public.activating["effect"] = 13
        self.assertIsNone(s.payment_members(self.menu,2,[]))
        s.public.activating["effect"] = 12
        s.asked[0]["end"] = 4
        self.assertIsNone(s.payment_members(self.menu,2,[]))
