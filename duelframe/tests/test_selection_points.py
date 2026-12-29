"""The actor can decline a chain and finish selecting, without selecting undo."""

import unittest
from unittest.mock import patch

import numpy as np

from duelframe.frame import CHAIN, EFFECT, PLACE, SORT, UNSELECT, YESNO, make
from duelframe.layout import BLOCKS, MESSAGES
from duelframe.points import NO_BACKTRACK, SELECTIONS, Points, backtracks
from duelframe.seat import Asking


def prompt(msg, actions):
    size = len(actions)
    menu = np.zeros((size, 36), np.uint8)
    menu[:, 0], menu[:, 1] = MESSAGES.index(msg), actions
    menu[:, 6], menu[:, 9] = menu[:, 1] == 9, 9 in actions
    menu[:, 20] = np.arange(size) + 1
    return {
        "msg": msg, "turn": 1, "menu": menu, "changes": np.zeros((0, 29), np.int16),
        "global": np.zeros(141, np.uint8), "cards": np.zeros((0, 61), np.uint8),
        "aux": np.zeros(max(s.stop for s in BLOCKS.values()), np.uint8),
        "context": np.zeros(48, np.uint8), "card_aux": np.zeros((0, 29), np.uint8),
        "menu_aux": np.zeros((size, 16), np.uint8), "activations": np.zeros((0, 12), np.uint8),
        "public_ids": np.zeros((0, 6), np.uint8), "own_ids": np.zeros((0, 2), np.uint8),
    }


class SelectionPoints(unittest.TestCase):
    def test_actor_indices_keep_the_original_reply_and_remove_cancel_flags(self):
        self.assertEqual(NO_BACKTRACK, "no_selection_backtrack/v1")
        self.assertEqual(set(SELECTIONS), {15, 18, 20, 23, 25, 26})
        for msg in SELECTIONS:
            with self.subTest(message=msg):
                raw = prompt(msg, (0, 9, 0))
                seat = Asking()
                offered = seat.ask(raw)
                self.assertEqual(offered.menu[:, 20].tolist(), [1, 3])
                self.assertFalse(offered.menu[:, [6, 9]].any())
                self.assertEqual(offered.global_[[129, 132]].tolist(), [0, 2])
                self.assertEqual(seat.take(1), 2)
                self.assertEqual(raw["menu"][:, 1].tolist(), [0, 9, 0])

    def test_only_protocol_reply_is_applied_without_requesting_a_decision(self):
        for msg in (PLACE, SORT, UNSELECT):
            for missing, index in (([0, 2], 1), ([2], 0), ([1, 2], 0)):
                seat = Asking()
                self.assertIsNone(seat.ask(prompt(msg, (0, 9, 0)), withdrawn=missing))
                self.assertEqual(seat.take(), index)
                self.assertEqual(seat.count, 0)

    def test_no_and_finish_remain_distinct_choices(self):
        for msg in (CHAIN, EFFECT, YESNO):
            self.assertEqual(Points().offer(make(prompt(msg, (8, 9)))).scored, [0, 1])
        raw = prompt(UNSELECT, (0, 9, 0))
        raw["menu"][2, 5] = 1
        offered = Asking().ask(raw)
        self.assertEqual(offered.menu[:, 5].tolist(), [0, 1])
        self.assertTrue(offered.menu[:, 8].all())

    def test_loop_guard_cannot_restore_backtracks_or_withdrawals(self):
        raw = prompt(UNSELECT, (0, 9, 0, 0))
        points = Points()
        points.heard.resolving = (1, 0)
        with patch.object(points, "found", return_value={0: "cycle", 3: "cycle"}):
            result = points.offer(make(raw), withdrawn=[2])
        self.assertTrue(result.given_back)
        self.assertEqual(result.held, {1: "backtrack", 2: "withdrawn"})
        self.assertEqual(result.scored, [0, 3])
        with self.assertRaises(ValueError):
            backtracks(PLACE, prompt(PLACE, (9, 9))["menu"])
