"""A later hand disclosure must not change an unresolved chain's source."""
from collections import Counter
import pickle
import struct
from types import SimpleNamespace
import unittest

from duelframe.shadow import pending
from duelframe.shadow.shadow import Shadow


class PendingSource(unittest.TestCase):
    def saved_link(self,z=16):
        s = Shadow.__new__(Shadow)
        s.me,s.him = 1,0
        address = 1<<14 | z<<1
        s.want = [["PhaseChange",0,2,0,0],["CardHappen",16402,55,11<<16,55],
                  ["CardMove",1<<24,26,address,77],["ChainSet",0,9,1,55],
                  ["ChainRun",0,9,1,55],["ChainEnd",0,9,1,55],
                  ["CardHappen",address,77,12<<16,77],["ChainSet",0,z,1,77],
                  ["ChainRun",0,z,1,77],["ChainStep",0,z,0,77],["DeckShuffle",0,0,0,0],
                  ["ChainEnd",0,z,1,77],["HandShuffle",0,0,0,0]]
        receipt = (8,0,z,77)
        s.arrivals = SimpleNamespace(entered={8:3},by_row={6:receipt})
        chain = [dict(number=1,state=1,player=0,zone=z,card=77,uid=18,effect=12)]
        low = bytearray(pending.LINKED+4)
        struct.pack_into("<I",low,pending.LINKED,1)
        struct.pack_into("<I",low,pending.LINKED-12,1)
        struct.pack_into("<3H16xH",low,pending.LINKS,77,0,z,24)
        self.point = SimpleNamespace(cursor=10,low=low,waiting=("RunDialog",2,1,34,0),
            came=[0,4,18,4,4,4,18,18,18,0],
            mind=pickle.dumps((dict(chain=chain,resolving=1),dict(stays={18:receipt}))))
        s.stack = [SimpleNamespace(cursor=i,waiting=None) for i in (0,1,6)]+[self.point]
        return s

    def test_native_link_and_rebound_pile_disagree_on_the_same_public_stay(self):
        for z in (16,17):
            s = self.saved_link(z)
            before = bytes(self.point.low),self.point.mind,list(self.point.came)
            self.assertEqual(s.entry_before(12),1)
            self.assertEqual(before,(self.point.low,self.point.mind,self.point.came))
            struct.pack_into("<H",self.point.low,pending.LINKS+22,18)
            self.assertEqual(s.entry_before(12),3)

    def exited(self,z=16):
        s = self.saved_link(z)
        point = self.point
        public,seat = pickle.loads(point.mind)
        receipt = seat["stays"].pop(18)
        # Another copy left first. Both moves can use the same top address.
        address = 1<<14 | z<<1
        s.want[6][1] = address | (1<<6)
        s.want[10:11] = [["CardMove",0,address,26,77],["CardMove",0,address,90,77]]
        s.arrivals.by_row.update({10:(9,0,z,77),11:receipt})
        point.came += [32,18]
        point.cursor = 12
        point.mind = pickle.dumps((public,seat))
        return s

    def test_source_exit_before_chain_end_rewinds_only_the_proven_instance(self):
        for z in (16,17):
            s = self.exited(z)
            before = bytes(self.point.low),self.point.mind,list(self.point.came)
            self.assertEqual(s.entry_before(13),1)
            self.assertEqual(before,(bytes(self.point.low),self.point.mind,self.point.came))
            struct.pack_into("<H",self.point.low,pending.LINKS+22,18)
            self.assertEqual(s.entry_before(13),3)

    def test_source_can_pay_its_own_exit_before_chain_set(self):
        s = self.exited()
        self.point.came[7:12] = [18,18,18,0,32]
        s.want.insert(7,s.want.pop(11))
        s.want[7][1] = 1<<24
        s.want[7][3],s.want[11][3] = 26,90
        refs = s.arrivals.by_row
        refs[7] = refs.pop(11)
        refs[11] = refs.pop(10)
        self.assertEqual(s.entry_before(13),1)
        refs[7] = refs[11]
        self.assertEqual(s.entry_before(13),3)

    def test_unproven_or_later_exit_cannot_rebind_a_link(self):
        for why in ("copy","receipt","uid","face","zone","actor","name","duplicate","later","arrival","conflict"):
            s = self.exited()
            if why=="copy": s.arrivals.by_row[11] = s.arrivals.by_row[10]
            if why=="receipt": del s.arrivals.by_row[11]
            if why=="uid": self.point.came[11] = 32
            if why=="face": s.want[11][2] &= ~(1<<14)
            if why=="zone": s.want[11][2] += 2
            if why=="actor": s.want[11][2] += 1
            if why=="name": s.want[11][4] += 1
            if why=="duplicate": self.point.came[10] = 18
            if why=="later": self.point.cursor = 11
            if why=="arrival": self.point.came[2] = 32
            if why=="conflict":
                public,seat = pickle.loads(self.point.mind)
                seat["stays"][18] = s.arrivals.by_row[10]
                self.point.mind = pickle.dumps((public,seat))
            self.assertEqual(s.entry_before(13),3,why)

    def test_only_the_resolving_layer_can_rebind_a_same_name_source(self):
        s = self.saved_link()
        point = self.point
        public,seat = pickle.loads(point.mind)
        active = public["chain"][0]
        public["resolving"] = active["number"] = 2
        public["chain"].insert(0,dict(active,number=1,state=0,uid=24))
        point.mind = pickle.dumps((public,seat))
        s.want[7][3] = s.want[8][3] = s.want[11][3] = 2
        s.want[6:6] = [["CardHappen",16416,77,12<<16,77],["ChainSet",0,16,1,77]]
        s.arrivals.by_row[8] = s.arrivals.by_row.pop(6)
        point.came[6:6] = [24,24]
        point.cursor += 2
        for offset in (0,-12):
            struct.pack_into("<I",point.low,pending.LINKED+offset,2)
        start = pending.LINKS+pending.LINK_SIZE
        struct.pack_into("<3H16xH",point.low,start,77,0,16,26)
        self.assertEqual(s.entry_before(13),1)
        struct.pack_into("<H",point.low,start+22,18)
        struct.pack_into("<H",point.low,pending.LINKS+22,26)
        self.assertEqual(s.entry_before(13),3)

    def test_unrelated_or_incomplete_arrivals_do_not_rewind_an_active_link(self):
        for why in ("name","step","arrival","copy","set","level","pending","closed","zone"):
            s = self.saved_link()
            if why=="name": s.want[2][4] = 78
            if why=="step": s.want[8][3] = 2
            if why=="arrival": s.arrivals.entered[8] = 7
            if why=="copy": s.arrivals.by_row[6] = (9,0,16,77)
            if why=="set": self.point.came[7] = 24
            if why=="level": struct.pack_into("<I",self.point.low,pending.LINKED-12,2)
            if why=="pending": self.point.came[2] = 24
            if why=="closed": self.point.mind = pickle.dumps((dict(chain=[]),{}))
            if why=="zone": struct.pack_into("<H",self.point.low,pending.LINKS+4,17)
            self.assertEqual(s.entry_before(12),3,why)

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


class PendingTarget(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.want = [
            ["HandShuffle",1,0,0,0], ["CardMove",5<<16,27,17,0], ["CardSet",1,8,0,0],
            ["PhaseChange",0,2,0,0], ["CardHappen",32,53,12<<16,53],
            ["CardLockon",1,8,0,0], ["ChainSet",0,16,1,53],
            ["CardHappen",15,29,11<<16,29], ["ChainSet",1,7,2,29],
        ]
        s.cursor = len(s.want)
        self.lock = dict(uid=27, slot=(1,8,0))
        self.link = dict(uid=64, number=1, targets=[self.lock], state=0)
        s.public = SimpleNamespace(locked=[], chain=[self.link, dict(uid=51, number=2, targets=[], state=0)])
        s.stack = [SimpleNamespace(cursor=s.cursor, came=[0,27,0,0,64,27,64,51,51], low=[], here={})]
        s.stats = Counter()
        s.book = SimpleNamespace(first=[None,0,0], crossed=[(0,1,2)], changed=None)
        s.crossing_owner = lambda at,w: 27 if w == 1 else 79
        s.cross = lambda *args: False

    def test_reapply_the_saved_target_before_resolving_a_lower_link(self):
        s = self.s
        self.assertTrue(s.turn_about())
        self.assertEqual(s.book.changed, 4)
        self.assertEqual(s.stack[-1].came[5], 79)
        self.assertEqual(s.stats["chain targets rebound at selection"], 1)
        self.assertFalse(s.turn_about())

    def test_pending_lock_before_chain_set_and_earlier_rebuild(self):
        s = self.s
        s.cursor = s.stack[-1].cursor = 6
        s.public.chain, s.public.locked = [], [self.lock]
        self.assertEqual(s.rebound_target(0,79,27), 4)
        s.book.changed = 1
        self.assertTrue(s.turn_about())
        self.assertEqual(s.book.changed, 1)

    def test_require_the_unresolved_link_the_original_slot_and_the_recorded_handle(self):
        s = self.s
        self.assertIsNone(s.rebound_target(0,79,33))
        for obj,key,value in ((self.lock,"slot",(1,7,0)), (self.link,"state",2),
                              (self.link,"uid",63), (self.link,"number",2),
                              (s.stack[-1].came,5,35), (s.want[5],3,1), (s.want[5],3,2),
                              (s.want[0],0,"MonstShuffle"), (s.want[6],0,"ChainEnd")):
            old,obj[key] = obj[key],value
            self.assertIsNone(s.rebound_target(0,27,79))
            obj[key] = old
        s.want[7] = ["HandShuffle",1,0,0,0]
        self.assertIsNone(s.rebound_target(7,27,79))
