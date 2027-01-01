"""Only a public difference of multisets can correct anonymous hidden exits."""
from collections import Counter
import ctypes
import itertools
import struct
from types import SimpleNamespace as Obj
import unittest

from duelframe.shadow.base import EXTRA, OUT, IDS, HIGH, SLOTS
from duelframe.shadow.shadow import Shadow


class Reinspection(unittest.TestCase):
    def scene(self):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,5,1
        s.stack = [Obj(cursor=4)]
        s.seat = Obj(backs={9:(3,1),11:(4,1)},stays={},visible={})
        s.public = Obj(shown={EXTRA:[{},{}]})
        s.held,s.told,s.stay,s.excluded = set(),set(),{},set()
        s.stats,s.reinspected = Counter(),set()
        s.shown = {3:41,5:41,7:42,9:43,11:44}
        self.engine = s.shown.copy()
        self.edits = []
        s.real = lambda u:0
        s.card = self.engine.get
        s.up = lambda p,i:False
        s.want = [["CardLockon",1,14,2,45],["CardMove",0,29,35,45],
                  ["CardMove",1<<24,29,99,0],["CardMove",1<<24,29,163,0],
                  ["ChainEnd",257,7,1,71]]
        s.uids = [13,13,9,11,15]
        counts = [[0]*18,[0]*18]
        counts[1][EXTRA] = 6
        choices = [dict(api="pick",card_id=m,args=[i]) for i,m in enumerate([41,41,42,43,44,45])]
        self.frame = dict(board=dict(my_player=0,counts=counts),choices=choices,window="RunList",subtype=7,
                          selection=dict(picked=[],count=6))
        s.asked = [dict(ask=["RunList",0,7,0],end=0,said=[dict(frame=self.frame)])]
        self.piles = {EXTRA:[3,5,7],OUT:[13,9,11]}
        s.pile = lambda p,z:self.piles[z]

        def rename(u,mid,*,since):
            self.edits.append((u,mid,since))
            self.engine[u] = mid
        s.name = rename
        return s

    def test_duplicate_stays_and_back_ordinals_are_preserved(self):
        s = self.scene()
        all_names = Counter(s.shown.values())
        wanted = Counter([41,43,44])
        self.assertTrue(s.remaining_extra(self.piles[EXTRA],wanted,{5}))
        self.assertEqual(s.shown[5],41)
        self.assertEqual(s.shown,self.engine)
        self.assertEqual(Counter(self.engine[u] for u in self.piles[EXTRA]),wanted)
        self.assertEqual(Counter(self.engine.values()),all_names)
        self.assertEqual(s.seat.backs,{9:(3,1),11:(4,1)})
        self.assertEqual(self.piles,{EXTRA:[3,5,7],OUT:[13,9,11]})
        self.assertEqual([k for _,_,k in self.edits],[4]*4)

    def test_cost_and_effect_can_both_remove_a_hidden_group(self):
        for flags in (0,1<<24,3<<16):
            s = self.scene()
            for row in s.want[2:4]:
                row[1] = flags
            valid = flags != 3<<16
            self.assertEqual(s.remaining_extra(self.piles[EXTRA],Counter([41,43,44]),{5}),valid)
            self.assertEqual(bool(self.edits),valid)

    def test_a_provisional_copy_is_free_only_after_the_actual_same_name_exit(self):
        for issue in ("valid","later","prior","actual","held twice","still here","wrong name",
                      "different source","published","bound","visible"):
            s = self.scene()
            s.held,s.held_by_row = {3},{1:3}
            s.seat.met = {3}
            s.shown.pop(3)
            s.way = lambda u:0
            self.engine[13] = 41
            s.want[1] = ["CardMove",0,29,16417,41]
            if issue=="later": s.cursor = 1
            if issue=="prior": s.uids[0] = 3
            if issue=="actual": s.uids[1] = 3
            if issue=="held twice": s.held_by_row[7] = 3
            if issue=="still here": s.uids[1] = 5
            if issue=="wrong name": s.want[1][4] = 42
            if issue=="different source": s.want[1][2] = 31
            if issue=="published": s.shown[3] = 41
            if issue=="bound": s.way = lambda u:1
            if issue=="visible": s.seat.stays[3] = (3,1,EXTRA,41)
            self.assertEqual(s.pending_extra(3,self.piles[EXTRA]),issue!="valid",issue)

    def test_later_named_exit_is_subtracted_from_the_same_inspected_group(self):
        s = self.scene()
        self.frame["choices"].append(dict(api="pick",card_id=46,args=[6]))
        self.frame["board"]["counts"][1][EXTRA] = self.frame["selection"]["count"] = 7
        s.want[4] = ["CardMove",3<<16,29,16385,46]
        self.assertTrue(s.remaining_extra(self.piles[EXTRA],Counter([41,43,44]),{5}))

    def test_current_menu_excludes_a_public_pendulum_return_from_anonymous_substitutions(self):
        for defect in ("wrong row","no source","hidden return","changed hand","net gain","valid"):
            s = self.scene()
            if defect=="net gain":
                self.frame["choices"].pop()
                self.frame["board"]["counts"][1][EXTRA] = self.frame["selection"]["count"] = 5
                s.want[:2] = [["PhaseChange",1,2,0,0],["CardMove",0,31,27,0]]
            s.e = lambda fn,p,z,i: int(i==3)
            self.piles[EXTRA].append(15)
            self.engine[15] = 46
            s.real = lambda u:46 if u==15 else 0
            s.uids[-1] = 15
            s.want[4] = ["CardMove",6<<16,16385,16413,46]
            s.want.append(["CardMove",0,29,227,43])
            counts = [[0]*18,[0]*18]
            counts[1][EXTRA] = 4
            frame = dict(board=dict(my_player=0,counts=counts),window="RunList",subtype=75,
                         selection=dict(picked=[],count=4),choices=[
                             dict(api="pick",card_id=m,args=[i]) for i,m in enumerate([41,43,44,46])])
            s.asked.append(dict(ask=["RunList",0,75,0],end=5,said=[dict(frame=frame)]))
            if defect=="wrong row": s.asked[-1]["end"] = 4
            if defect=="no source": s.uids[-1] = 0
            if defect=="hidden return": s.want[4][3] = 29
            if defect=="changed hand": s.want[5][2] = 27
            self.assertEqual(s.restored_extra(5),defect in ("valid","net gain"),defect)
            self.assertEqual(bool(self.edits),defect in ("valid","net gain"))
            self.assertEqual(self.engine[15],46)

    def test_rewind_keeps_the_previous_disclosure_and_the_new_one_separate(self):
        s = self.scene()
        buf = ctypes.create_string_buffer(HIGH+1)
        s.at,s.size = ctypes.addressof(buf),ctypes.sizeof(buf)
        s.e,s.serial,s.here,s.waiting,s.say = Obj(),itertools.count(),0,None,None
        s.names,s.released,s.prior_exits = [],{},{}
        s.forms = {mid:(mid.to_bytes(2,"little"),0) for mid in s.shown.values()}
        s.card = lambda u:struct.unpack_from("<H",buf,IDS+8*u)[0]
        del s.name
        for u,m in s.shown.items():
            struct.pack_into("<H",buf,IDS+8*u,m)
        def fill(zone,ids):
            for i,u in enumerate(ids):
                struct.pack_into("<HBB",buf,SLOTS[zone][1]+4*i,s.card(u),1,u>>1)
        before = s.shown.copy()
        s.cursor = 2
        fill(EXTRA,[3,5,7,9,11])
        early = s.keep()
        s.cursor = 5
        fill(EXTRA,[3,5,7])
        fill(OUT,[13,9,11])
        late = s.keep()
        self.assertTrue(s.remaining_extra(self.piles[EXTRA],Counter([41,43,44]),{5}))
        after = s.shown.copy()
        self.assertNotEqual(before,after)
        for at,expected in ((early,before),(late,after))*2:
            s.back(at)
            self.assertEqual(s.shown,expected)
            self.assertEqual({u:s.card(u) for u in expected},expected)

    def test_contradiction_does_not_partially_rename_the_group(self):
        for defect in ("missing","anonymous","face","stamp","earlier","duplicate","later",
                       "unknown","slot","held","known","wrong pile","older menu","exposed"):
            s = self.scene()
            if defect=="missing": s.asked.clear()
            if defect=="anonymous": self.frame["choices"][0]["card_id"] = 0
            if defect=="face": s.up = lambda p,i:i==2
            if defect=="stamp": s.seat.backs[11] = (3,1)
            if defect=="earlier": s.stack[0].cursor = 3
            if defect=="duplicate": s.uids[3] = 9
            if defect=="later": s.uids[-1] = 11
            if defect=="unknown": self.frame["choices"][-1]["card_id"] = 46
            if defect=="slot": s.want[3][3] -= 64
            if defect=="held": s.held.add(11)
            if defect=="known": s.real = lambda u:44 if u==11 else 0
            if defect=="wrong pile": s.want[3][2] = 31
            if defect=="older menu": s.asked[0]["ask"][1] = 1
            if defect=="exposed": s.want[2][4] = 43
            before = s.shown.copy()
            self.assertFalse(s.remaining_extra(self.piles[EXTRA],Counter([41,43,44]),{5}),defect)
            self.assertEqual(s.shown,before)
            self.assertEqual(self.edits,[])
