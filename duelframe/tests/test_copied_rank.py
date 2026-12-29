"""Public XYZ availability at the cost and resolution of a copied spell."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from duelframe.shadow import eligibility as checks
from duelframe.shadow.base import GRAVE,OUT,HAND,EXTRA,LARGE
from duelframe.shadow.shadow import Shadow


def slot(z,i=0,up=True):
    return 1 | z << 1 | i << 6 | int(up) << 14


class CopiedRank(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = 1,0,0,0
        s.want = [["CardHappen",slot(GRAVE,1),31,12<<16,31],
                  ["CardMove",1<<24,slot(GRAVE,1),slot(OUT,1),31],
                  ["CardMove",1<<24,slot(HAND,up=False),slot(GRAVE,1),32],
                  ["ChainSet",257,GRAVE,1,31],["ChainRun",257,GRAVE,1,31],["ChainStep",257,GRAVE,0,31],
                  ["CardMove",3<<16,slot(EXTRA,up=False),slot(5),61],
                  ["RunSpSummon",slot(5),0,0,61],["CutinSuccess",1,0,0x804,61],["ChainEnd",257,GRAVE,1,31]]
        s.uids = [1,1,3,1,1,0,5,5,5,1]
        self.zones = {GRAVE:[1,9],OUT:[11],EXTRA:[5,7],HAND:[3]}
        self.names = {1:31,3:32,5:61,7:LARGE,9:31,11:51}
        s.card,s.up,s.pile = self.names.get,lambda p,i:True,lambda p,z:self.zones[z]
        s.first = lambda mid:mid
        s.held,s.excluded = {5},set()
        s.loose,s.way = lambda u:u==7,lambda u:0
        s.public = SimpleNamespace(locked=[],activating=None,resolving=None,chain=[],shown={EXTRA:[{},{}]})
        s.seat = SimpleNamespace(stays={1:(3,1,GRAVE,31),9:(4,1,GRAVE,31),11:(5,1,OUT,51)})
        s.arrivals = SimpleNamespace(by_row={0:s.seat.stays[1],1:s.seat.stays[1]})
        self.active = dict(player=1,zone=GRAVE,card=31,effect=12,uid=1)
        ask = ["RunDialog",4,1,3]
        self.cells = [dict(player=1,locate=z,index=i,card_id=m,face_up=True) for z,i,m in
                      ((GRAVE,0,31),(GRAVE,1,32),(OUT,0,51),(OUT,1,31))]
        self.cells.append(dict(player=1,locate=5,index=0,face_up=True,card_id=61,rank=6,overlay=0))
        counts = [[0]*18 for _ in range(2)]
        counts[1][GRAVE],counts[1][OUT],counts[1][5],counts[1][EXTRA] = 2,2,1,1
        self.board = dict(my_player=0,turn_player=1,turn=3,phase=2,counts=counts,cards=self.cells)
        self.facts = dict(ask=ask,hand=[],extra=[],locked=[],chain=[],activating=None,resolving=None,
                          pile_refs=[[0,3],[1,3]],happened=[dict(player=1,zone=GRAVE,card=31,effect=12,turn=3)])
        self.packet = dict(frame=dict(board=self.board,window="RunDialog",subtype=4),facts=self.facts)
        s.asked = [dict(ask=ask,end=10,said=[self.packet])]
        def engine(fn,*args):
            if fn == "DuelGetCardNum":
                return len(self.zones.get(args[1],[]))
            if fn == "DuelGetCardFace":
                return 0
            return {"DuelGetTurnNum":3,"DuelWhichTurnNow":1,"DuelGetCurrentPhase":2}[fn]
        s.e = engine
        catalog = patch.multiple(checks,CARD_TYPES={31:2,32:2},XYZ_RANKS={61:6,62:7,63:7},
                                 PRINTED={i:(0x800021,4,8,6+(i!=61)) for i in (61,62,63)},
                                 SERIES={31:{18},32:{18,19},61:{9,11},62:{0x1009,11},63:{0x100a,11}})
        catalog.start()
        self.addCleanup(catalog.stop)

    def test_exact_source_and_cost_until_the_observed_product_is_summoned(self):
        s = self.s
        for n in range(7):
            s.cursor = n
            if n == 1:
                s.public.activating = self.active
                self.zones[GRAVE][:] = [9,1]
            if n == 2:
                self.zones[GRAVE].remove(1)
                self.zones[OUT].append(1)
                s.seat.stays[1] = (8,1,OUT,31)
            if n == 3:
                self.zones[HAND].remove(3)
                self.zones[GRAVE].append(3)
            if n == 4:
                s.public.activating = None
                s.public.chain = [dict(self.active,number=1,targets=[],state=0)]
            if n == 5:
                s.public.chain[0]["state"] = s.public.resolving = 1
            self.assertEqual(checks.constraints(s),{7:62},n)
            self.assertEqual(s.card(7),LARGE)
        s.public.chain[0]["uid"] = 9
        self.assertFalse(checks.copied_xyz(s,6,10))
        s.public.chain[0]["uid"] = 1
        s.uids[2] = 9
        self.assertFalse(checks.copied_xyz(s,6,10))
        self.assertFalse(checks.copied_xyz(s,7,10))

    def test_each_mark_is_checked_against_its_own_payment_before_the_move(self):
        s = self.s
        # Activation promotes the second copy before its departure.
        # Its stored arrival proves which one, even at cursor zero.
        s.seat.pile_serial = 5
        s.seat.pile_entry = {1:3,9:4,11:5}
        s.arrivals.entered = {6:2,7:3}
        s.arrivals.movement = {6:6,7:7}
        s.uid = lambda p,z,i:self.zones[z][i]
        marks = self.facts["pile_names"] = [[1,OUT,1,31,101,6],[1,GRAVE,1,32,102,7]]
        self.assertEqual(checks.copied_xyz(s,0,10),{7:62})
        marks[0][-1] = 3
        self.assertFalse(checks.copied_xyz(s,0,10))
        marks[0][-1] = 6
        marks[1][-1] = 4
        self.assertFalse(checks.copied_xyz(s,0,10))
        self.assertEqual(self.zones[GRAVE],[1,9])
        marks[1][-1] = 7
        s.cursor = 2
        s.public.activating = self.active
        self.zones[GRAVE].remove(1)
        self.zones[OUT].append(1)
        s.seat.stays[1] = (6,1,OUT,31)
        s.seat.pile_serial = s.seat.pile_entry[1] = 6
        self.assertEqual(checks.copied_xyz(s,2,10),{7:62})
        # The established source still needs its own local receipt.
        s.seat.pile_entry[1] = 3
        self.assertFalse(checks.copied_xyz(s,2,10))

    def test_all_printed_series_rank_and_traits_must_agree_on_one_class(self):
        s = self.s
        self.assertEqual(checks.next_rank(s,61),62)
        for data,changes in ((checks.SERIES,{62:{9,11}}),(checks.SERIES,{62:{0x1009}}),
                             (checks.SERIES,{63:{9,0x200b}}),(checks.XYZ_RANKS,{62:8}),
                             (checks.PRINTED,{62:(0x800021,1,8,7)})):
            with patch.dict(data,changes):
                self.assertIsNone(checks.next_rank(s,61))
        with patch.dict(checks.SERIES,{63:{9,0x200b}}):
            s.first = lambda mid:62 if mid==63 else mid
            self.assertEqual(checks.next_rank(s,61),62)

    def test_a_redundant_parent_cannot_establish_a_new_subseries(self):
        base = {9,0x1009,11}
        for derived in (base,{0x1009,11},{9,0x1009,0x2009,11}):
            with patch.dict(checks.SERIES,{61:base,62:derived}):
                self.assertIsNone(checks.next_rank(self.s,61))
        with patch.dict(checks.SERIES,{61:base,62:{0x3009,11}}):
            self.assertEqual(checks.next_rank(self.s,61),62)

    def test_a_namesake_on_top_does_not_confirm_the_activating_copy(self):
        s = self.s
        self.assertEqual(checks.copied_xyz(s,0,10),{7:62})
        s.cursor,s.public.activating = 1,self.active
        self.assertFalse(checks.copied_xyz(s,1,10))
        self.zones[GRAVE][:] = [9,1]
        self.assertEqual(checks.copied_xyz(s,1,10),{7:62})

    def test_only_an_unrestricted_unseen_placeholder_can_be_used(self):
        s = self.s
        for data,changes in ((self.facts,dict(extra=[[1,0,62]])),(self.facts,dict(pile_refs=[[0,3]])),
                             (self.facts,dict(chain=[{}])),(s.public.shown[EXTRA][1],{7:0}),
                             (self.cells[1],dict(card_id=52)),(self.cells[3],dict(face_up=False)),
                             (self.cells[4],dict(overlay=1)),(self.cells[4],dict(rank=7)),
                             (self.names,{7:62}),(self.names,{3:31}),(self.zones,{EXTRA:[5,9]}),
                             (checks.SERIES,{32:{19}}),(s.arrivals.by_row,{1:s.seat.stays[9]})):
            with patch.dict(data,changes):
                self.assertFalse(checks.copied_xyz(s,0,10),changes)
        s.excluded.add((0,7))
        self.assertFalse(checks.copied_xyz(s,0,10))
        s.excluded.clear()
        s.held.clear()
        self.assertFalse(checks.copied_xyz(s,0,10))

    def test_the_whole_announced_chain_is_required_before_using_a_class(self):
        s = self.s
        for i,k in ((0,1),(0,2),(1,1),(1,2),(1,3),(2,2),(2,3),(3,3),(4,1),(5,2),(6,2),(6,4),
                    (7,1),(8,3),(9,2)):
            with self.subTest(i=i,k=k):
                s.want[i][k] ^= 1
                self.assertFalse(checks.copied_xyz(s,0,10))
                s.want[i][k] ^= 1
        s.next = 1
        s.asked.insert(0,dict(end=1))
        self.assertFalse(checks.copied_xyz(s,0,10))
