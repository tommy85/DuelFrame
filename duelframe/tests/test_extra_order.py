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
