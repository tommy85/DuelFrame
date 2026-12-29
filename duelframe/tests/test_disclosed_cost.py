"""Replaying payment uses only the hand slot already disclosed by the game."""
import unittest
from types import SimpleNamespace

from duelframe.shadow import eligibility, piles
from duelframe.shadow.base import HAND, GRAVE, OUT
from duelframe.shadow.shadow import Shadow


def slot(zone, index=0, up=True):
    return 1 | zone << 1 | index << 6 | int(up) << 14


class HandPayment(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him, s.me, s.next, s.cursor = 1, 0, 0, 2
        s.public = SimpleNamespace(
            activating=dict(uid=11, player=1, zone=GRAVE, effect=7, card=21),
            chain=[], locked=[], resolving=None)
        s.want = [
            ["CardHappen", slot(GRAVE,1), 21, 7<<16, 21],
            ["CardMove", 1<<24, slot(GRAVE,1), slot(OUT), 21],
            ["CardMove", 1<<24, slot(HAND,1,False), slot(GRAVE,1), 22],
            ["ChainSet", 257, GRAVE, 1, 21],
        ]
        s.uids = [11, 11, 0, 0]
        s.excluded = set()
        self.piles = {GRAVE:[13], OUT:[11], HAND:[15,17,19]}
        self.names = {11:21, 13:22, 15:22, 17:22, 19:0}
        s.card = self.names.__getitem__
        s.pile = lambda p, z: self.piles[z]
        s.uid = lambda p, z, i: self.piles[z][i]
        s.whose = lambda n: 17 if n == 2 else 0
        s.e = lambda op, p, z, *args: len(self.piles[z]) if op == "DuelGetCardNum" else 1
        counts = [[0]*18 for _ in range(2)]
        counts[1][HAND], counts[1][GRAVE], counts[1][OUT] = 2, 2, 1
        self.cells = [dict(player=1, locate=z, index=i, card_id=mid, face_up=True)
                      for z,i,mid in ((GRAVE,0,22),(GRAVE,1,22),(OUT,0,21))]
        self.link = dict(player=1, zone=GRAVE, number=1, card=21, state=0,
                         now=[1,OUT,0], effect=7, targets=[])
        self.packet = dict(facts=dict(chain=[self.link], locked=[], activating=None, resolving=None),
                           frame=dict(board=dict(my_player=0, counts=counts, cards=self.cells)))
        s.asked = [dict(end=4, said=[self.packet])]

    def test_only_the_paid_copy_qualifies_for_this_check(self):
        s = self.s
        self.assertEqual(eligibility.disclosed_hand_cost(s,2),17)
        self.assertFalse(eligibility.disclosed_hand_cost(s,1))
        self.assertFalse(eligibility.disclosed_hand_cost(s,3))
        self.assertEqual(self.piles[HAND], [15,17,19])
        self.assertEqual(self.names[19], 0)
        s.excluded.add((2,17))
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))

    def test_marked_cost_arrives_after_its_slot_is_checked(self):
        s = self.s
        s.arrivals = piles.Arrivals()
        s.arrivals.read(0, s.want, [])
        s.seat = SimpleNamespace(pile_serial=1, stays={}, pile_entry={})
        labels = self.packet["facts"]["pile_names"] = [[1, GRAVE, 1, 22, 99, 2]]
        self.assertEqual(eligibility.disclosed_hand_cost(s,2), 17)
        self.assertEqual(s.seat.stays, {})
        self.assertEqual(s.seat.pile_entry, {})
        self.assertEqual(s.seat.pile_serial, 1)
        self.assertEqual(self.piles[GRAVE], [13])
        for i, value in ((2,0), (3,23), (5,1), (5,3)):
            before = labels[0][i]
            labels[0][i] = value
            self.assertFalse(eligibility.disclosed_hand_cost(s,2), (i, value))
            labels[0][i] = before
        s.arrivals.entered[2] = 4
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))
        s.arrivals.entered[2] = 3
        s.seat.pile_serial = 0
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))
        s.seat.pile_serial = 1
        s.uid = lambda p,z,i: 15 if z == HAND else self.piles[z][i]
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))

    def test_pending_payment_does_not_validate_an_older_copy_or_a_later_link(self):
        s = self.s
        s.arrivals = piles.Arrivals()
        # A face-up flip advances only the exposed-stay serial.
        s.arrivals.read(0, [["CardFlipTurn",slot(OUT),1,0,42],
                            ["CardMove",0,slot(HAND),slot(GRAVE),22]], [])
        s.arrivals.read(2, s.want[2:], [])
        s.seat = SimpleNamespace(pile_serial=1, stays={13:(2,1,GRAVE,22)}, pile_entry={13:1})
        labels = self.packet["facts"]["pile_names"] = [[1, GRAVE, 0, 22, 99, 1], [1, GRAVE, 1, 22, 99, 2]]
        self.assertEqual(eligibility.disclosed_hand_cost(s,2), 17)
        labels[0][5], labels[1][5] = 2, 1
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))
        labels[0][5], labels[1][5] = 1, 2
        s.seat.pile_entry.pop(13)
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))
        s.asked[0]["end"] = 2
        self.assertFalse(piles.arriving_payment(s,2,17,(1,GRAVE,1),22,2))

    def test_check_requires_a_matching_visible_link_and_public_cost(self):
        s = self.s
        for k, v in (("effect",8), ("now",[0,OUT,0]), ("state",1), ("player",0),
                     ("zone",OUT), ("card",23), ("targets",[[1,GRAVE,0]])):
            old, self.link[k] = self.link[k], v
            self.assertFalse(eligibility.disclosed_hand_cost(s,2), k)
            self.link[k] = old
        for n, k, v in ((0,2,23), (0,3,3<<16), (1,1,0), (1,2,slot(GRAVE)), (1,3,slot(GRAVE)), (1,4,23),
                        (2,4,0), (2,2,slot(HAND,0,False)),
                        (2,3,slot(GRAVE)), (2,1,0), (3,3,2)):
            old, s.want[n][k] = s.want[n][k], v
            self.assertFalse(eligibility.disclosed_hand_cost(s,2), (n,k))
            s.want[n][k] = old
        s.uids[1] = 13
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))
        s.uids[1], s.uids[0] = 11,13
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))

    def test_no_extension_to_a_different_link_or_resolution(self):
        s = self.s
        facts = self.packet["facts"]
        for key, value in (("resolving",1), ("locked",[[1,HAND,0]]), ("activating",dict(uid=11))):
            old, facts[key] = facts[key], value
            self.assertFalse(eligibility.disclosed_hand_cost(s,2), key)
            facts[key] = old
        s.public.chain = [dict(number=1,card=23)]
        s.want[-1][3] = self.link["number"] = 2
        facts["chain"].insert(0,dict(number=1,card=24))
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))

    def test_no_later_disclosure_or_conflicting_board(self):
        s = self.s
        s.asked[0]["end"] = 3
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))
        s.asked[0]["end"] = 4
        self.cells[0]["card_id"] = 23
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))
        self.cells[0]["card_id"] = 22
        s.asked.insert(0,dict(end=1))
        s.next = 1
        self.assertFalse(eligibility.disclosed_hand_cost(s,2))

    def test_eligibility_never_reopens_a_conflicting_cost(self):
        s = self.s
        s.force = SimpleNamespace(unknown=frozenset(),wild=SimpleNamespace(value=0))
        for near in (False,True):
            s.eligibility_at(2,near)
            self.assertEqual(s.force.unknown, {17})
            self.assertTrue(s.force.wild.value)
            s.excluded.add((2,17))
            s.eligibility_at(2,near)
            self.assertEqual(s.force.unknown, set())
            self.assertFalse(s.force.wild.value)
            s.excluded.clear()
            s.uids[1] = 13
            s.eligibility_at(2,near)
            self.assertFalse(s.force.wild.value)
            self.assertFalse(s.force.unknown)
            s.uids[1] = 11
