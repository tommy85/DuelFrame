"""Rebind monster shuffles when a later reveal settles a hidden departure."""
import collections
import struct
from types import SimpleNamespace
import unittest

from duelframe.shadow import base
from duelframe.shadow.shadow import Shadow


class ShuffledExit(unittest.TestCase):
    def hand_history(self):
        s = Shadow.__new__(Shadow)
        s.want = [
            ["HandShuffle", 0, 0, 0, 0],
            ["CardMove", 0, 26, 30, 0],
            ["CardMove", 11 << 16, 30, 26, 0],
            ["ChainEnd", 0, 7, 1, 12],
            ["CardHappen", 16410, 41, 11 << 16, 41],
            ["ChainSet", 0, 13, 1, 41],
            ["ChainRun", 0, 13, 1, 41],
            ["CardMove", 3 << 16, 16410, 49160, 41],
            ["ChainEnd", 0, 13, 1, 41],
            ["CardMove", 0, 49160, 16416, 41],
            ["CardMove", 3 << 16, 28, 16394, 55],
        ]
        s.cursor, s.stats = len(s.want), collections.Counter()
        s.public = SimpleNamespace(chain=[])
        s.book = SimpleNamespace(first=[None, 0, 0], crossed=[(0, 1, 2)], changed=None)
        s.crossing_owner = lambda row, way: 2 * way
        point = SimpleNamespace(cursor=s.cursor, came=[0, 4, 4, 8, 4, 4, 4, 4, 4, 4, 6],
                                low=bytearray(base.LOW), here={})
        s.stack = [point]
        return s

    def test_hand_reassignment_rebuilds_material_history_on_the_right_copy(self):
        s = self.hand_history()
        self.assertTrue(s.turn_about())
        self.assertEqual(s.book.changed, 4)
        self.assertEqual(s.stack[-1].came[7:11], [2, 2, 2, 6])
        self.assertFalse(s.turn_about())
        s = self.hand_history()
        s.book.changed = 1
        self.assertTrue(s.turn_about())
        self.assertEqual(s.book.changed, 1)

    def test_only_completed_placements_of_the_exchanged_instances_count(self):
        s = self.hand_history()
        came = s.stack[-1].came
        self.assertIsNone(s.rebound_monster(1, 8, 10, came))
        self.assertIsNone(s.rebound_monster(9, 2, 4, came))
        self.assertIsNone(s.rebound_monster(1, 2, 4, came[:7]))
        self.assertEqual(s.rebound_monster(7, 2, 4, came[:8]), 4)
        for src, dst in ((16410, 16), (16410, 49160 + 64), (16386, 49160)):
            s.want[7][2:4] = src, dst
            self.assertIsNone(s.rebound_monster(1, 2, 4, came))

    def test_a_late_disclosure_moves_the_returned_copy_cutoff_with_the_payment(self):
        s = self.hand_history()
        s.him = 0
        s.released = {4:3}
        s.want[2] = ["CardMove",9<<16,30,26,0]
        s.stack[-1].came[2] = 14
        self.assertTrue(s.turn_about())
        self.assertEqual(s.stack[-1].came[1:3],[2,14])
        self.assertEqual(s.released,{2:3})
        self.assertEqual(s.stats["hidden deck exits rebound after hand shuffle"],1)

    def test_transferring_the_latest_exit_keeps_the_earlier_identity_boundary(self):
        s = self.hand_history()
        s.him, s.released, s.prior_exits = 0, {4:8}, {4:{3}}
        s.want[4:8] = [["HandShuffle",0,0,0,0],["CardMove",0,26,30,0],
                       ["DeckShuffle",0,0,0,0],["CardMove",9<<16,30,26,0]]
        came = s.stack[-1].came
        came[4:8] = [0,4,0,14]
        s.rebound_release(4,2,4,came)
        self.assertEqual(s.released,{2:8})
        self.assertEqual(s.used_exits(),{3,8})
        self.assertEqual([s.cutoff(4,n) for n in (2,3,6,8)],[0,3,3,3])
        self.assertEqual([s.cutoff(2,n) for n in (6,8)],[0,8])

    def test_no_cutoff_transfer_without_a_hidden_return_and_separate_exit(self):
        for test in ("prior","future","zone","face","same","other","extra","collision","controller","later",
                     "wrong owner","not an exit","named","open hand"):
            s = self.hand_history()
            s.him = 0
            s.released = {4:3}
            came = s.stack[-1].came
            came[2] = 14
            if test=="prior":
                s.released[4] = 1
            elif test=="future":
                s.released[4] = len(came)+1
            elif test=="zone":
                s.want[1][3] = 16416
            elif test=="face":
                s.want[1][3] |= 1<<14
            elif test=="named":
                s.want[1][4] = 42
            elif test=="open hand":
                s.want[1][2] |= 1<<14
            elif test=="wrong owner":
                came[2] = 15
            elif test=="not an exit":
                s.want[2][3] = 30
            elif test=="same":
                came[2] = 4
            elif test=="other":
                came[1] = 6
            elif test=="extra":
                s.want[2][2] = 28
            elif test=="collision":
                s.released[2] = 1
            elif test=="controller":
                s.want[0][1] = 1
            else:
                s.want[2:2] = [["CardMove",0,30,32,0]]
                came.insert(2,4)
                s.released[4] += 1
            before = s.released.copy()
            s.rebound_release(0,2,4,came)
            self.assertEqual(s.released,before,test)

    def test_a_tribute_set_is_not_a_face_down_special_summon(self):
        s = self.hand_history()
        s.want[6:9] = [["CardMove",8<<16,16392,16416,60],["CardMove",5<<16,26,32776,0],
                       ["CardSet",0,4,1,0]]
        s.stack[-1].came[6] = 12
        self.assertIsNone(s.rebound_monster(1,2,4,s.stack[-1].came))
        self.assertTrue(s.turn_about())
        self.assertIsNone(s.book.changed)
        self.assertEqual(s.stack[-1].came[6:8],[12,2])
        s.want[7][1] = 3<<16
        self.assertEqual(s.rebound_monster(1,2,4,s.stack[-1].came),4)

    def test_facedown_banishment_retains_the_effect_handle_after_a_set(self):
        s = self.hand_history()
        s.want[1:] = [["CardMove",5<<16,26,32776,0],["CardSet",0,4,1,0],
                      ["PhaseChange",1,2,0,0],["CardHappen",16389,51,11<<16,51],
                      ["CardLockon",0,4,0,0],["ChainSet",257,2,1,51],
                      ["ChainRun",257,2,1,51],["ChainStep",257,2,0,51],
                      ["CardMove",0,32776,34,0],["ChainEnd",257,2,1,51]]
        came = s.stack[-1].came = [0,4,4,0,7,4,7,7,0,4,7]
        self.assertIsNone(s.rebound_monster(1,2,4,came[:9]))
        self.assertIsNone(s.rebound_monster(1,2,10,came))
        for origin,dest in ((32776,16418),(32776,32),(32840,34),(49160,34)):
            s.want[9][2:4] = origin,dest
            self.assertIsNone(s.rebound_monster(1,2,4,came))
        s.want[9][2:4] = 32776,34
        self.assertEqual(s.rebound_monster(1,2,4,came),4)
        self.assertTrue(s.turn_about())
        self.assertEqual(s.book.changed,4)

    def test_late_pile_replacement_rebuilds_a_direct_summon_even_after_chain_end(self):
        for zone in (base.DECK, base.EXTRA):
            s = self.hand_history()
            s.want[7][2] = zone << 1
            s.him, s.uids = 0, s.stack[-1].came
            s.released, s.waive = {}, set()
            s.binds = collections.defaultdict(set)
            s.book = SimpleNamespace(first=[None, 1, 7], label=lambda w: 10*w, must=lambda w: None)
            s.fourth = lambda *args: False
            s.bind = lambda *args: None
            s.pile = lambda p, z: [2]
            s.card = lambda uid: 20
            s.back = lambda point: None
            self.assertEqual(s.binding(), 4)
            # The link was set before the replacement and keeps its own source.
            self.assertEqual(s.uids[7:10], [2, 4, 2])
            self.assertEqual(s.uids[1], 4)

    def test_late_monster_shuffle_replays_the_link_that_selected_the_departed_card(self):
        s = Shadow.__new__(Shadow)
        s.book = SimpleNamespace(first=[None, 0, 1], crossed=[(2, 1, 2)], changed=None)
        s.want = [
            ["CardMove", 0, 30, 0, 0], ["CardMove", 0, 30, 4, 0],
            ["MonstShuffle", 0, 5, 0, 0], ["ChainEnd", 0, 7, 1, 15],
            ["CardHappen", 5, 22, 1, 22], ["CardLockon", 0, 2, 0, 0],
            ["ChainSet", 1, 2, 1, 22], ["ChainRun", 1, 2, 1, 22],
            ["CardMove", 0, 4, base.OUT << 1, 0], ["ChainEnd", 1, 2, 1, 22],
        ]
        s.public = SimpleNamespace(chain=[])
        s.stats = collections.Counter()
        s.cursor = len(s.want)
        before = SimpleNamespace(cursor=4, low=bytearray(base.LOW), came=[2, 4, 0, 0], here={1: 2, 2: 4})
        last = SimpleNamespace(cursor=s.cursor, low=bytearray(base.LOW), came=before.came + [7, 4, 7, 7, 4, 7],
                               here={1: 2, 2: 4})
        s.stack = [before, last]
        for uid, name, index in [(2, 17, 0), (4, 28, 2)]:
            for point in s.stack:
                struct.pack_into("<H", point.low, base.IDS + 8 * uid, name)
                at = base.SLOTS[base.OUT][0] if point is last and uid == 4 else s.zone(0, index)
                struct.pack_into("<HH", point.low, at, name, uid << 7)
            before.low[s.zone(0, index) + 8] = name + 1
        self.assertIsNone(s.first_shuffled_exit(2, 2, 6))
        self.assertTrue(s.turn_about())
        self.assertEqual(s.book.changed, 4)
        self.assertEqual(before.low[s.zone(0, 0) + 8], 29)
        self.assertEqual(before.low[s.zone(0, 2) + 8], 18)
        self.assertFalse(s.turn_about())
