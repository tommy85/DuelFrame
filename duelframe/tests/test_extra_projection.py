"""Validate Extra Deck indices on the two sides of a material payment."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from duelframe.room import wire
from duelframe.room.field import Card,Field
from duelframe.shadow import piles
from duelframe.shadow.base import EXTRA,GRAVE


def slot(z,i=0,up=True):
    return z<<1 | i<<6 | int(up)<<14


class Projection(unittest.TestCase):
    def setUp(self):
        self.pile = {EXTRA:[4,6,8],GRAVE:[14]}
        self.field = {0:10,1:12}
        self.counts = {EXTRA:3,GRAVE:1,0:2}
        def engine(fn,p,z,i=0):
            if fn == "DuelGetCardNum":
                return self.counts.get(z,0)
            if fn == "DuelGetCardFace":
                self.assertLess(i,self.counts.get(z,0),"out-of-range face query")
                return int(z!=EXTRA or i>0)
            raise AssertionError(fn)
        s = self.s = SimpleNamespace(him=0,next=0,cursor=5,e=engine,asked=[dict(end=13)])
        s.pile = lambda p,z:self.pile[z]
        s.card = {4:0,6:72,8:72,10:77,12:82,14:76}.get
        s.uid = lambda p,z,i:self.field.get(i) if (p,z)==(0,0) else 0
        s.seat = SimpleNamespace(stays={6:(2,0,EXTRA,72),8:(3,0,EXTRA,72),14:(1,0,GRAVE,76)})
        s.arrivals = SimpleNamespace(by_row={7:s.seat.stays[14],10:s.seat.stays[6]})
        s.want = [None]*5+[
            ["CardLockon",0,GRAVE,1,0],["CardLockon",0,0,1,0],
            ["CardMove",0,slot(GRAVE),slot(EXTRA,up=False),76],
            ["CardMove",0,slot(0),slot(EXTRA,up=False),77],
            ["CardMove",0,slot(0,1),slot(GRAVE),82],
            ["CardMove",3<<16,slot(EXTRA,3),slot(5),72],
            ["RunSpSummon",slot(5),0,0,72],["CutinSuccess",0,0,5,72]]
        printed = patch.object(piles,"EXTRA_MONSTERS",{76,77})
        printed.start()
        self.addCleanup(printed.stop)

    def test_closed_returns_shift_every_open_copy_and_materials_do_not(self):
        self.assertEqual(piles.before_returns(self.s,10,0,3),1)
        self.assertEqual(piles.extra_source(self.s,10),6)
        self.assertEqual(self.pile[EXTRA],[4,6,8])
        self.assertEqual(self.pile[GRAVE],[14])
        self.assertEqual(self.field,{0:10,1:12})
        self.s.arrivals.by_row[10] = self.s.seat.stays[8]
        self.assertIsNone(piles.extra_source(self.s,10))
        self.s.want[10][2] = slot(EXTRA,4)
        self.assertEqual(piles.extra_source(self.s,10),8)

    def test_no_projection_across_missing_or_inconsistent_payments(self):
        s = self.s
        for i,k,bit in ((5,2,1),(6,3,1),(7,4,1),(7,2,64),(8,2,1),(8,3,1<<14),
                        (9,3,64),(9,4,1),(10,2,128),(11,4,1),(12,3,1)):
            s.want[i][k] ^= bit
            self.assertIsNone(piles.extra_source(s,10),(i,k))
            s.want[i][k] ^= bit
        for data,changes in ((self.counts,{0:1}),(self.counts,{GRAVE:2}),(self.counts,{EXTRA:2}),
                             (self.field,{1:10}),(self.field,{0:14}),(s.asked[0],dict(end=12)),
                             (s.arrivals.by_row,{7:(2,0,GRAVE,76)})):
            with patch.dict(data,changes):
                self.assertIsNone(piles.extra_source(s,10),changes)
        self.assertEqual(piles.extra_source(s,10),6)

    def test_closed_prefix_order_cannot_reset_a_public_promotion(self):
        f = Field(1)
        pile = f.pile(0,EXTRA)
        a,b = Card(9,8),Card(8,8)
        c,d = Card(9,wire.OPEN,extra_stay=2),Card(9,wire.OPEN,extra_stay=5)
        pile.extend([a,b,c,d])
        f.promoted[1,wire.EXTRA] = [a,b,d,c]
        self.assertEqual(f.slots(0,EXTRA,[8,9,9,9],down={0,1}),[1,0,3,2])
        self.assertEqual(f.slots(0,EXTRA,[0,0,9,9],down={0,1}),[0,1,3,2])
        self.assertEqual(pile,[a,b,c,d])

    def test_the_summon_zone_is_empty_or_freed_by_the_confirmed_return(self):
        self.counts[5] = 1
        self.assertIsNone(piles.extra_source(self.s,10))
        self.s.want[10][3] = self.s.want[11][1] = slot(0)
        self.assertEqual(piles.extra_source(self.s,10),6)

    def returning_equips(self):
        s = self.s
        s.public = SimpleNamespace(equips={19:10,20:10})
        self.counts.update({9:1,10:1})
        ordinary = s.e
        def query(op,p,z,i=0):
            if (op,p,z)==("DuelGetCardNum",1,GRAVE):
                return 3
            return ordinary(op,p,z,i)
        s.e = query
        actual,lookup = s.card,s.uid
        s.uid = lambda p,z,i: {(0,9,0):19,(0,10,0):20}.get((p,z,i),lookup(p,z,i))
        s.card = lambda u:{19:61,20:62}.get(u,actual(u))
        s.want[10:10] = [["CardMove",6<<16,slot(9),slot(GRAVE,3)|1,61],
                         ["CardMove",6<<16,slot(10),slot(GRAVE,1),62]]
        s.arrivals.by_row[12] = s.arrivals.by_row.pop(10)
        s.asked[0]["end"] += 2
        return s

    def test_equips_go_to_their_owners_without_shifting_an_extra_slot(self):
        s = self.returning_equips()
        self.assertEqual(piles.before_returns(s,12,0,3),1)
        self.assertEqual(piles.extra_source(s,12),6)
        self.assertEqual(s.public.equips,{19:10,20:10})
        self.assertEqual(self.pile[EXTRA],[4,6,8])
        for i,k,mask in ((10,1,1),(11,1,6<<16),(10,2,1<<14),(11,2,2),
                         (10,3,1),(11,3,64),(10,3,1<<14),(11,4,1)):
            with self.subTest(i=i,field=k):
                s.want[i][k] ^= mask
                self.assertIsNone(piles.extra_source(s,12))
                s.want[i][k] ^= mask
        for link in ({19:12},{20:14},{99:10}):
            with patch.dict(s.public.equips,link):
                self.assertIsNone(piles.extra_source(s,12))
        with patch.dict(self.counts,{9:0}):
            self.assertIsNone(piles.extra_source(s,12))
        with patch.dict(self.counts,{10:2}):
            self.assertIsNone(piles.extra_source(s,12))
        s.want[8],s.want[10] = s.want[10],s.want[8]
        self.assertIsNone(piles.extra_source(s,12))

    def test_no_missing_or_face_down_equipment(self):
        s = self.returning_equips()
        normal = s.e
        s.e = lambda op,p,z,*ix: 0 if (op,z)==("DuelGetCardFace",9) else normal(op,p,z,*ix)
        self.assertIsNone(piles.extra_source(s,12))
        s.e = normal
        del s.want[10:12]
        s.arrivals.by_row[10] = s.arrivals.by_row.pop(12)
        s.asked[0]["end"] -= 2
        self.assertIsNone(piles.extra_source(s,10))

    def test_the_other_player_can_equip_a_returning_material(self):
        s = self.returning_equips()
        s.want[10][2] |= 1
        basic = s.uid
        s.uid = lambda p,z,i:(19 if p else 21) if (z,i)==(9,0) else basic(p,z,i)
        self.assertEqual(piles.extra_source(s,12),6)
        for i,k,mask in ((10,2,1),(10,2,1<<15),(10,3,1),(8,2,1),(9,2,1)):
            s.want[i][k] ^= mask
            self.assertIsNone(piles.extra_source(s,12),(i,k))
            s.want[i][k] ^= mask
        with patch.dict(s.public.equips,{19:14}):
            self.assertIsNone(piles.extra_source(s,12))
        native = s.e
        s.e = lambda op,p,z,*ix: 0 if (op,p,z)==("DuelGetCardFace",1,9) else native(op,p,z,*ix)
        self.assertIsNone(piles.extra_source(s,12))

    def test_materials_need_the_correct_owner_and_public_face(self):
        s = self.s
        before = s.card
        s.card = lambda uid:{11:77,13:82}.get(uid,before(uid))
        for index,uid in ((0,11),(1,13)):
            with patch.dict(self.field,{index:uid}):
                self.assertIsNone(piles.extra_source(s,10))
        base = s.e
        s.e = lambda fn,*a:0 if fn=="DuelGetCardFace" and a==(0,0,1) else base(fn,*a)
        self.assertIsNone(piles.extra_source(s,10))
        s.e = base
        self.assertEqual(piles.extra_source(s,10),6)
