"""Simulation is opt-in, local to this duel, and yields to real input and receipts."""
from collections import Counter
import random
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.live.clicks import CheckedInput, Clicks, PendingClick, list_binding
from duelframe.live.direct import Direct
from duelframe.live.events import ROOM, SOLO, RoomEnded
from duelframe.live.focus import Suspended
from duelframe.live.simulation import Simulation, mouse_operation, simulation
from duelframe.live.solo import exchange, pointer
from duelframe.shadow.client import OutOfSync


class Output(unittest.TestCase):
    def setUp(self):
        self.time = 0.
        self.sim = Simulation(random.Random(43), lambda: self.time)
        self.hand = h = Clicks.__new__(Clicks)
        h.toggled, h.engine, h.responding = True, False, False
        h.reader = SimpleNamespace(_pid=17)
        h.tended = h.moved = 0.
        h.looked, h.room = float("inf"), SimpleNamespace(me=0)
        h.mode, h.net, h.a, h.say = ROOM, Mock(items=[]), Mock(), Mock()
        h.net.pump.side_effect = self.advance
        h.told_of, h.counts = None, Counter()
        h.in_room = Mock(return_value=True)
        h.a._get_live_roots.return_value = (None, Mock(), None, None)
        h.a._get_live_roots.return_value[1].try_get.return_value = 0
        h.a._draw_wait_phase.return_value = 0
        h.a.win.get_client_geometry.return_value = (50, 10, 1280, 720)
        h.a.win.input_available.return_value = True
        self.cursor, self.input_at, self.down = (640, 300), -5., False
        h.a.win.pointer_sample.side_effect = lambda: (
            self.cursor, int(1000*self.input_at), int(1000*(self.time-self.input_at)), self.down)
        h.a.win.move_to.side_effect = self.move
        h.a.win.idle_move.side_effect = CheckedInput(h.a.win, h.net.check).idle_move

    def move(self, x, y):
        self.cursor = x, y
        self.input_at = self.time

    def advance(self, seconds):
        self.time += seconds

    def test_default_off_for_both_transports(self):
        self.assertIsNone(simulation(self.hand))
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(Direct(self.hand, folder).simulation)
            self.hand.simulation = self.sim
            self.assertIs(Direct(self.hand, folder).simulation, self.sim)

    def test_remaining_time_only_once_per_prompt(self):
        for online in (False, True):
            self.time = 0.
            self.sim.begin()
            end = self.sim.deadline
            self.assertTrue(.2 <= end <= .5)
            self.advance(.123)
            with patch("duelframe.live.simulation.time.sleep", side_effect=self.advance):
                self.assertTrue(self.sim.wait(self.hand, online=online))
                self.assertFalse(self.sim.wait(self.hand, online=online))
            self.assertAlmostEqual(self.time, end)
            self.sim.begin()
            self.advance(.51)
            self.assertFalse(self.sim.wait(self.hand, online=online))

    def test_stop_and_incoming_packet_interrupt_the_delay(self):
        self.sim.begin()
        self.hand.net.check.side_effect = [None, RoomEnded("F8")]
        with self.assertRaises(RoomEnded):
            self.sim.wait(self.hand)
        self.assertLessEqual(self.time, .02)
        self.hand.net.check.side_effect = None
        self.hand.net.items.append(("answer",))
        self.sim.begin()
        self.assertTrue(self.sim.wait(self.hand))
        self.assertLessEqual(self.time, .04)
        self.assertEqual(self.hand.net.items, [("answer",)])

    def test_same_list_index_on_a_changed_panel_cannot_take_an_old_decision(self):
        h = self.hand
        h.simulation, h.patience, h.net.shown = self.sim, 10, True
        h.answer, h.advanced = Mock(return_value=None), Mock(return_value=False)
        h.tend, h.agree = Mock(), Mock(return_value=False)
        h.move, h.execute = Mock(return_value={"indices": [0]}), Mock()
        def prompt(uid=21, owner=80, ticks=()):
            row = SimpleNamespace(index=0, meta={"eng_idx": 4, "ui_idx": 2}, uid=uid, cid=99)
            p = SimpleNamespace(options=[row], kind="SELECT_LIST")
            selected = Mock()
            selected.try_get.return_value = len(ticks)
            selected.as_list.return_value = ticks
            panel = Mock(a=owner)
            panel.try_get.return_value = selected
            p.signature = str(list_binding(p, panel, SimpleNamespace(a=180)))
            return p
        for change in (dict(uid=22), dict(owner=90), dict(ticks=(1,))):
            self.sim.begin()
            h.prompt = Mock(side_effect=[prompt(), prompt(**change)])
            with self.subTest(change=change), self.assertRaisesRegex(RuntimeError, "selection changed"):
                h.do(("RunList", 0, 6, 0), [], [], None)
            h.execute.assert_not_called()
            self.assertEqual(self.sim.busy, 0)

        h.ours = Mock()
        h.execute.side_effect = Suspended()
        h.prompt = Mock(side_effect=[prompt(), prompt(), prompt(uid=22)])
        self.sim.begin()
        with self.assertRaisesRegex(RuntimeError, "selection changed"):
            h.do(("RunList", 0, 6, 0), [], [], None)
        h.execute.assert_called_once()
        self.assertEqual(self.sim.busy, 0)

    def test_resume_only_the_selected_prefix_of_our_multi_pick(self):
        def menu(ticks, uid=43):
            binding = (30, 40, ticks, ((0, 6, 0, uid), (1, 4, 1, 44)), "original")
            return SimpleNamespace(kind="SELECT_LIST", signature=str(binding), raw_data=dict(list_binding=binding))
        saved = PendingClick(menu(()), dict(indices=[0, 1]), 0)
        self.assertFalse(saved.same(menu((6,)), 0))
        self.assertTrue(saved.same(menu((6,)), 1))
        self.assertTrue(saved.same(menu((6, 4)), 2))
        self.assertFalse(saved.same(menu((4,)), 2))
        self.assertFalse(saved.same(menu((6,), uid=45), 2))

    def test_confirmed_click_cannot_be_repeated_when_ticks_change_before_the_receipt(self):
        h = self.hand
        h.simulation, h.patience, h.net.shown = self.sim, 10, True
        h.advanced = Mock(return_value=False)
        h.answer = Mock(side_effect=[None, None, None, (7, [0, 1])])
        h.tend, h.ours, h.agree = Mock(), Mock(), Mock(return_value=False)
        h.move = Mock(return_value={"indices": [0, 1]})
        h.execute = Mock(return_value=SimpleNamespace(ok=True, message="", chosen_label="pair", steps=[]))
        def menu(signature):
            return SimpleNamespace(kind="SELECT_LIST", options=[], act_type=0, dialog_type="", list_type="",
                                   min_select=2, max_select=2, cancelable=False, signature=signature)
        h.prompt = Mock(side_effect=[menu("A"), menu("A"), menu("A with two ticks")])
        self.sim.begin()
        self.assertEqual(h.do(("RunList", 0, 6, 0), [], [], None), (7, [0, 1]))
        h.execute.assert_called_once()

        # A list in the middle of a command can still require placement.
        h.execute.reset_mock()
        placement = menu("choose slot")
        placement.kind = "SELECT_PLACE"
        h.answer.side_effect = [None, None, None, (4, [0, 7, 0, 12])]
        h.prompt.side_effect = [menu("A"), menu("A"), placement]
        h.move.side_effect = [{"indices": [0]}, {"indices": [0]}, {"index": 1}]
        self.sim.begin()
        self.assertEqual(h.do(("WaitInput", 2, 0, 2), [], [], None), (4, [0, 7, 0, 12]))
        self.assertEqual([x.args[0].kind for x in h.execute.call_args_list], ["SELECT_LIST", "SELECT_PLACE"])

    def test_solo_rechecks_the_original_menu_after_focus_loss(self):
        h = self.hand
        h.simulation, h.patience = self.sim, 10
        h.tend, h.ours, h.agree = Mock(), Mock(), Mock(return_value=False)
        h.prompt = Mock(side_effect=[SimpleNamespace(kind="SELECT_LIST", signature=x) for x in ("A", "B")])
        h.move = Mock(return_value={"indices": [0]})
        h.execute = Mock(side_effect=Suspended())
        with self.assertRaises(OutOfSync):
            pointer(h, dict(row=dict(api="list", args=[0]), view="RunList", kind=6))
        h.execute.assert_called_once()

    def test_solo_picks_share_the_same_deadline_through_final_submission(self):
        board = dict(my_player=1, turn_player=1, turn=0, phase=2, lp=[8000, 8000])
        for mode in ("mouse", "engine"):
            link, hand = Mock(), Mock(counts=Counter(), room=None)
            hand.hold.side_effect = lambda ready, seconds: Clicks.hold(hand, ready, seconds)
            rng = Mock()
            rng.randint.return_value = 500
            rng.uniform.return_value = 8.
            hand.simulation = Simulation(rng, lambda: self.time)
            data = {"ready": dict(me=1, mode="solo")}
            for seq, api in enumerate(("pick", "pick", "multi", None), 1):
                row = dict(api=api, args=[0], card_id=1)
                event = "Picked" if seq < 4 else "Submitted"
                events = [dict(name=event, request=seq-1, choice=0)] if seq > 1 else []
                if not api:
                    events.extend([dict(name="Outcome", result="Win"), dict(name="Detached")])
                data[f"frame-{seq}"] = dict(duel="D", seq=seq, armed=bool(api), events=events,
                                            frame=dict(board=board, choices=[row] if api else []))

            def answer(said):
                if said["seq"] == 1:
                    self.advance(.55)
                return 0 if said["armed"] else None
            link.read.side_effect = lambda name: data.pop(name, None)
            result = exchange(link, hand, Mock(timeout=1, side_effect=answer), Mock(), mode, Mock())
            self.assertEqual(result["decisions"], 3)
            rng.randint.assert_called_once_with(200, 500)
            self.assertIsNone(hand.simulation.deadline)

    def test_idle_motion_yields_to_clicks_draws_stop_and_focus(self):
        h = self.hand
        h.simulation = self.sim
        for mode in (ROOM, SOLO):
            for engine in (True, False):
                with self.subTest(engine=engine, mode=mode), patch("time.sleep"), patch(
                        "duelframe.live.clicks.time.monotonic", side_effect=lambda: self.time):
                    h.mode, h.engine = mode, engine
                    h.a.win.move_to.reset_mock()
                    with mouse_operation(h):
                        with mouse_operation(h):
                            self.advance(18)
                            h.tend()
                        self.advance(18)
                        h.tend()
                    h.a.win.move_to.assert_not_called()
                    self.advance(18)
                    h.tend()
                    self.assertEqual(h.a.win.move_to.call_count, 1)
                    for _ in range(9):
                        self.advance(.08)
                        h.tend()
                    self.assertTrue(4 <= h.a.win.move_to.call_count <= 9)
                    self.assertTrue(all(50 <= a.args[0] < 1330 and 10 <= a.args[1] < 730
                                        for a in h.a.win.move_to.call_args_list))
        h.a.win.move_to.reset_mock()
        h.a._draw_wait_phase.return_value = 1
        h.a._exec_draw.return_value = True, ""
        self.advance(18)
        h.tend()
        h.a._exec_draw.assert_called_once()
        h.a._draw_wait_phase.return_value = 0
        h.focus = Mock()
        h.focus.active.return_value = False
        self.advance(18)
        h.tend()
        h.a.win.move_to.assert_not_called()
        h.net.check.side_effect = RoomEnded("F8")
        with self.assertRaises(RoomEnded):
            h.tend()

    def test_no_fast_steps_and_no_jump_even_near_edges(self):
        for start in ((-300, -80), (-201, -31), (-250, -60)):
            for _ in range(64):
                path = self.sim.idle_path((-300, -80, 100, 50), start)
                self.assertTrue(4 <= len(path) <= 9)
                for a, b in zip((start, *path), path):
                    self.assertEqual(sum(abs(u-v) for u, v in zip(a, b)), 1)
                    self.assertTrue(-300 <= b[0] < -200 and -80 <= b[1] < -30)
        self.assertFalse(self.sim.idle_path((0, 0, 1280, 720), (-1, 60)))
        self.advance(18)
        self.sim.step(self.hand, 1)
        self.advance(.06)
        self.sim.step(self.hand, 1, required=True)
        self.hand.a.win.move_to.assert_called_once()
        self.advance(.01)
        self.sim.step(self.hand, 1)
        self.assertEqual(self.hand.a.win.move_to.call_count, 2)

    def test_manual_motion_wins_mid_path_then_restart_from_current_pixel(self):
        h = self.hand
        self.advance(18)
        self.sim.step(h, 1)
        self.assertTrue(self.sim.path)
        self.advance(.1)
        self.move(331, 299)
        self.sim.step(h, 1)
        self.assertFalse(self.sim.path)
        self.advance(.9)
        self.move(719, 520)
        self.advance(.7)
        self.sim.step(h, 1, required=True)
        h.a.win.move_to.assert_called_once()
        self.advance(.81)
        self.sim.step(h, 1, required=True)
        self.assertEqual(h.a.win.move_to.call_count, 2)
        self.assertEqual(abs(self.cursor[0]-719) + abs(self.cursor[1]-520), 1)
        self.assertIsNone(self.sim.deadline)

    def test_button_down_motion_back_to_same_pixel_and_focus_change(self):
        h = self.hand
        self.advance(15)
        self.down = True
        self.sim.step(h, 1, required=True)
        h.a.win.move_to.assert_not_called()
        self.down = False
        self.advance(2)
        self.sim.step(h, 1)
        self.advance(.09)
        self.move(*self.cursor)
        self.sim.step(h, 1)
        h.a.win.move_to.assert_called_once()
        self.assertFalse(self.sim.path)
        self.advance(2)
        self.sim.step(h, 1)
        self.advance(.09)
        self.sim.step(h, 2)
        self.assertFalse(self.sim.path)
        self.assertEqual(h.a.win.move_to.call_count, 2)

    def test_overlay_over_next_pixel_prevents_motion(self):
        self.hand.a.win.covers_point.return_value = False
        self.advance(15)
        self.sim.step(self.hand, 1)
        self.hand.a.win.move_to.assert_not_called()
        self.assertFalse(self.sim.path)

    def test_stop_random_movement_only_when_cursor_changes_during_final_check(self):
        h = self.hand
        h.simulation = self.sim
        self.advance(15)
        h.ours = Mock(side_effect=lambda: self.move(700, 400))
        self.sim.step(h, 1, required=True)
        self.assertFalse(self.sim.path)
        h.a.win.move_to.assert_not_called()
        self.sim.begin()
        self.assertIsNotNone(self.sim.deadline)
        # The next actual mouse operation has its own focus and binding checks.
        with mouse_operation(h):
            self.assertEqual(self.sim.busy, 1)
            self.assertFalse(self.sim.step(h, 1, required=True))

    def test_only_small_nonzero_offsets(self):
        locations = {self.sim.offset() for _ in range(1024)}
        self.assertEqual(locations, {(x, y) for x in range(-2, 3) for y in range(-2, 3)} - {(0, 0)})
