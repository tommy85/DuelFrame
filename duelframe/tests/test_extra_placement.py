"""A partial reveal and a placement can name the same hidden Extra card."""
import unittest
from types import SimpleNamespace

from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller


class DisclosedPlacement(unittest.TestCase):
    def show(self, me=0, first=0, *, many=False):
        t = Teller(SimpleNamespace(art={}, md={10: 17, 11: 19}, stats={}))
        t.me, t.field, t.out, t.slots = me, Field(first), [], {}
        p = 1 - me
        self.pile = t.field.pile(p, 14)
        self.pile.extend([Card(0, 8), Card(0, 8), Card(0, 8)])
        t.facts = {"placing": {"card": 10, "seen": False, "at": None}}
        t.resolving = t.applied_link = 2
        t.rows = [["CardLockon", p, 14, 2, 10]]
        if many:
            t.rows.append(["CardLockon", p, 270, 2, 11])
        t.CardLockon(0, *t.rows[0][1:])
        self.assertEqual(t.out[-1][0], wire.CONFIRM_CARDS)
        self.assertEqual(t.out[-1][8:11], bytes((p ^ first, wire.EXTRA, 0)))
        return t

    def test_one_object_across_reveal_zone_position_and_summon(self):
        for first in (0,1):
            for me in (0,1):
                with self.subTest(me=me,first=first):
                    t, p = self.show(me,first), 1-me
                    shown = self.pile[0]
                    for _ in range(2):
                        t.lie(p,14,[0,0,17],{0,1})
                        self.assertEqual(t.slots[p,14,2], (p ^ first, wire.EXTRA, 0, 8))
                        self.assertEqual([x.code for x in self.pile],[17,0,0])
                    t.rows = [["CardMove", 3 << 16, p | 28 | 128 | 16384, me | 16384, 10]]
                    t.CardMove(0, *t.rows[0][1:])
                    self.assertIsNone(t.extra_placing)
                    self.assertIs(t.field.on(me,0),shown)
                    self.assertEqual([x.code for x in self.pile],[0,0])
                    self.assertEqual(t.out[-1][0],wire.MOVE)
                    self.assertEqual(t.out[-1][5:9],bytes((p ^ first,wire.EXTRA,0,8)))

    def test_a_public_copy_keeps_its_own_arrival(self):
        t = self.show()
        public = Card(17, wire.OPEN, extra_stay=5)
        self.pile.append(public)
        t.lie(1,14,[0,0,17,17],{0,1})
        self.assertEqual(t.slots[1,14,2][2],0)
        self.assertEqual(t.slots[1,14,3][2],3)
        self.assertIs(t.leaving(29 | 192 | 16384,17,extra=5),public)
        self.assertIs(t.leaving(29 | 128 | 16384,17,summon=True),self.pile[0])
        self.assertIsNot(t.leaving(29 | 128,17,summon=True),self.pile[0])

    def test_known_placement_must_match_owner_zone_and_index(self):
        for at in ([1,14,2],[1,14,1],[0,14,2],[0,13,0],[1,14,True],None):
            t = self.show()
            t.facts["placing"].update(at=at,seen=True)
            t.lie(1,14,[0,0,17],{0,1})
            self.assertEqual(t.extra_placing is not None, at == [1,14,2])

    def test_only_this_links_summon_to_our_field_uses_the_mapping(self):
        for why,destination in ((0,16416),(3,16416),(3,16385),(0,16384)):
            t = self.show()
            shown = self.pile[0]
            t.lie(1,14,[0,0,17],{0,1})
            t.rows = [["CardMove",why << 16,29 | 128 | 16384,destination,10]]
            t.CardMove(0,*t.rows[0][1:])
            self.assertIn(shown,self.pile)
            self.assertIsNone(t.extra_placing)
        t = self.show()
        t.lie(1,14,[0,0,17],{0,1})
        t.resolving = 1
        self.assertIsNot(t.leaving(29 | 128 | 16384,17,summon=True),self.pile[0])

    def test_another_card_or_absent_placement_does_not_bind(self):
        for placing in (None,{"card":11}):
            t = self.show()
            t.facts["placing"] = placing
            t.lie(1,14,[0,0,17],{0,1})
            self.assertIsNone(t.extra_placing)
        self.assertIsNone(self.show(many=True).extra_placing)

    def test_a_shuffle_or_another_link_ends_the_mapping(self):
        for end in (lambda t:t.calm(), lambda t:t.shuffle_extra(1), lambda t:t.ChainEnd(0,0,0,2,10),
                    lambda t:t.ChainRun(0,0,0,1,11)):
            t = self.show()
            t.lie(1,14,[0,0,17],{0,1})
            self.assertIsNotNone(t.extra_placing)
            end(t)
            self.assertIsNone(t.extra_placing)
