"""A single hand display cannot point two different positions to one object."""
import struct
from types import SimpleNamespace as Obj
from unittest import TestCase
from duelframe.room.tell import Teller
from duelframe.room.field import Field,Card
from duelframe.room import wire
from duelframe.md.request import HAND


class HandDisplay(TestCase):
    def scene(self, viewer=0):
        t=Teller(Obj(md={1:11,2:22,3:33},art={}))
        t.me,t.field,t.out,t.slots=viewer,Field(0),[],{}
        for code in (11,22,11,33):
            t.field.put(Card(code),0,HAND,wire.CLOSED)
        return t

    def show(self,t,ids):
        t.rows=[["CardLockon",0,HAND | i<<8,2,mid]for i,mid in ids]
        t.CardLockon(0,*t.rows[0][1:])
        self.assertEqual(t.out[-1][:4],bytes([31,1,0,len(ids)]))
        return list(struct.iter_unpack("<I3B",t.out[-1][4:]))

    def test_complete_rows_match_the_correct_copies_for_both_viewers(self):
        for viewer in (0,1):
            t=self.scene(viewer)
            rows=self.show(t,[(0,2),(1,1),(2,3),(3,1)])
            self.assertEqual(rows,[(22,0,2,1),(11,0,2,0),(33,0,2,3),(11,0,2,2)])
            self.assertEqual(len(set(t.hand_order[0].values())),4)
            t.HandShuffle(0,0,0,0,0)
            self.assertNotIn(0,t.hand_order)
            if viewer:
                self.assertTrue(all(c.code==0 for c in t.field.pile(0,HAND)))

    def test_partial_rows_respect_anchors_and_do_not_publish_the_rest(self):
        t=self.scene(1)
        pile=t.field.pile(0,HAND)
        t.hand_order[0]={1:pile[2]}
        self.assertEqual(self.show(t,[(1,1),(3,1)]),[(11,0,2,2),(11,0,2,0)])
        self.assertEqual(t.hand_order[0],{1:pile[2],3:pile[0]})

    def test_conflicting_positions_do_not_change_the_hand(self):
        for fields in ([(0,1),(0,3)],[(4,3),(2,1)],[(0,2),(2,2)]):
            t=self.scene()
            with self.assertRaises(ValueError):
                self.show(t,fields)
            self.assertFalse(t.hand_order)
            self.assertEqual([c.code for c in t.field.pile(0,HAND)],[11,22,11,33])
            self.assertFalse(t.out)

    def test_departure_keeps_the_confirmed_copy_until_shuffle(self):
        t=self.scene(1)
        self.show(t,[(0,2),(1,1),(2,3),(3,1)])
        pile=t.field.pile(0,HAND)
        for code in (11,0):
            self.assertIs(t.leaving(HAND<<1 | 3<<6,code),pile[2])
        t.HandShuffle(0,0,0,0,0)
        self.assertFalse(t.display_slots)
        self.assertIs(t.leaving(HAND<<1 | 3<<6,0),pile[3])

    def test_repeat_of_one_slot_never_invents_a_second_copy(self):
        t=self.scene(1)
        rows=self.show(t,[(0,1),(0,1)])
        self.assertEqual(rows[0],rows[1])
        self.assertEqual(len(t.display_slots[0]),1)

    def test_historical_recordings_keep_the_recorded_mapping(self):
        t=self.scene()
        t.conversion_version=5
        rows=self.show(t,[(0,2),(1,1),(2,3),(3,1)])
        self.assertEqual([r[3]for r in rows],[1,0,3,0])
