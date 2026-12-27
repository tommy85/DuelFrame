"""Only the local UI receives mouse events. Model and network choices stay single-shot."""

from dataclasses import replace
import unittest
from unittest.mock import Mock, call, patch

from duelframe.live.events import RoomEnded
from duelframe.live.focus import Suspended
from duelframe.live.press import State, deliver


READY = State(True, False, False, None, False)
DOWN = replace(READY, down=True)
UP = replace(READY, click=9.0, releasing=True)
CLOSED = replace(UP, closed=True)


@patch("duelframe.live.press.time.sleep")
class Delivery(unittest.TestCase):
    def test_slow_game_frame_requires_a_native_press_and_release(self, _sleep):
        read = Mock(side_effect=[READY, READY, READY, DOWN, UP, CLOSED])
        send = Mock()
        deliver(read, send, Mock(), lambda: False, Mock(), panel=True)
        self.assertEqual(send.call_args_list, [call(True), call(False)])
        self.assertEqual(read.call_count, 6)

    def test_blocked_opening_and_stale_hover_cannot_click(self, _sleep):
        for value in (replace(READY, busy=True), replace(READY, pointed=False), DOWN, UP, CLOSED):
            send = Mock()
            with self.assertRaises(Suspended):
                deliver(lambda: value, send, Mock(), lambda: False, Mock())
            send.assert_not_called()

    def test_same_panel_still_waiting_is_not_a_submitted_answer(self, _sleep):
        for state in (READY, replace(READY, click=11.0)):
            read = Mock(side_effect=[READY, DOWN, state])
            send = Mock()
            with self.assertRaises(Suspended):
                deliver(read, send, Mock(), lambda: False, Mock(), panel=True)
            self.assertEqual(send.call_args_list, [call(True), call(False)])
            # The next decision loop must read a fresh prompt. The first
            # server receipt supersedes the stale UI before any new press.
            with self.assertRaises(Suspended):
                deliver(lambda: READY, send, Mock(), lambda: True, Mock(), panel=True)
            self.assertEqual(send.call_count, 2)

    def test_window_change_or_stop_always_releases_button(self, _sleep):
        for interruption in (Suspended, RoomEnded):
            send = Mock()
            with self.assertRaises(interruption):
                deliver(lambda: READY, send, Mock(side_effect=[None, None, interruption()]), lambda: False, Mock())
            self.assertEqual(send.call_args_list, [call(True), call(False)])

    def test_post_game_button_uses_a_new_click_receipt(self, _sleep):
        send = Mock()
        deliver(Mock(side_effect=[READY, DOWN, UP]), send, Mock(), lambda: False, Mock())
        self.assertEqual(send.call_args_list, [call(True), call(False)])

    def test_mouse_release_timeout_never_counts_as_delivery(self, _sleep):
        send = Mock()
        with self.assertRaises(TimeoutError):
            deliver(lambda: READY, send, Mock(), lambda: False, Mock(), clock=Mock(side_effect=[7, 9]))
        self.assertEqual(send.call_args_list, [call(True), call(False)])
