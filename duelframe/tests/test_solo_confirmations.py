"""Only visible progress can account for a Solo confirmation with no live prompt."""

import unittest
from types import SimpleNamespace

from duelframe.cards import Cards
from duelframe.room.seat import Seat
from duelframe.shadow.course import Course


class SoloConfirmations(unittest.TestCase):
    def setUp(self):
        self.s = s = Course()
        s.cursor, s.me, s.room, s.want = 0, 0, False, []
        self.ask = ["WaitInput", 5, 0, 2]
        self.frame = dict(board=dict(my_player=0), window="WaitInput", subtype=5,
                          choices=[dict(api="command"), dict(api="pass")])
        self.facts = dict(ask=self.ask[:], log_at=0, log=s.want)
        self.real = dict(said=[dict(facts=self.facts, frame=self.frame)],
                         ask=self.ask, end=0)
        s.next, s.asked, s.public = 0, [self.real], SimpleNamespace(chain=[])

    def answer(self, *args, p=0):
        return self.s.solo_dialog(("RunDialog", *args, p), self.real)

    def test_empty_window_needs_visible_phase_progress(self):
        self.assertIsNone(self.answer(4, 1, 0))
        self.s.want[:] = [["PhaseChange", 0, 1, 0, 0]]
        self.assertIsNone(self.answer(4, 1, 0))
        self.real["end"] = 1
        self.assertEqual(self.answer(4, 1, 0), 0)
        self.assertIsNone(self.answer(4, 1, 1))
        self.assertIsNone(self.answer(4, 1, 0, p=1))
        self.s.want[0][2] = 7
        self.assertIsNone(self.answer(4, 1, 0))
        self.s.want[0][2] = 1
        self.frame["board"]["my_player"] = 1
        self.assertIsNone(self.answer(4, 1, 0))
        self.frame["board"]["my_player"] = 0
        self.s.want[0][0] = "CardMove"
        self.assertIsNone(self.answer(4, 1, 0))

    def test_activation_must_already_be_on_the_same_chain(self):
        for p in (0, 1):
            self.s.me, self.s.cursor, self.real["end"] = p, 1, 2
            event = ["ChainSet", 257*p, 13, 1, 71]
            self.frame["board"]["my_player"] = p
            self.s.uids = [42, 0]
            self.s.want[:] = [["CardHappen", 26+p, 71, 0, 71], event]
            self.assertEqual(self.answer(2, 1, 42, p=p), 1)
            self.assertIsNone(self.answer(2, 1, 43, p=p))
            self.frame["board"]["my_player"] = 1-p
            self.assertIsNone(self.answer(2, 1, 42, p=p))
            self.frame["board"]["my_player"] = p
            for index, bad in enumerate(("ChainEnd", 257*(1-p), 10, 3, 72)):
                wrong = event[:]
                wrong[index] = bad
                self.s.want[1] = wrong
                self.assertIsNone(self.answer(2, 1, 42, p=p))

    def test_never_borrow_a_previous_activation_or_a_stale_interval(self):
        self.s.cursor, self.real["end"], self.s.uids = 1, 2, [42, 0]
        self.s.want[:] = [["CardHappen", 26, 71, 0, 71], ["ChainSet", 0, 13, 1, 71]]
        self.facts.update(log_at=1, log=self.s.want[1:])
        self.assertIsNone(self.answer(2, 1, 42))
        self.s.next, self.s.asked = 1, [dict(end=1), self.real]
        self.assertIsNone(self.answer(2, 1, 42))

    def test_open_menu_never_select_effect_or_pass(self):
        for kind in (1, 2, 3):
            self.assertEqual(self.answer(4, 1, kind), 1)
        self.assertIsNone(self.answer(4, 1, 4))
        self.s.room = True
        self.assertIsNone(self.answer(4, 1, 1))
        self.s.room = False
        self.frame["board"]["my_player"] = 1
        self.assertIsNone(self.answer(4, 1, 1))
        self.frame["board"]["my_player"] = 0
        self.frame["choices"].pop(0)
        self.assertIsNone(self.answer(4, 1, 1))

    def test_live_chain_only_proves_an_empty_window_before_its_own_resolution(self):
        self.s.public.chain = [dict(player=1, zone=8, number=1, card=38, state=0)]
        self.s.want[:] = [["ChainRun", 257, 8, 1, 38]]
        self.real["end"] = 1
        self.assertEqual(self.answer(4, 1, 0), 0)
        self.assertIsNone(self.answer(4, 1, 1))
        self.s.want[0][-1] = 12
        self.assertIsNone(self.answer(4, 1, 0))

    def test_other_seat_activated_and_moved_the_same_source_as_cost(self):
        self.s.want[:] = [["CardHappen", 91, 48, 0, 48], ["CardMove", 0, 91, 16417, 48],
                          ["ChainSet", 257, 13, 1, 48]]
        self.real["end"], self.s.uids = 3, [47, 0, 0]
        self.assertEqual(self.answer(4, 1, 0), 0)
        self.s.cursor = 1
        self.assertEqual(self.answer(2, 1, 65536+47), 1)
        self.assertIsNone(self.answer(2, 1, 47))
        self.s.want[1][2] += 64
        self.assertIsNone(self.answer(2, 1, 65536+47))
        self.s.cursor = 0
        self.assertIsNone(self.answer(4, 1, 0))

    def test_open_hand_confirmation_needs_matching_instance_and_slot(self):
        self.s.cursor = self.real["end"] = 1
        self.s.uids = [19]
        self.s.want[:] = [["CardLockon", 0, 13, 2, 47]]
        self.assertEqual(self.answer(2, 1, 19), 1)
        self.assertIsNone(self.answer(2, 1, 18))
        self.s.want[0][2] = 16
        self.assertIsNone(self.answer(2, 1, 19))

    def test_main_menu_after_an_empty_window_is_still_a_real_question(self):
        self.ask[1] = self.facts["ask"][1] = self.frame["subtype"] = 2
        self.assertEqual(self.answer(4, 1, 0), 0)
        self.assertIsNone(self.answer(4, 1, 2))
        self.s.public.chain = [dict(state=0)]
        self.assertIsNone(self.answer(4, 1, 0))

    def test_never_skip_an_actual_prompt_or_inconsistent_facts(self):
        self.real["said"][0]["facts"]["ask"][1] = 2
        self.assertIsNone(self.answer(4, 1, 1))
        self.real["ask"] = ["RunDialog", 4, 1, 1]
        self.assertIsNone(self.answer(4, 1, 1))

    def test_null_fields_are_not_a_departure_but_partial_reference_is_invalid(self):
        seat = Seat(Cards.load(), [])
        for data in ({}, dict(log_at=None, entry=None)):
            seat.settle([dict(name="CardMove", **data)])
        self.assertEqual(seat.standing.departures, {})
        for data in (dict(log_at=0), dict(entry=2), dict(log_at=None, entry=2), dict(log_at=0, entry=False)):
            with self.assertRaisesRegex(ValueError, "invalid public departure"):
                seat.settle([dict(name="CardMove", **data)])
        seat.settle([dict(name="CardMove", log_at=0, entry=2)])
        self.assertEqual(seat.standing.departures, {0: 2})
