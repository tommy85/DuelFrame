"""Only the local UI receives mouse events. Model and network choices stay single-shot."""

from dataclasses import replace
import unittest
from unittest.mock import Mock, call, patch

from duelframe.live.events import RoomEnded
from duelframe.live.focus import Suspended
from duelframe.live.press import State, deliver, display_source, list_control, state


READY = State(True, False, False, None, False)
DOWN = replace(READY, down=True)
UP = replace(READY, click=9.0, releasing=True)
CLOSED = replace(UP, closed=True)


class ListControl(unittest.TestCase):
    def setUp(self):
        def ref(n, **fields):
            x = Mock(a=n)
            x.fields = fields
            x.try_get.side_effect = fields.get
            return x
        self.button = ref(7, _interactable=True)
        self.panel = ref(3, m_CloseButton=self.button, m_Cancable=True, m_Open=False, m_IsWaitInput=False)
        self.worker = ref(2, currentViewType=56)
        self.data = ref(8, listType=39, itemMax=1)
        self.selector = ref(4, currentPointedItem=self.button)
        self.actor = Mock()
        self.hud = ref(10, cardSelectionList=self.panel)
        self.actor._get_live_roots.return_value = None, self.worker, self.hud, None
        ctx = self.actor._ctx.return_value
        ctx.get_class.side_effect = lambda name: ref(1, instance=self.selector, s_instance=ref(6))
        self.reader = self.actor.reader
        self.reader._get_engine_work.return_value = ref(5, currentListData=self.data), "pvpWork"
        self.reader._component_is_active.return_value = True
        self.reader._btn_visible_on_screen.return_value = True
        self.reader._is_csl_visible.return_value = False
        self.reader.list_source = self.panel.a, self.data.a

    def read(self):
        return state(self.actor, self.button, self.panel)

    def test_inspection_cannot_turn_into_a_selection_during_hover(self):
        self.reader._is_csl_visible.return_value = True
        ids = Mock()
        ids.as_array.return_value = list(range(1, 33))
        self.data.fields.update(listType=5, selMin=0, selMax=0, itemMax=32, itemUids=ids)
        self.panel.fields.update(m_Open=True, m_IsWaitInput=True)
        source = display_source(self.panel, self.data)
        self.assertEqual(source, (3, 8, 5, 32, tuple(range(1, 33))))
        self.actor.confirm_display = "m_CloseButton", source
        self.assertEqual(self.read(), READY)
        for field, value in (("listType", 39), ("itemMax", 31), ("selMax", 1), ("selMin", 1)):
            with patch.dict(self.data.fields, {field: value}):
                self.assertTrue(self.read().closed)
        with patch.dict(self.panel.fields, {"m_DecideButton": Mock(a=19)}):
            self.assertTrue(self.read().busy)
        send = Mock()
        with patch.dict(self.hud.fields, {"decisionButton": Mock(a=21)}), self.assertRaises(Suspended):
            deliver(self.read, send, Mock(), lambda: False, Mock(), panel=True)
        ids.as_array.return_value = list(range(2, 34))
        with self.assertRaises(Suspended):
            deliver(self.read, send, Mock(), lambda: False, Mock(), panel=True)
        send.assert_not_called()

    def test_changed_data_or_hidden_button_during_hover_sends_nothing(self):
        self.assertEqual(self.read(), READY)
        self.panel.fields.update(m_Open=True, m_IsWaitInput=True)
        self.reader._is_csl_visible.return_value = True
        self.worker.fields["currentViewType"] = 39  # CardUpdate alone does not close a list
        self.assertEqual(self.read(), READY)
        send = Mock()
        work, _ = self.reader._get_engine_work.return_value
        for source, field in ((work, "currentListData"), (self.hud, "cardSelectionList")):
            with patch.dict(source.fields, {field: Mock(a=19)}), self.assertRaises(Suspended):
                deliver(self.read, send, Mock(), lambda: False, Mock(), panel=True)
        for field in ("_btn_visible_on_screen", "_component_is_active"):
            with patch.object(self.reader, field, return_value=False), self.assertRaises(Suspended):
                deliver(self.read, send, Mock(), lambda: False, Mock(), panel=True)
        send.assert_not_called()

    def test_active_runlist_can_cancel_with_panel_flags_clear(self):
        self.assertEqual(list_control(self.actor, self.worker, self.panel, self.button), (True, True))
        self.assertEqual(self.read(), READY)
        edges = []

        def send(down):
            edges.append(down)
            self.selector.fields["pressedItem"] = self.button if down else None
            self.button.fields["pointerDown"] = down
            self.panel.fields["m_Closing"] = not down

        deliver(self.read, send, Mock(), lambda: False, Mock(), panel=True)
        self.assertEqual(edges, [True, False])

    def test_old_list_hidden_control_or_finished_duel_is_never_clicked(self):
        for ref, field, value in (
            (self.data, "itemMax", 0), (self.data, "listType", 0),
            (self.worker, "currentViewType", 4), (self.worker, "duelOver", True),
            (self.panel, "m_Closing", True), (self.panel, "m_Cancable", False),
            (self.panel, "m_CloseButton", Mock(a=9)),
        ):
            with self.subTest(field=field), patch.dict(ref.fields, {field: value}):
                self.assertTrue(self.read().closed)
        for field in ("_component_is_active", "_btn_visible_on_screen"):
            with patch.object(self.reader, field, return_value=False):
                self.assertTrue(self.read().closed)
        self.reader.list_source = (3, 9)
        self.assertTrue(self.read().closed)

    def test_an_opening_or_blocked_list_still_requires_a_live_selector(self):
        for obj, key in ((self.panel, "m_Opening"), (self.panel, "m_InputBlockCounter"),
                         (self.worker, "inputBlockActivated"), (self.worker, "screenEffectBlockForScreenInput")):
            with patch.dict(obj.fields, {key: True}):
                self.assertTrue(self.read().busy)
        self.worker.fields["currentViewType"] = 4
        self.reader._is_csl_visible.return_value = True
        self.panel.fields["m_IsWaitInput"] = True
        self.assertEqual(self.read(), READY)
        self.button.fields["_interactable"] = False
        self.assertTrue(self.read().busy)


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
