"""Two different audiences in one resolving hand and deck exchange."""
import struct
from types import SimpleNamespace
import unittest

from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.shadow.base import DECK, HAND, OUT


class ComparisonNotifications(unittest.TestCase):
    def fixture(self, me=1):
        cards = SimpleNamespace(md={1:100,2:101,3:102,4:103},art={},stats={})
        t = Teller(cards)
        t.field,t.me,t.out = Field(0),me,[]
        t.chain_cards = {1:(0,7,100,11)}
        t.field.pile(0,HAND).append(Card(101 if me == 0 else 0))
        t.field.pile(0,DECK).extend([Card(position=8) for _ in range(4)])
        rows = [["ChainRun",0,7,1,1],["ChainStep",0,7,0,1],
                ["CardLockon",0,HAND,2,2],["CardLockon",0,DECK,2,3],
                ["CardMove",0,16410,34,2 if me == 0 else 0],
                ["CardMove",11<<16,30,26,4 if me == 0 else 0],["CardLockon",0,HAND,2,4],
                ["CardMove",0,30,98,3 if me == 0 else 0],["DeckShuffle",0,0,0,0],
                ["ChainEnd",0,7,1,1],["HandShuffle",0,0,0,0]]
        return t,rows

    def hear(self,t,rows):
        return t.hear([(row,None) for row in rows],t.told,{},dict(my_player=t.me),final=True)

    def test_each_display_has_the_native_audience_and_a_separate_confirmation(self):
        for me in (0,1):
            for split in (False,True):
                t,rows = self.fixture(me)
                if split:
                    idle = [["Idle",0,0,0,0]]
                    out = self.hear(t,rows[:3])+self.hear(t,idle+rows[3:5])+self.hear(t,idle+rows[5:])
                else:
                    out = self.hear(t,rows)
                self.assertEqual([v[0] for v in out],[72,31]+[31]*me+[50,50,31,50,33,32,73,74])
                shown = [struct.unpack("<4BI3B",msg) for msg in out if msg[0]==wire.CONFIRM_CARDS]
                self.assertEqual(shown,[(31,1,0,1,101,0,wire.HAND,0)]+[(31,1,0,1,102,0,wire.DECK,0)]*me
                                 + [(31,1,0,1,103,0,wire.HAND,0)])
                self.assertEqual([struct.unpack_from("<I",m,1)[0] for m in out if m[0]==wire.MOVE],
                                 [0]*3 if me else [101,103,102])
                self.assertEqual(out[-4],struct.pack("<3BI",33,0,1,0 if me else 103))
                self.assertTrue(all(c.code==0 for c in t.field.pile(0,DECK)))

    def test_payment_position_link_and_visibility_are_required(self):
        t,rows = self.fixture()
        self.hear(t,rows[:2])
        t.rows = rows
        self.assertTrue(t.selected_after_hand(3,0,rows[2]))
        for at,k in ((2,1),(2,2),(2,3),(3,1),(3,2),(3,3),(4,1),(4,2),(4,3),(4,4)):
            rows[at][k] ^= 1
            self.assertFalse(t.selected_after_hand(3,0,rows[2]),(at,k))
            rows[at][k] ^= 1
        t.disabled.add(1)
        self.assertFalse(t.selected_after_hand(3,0,rows[2]))
        t.disabled.clear()
        t.applied_link = None
        self.assertFalse(t.selected_after_hand(3,0,rows[2]))

    def test_both_seats_pay_the_shown_sdk_instance_across_different_hand_orders(self):
        for me in (0,1):
            for same in (True,False):
                t,rows = self.fixture(me)
                hand = t.field.pile(0,HAND)
                left,shown = Card(101 if same else 103),Card(101)
                hand[:] = [left,shown]
                if same:
                    t.hand_order[0] = {0:shown,1:left}
                out = self.hear(t,rows[:3])+self.hear(t,rows[3:5])
                self.assertEqual(next(msg for msg in out if msg[0]==31)[-1],1)
                paid = next(msg for msg in out if msg[0]==50)
                self.assertEqual(paid[7],1)
                self.assertEqual(hand,[left])
                self.assertIs(t.field.pile(0,OUT)[0],shown)
                self.assertNotIn(0,t.hand_order)

    def test_a_confirmation_cannot_overwrite_a_different_verified_hand_slot(self):
        t,rows = self.fixture()
        hand = t.field.pile(0,HAND)
        hand[:] = [Card(103),Card(101)]
        t.hand_order[0] = {0:hand[0]}
        with self.assertRaisesRegex(ValueError,"confirmation"):
            self.hear(t,rows[:3])
        self.assertEqual([x.code for x in hand],[103,101])

    def test_shuffles_do_not_move_across_another_row_or_link(self):
        for at in (5,9,10):
            t,rows = self.fixture()
            rows.insert(at,["ManaSet",1,0,0,0])
            out = self.hear(t,rows)
            self.assertEqual([m[0] for m in out if m[0] in (32,33,73)],[32,73,33])
        t,rows = self.fixture()
        out = self.hear(t,rows[:-1])+self.hear(t,rows[-1:])
        self.assertEqual([m[0] for m in out if m[0] in (32,33,73)],[32,73,33])

    def test_a_deck_top_reveal_without_the_paid_hand_retains_its_message(self):
        t,rows = self.fixture()
        out = self.hear(t,rows[:2]+rows[3:4])
        self.assertEqual([m[0] for m in out],[72,30])
