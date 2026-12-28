"""Opposing responses must be justified by the current public interval."""
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow.shadow import Shadow


class Priority(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me, s.him, s.next, s.cursor = 0, 1, 0, 0
        s.stats, s.battle_steps, s.stack = Counter(), {}, []
        s.public = SimpleNamespace(chain=[], resolving=0)
        s.waiting = ("RunDialog", 4, 1, 1, 1)
        self.engine = dict(DuelWhichTurnNow=0, DuelGetCurrentPhase=2)
        s.e = self.engine.__getitem__
        s.asked = [dict(end=4, ask=["WaitInput", 2, 0, 2])]
        s.want = [["CardHappen", 1 << 14 | 5, 55, 12 << 16, 55],
                  ["LifeDamage", 1, -100, 513, 0], ["LifeDamage", 1, -100, 512, 0],
                  ["ChainSet", 1, 2, 1, 55]]
        s.uid = lambda p, z, i: 7 if (p, z, i) == (1, 2, 0) else 0
        s.whose = lambda n: 7
        s.card = lambda uid: 55 if uid == 7 else 0

    def test_paid_response_before_the_next_turn_player_input(self):
        self.assertEqual(self.s.paid_response_source(0), 7)
        self.assertEqual(self.s.ways(), [[("DuelDlgSetResult", 1)]])
        self.s.want[1:3] = [["CardMove", 1 << 24, 27, 33, 0]]
        self.s.asked[0]["end"] = 3
        self.assertEqual(self.s.paid_response_source(0), 7)
        self.s.want[1][2] = 26
        self.assertFalse(self.s.paid_response_source(0))

    def test_automatic_draw_trigger_is_not_a_second_command(self):
        s = self.s
        s.cursor = 1
        s.want = [["CardMove",9 << 16,30,26,88],["CardHappen",16389,55,2 << 16,55],
                  ["ChainSet",257,2,1,55]]
        s.asked[0]["end"] = 3
        self.engine["DuelGetCurrentPhase"] = 0
        s.e = lambda name,*args:1 if name=="DuelGetCardFace" else self.engine[name]
        mark = ("CardHappen",16389,55,(2 << 16) | 7)
        expected = [("CardUpdate",0,0,0),("CutinActivate",1,7,0x20204),mark,("RunDialog",2,1,65543)]
        out = list(expected)
        speaker = 0
        def after(engine,calls,events):
            self.assertEqual(calls,[("DuelDlgSetResult",0)])
            events.extend(out)
            engine.waiting = ("RunDialog",2,1,65543,speaker)
            return ("RunDialog",2,1,65543)
        with patch("duelframe.shadow.rules.d.aside",return_value=nullcontext()), \
             patch("duelframe.shadow.rules.d.after",side_effect=after):
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
            speaker = 1
            self.assertFalse(s.automatic_after_draw())
            speaker = 0
            out[2] = ("CardHappen",16389,55,(2 << 16) | 9)
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            for event in (("ChainStep",257,2,55),("PhaseChange",0,1,0)):
                out[:] = [event,*expected]
                self.assertFalse(s.automatic_after_draw())
            out[:] = expected
            s.want[1][3] |= 7
            self.assertFalse(s.automatic_after_draw())
            s.want[1][3] ^= 7
            s.asked[0]["end"] = 2
            self.assertFalse(s.automatic_after_draw())
            s.asked[0]["end"] = 3
            s.want[0][2] = 31
            self.assertFalse(s.automatic_after_draw())

    def test_no_prior_evidence_from_a_later_window_or_different_link(self):
        for phase in (1, 3, 5):
            self.engine["DuelGetCurrentPhase"] = phase
            self.assertFalse(self.s.immediate_response(0))
        self.engine.update(DuelGetCurrentPhase=2, DuelWhichTurnNow=1)
        self.assertFalse(self.s.immediate_response(0))
        self.engine["DuelWhichTurnNow"] = 0
        self.s.asked[0]["end"] = 3
        self.assertFalse(self.s.immediate_response(0))
        self.s.asked[0]["end"] = 4
        self.s.want[-1][3] = 2
        self.assertFalse(self.s.immediate_response(0))
        self.s.want[-1][3] = 1
        self.s.public.resolving = 1
        self.assertFalse(self.s.immediate_response(0))

    def test_source_must_be_visible_and_payment_belongs_to_that_activation(self):
        self.s.want[0][1] = 5
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want[0][1] |= 1 << 14
        self.s.want[0][2] = 44
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want[0][2] = 55
        self.s.want[-1][2] = 4
        self.assertFalse(self.s.immediate_response(0))
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want[-1][2] = 2
        self.s.want.insert(1, self.s.want.pop())
        self.assertFalse(self.s.paid_response_source(0))

    def test_battle_evidence_belongs_to_the_announcement_even_after_a_flip(self):
        self.s.battle_steps[0] = (3, 2)
        self.assertFalse(self.s.immediate_response(0))
        self.assertFalse(self.s.paid_response_source(0))
        self.s.want.insert(0, ["CardFlipTurn", self.s.want[0][1], 1, 0, 55])
        self.s.asked[0]["end"] += 1
        self.s.battle_steps = {1: (3, 2)}
        self.assertFalse(self.s.immediate_response(0))
        self.s.battle_steps.clear()
        self.assertTrue(self.s.immediate_response(0))
        self.s.want[-1][2] = 3
        self.assertFalse(self.s.immediate_response(0))
