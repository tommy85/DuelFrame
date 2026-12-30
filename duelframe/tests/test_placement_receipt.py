"""The client may place a card early and display notices outside the decision stream."""

from collections import Counter, deque
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from duelframe.live.clicks import Clicks, idle_notice
from duelframe.live.events import ROOM
from duelframe.live.focus import Suspended
from duelframe.live.packets import COMMAND
from duelframe.live.player import Player, sends
from duelframe.shadow.client import OutOfSync
from duelframe.windows.il2cpp import OwnedRef
from duelframe.windows.reader import MasterDuelReader
from duelframe.windows.notices import PANEL_TYPES


class Placement(unittest.TestCase):
    def setUp(self):
        self.hand = h = Clicks.__new__(Clicks)
        h.mode = ROOM
        h.room = Obj(me=1, at=Mock(return_value=81), card=Mock(return_value=72))
        h.net = Mock(items=deque(), shown=True)
        h.tend, h.ours, h.say, h.counts, h.patience = Mock(), Mock(), Mock(), Counter(), 1
        self.seat = seat = Obj(placed=None, earlier=lambda: None, events=[], scales=False,
                               subject=Mock(return_value=81), prompt=("WaitInput", 2, 0, 2))
        self.follower = Mock()
        self.follower.reply.return_value = {}
        self.frames = frames = Mock(seq=28)
        self.player = Player(Obj(me=1, seat=seat, room=h.room), self.follower, frames, h, Mock())
        self.command = dict(api="command", args=[1, 13, 3, 3], card_id=72, text_id=0)
        self.zone = dict(api="target", args=[1, 9, 0, 12], card_id=0, text_id=0)
        self.source = dict(seq=31, frame=dict(choices=[self.command], window="WaitInput", subtype=2),
                           facts=dict(ask=list(seat.prompt), log=[], log_at=0))
        zones = [dict(self.zone, args=[1, z, 0, 12]) for z in (7, 9, 10)]
        self.placement = dict(seq=33, frame=dict(choices=zones, subtype=7, window="WaitInput"),
                              facts=dict(ask=["WaitInput", 7, 81, -1], log=[], log_at=0))
        seat.request = Mock(return_value=self.placement)
        self.player.submitting = [28]
        self.player.owed = [("answer", self.source, dict(row=0))]
        self.plan = [self.command]
        self.got = COMMAND, list(self.zone["args"])

        def post(*a):
            frames.seq += 1
            return 1

        frames.post.side_effect = post
        h.prompt = Mock(side_effect=[self.prompt("IDLE"), self.prompt("SELECT_PLACE")])

        def move(p, ask, plan):
            if p.kind == "SELECT_PLACE":
                return Clicks.move(h, p, ask, plan)
            return dict(index=0)

        def execute(p, choice):
            if p.kind == "SELECT_PLACE":
                h.net.items.append(("answer", *self.got))
            return Obj(ok=True, chosen_label="", steps=[], message="")

        h.move, h.execute = move, Mock(side_effect=execute)

    def prompt(self, kind):
        options = [Obj(index=i, pos_id=z, cid=72, label="zone", action_type="place",
                       meta={"target_cmd":"Action", "is_mine":True}) for i,z in enumerate((7,9,10))]
        return Obj(kind=kind, signature=kind, dialog_type="", list_type="", act_type=2,
                   trigger_cid=72, raw_data={"key":"1 3 3", "target_command":"Action"},
                   min_select=1, max_select=1, cancelable=False,
                   options=options if kind == "SELECT_PLACE" else [])

    def submit(self):
        ask = self.seat.prompt
        self.player.done(ask, [self.command], self.plan, sends(*ask[:2], self.command))

    def test_zone_only_receipt_preserves_both_answers_without_clicking_or_asking_twice(self):
        self.submit()
        self.assertEqual(self.follower.answer.call_args.kwargs, {"row": 0})
        self.assertEqual(self.player.changed, 0)
        self.assertTrue(self.player.early)
        self.assertEqual(self.player.zone_frame, 29)
        command = self.follower.journal.call_args.kwargs["receipt"]
        self.assertEqual(command["frames"], [28])
        self.assertTrue(command["advanced"])
        self.assertFalse(command["observed"])
        self.player.question("WaitInput", 7, 81, -1)
        self.follower.question.assert_called_once_with(self.placement)
        self.assertEqual(self.follower.answer.call_count, 2)
        self.assertEqual(self.follower.answer.call_args.kwargs, {"row": 1})
        self.assertIsNone(self.player.zone_receipt)
        self.assertIsNone(self.player.zone_frame)
        self.assertEqual(self.hand.execute.call_count, 2)
        self.assertEqual(self.frames.post.call_count, 1)
        zone = self.follower.journal.call_args.kwargs["receipt"]
        self.assertEqual((zone["frames"], zone["actual"], zone["matched"]), ([29], self.got, True))
        self.assertEqual((self.hand.counts["answered"], self.hand.counts["answered unseen"]), (1, 1))

    def test_another_zone_cannot_replace_the_command(self):
        self.got = COMMAND, [1, 10, 0, 12]
        self.submit()
        self.assertEqual(self.player.changed, 1)
        self.assertIsNone(self.player.zone_receipt)
        self.assertFalse(self.follower.journal.call_args.kwargs["receipt"]["matched"])

    def test_no_transfer_without_a_successful_command_click(self):
        self.hand.prompt = Mock(return_value=self.prompt("SELECT_PLACE"))
        self.submit()
        self.assertEqual(self.player.changed, 1)
        self.assertIsNone(self.player.zone_receipt)

    def test_a_different_card_cannot_consume_an_early_receipt(self):
        self.submit()
        with self.assertRaises(OutOfSync):
            self.player.question("WaitInput", 7, 82, -1)
        self.assertEqual(self.hand.execute.call_count, 2)
        self.assertEqual(self.frames.post.call_count, 1)

    def test_a_conflicting_hand_panel_is_not_a_request_for_a_zone(self):
        h = self.hand
        h.zone = Mock(return_value=self.zone)
        for reason in ("name", "choice", "copy", "operation", "other", "uid", "missing"):
            with self.subTest(reason=reason):
                panel = self.prompt("SELECT_PLACE")
                h.room.at.return_value = 81
                if reason == "name":
                    panel.trigger_cid = 74
                elif reason == "choice":
                    panel.options[-1].cid = 74
                elif reason == "copy":
                    panel.raw_data["key"] = "1 2 3"
                elif reason == "operation":
                    panel.raw_data["target_command"] = "Set"
                elif reason == "other":
                    panel.raw_data["key"] = "0 3 3"
                elif reason == "uid":
                    h.room.at.return_value = 0
                elif reason == "missing":
                    panel.trigger_cid = 0
                    for row in panel.options:
                        row.cid = 0
                self.assertIsNone(h.move(panel, self.seat.prompt, [self.command]))
                h.zone.assert_not_called()

    def test_one_printing_can_show_alternate_art_but_must_keep_the_same_hand_index(self):
        panel = self.prompt("SELECT_PLACE")
        panel.trigger_cid = 110
        for row in panel.options:
            row.cid = 110
        with patch("duelframe.live.clicks.artwork_names", return_value={110:72}):
            self.hand.zone = Mock(return_value=self.zone)
            move = self.hand.move(panel, self.seat.prompt, [self.command])
            self.assertEqual(move["index"], 1)
            self.hand.a = Mock()
            Clicks.execute(self.hand, panel, move)
            check = self.hand.a.execute.call_args.kwargs["sequence_check"]
            own = Obj(index=3, uid=81, cid=110)
            snap = Obj(prompt=panel, in_duel=True, duel_over=False, my_team=1, boards=[Obj(hand=[own])])
            self.assertEqual(check(snap), "")
            for other in (Obj(index=3,uid=99,cid=72), Obj(index=3,uid=81,cid=73), Obj(index=2,uid=81,cid=72)):
                snap.boards[0].hand = [other]
                self.assertTrue(check(snap))
            snap.boards[0].hand = [own, own]
            self.assertTrue(check(snap))
            snap.boards[0].hand = [own]
            panel.raw_data["key"] = "1 2 3"
            self.assertTrue(check(snap))
            panel.raw_data["key"] = "1 3 3"
            self.hand.room.at.return_value = 99
            self.assertTrue(check(snap))
            Clicks.execute(self.hand, panel, move)
            verify = self.hand.a.execute.call_args.kwargs["sequence_check"]
            snap.boards[0].hand = [Obj(index=3, uid=99, cid=72)]
            self.assertTrue(verify(snap))

    def test_a_second_signature_after_delivery_cannot_click_the_placement_again(self):
        h = self.hand
        calls = []
        def deliver(p, move):
            calls.append(p.kind)
            return Obj(ok=True, chosen_label="", steps=[], message="")

        def pump(wait=0):
            if wait and calls == ["IDLE", "SELECT_PLACE"]:
                h.net.items.append(("answer", *self.got))

        h.net.pump.side_effect = pump
        h.execute.side_effect = deliver
        self.submit()
        self.assertEqual(calls, ["IDLE", "SELECT_PLACE"])
        self.assertEqual(h.prompt.call_count, 2)
        self.assertEqual(self.player.changed, 0)

    def test_missing_placement_cannot_leak_its_receipt_into_the_next_command(self):
        self.submit()
        with self.assertRaises(OutOfSync):
            self.player.question("WaitInput", 2, 0, 2)


def ui():
    def control(key, group, path):
        button = OwnedRef(None,key,0)
        button.try_get = {"_interactable":True}.get
        return Obj(btn_ref=button, btn_ptr=key, group=group, go_path=path)

    return Obj(connected=True, pid=17, in_duel=True, duel_over=False, dialog_stack=[], error="",
               top_view="DuelClient", buttons=[
                   control(1, "DuelHUD", "DuelMenuButton/Button"),
                   control(2, "DuelOkDialog", "FieldViewButton/Button"),
                   control(3, "DuelDialogBase", "DuelDialogBase(Clone)/FullScreen"),
                   control(4, "DuelOkDialog", "ButtonGroup/Button")])


class IdleNotice(unittest.TestCase):
    def setUp(self):
        self.hand = h = Clicks.__new__(Clicks)
        h.responding, h.net, h.reader = False, Mock(items=[]), MasterDuelReader.__new__(MasterDuelReader)
        h.reader._pid = 17
        h.reader._btn_visible_on_screen = h.reader._component_is_active = lambda *_: True
        h.mode = ROOM
        h.worker = OwnedRef(None, 200, 0)
        h.panel = OwnedRef(None, 201, 0)
        h.panel.get = {}.__getitem__
        h.panel.try_get = {"isShowing":True,"selector":None}.get
        h.worker.try_get = {**dict.fromkeys(PANEL_TYPES),"okDialog":h.panel}.get
        h.ours, h.a, h.counts, h.say = Mock(), Mock(), Counter(), Mock()
        h.a._get_live_roots.return_value = (None,h.worker,None,None)
        h.a.read_ui.side_effect = ui
        h.prompt = Mock(return_value=None)
        h.box = None
        h.a.execute.return_value = Obj(ok=True)
        self.ok = Obj(kind="DIALOG", dialog_type="Ok", signature="one", summary="ok",
                      raw_data=dict(dialog_source="okDialog", notice_identity=(201,4)),
                      options=[Obj(index=0, action_type="dialog")])

        def press(hwnd, button, label, steps, check):
            check()
            self.assertEqual(button.a, 4)
            return True, ""

        h.a._click_button.side_effect = press

    def test_one_acknowledgement_per_visible_panel_without_model_input(self):
        h = self.hand
        for _ in range(4):
            self.assertTrue(h.acknowledge_idle(8, None))
        h.a._click_button.assert_called_once()
        self.assertEqual(h.counts["boxes clicked away"], 1)

    def test_card_inspector_beside_ok_is_never_the_target(self):
        h = self.hand
        panel = ui()
        panel.buttons[:0] = [
            Obj(group="ButtonGroup", go_path=path, btn_ptr=i, btn_ref=OwnedRef(None,i,0))
            for i,path in enumerate(("TypeGroup/IconType","Window/CardArea"), 5)]
        self.assertEqual(idle_notice(panel,17)[0], (3,4))
        h.a.read_ui.side_effect = lambda: panel
        for _ in range(3):
            self.assertTrue(h.acknowledge_idle(8,self.ok))
        h.a._click_button.assert_called_once()
        self.assertEqual(h.a._click_button.call_args.args[1].a,4)
        del panel.buttons[0]
        self.assertEqual(idle_notice(panel,17)[0], (3,4))

    def test_card_inspector_cannot_hide_a_choice_or_share_an_ok_button(self):
        for issue in ("icon only","other","duplicate","stale","same","ok","confirm"):
            with self.subTest(issue=issue):
                panel = ui()
                def item(path, number):
                    return Obj(group="ButtonGroup",go_path=path,btn_ptr=number,btn_ref=OwnedRef(None,number,0))
                panel.buttons.append(item("TypeGroup/IconType",5))
                if issue != "icon only":
                    number = {"ok":4, "same":5}.get(issue,6)
                    panel.buttons.append(item("Window/CardArea",number))
                if issue == "other":
                    panel.buttons.append(item("Window/Decide",7))
                elif issue == "duplicate":
                    panel.buttons.append(item("Window/CardArea",7))
                elif issue == "stale":
                    panel.buttons[-1].btn_ptr = 7
                elif issue == "confirm":
                    panel.buttons[-1].group = "DuelConfirmDialog"
                self.assertIsNone(idle_notice(panel,17))

    def test_status_icons_can_never_be_the_acknowledgement_or_stand_in_for_the_inspector(self):
        panel = ui()
        def control(path, ptr):
            return Obj(group="ButtonGroup",go_path=path,btn_ptr=ptr,btn_ref=OwnedRef(None,ptr,0))
        area = control("Window/CardArea",5)
        status = control("StatueIcons/IconStatueHandOpen",6)
        panel.buttons += [area,status,control("TypeGroup/IconType",7)]
        self.assertEqual(idle_notice(panel,17)[0],(3,4))
        h = self.hand
        h.a.read_ui.side_effect = lambda:panel
        for _ in range(3):
            self.assertTrue(h.acknowledge_idle(8,self.ok))
        h.a._click_button.assert_called_once()
        self.assertEqual(h.a._click_button.call_args.args[1].a,4)
        for path in ("StatueIcons/Confirm","StatueIcons/IconStatue",
                     "StatueIcons/IconStatueHandOpen/Button","Window/IconStatueHandOpen"):
            panel.buttons.append(control(path,8))
            self.assertIsNone(idle_notice(panel,17))
            panel.buttons.pop()
        for item in (control(status.go_path,8),control("StatueIcons/IconStatueOther",4)):
            panel.buttons.append(item)
            self.assertIsNone(idle_notice(panel,17))
            panel.buttons.pop()
        panel.buttons.remove(area)
        self.assertIsNone(idle_notice(panel,17))

    def test_spell_and_activation_icons_can_accompany_but_never_receive_ok(self):
        paths = ("SpellTrapType/SpellTrapOutline","IconActivatedGroup/IconActivated")
        def button(path,index):
            return Obj(group="ButtonGroup",go_path=path,btn_ptr=index,btn_ref=OwnedRef(None,index,0))
        for extras in (paths,paths[:1],paths[1:]):
            panel = ui()
            panel.buttons[:0] = [button(path,i) for i,path in enumerate(extras,10)]
            self.assertIsNone(idle_notice(panel,17))
            panel.buttons[:0] = [button("Window/CardArea",7),button("TypeGroup/IconType",8)]
            self.assertEqual(idle_notice(panel,17)[0],(3,4))
            for unexpected in (button(extras[0],13),button("IconActivatedGroup/Activate",13),
                               button("SpellTrapType/SpellTrapOutline/Button",13)):
                panel.buttons.append(unexpected)
                self.assertIsNone(idle_notice(panel,17))
                panel.buttons.pop()
            panel.buttons[2] = button(extras[0],4)
            self.assertIsNone(idle_notice(panel,17))

    def test_idle_ok_with_a_window_surface_rechecks_on_hover(self):
        for inspector in (False, True):
            with self.subTest(inspector=inspector):
                self.setUp()
                self.check_surface_hover(inspector)

    def check_surface_hover(self, inspector):
        h = self.hand
        panel = ui()
        if inspector:
            panel.buttons[:0] = [
                Obj(group="ButtonGroup",go_path=path,btn_ptr=i,btn_ref=OwnedRef(None,i,0))
                for i,path in enumerate(("TypeGroup/IconType","Window/CardArea","StatueIcons/IconStatueHandOpen",
                                         "SpellTrapType/SpellTrapOutline","IconActivatedGroup/IconActivated"), 14)]
        ok = panel.buttons[-1].btn_ref
        ok.class_name = lambda: "YgomSystem.UI.SelectionButton"
        surface = OwnedRef(None, 7, 0)
        surface.class_name = lambda: "YgomSystem.UI.RectSelectionItem"
        ok.get = surface.get = {}.__getitem__
        surface.try_get = {"_interactable":True}.get
        backing, items, selector = [OwnedRef(None, i, 0) for i in (8,9,10)]
        backing.array_len = lambda: 2
        items.try_get = {"_size":2, "_items":backing}.get
        items.as_list = lambda n: [surface,ok][:n]
        selector.try_get = {"items":items}.get
        h.panel.try_get = {"isShowing":True, "selector":selector}.get
        h.a.read_ui.side_effect = lambda: panel
        self.ok.raw_data["notice_identity"] = None
        h.prompt.return_value = self.ok
        with (patch("duelframe.windows.reader.go_from_component", return_value=8),
              patch("duelframe.windows.reader.go_name", return_value="Dialog"),
              patch("duelframe.windows.reader.go_parent_name", return_value="Window")):
            self.assertTrue(h.acknowledge_idle(8,self.ok))
            press = h.a._click_button.side_effect
            def replace_during_hover(hwnd, button, label, steps, check):
                surface.class_name = lambda: "YgomSystem.UI.SelectionButton"
                check()
                self.fail("a second button was ignored")
            h.a._click_button.side_effect = replace_during_hover
            with self.assertRaises(Suspended):
                h.acknowledge_idle(8,self.ok)
            h.a._click_button.side_effect = press
            surface.class_name = lambda: "YgomSystem.UI.RectSelectionItem"
            for _ in range(4):
                self.assertTrue(h.acknowledge_idle(8,self.ok))
        self.assertEqual(h.counts["boxes clicked away"],1)

    def test_reader_and_idle_route_share_a_single_confirmation(self):
        for idle_first in (True,False):
            self.setUp()
            h = self.hand
            if idle_first:
                h.acknowledge_idle(8,None)
                h.acknowledge_idle(8,None)
            with patch("duelframe.live.clicks.time.monotonic",side_effect=range(0,100,5)):
                for _ in range(4):
                    self.assertTrue(h.agree(self.ok))
            for _ in range(3):
                self.assertTrue(h.acknowledge_idle(8,None))
            self.assertEqual((h.a._click_button.call_count,h.a.execute.call_count),
                             (int(idle_first),int(not idle_first)))
            self.assertEqual([c.args[0] for c in h.say.call_args_list], ["notice issued"])
            # Missing visibility is not proof of closure.
            h.panel.try_get = {}.get
            self.assertFalse(h.agree(None))
            self.assertIsNotNone(h.issued_notice)
            h.panel.try_get = {"isShowing":False}.get
            self.assertFalse(h.agree(None))
            self.assertIsNone(h.issued_notice)
            self.assertEqual(h.say.call_args.args,("notice closed",dict(source="okDialog")))
            h.panel.try_get = {"isShowing":True,"selector":None}.get
            h.acknowledge_idle(8,None)
            h.acknowledge_idle(8,None)
            self.assertEqual(h.counts["boxes clicked away"],2)

    def test_typed_notice_waits_for_uncontested_button(self):
        h = self.hand
        with patch("duelframe.live.clicks.time.monotonic",side_effect=range(0,100,5)):
            h.agree(self.ok)
            h.net.items.append(("receipt",))
            with self.assertRaises(Suspended):
                h.agree(self.ok)
            h.a.execute.assert_not_called()
            h.net.items.clear()
            h.agree(self.ok)
            self.ok.options[0].index = 1
            self.assertFalse(h.agree(self.ok))
            h.a.execute.assert_not_called()

    def test_replacing_a_button_alone_cannot_reissue_the_same_notice(self):
        h = self.hand
        with patch("duelframe.live.clicks.time.monotonic",side_effect=range(0,100,5)):
            h.agree(self.ok)
            h.agree(self.ok)
            self.ok.raw_data["notice_identity"] = (201,5)
            h.agree(self.ok)
            h.agree(self.ok)
            h.a.execute.assert_called_once()

    def test_a_new_confirmed_message_reusing_the_panel_can_be_acknowledged(self):
        for source in ("text_id", "callback"):
            self.setUp()
            h = self.hand
            self.ok.raw_data.update(text_id=11,ui_msg="First message")
            with patch("duelframe.live.clicks.time.monotonic",side_effect=range(0,100,5)):
                h.agree(self.ok)
                h.agree(self.ok)
                self.ok.summary = self.ok.raw_data["ui_msg"] = "Second message"
                self.assertTrue(h.agree(self.ok))
                h.a.execute.assert_called_once()
                if source == "callback":
                    h.notice("RunDialog",0)
                else:
                    self.ok.raw_data["text_id"] = 12
                h.agree(self.ok)
                h.agree(self.ok)
                self.assertEqual(h.a.execute.call_count,2)
                self.assertEqual([c.args[0] for c in h.say.call_args_list],
                                 ["notice issued","notice closed","notice issued"])
                self.assertNotIn("message",str(h.say.call_args_list))

    def test_a_failed_press_never_reports_closure(self):
        h = self.hand
        h.a.execute.return_value = Obj(ok=False)
        with patch("duelframe.live.clicks.time.monotonic",side_effect=range(0,100,5)):
            h.agree(self.ok)
            h.agree(self.ok)
        self.assertIsNone(h.issued_notice)
        self.assertEqual(h.counts["boxes clicked away"],0)
        self.assertEqual(h.say.call_args.args,("notice pending",dict(source="okDialog")))

    def test_another_overlay_during_hover_blocks_a_lingering_ok(self):
        h = self.hand
        h.acknowledge_idle(8,None)
        def hover(hwnd,button,label,steps,check):
            panel = OwnedRef(None,201,0)
            panel.try_get = {"isShowing":True}.get
            h.worker.try_get = {**dict.fromkeys(PANEL_TYPES),"okDialog":h.panel,"ritualDialog":panel}.get
            check()
            self.fail("pressed through another panel")
        h.a._click_button.side_effect = hover
        with self.assertRaises(Suspended):
            h.acknowledge_idle(8,None)
        self.assertEqual(h.counts["boxes clicked away"],0)

    def test_stale_idle_button_cannot_override_a_closed_or_replaced_panel(self):
        h = self.hand
        self.assertTrue(h.acknowledge_idle(8,None))
        h.panel.try_get = {"isShowing":False,"selector":None}.get
        self.assertFalse(h.acknowledge_idle(8,None))
        other = OwnedRef(None, 5, 0)
        other.class_name = lambda:"SelectionButton"
        other.try_get = {"_interactable":True}.get
        h.panel.try_get = {"isShowing":True,"selector":None,"okButton":other}.get
        h.panel.get = {"okButton":other}.__getitem__
        self.assertFalse(h.acknowledge_idle(8,None))
        h.a._click_button.assert_not_called()

    def test_no_action_on_replacement_focus_change_or_pending_input(self):
        h = self.hand
        h.acknowledge_idle(8, None)
        h.a.read_ui.side_effect = [ui(), ui(), Obj(connected=False)]
        with self.assertRaises(Suspended):
            h.acknowledge_idle(8, None)
        h.a._click_button.reset_mock()
        h.net.items.append(("packet",))
        self.assertFalse(h.acknowledge_idle(8, None))
        h.net.items.clear()
        self.assertFalse(h.acknowledge_idle(8, Obj(kind="SELECT_LIST")))
        h.a._click_button.assert_not_called()

    def test_choice_or_action_during_hover_cancels_the_press_even_if_ui_lingers(self):
        for issue in ("choice", "responding", "new receipt"):
            with self.subTest(issue=issue):
                self.setUp()
                h = self.hand
                h.acknowledge_idle(8, None)
                def hover(hwnd, button, label, steps, check):
                    if issue == "choice":
                        h.prompt.return_value = Obj(kind="SELECT_LIST")
                    elif issue == "responding":
                        h.responding = True
                    else:
                        h.net.items.append(("answer",))
                    check()
                    self.fail("stale OK was pressed")
                h.a._click_button.side_effect = hover
                with self.assertRaises(Suspended):
                    h.acknowledge_idle(8, None)
                self.assertIsNone(h.idle_box)
                self.assertEqual(h.counts["boxes clicked away"], 0)

    def test_field_toggle_is_never_a_decision_and_other_overlays_are_rejected(self):
        for issue in ("foreign", "ambiguous", "confirm", "missing", "partial", "over", "view", "dialog"):
            panel = ui()
            if issue == "foreign":
                panel.pid = 18
            elif issue == "ambiguous":
                panel.buttons.append(panel.buttons[-1])
            elif issue == "confirm":
                panel.buttons[-1].group = "DuelConfirmDialog"
            elif issue == "missing":
                del panel.buttons[-2]
            elif issue == "partial":
                panel.buttons[-1].btn_ptr = 19
            elif issue == "over":
                panel.duel_over = True
            elif issue == "view":
                panel.top_view = "RoomViewController"
            elif issue == "dialog":
                panel.dialog_stack = ["CommonDialog"]
            self.assertIsNone(idle_notice(panel, 17), issue)
