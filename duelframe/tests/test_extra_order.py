"""A public whole-pile removal is evidence about every exit, never an answer."""
from collections import Counter
import ctypes as C
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow import engine as d, extra
from duelframe.shadow.base import EXTRA, EXTRA_MONSTERS, OUT


class Private:
    def __init__(self):
        self.work = C.create_string_buffer(d.LOW)
        self.events, self.busy, self.waiting = [], {}, None
        self.uids = [6, 2, 4]
        self.moves = 0

    def __call__(self, method, player, zone, *args):
        if method == "DuelGetCardFace":
            return 0
        return 3 if player == 1 and zone == OUT else 0

    def step(self):
        i = self.work[0][0]
        self.moves += 1
        self.work[0] = i + 1
        self.events.append((d.VIEWS.index("CardMove"), self.uids[i], 28 | (2-i) << 6, 16418 | i << 6, 0, 0))
        return 0


class WholePile(unittest.TestCase):
    def setUp(self):
        a, b, c = sorted(EXTRA_MONSTERS)[:3]
        s = self.s = SimpleNamespace(me=1, him=0, e=Private(), stats=Counter(), stay={}, excluded={}, shown={}, held=set())
        s.public = SimpleNamespace(resolving=1, chain=[dict(number=1, player=1, zone=16, card=75, state=1)],
                                   shown={EXTRA: [{}, {}]})
        s.want = [["ChainStep", 257, 16, 0, 75]]
        s.want += [["CardMove", 0, 29 | (2-i) << 6, 35 | i << 6, x] for i, x in enumerate((a, b, c))]
        s.want += [["CardMove", 0, 28, 16418 | i << 6, x] for i, x in enumerate((a, b, c))]
        s.want += [["ChainEnd", 257, 16, 1, 75]]
        s.next, s.asked = 0, [dict(end=len(s.want))]
        self.pile = [2, 4, 6]
        s.pile = lambda *_: list(self.pile)
        self.names = {2: b, 4: a, 6: b, 1: a, 3: b, 5: c}
        s.uid = lambda p, z, i: 2*i+1
        s.real, s.free = lambda u: b if u == 6 else 0, lambda u: u != 6
        s.card, s.up = self.names.get, lambda *_: False
        def exchange(p, z, i, j):
            self.assertEqual((p, z), (0, EXTRA))
            self.pile[i], self.pile[j] = self.pile[j], self.pile[i]
        s.exchange = Mock(side_effect=exchange)
        s.name = Mock(side_effect=self.names.__setitem__)

    def test_automatic_permutation_is_read_once_and_stable_instances_are_retained(self):
        s = self.s
        before = bytes(s.e.work)
        extra.align(s, 4)
        self.assertEqual(s.e.moves, 3)
        self.assertEqual(bytes(s.e.work), before)
        self.assertEqual(s.e.events, [])
        self.assertEqual(self.pile[0], 6)
        self.assertNotIn(6, [call.args[0] for call in s.name.call_args_list])
        self.assertEqual([self.names[self.pile[i]] for i in (2, 0, 1)], [r[4] for r in s.want[4:7]])

    def test_inconsistent_or_partial_evidence_leaves_the_pile_alone(self):
        s = self.s
        for i, k in ((0, 4), (1, 2), (2, 3), (3, 4), (4, 2), (6, 3), (7, 3)):
            with self.subTest(row=i, field=k):
                s.want[i][k] ^= 1
                extra.align(s, 4)
                s.want[i][k] ^= 1
        s.asked[0]["end"] -= 1
        extra.align(s, 4)
        s.asked[0]["end"] += 1
        self.assertEqual(s.e.moves, 0)
        s.e.uids[2] = s.e.uids[1]
        extra.align(s, 4)
        s.e.uids[2] = 4
        s.excluded[6, 2] = {self.names[2]}
        extra.align(s, 4)
        s.name.assert_not_called()
        s.exchange.assert_not_called()

    def test_an_earlier_unknown_exit_cannot_occupy_a_reserved_later_instance(self):
        s = self.s
        s.held.add(2)
        self.names[2], self.names[4] = self.names[5], self.names[6]
        extra.align(s, 4)
        self.assertEqual(self.pile[1], 2)
        self.assertEqual(self.pile[0], 6)
        s.name.assert_called_once_with(4, self.names[1])

    def test_inconsistent_reserved_instances_are_not_renamed(self):
        s = self.s
        s.held.add(2)
        extra.align(s, 4)
        self.names[2] = 0
        extra.align(s, 4)
        s.name.assert_not_called()
        s.exchange.assert_not_called()

    def repeated(self):
        # The two anonymous reservations are names, not identities.
        # The third object was publicly known and must retain its UID.
        self.s.held.update((2,4,6))
        self.names[2] = self.names[4]
        self.s.want[6][4] = self.names[4]
        return self.s

    def test_complete_anonymous_group_preserves_each_reserved_copy(self):
        s = self.repeated()
        original = self.names.copy()
        extra.align(s,4)
        self.assertEqual(self.pile,[6,4,2])
        self.assertEqual(self.names,original)
        self.assertEqual(s.held,{2,4,6})
        self.assertEqual([self.names[self.pile[i]] for i in (2,0,1)],[x[4] for x in s.want[4:7]])
        self.assertEqual(s.stats["whole extra pile bound to public exits"],1)
        s.name.assert_not_called()
        s.exchange.assert_called_once_with(0,EXTRA,0,2)

    def test_public_identity_or_incomplete_duplicates_do_not_become_anonymous(self):
        for bad in ("partial","unreserved","shown","excluded","history","prior","phase"):
            with self.subTest(bad=bad):
                self.setUp()
                s = self.repeated()
                if bad=="partial":
                    s.want[6][4] = self.names[5]
                elif bad=="unreserved":
                    s.held.remove(4)
                elif bad=="shown":
                    s.shown[2] = self.names[2]
                elif bad=="excluded":
                    s.excluded[6,4] = {self.names[4]}
                elif bad=="history":
                    s.real = lambda u:self.names[u] if u in (4,6) else 0
                elif bad=="prior":
                    s.free = lambda u:u==2
                else:
                    s.stay[2] = 4
                extra.align(s,4)
                self.assertEqual(self.pile,[2,4,6])
                s.name.assert_not_called()
                s.exchange.assert_not_called()

    def partial(self):
        s = self.s
        # One of three anonymous cards departs. The simulated first exit
        # uses index 2, which was reserved for a later public summon.
        s.want = [s.want[0],["CardMove",0,29,163,self.names[5]],s.want[4],s.want[-1]]
        s.asked[0]["end"] = 4
        s.real,s.free = lambda u:0, lambda u:True
        s.held_by_row = {2:4,7:6}
        s.held = {4,6}
        return s

    def test_a_partial_random_removal_preserves_the_later_summon(self):
        s = self.partial()
        extra.align(s,2)
        self.assertEqual(s.e.moves,1)
        self.assertEqual(self.pile,[2,6,4])
        self.assertEqual(s.held_by_row,{2:4,7:6})
        s.name.assert_not_called()
        self.assertEqual(s.stats["extra exits bound to reserved instances"],1)

    def test_a_partial_removal_cannot_use_a_conflicting_reservation(self):
        for conflict in ("absent","overlap","name","shown","prior","entry","excluded","missing"):
            self.setUp()
            s = self.partial()
            if conflict=="absent":
                del s.held_by_row[2]
            elif conflict=="overlap":
                s.held_by_row[7] = 4
            elif conflict=="name":
                self.names[4] = self.names[2]
            elif conflict=="shown":
                s.shown[6] = self.names[6]
            elif conflict=="prior":
                s.free = lambda u:u!=6
            elif conflict=="entry":
                s.stay[6] = 3
            elif conflict=="excluded":
                s.excluded[2,4] = {self.names[4]}
            else:
                s.asked[0]["end"] -= 1
            extra.align(s,2)
            s.name.assert_not_called()
            s.exchange.assert_not_called()

    def test_a_prompt_or_repeated_state_never_invokes_another_command(self):
        s = self.s
        s.e.step = Mock(return_value=0)
        extra.align(s, 4)
        s.e.step.assert_called_once()
        s.e.waiting = ("RunList", 1, 39, 0, 1)
        extra.align(s, 4)
        s.e.step.assert_called_once()
        s.name.assert_not_called()
        s.exchange.assert_not_called()
