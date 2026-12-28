"""Observable differences between requesting a skipped Battle Phase and ending directly."""
import unittest
from unittest.mock import Mock

from duelframe.shadow import engine
from duelframe.shadow.rules import Rules


def observation(end, players):
    return dict(end=end, said=[dict(facts=dict(players=players))])


class SkippedBattle(unittest.TestCase):
    def setUp(self):
        s = self.rules = Rules()
        s.me, s.him, s.cursor, s.next = 1, 0, 0, 0
        self.record = [s.him, 123, 1024, 0]
        s.e = Mock(return_value=1)
        s.e.ints.return_value = self.record
        s.want = [["PhaseChange", 0, 5, 0, 0]]
        s.asked = [observation(0, [self.record]), observation(1, [])]

    def test_only_the_first_public_state_after_the_exit_is_evidence(self):
        s = self.rules
        self.assertTrue(s.battle_skipped())
        s.asked.insert(1, observation(1, [self.record]))
        self.assertFalse(s.battle_skipped())
        s.asked = [observation(0, [self.record])]
        self.assertFalse(s.battle_skipped())
        s.asked.append(observation(1, None))
        self.assertFalse(s.battle_skipped())

    def test_next_turn_before_draw_is_still_evidence(self):
        s = self.rules
        s.want.extend([["TurnChange", 1, 0, 0, 0], ["PhaseChange", 1, 0, 0, 0]])
        s.asked = [observation(3, [])]
        self.assertTrue(s.battle_skipped())
        s.want.insert(1, ["CardHappen", 0, 5, 0, 0])
        self.assertFalse(s.battle_skipped())

    def test_another_player_source_or_kind_cannot_prove_battle_entry(self):
        for i, value in enumerate([1, 0, 512]):
            with self.subTest(index=i):
                self.rules.e.ints.return_value = self.record[:i] + [value] + self.record[i+1:]
                self.assertFalse(self.rules.battle_skipped())

    def test_stale_attachment_and_source_substitution_are_not_consumption(self):
        s = self.rules
        s.asked = [observation(0, []), observation(1, [])]
        self.assertFalse(s.battle_skipped())
        s.next = 1
        self.assertFalse(s.battle_skipped())
        for source in (456, 0):
            s.asked = [observation(0, [self.record]), observation(1, [[s.him, source, 1024, 0]])]
            self.assertFalse(s.battle_skipped())

    def test_read_once_preserves_duplicate_effects(self):
        s = self.rules
        s.e.return_value = 2
        s.e.ints.return_value = self.record * 2
        self.assertEqual(engine.player_effects(s.e), [self.record, self.record])
        s.e.ints.assert_called_once()
        s.asked = [observation(1, [self.record])]
        self.assertTrue(s.battle_skipped())
        s.e.return_value = 0
        self.assertEqual(engine.player_effects(s.e), [])
