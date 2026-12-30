"""A later hand disclosure must not change an unresolved chain's source."""
from collections import Counter
from types import SimpleNamespace
import unittest

from duelframe.shadow.shadow import Shadow


class PendingSource(unittest.TestCase):
    def attack(self, *, direct=False):
        s = Shadow.__new__(Shadow)
        s.want = [["HandShuffle",1,0,0,0],["CardMove",5<<16,27,32777,0],
                  ["CardSet",1,4,1,0],["PhaseChange",0,3,0,0],
                  ["BattleAttack",512,1,-1,0],["BattleAttack",512,1,7 if direct else 4,0],
                  ["ChainSet",0,2,1,60],["ChainRun",0,2,1,60],["ChainEnd",0,2,1,60]]
        low = bytearray(7600)
        def field(p,z,uid):
            i = s.zone(p,z)
            low[i:i+4] = bytes((77,0,uid&1,uid>>1))
        field(0,2,8)
        field(1,4,29)
        field(1,3,7)
        s.stack = [SimpleNamespace(cursor=4,low=low),SimpleNamespace(cursor=9,low=bytearray(low))]
        return s

    def test_rebound_defender_needs_the_declared_attack_even_across_completed_links(self):
        s = self.attack()
        self.assertEqual(s.rebound_attack(0,29,7),4)
        self.assertEqual(s.rebound_attack(0,9,8),4)
        self.assertIsNone(s.rebound_attack(0,7,9))
        self.assertIsNone(s.rebound_attack(4,29,7))
        self.assertIsNone(self.attack(direct=True).rebound_attack(0,29,7))
        s.stack[0].cursor = 0
        self.assertIsNone(s.rebound_attack(0,29,7))

    def test_a_later_occupant_or_a_new_battle_cannot_change_an_earlier_target(self):
        s = self.attack()
        s.stack[-1].low[:] = bytes(len(s.stack[-1].low))
        self.assertEqual(s.rebound_attack(0,29,7),4)
        for v in ("PhaseChange","TurnChange","DuelEnd","BattleEnd","BattleRun"):
            s.want[-1] = [v,0,0,0,0]
            self.assertIsNone(s.rebound_attack(0,29,7))
        s.want[-1] = ["BattleAttack",512,1,-1,0]
        self.assertIsNone(s.rebound_attack(0,29,7))
        s.want[-1] = ["BattleAttack",512,1,4,0]
        self.assertIsNone(s.rebound_attack(0,29,7))
        s = self.attack()
        for i,j in ((4,1),(4,3),(5,1),(5,2),(5,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(s.rebound_attack(0,29,7))
            s.want[i][j] ^= 1

    def test_declaration_uses_the_exact_source_command_snapshot(self):
        s = self.attack()
        source = s.stack[0]
        source.cursor = 3
        for change in (["CardMove",0,16393,16417,77],["CardSwap",0,16393,16391,0],
                       ["MonstShuffle",1,24,0,0]):
            s.want[3] = change
            self.assertIsNone(s.rebound_attack(0,29,7))
        source.cursor,source.waiting = 4,("WaitInput",3,0,2,0)
        source.n,source.ways = 1,[[("DuelComDoCommand",0,2,0,0)]]
        s.stack.insert(1,SimpleNamespace(cursor=4,waiting=("WaitInput",8,49,2,0),low=bytearray(source.low)))
        self.assertEqual(s.entry_before(4),0)
        self.assertEqual(s.rebound_attack(0,29,7),4)
        source.ways[0] = [("DuelComDoCommand",0,1,0,0)]
        self.assertEqual(s.entry_before(4),1)
        self.assertIsNone(s.rebound_attack(0,29,7))

    def prepare(self, row, uid=7, changed=None, *, continuous=False, unnumbered=False, number=1):
        s = self.s = Shadow.__new__(Shadow)
        s.want = [
            ["ChainEnd", 0, 2, 1, 2],
            ["HandShuffle", 1, 0, 0, 0],
            ["CardHappen", 27, 31, 11 << 16, 31],
            ["ChainSet", 1, 13, 1, 31],
            ["HandShuffle", 1, 0, 0, 0],
            ["CardHappen", 3, 33, 11 << 16, 33],
            ["ChainSet", 1, 1, 2, 33],
        ]
        came = [0, 0, 7, 7, 0, 11, 11]
        if continuous:
            s.want.insert(5, ["CardHappen", 27, 31, 0, 31])
            came.insert(5, 7)
        if unnumbered:
            s.want[2:4] = [["CardMove", 4 << 16, 27, 17, 31],
                           ["CardHappen", 17, 31, 0, 31], ["ChainSet", 1, 8, 1, 31]]
            came.insert(2, 7)
        s.stats, s.cursor = Counter(), len(s.want)
        s.public = SimpleNamespace(chain=[dict(uid=uid, number=number), dict(uid=11, number=2)])
        s.book = SimpleNamespace(first=[None, 0, 0], crossed=[(row, 1, 2)], changed=changed)
        s.crossing_owner = lambda at, w: 5 + 2*w
        s.stack = [SimpleNamespace(cursor=s.cursor, came=came, low=[], here={})]
        s.cross = lambda *args: None
        self.assertTrue(s.turn_about())
        self.assertFalse(s.turn_about())
        return s

    def test_shuffle_after_previous_link_precedes_the_pending_activation(self):
        s = self.prepare(1)
        self.assertEqual(s.book.changed, 1)
        self.assertEqual(s.stack[-1].came[2], 9)
        self.assertEqual(s.stack[-1].came[5], 11)

    def test_earlier_rebuild_point_is_preserved(self):
        self.assertEqual(self.prepare(1, changed=0).book.changed, 0)

    def test_later_shuffle_cannot_reassign_an_earlier_source(self):
        s = self.prepare(4)
        self.assertIsNone(s.book.changed)
        self.assertEqual(s.stack[-1].came[2], 7)

    def test_an_unrelated_pending_activation_needs_no_replay(self):
        self.assertIsNone(self.prepare(1, uid=13).book.changed)
        self.assertIsNone(self.prepare(1, number=3).book.changed)

    def test_a_continuous_effect_does_not_reopen_an_earlier_link(self):
        self.assertIsNone(self.prepare(4, continuous=True).book.changed)

    def test_unnumbered_spell_activation_still_has_a_matching_link(self):
        self.assertEqual(self.prepare(1, unnumbered=True).book.changed, 1)
