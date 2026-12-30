"""When a phase action has expired, the actual selector proves its absence."""
from contextlib import nullcontext
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow import engine
from duelframe.shadow.shadow import Shadow


class EndPhase(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.room, s.next, s.me, s.cursor = True, 0, 0, 23
        s.waiting = ("RunDialog", 4, 1, 3, 0)
        s.e = SimpleNamespace(list=lambda: dict(items=[]), waiting=s.waiting)
        self.dialog = dict(frame=dict(board=dict(phase=5), choices=[dict(api="dialog", args=[1])]),
                           facts=dict(ask=["RunDialog", 4, 1, 3], asking=dict(mix=[[1, 251], [2, 0], [1, 269]])))
        self.real = copy.deepcopy(self.dialog)
        self.real["facts"]["ask"][-1] = 1
        self.real["row"] = 0
        self.menu = dict(window="WaitInput", subtype=4, board=dict(phase=5), choices=[
            dict(api="command", args=[0, 8, 0, 3], card_id=41, text_id=0),
            dict(api="pass", args=[], card_id=0, text_id=0)])
        s.asked = [dict(end=23, ask=["WaitInput", 4, 0, 2], said=[dict(frame=self.menu)])]
        def wait(kind, flags, board, add):
            add("command", (0, 8, 0, 3), 41)
            add("pass", ())
        s.seat = SimpleNamespace(wait=wait)

    def check(self, final=("WaitInput", 4, 0, 2, 0)):
        def transition(e, calls, events):
            e.waiting = final
            return ("WaitInput", 4, 0, 2)
        with patch.object(self.s.e, "waiting", self.s.e.waiting), \
                patch.object(engine, "aside", return_value=nullcontext()), \
                patch.object(engine, "after", side_effect=transition):
            return self.s.phase_response(self.dialog, self.real)

    def test_requires_the_complete_verified_follow_up(self):
        self.assertTrue(self.check())
        self.assertFalse(self.check(("WaitInput", 5, 0, 2, 0)))
        self.assertFalse(self.check(("WaitInput", 4, 0, 2, 1)))
        with patch.object(self.s.e, "waiting", ("RunDialog", 4, 1, 1, 0)):
            self.assertFalse(self.check())
        with patch.dict(self.s.asked[0], end=24):
            self.assertFalse(self.check())
        with patch.dict(self.menu["choices"][0], card_id=42):
            self.assertFalse(self.check())
        with patch.dict(self.menu["choices"][0], phase_item=0):
            self.assertFalse(self.check())
        with patch.dict(self.real["facts"], asking=dict(mix=[[1, 269]])):
            self.assertFalse(self.check())
        self.s.e.list = lambda: dict(items=[object()])
        self.assertFalse(self.check())

    def test_never_opens_a_declined_or_unknown_window(self):
        with patch.object(engine, "after", side_effect=AssertionError("unobserved decision")):
            self.real["frame"]["choices"][0]["args"] = [0]
            self.assertFalse(self.s.phase_response(self.dialog, self.real))
            self.real.pop("row")
            self.assertFalse(self.s.phase_response(self.dialog, self.real))

    def test_main_phase_exit_requires_the_identical_card_selector(self):
        for packet,flag in ((self.dialog,1),(self.real,3)):
            packet["frame"]["board"]["phase"] = 2
            packet["facts"]["ask"][-1] = flag
            packet["facts"]["asking"]["mix"][0] = [1,64]
        self.menu["board"]["phase"] = 2
        self.s.e.waiting = self.s.waiting = ("RunDialog",4,1,1,0)
        untouched = copy.deepcopy(self.real)
        self.assertTrue(self.check())
        self.assertEqual(self.real,untouched)
        with patch.dict(self.menu["choices"][0],args=[0,9,0,3]):
            self.assertFalse(self.check())
        with patch.dict(self.menu["choices"][0],phase_item=1):
            self.assertFalse(self.check())
        self.s.e.waiting = self.s.waiting = ("RunDialog",4,1,4,0)
        self.dialog["facts"]["ask"][-1] = 4
        self.assertFalse(self.check())
