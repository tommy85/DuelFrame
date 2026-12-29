"""A public permission and the chain source can be different cards."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from collections import Counter

from duelframe.shadow.shadow import Shadow
from duelframe.shadow import engine


class SetPermission(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him, s.me, s.cursor, s.next, s.excluded = 1, 0, 0, 0, {}
        s.public = SimpleNamespace(chain=[dict(number=1, state=0)], resolving=None)
        self.slots = {(1, 4, 0): 3, (1, 9, 0): 5, (1, 10, 0): 7}
        self.up = {(1, 4, 0)}
        self.cards = {3: 41, 5: 44, 7: 47}
        s.uid = lambda *place: self.slots.get(place, 0)
        s.card = self.cards.get
        s.free = lambda uid: False
        s.e = lambda key, *place: int(place in self.up)
        self.source = ["CardHappen", 9, 41, 0, 41]
        self.flip = ["CardFlipTurn", 16403, 1, 0, 44]
        self.effect = ["CardHappen", 16403, 44, 11 << 16, 44]
        self.link = ["ChainSet", 257, 9, 2, 44]
        self.mix = [[1, 738], [5, 44]]
        s.want = [self.source, self.flip, self.effect, self.link]
        s.asked = [dict(end=4)]

    def test_command_uses_the_revealed_slot_not_the_continuous_source(self):
        s = self.s
        for phase in (False, True):
            self.assertEqual(s.deed(phase), ((1, 9, 0), (3,), 44, 1))
        self.assertEqual(s.own_activation_cost(self.mix, 5), 0)
        self.assertIsNone(s.own_activation_cost(self.mix, 7))
        self.effect[3] = 0
        self.assertIsNotNone(s.permitted_flip(0))
        s.asked[0]["end"] = 3
        self.assertIsNone(s.permitted_flip(0))

    def test_both_locations_and_the_link_must_match(self):
        s = self.s
        for row, index, val in ((0, 1, 8), (0, 1, 16393), (0, 2, 50), (0, 3, 65536),
                                (1, 3, 4), (1, 4, 47), (2, 1, 16405), (2, 4, 49),
                                (3, 1, 0), (3, 2, 10), (3, 3, 1), (3, 4, 89)):
            with self.subTest(row=row, field=index, value=val):
                old = s.want[row][index]
                s.want[row][index] = val
                self.assertIsNone(s.permitted_flip(0))
                s.want[row][index] = old
        s.excluded[1, 5] = {44}
        self.assertIsNone(s.permitted_flip(0))
        s.excluded.clear()
        self.up.add((1, 9, 0))
        self.assertIsNone(s.permitted_flip(0))
        self.up.clear()
        self.assertIsNone(s.permitted_flip(0))

    def test_all_continuous_sources_precede_one_activated_instance(self):
        s = self.s
        another = ["CardHappen", 5, 41, 0, 41]
        self.slots[1,2,0] = 11
        self.cards[11] = 41
        self.up.add((1,2,0))
        s.want = [self.source,another,self.flip,self.effect,["CardLockon",1,4,0,0],self.link]
        s.asked[0]["end"] = len(s.want)
        s.e = lambda key,*place: 2 if key == "DuelGetCurrentPhase" else int(place in self.up)
        for cid in (41,42):
            self.cards[11] = another[2] = another[4] = cid
            self.assertEqual(s.deed(False),((1,9,0),(3,),44,2))
            self.assertEqual(s.disclosed_activation(0),5)
            self.assertEqual(s.own_activation_cost(self.mix,5),0)
        s.excluded[2,5] = {44}
        self.assertIsNone(s.permitted_flip(0))
        s.excluded.clear()
        s.asked[0]["end"] = 5
        self.assertIsNone(s.permitted_flip(0))
        s.asked[0]["end"] = 6
        self.up.remove((1,2,0))
        self.assertIsNone(s.permitted_flip(0))
        self.up.add((1,2,0))
        self.cards[11] = 41
        self.assertIsNone(s.permitted_flip(0))
        s.want[1] = self.source
        self.assertIsNone(s.permitted_flip(0))

    def test_several_permissions_use_the_actual_link_timing(self):
        s = self.s
        self.slots[1,2,0] = 11
        self.cards[11] = 41
        self.up.add((1,2,0))
        s.want.insert(1,["CardHappen",5,41,0,41])
        s.asked[0]["end"] = 5
        s.waiting = ("RunDialog",4,1,2,s.him)
        s.battle_steps,s.stats = {3:(4,0)},Counter()
        s.soon = lambda:False
        s.whose = lambda n:0
        with patch.object(engine,"battle_step",return_value=(2,0)):
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
        with patch.object(engine,"battle_step",return_value=(4,0)):
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            s.battle_steps[3] = (2,0)
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
        s.want[1][3] = 1 << 16
        self.assertIsNone(s.permitted_flip(0))

    def test_rewinding_between_givers_never_makes_them_the_activated_source(self):
        s = self.s
        self.slots[1,2,0] = 11
        self.cards[11] = 41
        self.up.add((1,2,0))
        s.want.insert(1,["CardHappen",5,41,0,41])
        s.asked[0]["end"] = 5
        s.uids = [3,11,0,0,0]
        s.pushed = {0}
        for s.cursor in (0,1,2):
            self.assertEqual(s.next_used(0),(5,[5]))
            self.assertEqual(s.next_used(5),(5,[]))
            self.assertEqual(s.next_used(3),(5,[5]))
        self.up.add((1,9,0))
        s.cursor = 3
        self.assertEqual(s.next_used(0),(5,[5]))
        self.assertEqual(s.next_used(5),(5,[]))
        self.up.remove((1,9,0))
        for s.cursor in (0,1,2):
            with patch.dict(s.asked[0],end=4):
                self.assertEqual(s.next_used(0),(0,[]))
            with patch.dict(s.excluded,{(2,5):{44}}):
                self.assertEqual(s.next_used(0),(0,[]))
            self.link[3] = 3
            self.assertEqual(s.next_used(0),(0,[]))
            self.link[3] = 2
        with patch.dict(s.asked[0],end=2):
            for suffix in (s.want,s.want[:2]):
                with patch.object(s,"want",suffix):
                    for s.cursor in (0,1):
                        self.assertEqual(s.next_used(0),(0,[]))
        s.want[2] = ["BattleRun",0,0,0,0]
        self.assertIsNone(s.pending_flip(2))

    def test_payment_instead_shows_another_set_card_then_closes_it(self):
        s = self.s
        s.want = [self.flip, self.effect, ["CardFlipTurn", 16405, 1, 4, 47],
                  ["CardLockon", 1, 10, 2, 47], ["CardFlipTurn", 21, 0, 4, 0], self.link]
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(s.own_activation_cost(self.mix, 5), 1)
        s.excluded[0,5] = {44}
        self.assertIsNone(s.own_activation_cost(self.mix, 5))
        s.excluded.clear()
        self.assertIsNone(s.own_activation_cost([[1, 738], [5, 47]], 7))
        self.assertIsNone(s.own_activation_cost([[1, 739], [5, 44]], 5))
        self.up.add((1, 10, 0))
        self.assertIsNone(s.own_activation_cost(self.mix, 5))
        self.up.clear()
        self.cards[7] = 52
        self.assertIsNone(s.own_activation_cost(self.mix, 5))
        self.cards[7] = 47
        s.want[3][3] = 0
        self.assertIsNone(s.own_activation_cost(self.mix, 5))

    def test_chain_cannot_be_interrupted_or_renumbered(self):
        s = self.s
        s.public.chain[0]["number"] = 2
        self.assertIsNone(s.permitted_flip(0))
        s.public.chain[0]["number"] = 1
        for view in ("CardDisable", "ChainRun", "ChainStep", "ChainEnd", "TurnChange"):
            s.want.insert(3, [view, 1, 9, 1, 44])
            s.asked[0]["end"] = 5
            self.assertIsNone(s.permitted_flip(0))
            s.want.pop(3)

    def test_answer_only_in_the_announced_battle_window(self):
        s = self.s
        s.waiting = ("RunDialog", 4, 1, 3, s.him)
        s.battle_steps, s.stats = {2:(4,0)}, Counter()
        s.soon = lambda: False
        s.immediate_response = lambda at: False
        s.whose = lambda n: 0
        with patch.object(engine, "battle_step", return_value=(2,0)):
            self.assertEqual(s.ways(), [[("DuelDlgSetResult", 0)]])
        with patch.object(engine, "battle_step", return_value=(4,0)):
            self.assertEqual(s.ways(), [[("DuelDlgSetResult", 1)]])
            s.public.chain.clear()
            self.link[3] = 1
            s.waiting = ("RunDialog", 4, 1, 2, s.him)
            self.assertEqual(s.ways(), [[("DuelDlgSetResult", 0)]])
