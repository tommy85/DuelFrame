"""Necessary constraints at a shuffle and direct cycle reconstruction."""
import unittest
from unittest.mock import patch

from duelframe.shadow.ledger import Ledger


class Assignment(unittest.TestCase):
    def test_exclusion_between_two_confirmations_may_need_both_shuffles(self):
        b = Ledger(lambda *_:True)
        x,y = b.new(0),b.new(1)
        a,c = b.mix(2,[x,y])
        d,_ = b.mix(3,[a,c])
        b.learn(x,71)
        b.learn(d,71)
        self.assertTrue(b.refuse(a,71))
        self.assertEqual(b.forgotten,0)
        self.assertTrue(all(b.sound(way) for way in b.ways))

    def test_an_acquired_suffix_can_continue_through_its_later_shuffle(self):
        b = Ledger(lambda *_:True)
        x,y,z = b.about = [b.new(i) for i in range(3)]
        a,u = b.mix(3,[x,y])
        v,c = b.mix(4,[u,z])
        b.learn(a,73)
        b.learn(v,72)
        b.learn(c,71)
        self.assertEqual(b.confirm_hand_entry(0,71,exact=True),((3,1,2),(4,1,3)))
        self.assertTrue(all(b.sound(way) for way in b.ways))

    def test_conflict_between_adjacent_stays_cannot_be_repaired_by_earlier_shuffles(self):
        b = Ledger(lambda card, kind: kind != "m1")
        earlier = [b.new(0) for _ in range(6)]
        for n in range(5):
            earlier = b.mix(n, earlier)
        b.name[earlier[1]] = 8
        final = b.mix(5, earlier[:3])
        b.name[final[0]], b.kind[final[1]], b.name[final[2]] = 12, "m1", 22
        snapshot = [row[:] for row in b.ways]
        with patch.object(b, "local_cycle", side_effect=AssertionError("a boundary was already impossible")):
            self.assertEqual(b.assignment(2), ())
        self.assertEqual(snapshot, b.ways)
        self.assertFalse(b.crossed)

    def test_two_slots_cannot_reserve_the_same_only_predecessor(self):
        self.assertFalse(Ledger.covers({1:[11,12], 2:[13], 3:[13]}))
        self.assertTrue(Ledger.covers({1:[11,12], 2:[13], 3:[11,13]}))

    def test_a_cycle_uses_distinct_slots_and_preserves_other_assignments(self):
        b = Ledger(lambda *args: True)
        before = [b.new(0) for _ in range(7)]
        for i, item in enumerate(before):
            b.name[item] = i+1
        after = b.mix(1,before)
        b.name[after[0]] = 3
        b.never[after[2]] = {1}
        b.excluded[after[2]] = set(before[3:])
        start = list(b.of)
        plan = b.assignment(1)
        self.assertEqual(start, b.of)
        self.assertEqual(plan, ((0,1,2),(0,2,3)))
        self.assertTrue(b.settle(1))
        self.assertEqual([b.label(b.of[k]) for k in after], [3,1,2,4,5,6,7])

    def test_unnamed_histories_are_not_rejected_by_temporary_type_ambiguity(self):
        b = Ledger(lambda *args: True)
        start = [b.new(0)]
        finish = b.mix(1,start)
        b.kind[start[0]], b.kind[finish[0]] = "m1", "m2"
        self.assertTrue(b.covers(b.shuffle_edges(0)))
        b.excluded[finish[0]] = set(start)
        self.assertFalse(b.covers(b.shuffle_edges(0)))
