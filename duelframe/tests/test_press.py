"""Only the local UI receives mouse events. Model and network choices stay single-shot."""

from collections import Counter
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from duelframe.live.events import ROOM, RoomEnded
from duelframe.live.focus import Suspended
from duelframe.live.clicks import CheckedInput, Clicks, PendingClick
from duelframe.live.simulation import Simulation
from duelframe.live.press import (State, bind_display, confirm_selection, consume_display, deliver, display_source,
                                   list_control, press_display, state)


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

    def deciding(self):
        self.actor.confirm_display = None
        self.actor.confirm_selection = None
        self.actor.win = CheckedInput(Mock(),Mock())
        self.reader._is_csl_visible.return_value = True
        self.reader.list_size = 4
        selected = Mock()
        selected.try_get.return_value = 2
        selected.as_list.return_value = [0,3]
        self.panel.fields.update(m_UseDecideButton=True,m_Open=True,m_IsWaitInput=True,
                                 m_DecideButton=self.button,m_SelectedList=selected)
        hand = Mock(rows=[{"api":"multi"}],confirmed_list_click=False)
        hand.advanced.return_value = False
        return hand

    def test_decide_holds_one_down_and_rechecks_the_entire_selection(self):
        hand = self.deciding()
        checked,edges = Mock(),[]
        def click():
            self.actor.win.left_click(check=checked)
            return True,""
        def send(down):
            checked.assert_called_once()
            edges.append(down)
            self.selector.fields["pressedItem"] = self.button if down else None
            self.button.fields["pointerDown"] = down
            self.panel.fields["m_Closing"] = not down
        with patch("duelframe.live.press.left_button",side_effect=send):
            self.assertEqual(confirm_selection(self.actor,self.button,hand,click),(True,""))
        self.assertEqual(edges,[True,False])
        self.assertTrue(hand.confirmed_list_click)
        self.assertIsNone(self.actor.win.delivery)
        self.assertIsNone(self.actor.confirm_selection)
        hand.say.assert_any_call("list confirmation",dict(control="m_DecideButton",count=2,
                                                         captured=True,transition="panel_changed"))

    def test_new_ticks_or_a_new_panel_prevent_press_even_at_the_same_pixel(self):
        for changed in ("ticks","control","source","receipt","guard"):
            with self.subTest(changed=changed):
                self.setUp()
                hand = self.deciding()
                def verify():
                    if changed == "ticks":
                        self.panel.fields["m_SelectedList"].as_list.return_value = [0,1]
                    if changed == "control":
                        self.panel.fields["m_DecideButton"] = Mock(a=27)
                    if changed == "source":
                        self.reader.list_source = 3,23
                    if changed == "receipt":
                        hand.advanced.return_value = True
                    if changed == "guard":
                        raise Suspended()
                def click():
                    self.actor.win.left_click(check=verify)
                    return True,""
                with patch("duelframe.live.press.left_button") as send,self.assertRaises(Suspended):
                    confirm_selection(self.actor,self.button,hand,click)
                send.assert_not_called()
                self.assertFalse(hand.confirmed_list_click)
                self.assertIsNone(self.actor.win.delivery)
                self.assertIsNone(self.actor.confirm_selection)

    def test_early_panel_change_is_not_a_confirmed_local_action(self):
        hand = self.deciding()
        def send(down):
            if down:
                self.panel.fields["m_Closing"] = True
        def click():
            self.actor.win.left_click(check=Mock())
            return True,""
        with patch("duelframe.live.press.left_button",side_effect=send) as mouse:
            ok, _ = confirm_selection(self.actor,self.button,hand,click)
        self.assertEqual(mouse.call_args_list,[call(True),call(False)])
        self.assertFalse(ok)
        self.assertFalse(hand.confirmed_list_click)

    def test_release_does_not_mistake_a_tick_change_for_panel_closure(self):
        for changed,queued in ((True,False),(False,False),(True,True),(False,True)):
            with self.subTest(changed=changed,queued=queued):
                self.setUp()
                hand = self.deciding()
                def send(down):
                    self.selector.fields["pressedItem"] = self.button if down else None
                    self.button.fields["pointerDown"] = down
                    if not down:
                        hand.advanced.return_value = queued
                        self.selector.fields.update(preClickedItem=self.button,preClickedTime=2.25)
                        if changed:
                            self.panel.fields["m_SelectedList"].as_list.return_value = [0,1]
                def click():
                    self.actor.win.left_click(check=Mock())
                    return True,""
                with patch("duelframe.live.press.left_button",side_effect=send) as mouse:
                    ok,_ = confirm_selection(self.actor,self.button,hand,click)
                self.assertEqual(mouse.call_args_list,[call(True),call(False)])
                self.assertEqual(ok,not changed)
                self.assertEqual(hand.confirmed_list_click,not changed)
                self.assertEqual(hand.unbound_click,changed)
                hand.say.assert_any_call("list confirmation",dict(control="m_DecideButton",count=2,
                    captured=not changed,transition="unbound_click" if changed else "clicked"))

    def test_real_click_waits_for_receipt_and_failed_capture_preserves_the_binding(self):
        for sim in (None,Simulation()):
            for outcome in ("clicked","unbound","missed"):
                with self.subTest(sim=bool(sim),outcome=outcome):
                    hand = Clicks.__new__(Clicks)
                    hand.simulation,hand.patience,hand.counts = sim,10,Counter()
                    hand.net = SimpleNamespace(shown=True,pump=Mock())
                    hand.answer = Mock(side_effect=[None,None,None,(11,{"res":0,"multi":False})])
                    hand.ours,hand.tend,hand.say = Mock(),Mock(),Mock()
                    hand.advanced,hand.agree = Mock(return_value=False),Mock(return_value=False)
                    hand.move = Mock(return_value={"indices":[0]})
                    def menu(source):
                        binding = (source,4,(),((0,0,0,42),),"item")
                        return SimpleNamespace(kind="SELECT_LIST",options=[],dialog_type="",act_type=0,
                            min_select=1,max_select=1,cancelable=False,list_type="Selectable",
                            signature=str(binding),raw_data={"list_binding":binding})
                    hand.prompt = Mock(side_effect=[menu(10),menu(20)])
                    def execute(*args):
                        hand.confirmed_list_click = outcome=="clicked"
                        hand.unbound_click = outcome=="unbound"
                        return SimpleNamespace(ok=hand.confirmed_list_click,steps=[],chosen_label="",message="")
                    hand.execute = Mock(side_effect=execute)
                    args = (("RunList",0,39,0),[],[dict(api="list",args=[0])],None)
                    if outcome=="missed":
                        with self.assertRaisesRegex(RuntimeError,"selection changed"):
                            hand.do(*args)
                    else:
                        self.assertEqual(hand.do(*args),(11,{"res":0,"multi":False}))
                    hand.execute.assert_called_once()

    def compact(self):
        self.worker.fields.update(currentViewType=39, currentActType=0, inputting=True, duelOver=False)
        self.panel.fields.update(m_UseDecideButton=False, m_Closing=False, m_Opening=False)
        ids = Mock()
        ids.as_array.return_value = [15, 5, 8]
        self.data.fields.update(listType=5, itemMax=3, itemUids=ids, selMin=0, selMax=0)
        self.actor.confirm_display = self.actor.confirm_selection = None
        self.reader._pid = 54
        self.reader.list_source = (11, 12)
        ui = SimpleNamespace(pid=54, connected=True, error="", in_duel=True, duel_over=False,
                             dialog_stack=[], top_view="DuelClient")
        self.actor.read_ui.return_value = ui
        self.actor.win.input_available.return_value = True
        hand = object.__new__(Clicks)
        hand.mode, hand.ours, hand.advanced, hand.say = ROOM, Mock(), Mock(return_value=False), Mock()
        hand.a, hand.reader, hand.counts = self.actor, self.reader, Counter()
        hand.responding, hand.rows, hand.simulation = False, [], None
        hand.room = SimpleNamespace(me=1, names=dict(listType=5, itemMax=3, selMin=0, selMax=0, itemUids=[5, 8, 15]))
        bind_display(hand, ("RunList",1,5,0), [], [], None)
        return hand

    def test_read_only_card_update_is_bound_once_per_request(self):
        hand = self.compact()
        def click(hwnd, button, label, steps, *, check, strict_hover):
            self.assertTrue(strict_hover)
            self.assertIs(button, self.button)
            self.assertEqual(label, "ListDisplay")
            check()
            self.assertEqual(self.read(), READY)
            with patch.dict(self.worker.fields, {"currentActType": 2}):
                self.assertTrue(self.read().conflict)
                self.assertFalse(self.read().closed)
            return True, ""
        self.actor._click_button.side_effect = click
        self.assertTrue(hand.close_display(99))
        self.assertEqual(self.reader.list_source, (11,12))
        self.assertFalse(hand.close_display(99))
        hand.room.names = dict(hand.room.names)
        bind_display(hand, ("RunList",1,5,0), [], [], None)
        self.assertTrue(hand.close_display(99))
        self.assertEqual(self.actor._click_button.call_count, 2)
        self.assertEqual(hand.counts["displays"], 2)

    def live_display(self):
        hand = self.compact()
        self.worker.fields["currentViewType"] = 56
        self.reader.list_source = (3,8)
        hand.responding = True
        source = display_source(self.panel,self.data)
        prompt = SimpleNamespace(kind="SELECT_LIST",signature="view",min_select=0,max_select=1,
                                 list_type="Selectable",cancelable=True,raw_data=dict(display_source=source),
                                 options=[SimpleNamespace(action_type="select",uid=u) for u in (5,8,15)])
        hand.prompt = Mock(return_value=prompt)
        return hand,prompt

    def test_live_compact_zero_pick_uses_the_visible_close_control_once(self):
        hand,prompt = self.live_display()
        def click(hwnd,button,label,steps,*,check,strict_hover):
            self.assertTrue(strict_hover)
            self.assertIs(button,self.button)
            self.assertEqual(label,"ListDisplay")
            check()
            self.assertEqual(self.read(),READY)
            with patch.dict(self.worker.fields,{"currentViewType":39}):
                self.assertTrue(self.read().conflict)
                with self.assertRaises(Suspended):
                    check()
            return True,""
        self.actor._click_button.side_effect = click
        self.assertTrue(hand.execute(prompt,dict(display=5)).ok)
        self.assertFalse(hand.execute(prompt,dict(display=5)).ok)
        self.actor._click_button.assert_called_once()
        self.assertIsNone(hand.pending_display)
        self.assertIsNone(self.actor.confirm_display)
        self.assertEqual(hand.counts["displays"],1)

    def test_active_compact_confirmation_is_bound_to_both_zero_ranges_and_the_same_view(self):
        hand,prompt = self.live_display()
        for target,change in ((self.worker.fields,dict(currentViewType=39)),
                              (self.worker.fields,dict(currentActType=3)),
                              (self.panel.fields,dict(m_IsWaitInput=True)),
                              (self.panel.fields,dict(m_UseDecideButton=True)),
                              (self.panel.fields,dict(m_Cancable=False)),
                              (self.panel.fields,dict(m_DecideButton=Mock(a=19))),
                              (vars(hand),dict(responding=False)), (vars(hand),dict(rows=[1])),
                              (hand.room.names,dict(selMax=1)),(self.data.fields,dict(selMax=1)),
                              (hand.room.names,dict(itemUids=[5,8,16])),
                              (prompt.raw_data,dict(display_source=(3,7,5,3,(5,8,15))))):
            with patch.dict(target,change):
                self.assertFalse(hand.execute(prompt,dict(display=5)).ok,change)
        self.actor._click_button.assert_not_called()
        self.assertTrue(hand.pending_display)

    def test_active_display_exit_during_hover_does_not_press(self):
        hand,prompt = self.live_display()
        def click(hwnd,button,label,steps,*,check,strict_hover):
            check()
            self.data.fields["selMax"] = 1
            check()
            self.fail("display turned into a real choice")
        self.actor._click_button.side_effect = click
        with self.assertRaises(Suspended):
            hand.execute(prompt,dict(display=5))
        self.assertTrue(hand.pending_display)
        self.assertEqual(self.reader.list_source,(3,8))
        self.assertIsNone(self.actor.confirm_display)

    def test_an_identical_looking_replacement_cannot_inherit_the_press(self):
        hand,prompt = self.live_display()
        move = dict(display=5)
        delayed = PendingClick(prompt,move,0)
        self.assertTrue(delayed.same(prompt,0))
        for panel,data in ((6,8),(3,9)):
            self.panel.a,self.data.a = panel,data
            self.reader.list_source = panel,data
            other = SimpleNamespace(**vars(prompt))
            other.raw_data = dict(display_source=display_source(self.panel,self.data))
            hand.prompt.return_value = other
            self.assertTrue(hand.confirm_list(other,5))
            self.assertFalse(delayed.same(other,0))
            self.assertFalse(hand.execute(prompt,move).ok)
        self.actor._click_button.assert_not_called()

    def test_display_consumed_at_mouse_down_even_on_focus_loss_or_slow_close(self):
        for states in ([READY, Suspended()], [READY, DOWN, replace(UP, releasing=False)], [READY, DOWN, CLOSED]):
            hand = self.compact()
            def click(*args, **kwargs):
                press_display(hand, self.actor, self.panel, self.button, kwargs["check"])
                return True, ""
            self.actor._click_button.side_effect = click
            with patch("duelframe.live.press.left_button") as send, patch("duelframe.live.press.state", side_effect=states):
                if states[-1] == CLOSED:
                    self.assertTrue(hand.close_display(99))
                else:
                    with self.assertRaises(Suspended):
                        hand.close_display(99)
                    self.assertEqual(hand.counts["displays"], 0)
                self.assertFalse(hand.close_display(99))
                self.assertEqual(send.call_args_list, [call(True), call(False)])

    def test_prompt_arriving_during_press_check_prevents_mouse_down(self):
        for change in ("receipt", "hidden", "another"):
            hand = self.compact()
            def read(*args):
                if change == "receipt":
                    hand.advanced.return_value = True
                elif change == "hidden":
                    self.reader._component_is_active.return_value = False
                else:
                    hand.room.names = dict(hand.room.names)
                return READY
            def click(*args, **kwargs):
                press_display(hand, self.actor, self.panel, self.button, kwargs["check"])
                return True, ""
            self.reader._component_is_active.return_value = True
            self.actor._click_button.side_effect = click
            with patch("duelframe.live.press.left_button") as send, patch("duelframe.live.press.state", side_effect=read):
                with self.assertRaises(Suspended):
                    hand.close_display(99)
                send.assert_not_called()
                self.assertEqual(hand.counts["displays"], 0)

    def test_compact_handoff_is_not_a_confirmed_close_or_a_second_opportunity(self):
        for changed in ("mode", "act", "closing", "ordinary"):
            hand = self.compact()
            options = [SimpleNamespace(action_type="select",uid=i) for i in (5,8,15)]
            prompt = SimpleNamespace(kind="SELECT_LIST",raw_data=dict(display_source=display_source(self.panel,self.data)),
                                     options=options)
            self.reader.list_source = (3,8)
            self.assertTrue(hand.confirm_list(prompt,5))
            def button(down):
                self.selector.fields["pressedItem"] = self.button if down else None
                self.button.fields["pointerDown"] = down
                if not down:
                    if changed == "mode":
                        self.panel.fields["m_Open"] = True
                    elif changed == "act":
                        self.worker.fields["currentActType"] = 2
                    else:
                        self.panel.fields["m_Closing"] = True
            def click(*args, **kw):
                press_display(hand, self.actor, self.panel, self.button, kw["check"])
                return True, ""
            self.actor._click_button.side_effect = click
            if changed == "ordinary":
                consume_display(hand)
            else:
                with patch("duelframe.live.press.left_button",side_effect=button) as send:
                    if changed == "closing":
                        self.assertTrue(hand.close_display(99))
                    else:
                        with self.assertRaises(Suspended):
                            hand.close_display(99)
                        self.assertEqual(hand.counts["displays"], 0)
                    self.assertEqual(send.call_args_list,[call(True),call(False)])
            self.panel.fields.update(m_Open=False, m_Closing=False)
            self.assertFalse(hand.confirm_list(prompt,5))
            bind_display(hand, ("RunList",1,5,0), [], [], None)
            self.assertIsNone(hand.pending_display)
            hand.room.names = dict(hand.room.names)
            bind_display(hand, ("RunList",1,5,0), [], [], None)
            self.assertTrue(hand.confirm_list(prompt,5))

    def test_changed_display_during_hover_must_not_press(self):
        hand = self.compact()
        def click(*args, **kw):
            kw["check"]()
            hand.room.names = dict(hand.room.names)
            kw["check"]()
            self.fail("hover proof survived a new publication")
        self.actor._click_button.side_effect = click
        with self.assertRaises(Suspended):
            hand.close_display(99)
        self.assertEqual(self.reader.list_source, (11,12))
        self.assertFalse(self.actor.compact_display)
        self.assertIsNone(self.actor.confirm_display)
        self.assertFalse(hand.close_display(99))
        self.actor._click_button.assert_called_once()

    def test_compact_display_must_match_both_sources_and_one_button(self):
        hand = self.compact()
        for target, update in (
                (hand.room.names, {"itemUids":[5,8,16]}), (hand.room.names, {"itemMax":2}),
                (hand.room.names, {"selMax":1}), (self.data.fields, {"selMax":1}),
                (self.worker.fields, {"currentViewType":56}), (self.worker.fields, {"currentActType":9}),
                (self.worker.fields, {"inputting":False}), (self.panel.fields, {"m_Cancable":False}),
                (self.panel.fields, {"m_UseDecideButton":True}), (self.panel.fields, {"m_Open":True}),
                (self.panel.fields, {"m_Opening":True}), (self.panel.fields, {"m_IsWaitInput":True}),
                (self.panel.fields, {"m_DecideButton":Mock(a=2)}), (self.hud.fields, {"decisionButton":Mock(a=6)}),
                (self.panel.fields, {"m_SelectedList":Mock(try_get=Mock(return_value=1))}),
                (vars(self.actor.read_ui.return_value), {"pid":2}), (vars(self.actor.read_ui.return_value), {"dialog_stack":[1]}),
                (vars(hand), {"responding":True}), (vars(hand), {"rows":[1]})):
            with self.subTest(update=update), patch.dict(target, update):
                self.assertFalse(hand.close_display(99))
        hand.advanced.return_value = True
        self.assertFalse(hand.close_display(99))
        self.actor._click_button.assert_not_called()

    def test_unrelated_adapter_does_not_bind_or_consume_room_displays(self):
        hand = self.compact()
        hand.mode = None
        bind_display(hand, ("RunList",1,5,0), [], [], None)
        self.assertIsNone(hand.pending_display)
        consume_display(hand)
        self.assertFalse(hasattr(hand, "pressed_display"))

    def test_any_action_or_selectable_list_retires_the_confirmation(self):
        hand = self.compact()
        for ask, rows, plan, want in (
                (("RunList",1,5,0), [1], [], None), (("RunList",1,5,0), [], [1], None),
                (("RunList",1,5,0), [], [], (11,{})), (("RunList",0,5,0), [], [], None),
                (("WaitInput",4,5,0), [], [], None), (("RunList",1,39,0), [], [], None)):
            bind_display(hand, ("RunList",1,5,0), [], [], None)
            bind_display(hand, ask, rows, plan, want)
            self.assertIsNone(hand.pending_display)
        for update in (dict(itemUids=[5,8,8]), dict(selMax=1), dict(listType=1), dict(itemUids=[5,8,0])):
            with patch.dict(hand.room.names, update):
                bind_display(hand, ("RunList",1,5,0), [], [], None)
                self.assertIsNone(hand.pending_display)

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
