"""Windows reader and draw controls, exercised without touching the game."""
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe import Cards
from duelframe.live.clicks import CheckedInput, Clicks
from duelframe.live.direct import Direct
from duelframe.live.events import ROOM
from duelframe.live.focus import Suspended
from duelframe.live.roomstate import FACE, Room
from duelframe.shadow.client import OutOfSync
from duelframe.windows import actuator, i18n, il2cpp, screen
from duelframe.windows.deck import DeckManager
from duelframe.windows.reader import MasterDuelReader
from duelframe.windows.notices import PANEL_TYPES
from duelframe.windows.state import CardSnapshot, DuelSnapshot, PromptOption


class WindowsClient(unittest.TestCase):
    def test_lockon_keeps_both_same_name_instances_and_rechecks_the_selected_root(self):
        reader = MasterDuelReader.__new__(MasterDuelReader)
        reader.db = Mock()
        reader.db.name_by_cid.return_value = "visible"
        reader._is_csl_visible = Mock(return_value=False)
        worker = il2cpp.OwnedRef(None,8,0)
        worker.try_get = dict(dlgTextId=0, currentViewType=4).get
        worker.try_any = lambda *keys,default=None: default
        for me in (0, 1):
            for seat in (0, 1):
                player = me if not seat else 1-me
                hand = Clicks.__new__(Clicks)
                hand.room, hand.mode, hand.target_act = Room(me), ROOM, 9
                room = hand.room
                room.s.info.update(player=me, phase=2, turn=5)
                room.s.order = [dict(pos=player | z<<8,uid=u) for z,u in ((0,79),(3,3))]
                room.s.cards = [dict(uid=u,id=55,flags=FACE,commands=1<<12) for u in (79,3)]
                hand.rows = [dict(api="target",args=[player,z,0,12],card_id=55) for z in (0,3)]
                selected = hand.rows[1]
                ask = ("WaitInput",9,59,0)
                root = player,3,3,55

                def build(issue=None):
                    snap = DuelSnapshot(my_team=me,connected=True,in_duel=True,inputting=True,
                                        turn=6,phase=2,turn_visible=True,current_act_type=9,
                                        field_roots_complete=True,field_roots=[(player,0,79,55),root])
                    board = snap.boards[seat].mzone
                    board[0] = CardSnapshot(uid=79,cid=55,pos_id=0,controller=seat,commands=["Decide"])
                    cards = {79:board[0]}
                    if issue=="no name":
                        board[3] = cards[3] = CardSnapshot(uid=3,pos_id=3,controller=seat)
                    if issue=="occupant":
                        board[3] = cards[7] = CardSnapshot(uid=7,cid=55,pos_id=3,controller=seat)
                    if issue in ("duplicate", "different record", "hidden record", "other instance",
                                 "material", "hand", "team", "name", "second root"):
                        board[3] = CardSnapshot(uid=3,cid=55,pos_id=3,controller=seat,commands=["Decide"])
                        cards[3] = CardSnapshot(uid=3,cid=55,pos_id=3,controller=seat,
                                                commands=[] if issue=="duplicate" else ["Decide"])
                        if issue=="different record": cards[3].pos_id = 1
                        if issue=="hidden record": cards[3].face_up = False
                        if issue=="other instance": cards[3].uid = 22
                        if issue=="material": cards[3].index = 1
                        if issue=="hand": cards[3].pos_id = 13
                        if issue=="team": cards[3].controller = 1-seat
                        if issue=="name": cards[3].cid = 56
                        if issue=="second root": snap.field_roots.append(root)
                    if issue=="different": snap.field_roots[1] = (player,3,7,55)
                    if issue=="hidden": snap.field_roots[1] = (player,3,3,0)
                    if issue=="ambiguous": snap.field_roots.append((player,3,7,55))
                    if issue=="other zone": snap.field_roots.append((player,4,3,55))
                    if issue=="phase": snap.phase = 3
                    if issue=="turn": snap.turn += 1
                    if issue=="player": snap.turn_player = 1
                    if issue=="missing info": snap.turn_visible = False
                    if issue=="incomplete": snap.field_roots_complete = False
                    if issue=="closed": snap.inputting = False
                    hand.field_targets(snap,cards)
                    snap.prompt = reader._build_prompt(snap,worker,worker,None,None,me,cards,{}, {})
                    return snap

                for issue in (None, "no name", "duplicate"):
                    snap = build(issue)
                    self.assertEqual([(o.uid,o.pos_id) for o in snap.prompt.options],[(79,0),(3,3)])
                    move = hand.move(snap.prompt,ask,[selected])
                    self.assertEqual(move,dict(index=1,field_target=[player,3,3,55]))
                    hand.a = Mock()
                    hand.execute(snap.prompt,move)
                    check = hand.a.execute.call_args.kwargs["sequence_check"]
                    self.assertEqual(check(snap),"")
                    snap.field_roots.pop()
                    self.assertTrue(check(snap))
                for issue in ("occupant","different","hidden","ambiguous","other zone",
                              "different record","hidden record","other instance",
                              "material","hand","team","name","second root",
                              "phase","turn","player","missing info","incomplete","closed"):
                    conflict = build(issue)
                    self.assertIsNone(hand.move(conflict.prompt,ask,[selected]),issue)
                    self.assertTrue(check(conflict),issue)
                with patch.dict(room.s.cards[1],commands=0):
                    self.assertIsNone(hand.move(build().prompt,ask,[selected]))
                with patch.object(hand,"rows",[*hand.rows,selected]):
                    self.assertIsNone(hand.move(build().prompt,ask,[selected]))

    def test_next_direct_attack_after_a_position_change_uses_the_active_instance(self):
        for me in (0,1):
            hand = Clicks.__new__(Clicks)
            hand.mode,hand.target_act,hand.room = ROOM,3,Room(me)
            room = hand.room
            room.s.info.update(player=me,turn=5,phase=3)
            room.s.order = [dict(pos=me | z<<8,uid=u) for z,u in ((2,21),(3,75))]
            room.s.cards = [dict(uid=21,id=51,flags=FACE,commands=0),
                            dict(uid=75,id=52,flags=FACE,commands=1)]
            room.s.attack[3] = 128
            attack = dict(api="command",args=[me,3,0,0],card_id=52,attack_targets=128)
            hand.rows = [attack,dict(api="phase",args=[4]),dict(api="phase",args=[5])]
            reader = MasterDuelReader.__new__(MasterDuelReader)
            reader.db = Mock()
            reader.db.name_by_cid.return_value = "visible"
            root = (me,3,75,52)

            def build(issue):
                snap = DuelSnapshot(connected=True,in_duel=True,inputting=True,my_team=me,turn=6,
                                    current_act_type=3,phase=3,battle_visible=True,field_roots_complete=True,
                                    field_roots=[root],movable_phases=[4,5])
                cards = {21:CardSnapshot(uid=21,cid=51,pos_id=2)}
                snap.boards[0].mzone[2] = cards[21]
                if issue=="missing name":
                    snap.boards[0].mzone[3] = cards[75] = CardSnapshot(uid=75,pos_id=3)
                if issue=="slot conflict":
                    snap.boards[0].mzone[3] = cards[76] = CardSnapshot(uid=76,cid=52,pos_id=3)
                if issue=="uid conflict": cards[75] = CardSnapshot(uid=75,pos_id=13)
                if issue=="incomplete": snap.field_roots_complete = False
                if issue=="overlap": snap.field_roots.append((me,3,76,52))
                if issue=="position": snap.field_roots = [(me,4,75,52)]
                if issue=="different": snap.field_roots = [(me,3,75,55)]
                if issue=="turn": snap.turn += 1
                if issue=="closed": snap.inputting = False
                if issue=="team": snap.my_team = 1-me
                hand.field_targets(snap,cards)
                snap.prompt = reader._build_command_prompt(snap,3,"Battle",me,cards,{})
                return snap

            for issue in ("absent","missing name"):
                snap = build(issue)
                self.assertEqual([x.action_type for x in snap.prompt.options],["attack","phase","phase"])
                move = hand.move(snap.prompt,("WaitInput",3,0,2),[attack])
                self.assertEqual(move,dict(index=0,field_attack=[me,3,75,52]))
                hand.a = Mock()
                hand.execute(snap.prompt,move)
                check = hand.a.execute.call_args.kwargs["sequence_check"]
                self.assertEqual(check(snap),"")
                snap.field_roots.clear()
                self.assertTrue(check(snap))
                with patch.dict(room.s.attack,{3:1}):
                    self.assertTrue(check(build("absent")))
            for issue in ("slot conflict","uid conflict","incomplete","overlap","position",
                          "different","turn","closed","team"):
                snap = build(issue)
                self.assertEqual([x.action_type for x in snap.prompt.options],["phase","phase"],issue)
            with patch.dict(room.s.cards[1],commands=0):
                self.assertEqual(len(build("absent").prompt.options),2)

    def test_a_stale_ok_after_list_selection_is_not_a_material_confirmation(self):
        def ref(**fields):
            obj = il2cpp.OwnedRef(None,8,0)
            obj.get = fields.__getitem__
            obj.try_get = {**dict.fromkeys(PANEL_TYPES), "selector":None, **fields}.get
            obj.try_any = lambda *keys,default=None:next((fields[k] for k in keys if k in fields),default)
            return obj

        reader = MasterDuelReader.__new__(MasterDuelReader)
        reader.db = Mock()
        reader.db.name_by_cid.return_value = "material"
        reader._is_csl_visible = Mock(return_value=False)
        dialog = {"dlgType":0}
        work = ref(currentDialogData=ref(**dialog))
        snap = DuelSnapshot(in_duel=True,my_team=1,current_act_type=8,inputting=True)
        worker = ref(dlgTextId=100,currentViewType=11,okDialog=ref(isShowing=False))
        def build(w, cards):
            return reader._build_prompt(snap,ref(),w,ref(),work,1,cards,{}, {})
        self.assertIsNone(build(worker,{}))
        for kind in (0,1,14):
            with self.subTest(kind=kind):
                work = ref(currentDialogData=ref(dlgType=kind))
                self.assertIsNone(reader._build_dialog_prompt(snap,worker,work,8,"",1,{}))
        work = ref(currentDialogData=ref(dlgType=0))
        hand = Clicks.__new__(Clicks)
        hand.room,hand.mode,hand.target_act,hand.box = Room(1),ROOM,8,None
        hand.room.s.cards = [dict(uid=77,id=42,flags=FACE,commands=1<<12)]
        hand.room.s.order = [dict(pos=1,uid=77)]
        row = dict(api="target",args=[1,0,0,12],card_id=42)
        hand.rows = [row]
        card = snap.boards[0].mzone[0] = CardSnapshot(uid=77,cid=42,controller=0,pos_id=0)
        hand.field_targets(snap,{77:card})
        prompt = build(worker,{77:card})
        self.assertEqual(prompt.kind,"SELECT_TARGET")
        self.assertFalse(hand.agree(prompt))
        self.assertEqual(hand.move(prompt,("WaitInput",8,123,2),[row]),
                         dict(index=0,field_target=[1,0,77,42]))
        btn = ref(_interactable=True)
        btn.class_name = lambda:"SelectionButton"
        reader._btn_visible_on_screen = Mock(return_value=True)
        reader._component_is_active = Mock(return_value=True)
        visible = build(ref(dlgTextId=100,okDialog=ref(isShowing=True,okButton=btn)),{77:card})
        self.assertEqual(visible.dialog_type,"Ok")
        self.assertTrue(hand.agree(visible))
        visible.raw_data["dialog_source"] = ""
        self.assertFalse(hand.agree(visible))
        self.assertIsNone(hand.box)
        confirm = build(ref(dlgTextId=100,confirmDialog=ref(isShowing=True)),{77:card})
        self.assertEqual(confirm.dialog_type,"Confirm")
        self.assertFalse(hand.agree(confirm))

    def test_an_ok_never_falls_through_to_a_new_panel_or_replaced_button(self):
        def ref(address,**fields):
            target = il2cpp.OwnedRef(None,address,0)
            target.get = fields.__getitem__
            target.try_get = {**dict.fromkeys(PANEL_TYPES), "selector":None, "_interactable":True, **fields}.get
            target.class_name = lambda:"SelectionButton"
            return target
        actor = actuator.MasterDuelActuator.__new__(actuator.MasterDuelActuator)
        reader = actor.reader = MasterDuelReader.__new__(MasterDuelReader)
        reader._btn_visible_on_screen = Mock(return_value=True)
        reader._component_is_active = Mock(return_value=True)
        panel = ref(20,isShowing=True,okButton=ref(21))
        worker = ref(1,okDialog=panel)
        backing = ref(60)
        backing.array_len = Mock(return_value=9)
        items = ref(61,_size=9,_items=backing)
        listed = [ref(21)]*9
        items.as_list = lambda limit:listed[:limit]
        notice = ref(1,okDialog=ref(20,isShowing=True,okButton=ref(21),selector=ref(62,items=items)))
        self.assertEqual(reader.notice_button(notice,"okDialog")[1].a,21)
        listed[-1] = ref(24)
        self.assertIsNone(reader.notice_button(notice,"okDialog"))
        listed.pop()
        self.assertIsNone(reader.notice_button(notice,"okDialog"))
        listed.append(ref(21))
        backing.array_len.return_value = 8
        self.assertIsNone(reader.notice_button(notice,"okDialog"))
        other = ref(1,confirmDialog=ref(22,isShowing=True))
        prompt = SimpleNamespace(kind="DIALOG",dialog_type="Ok",summary="ok",signature="sig",
            raw_data=dict(dialog_source="okDialog",notice_identity=(20,21)),
            options=[PromptOption(0,"dialog","OK")])
        snap = DuelSnapshot(in_duel=True,needs_action=True,prompt=prompt)
        reader.read_snapshot = Mock(return_value=snap)
        def perform():
            return actor._exec_dialog(1,prompt.options[0],[],prompt=prompt)
        actor._get_live_roots = Mock(return_value=(None,other,None,None))
        actor._click_button = Mock(return_value=(True,""))
        self.assertFalse(perform()[0])
        actor._click_button.assert_not_called()
        for next_worker in (other,ref(1,okDialog=ref(20,isShowing=True,okButton=ref(23))),
                            ref(1,okDialog=panel,selectDialog=ref(56,isShowing=True)),
                            ref(1,okDialog=ref(20,isShowing=True,okButton=ref(21),button=ref(24)))):
            actor._get_live_roots.side_effect = [(None,worker,None,None),(None,next_worker,None,None)]
            pressed = []
            def move(*args,check,**kwargs):
                check()
                pressed.append(True)
                return True,""
            actor._click_button.side_effect = move
            with self.assertRaises(RuntimeError):
                perform()
            self.assertEqual(pressed,[])
        actor._get_live_roots.side_effect = None
        actor._get_live_roots.return_value = (None,worker,None,None)
        self.assertTrue(perform()[0])
        self.assertEqual(pressed,[True])

    def test_read_only_list_closes_without_submitting_a_card(self):
        hand = Clicks.__new__(Clicks)
        hand.mode, hand.room, hand.rows = ROOM, Room(0), []
        hand.a, hand.reader, hand.ours, hand.say = Mock(), Mock(), Mock(), Mock()
        hand.reader.list_source = (90, 71)
        hand.room.names = dict(listType=5, selMin=0, selMax=0, itemMax=32, itemUids=list(range(1, 33)))
        # The HUD reuses a Selectable view with a nominal maximum of 1.
        prompt = SimpleNamespace(kind="SELECT_LIST", signature="one", list_type="Selectable",
                                 min_select=0, max_select=1, cancelable=True,
                                 raw_data={"display_source": (90, 71, 5, 32, tuple(range(1, 33)))},
                                 options=[PromptOption(i, "select", "item", uid=32-i) for i in range(32)])
        hand.prompt = Mock(return_value=prompt)
        panel, close, hud = Mock(), Mock(), Mock()
        buttons = {"m_CloseButton": close}
        panel.try_get.side_effect = buttons.get
        hud.try_get.side_effect = {"cardSelectionList": panel}.get
        hand.a._get_live_roots.return_value = None, None, hud, None
        hand.a._click_button.return_value = True, "OK"
        ask = ("RunList", 0, 5, 0)
        move = hand.move(prompt, ask, [])
        self.assertEqual(move, dict(display=5))
        self.assertTrue(hand.execute(prompt, move).ok)
        self.assertEqual(hand.a._click_button.call_args.args[1:3], (close, "ListDisplay"))
        self.assertIsNone(hand.a.confirm_display)
        for field, value in (("selMax", 1), ("listType", 39), ("itemUids", list(range(2, 34)))):
            with patch.dict(hand.room.names, {field: value}):
                self.assertIsNone(hand.move(prompt, ask, []))
                self.assertFalse(hand.execute(prompt, move).ok)
        self.assertIsNone(hand.move(prompt, ("RunList", 1, 5, 0), []))
        self.assertIsNone(hand.move(prompt, ("RunList", 0, 39, 0), []))
        with patch.dict(buttons, {"m_DecideButton": Mock()}):
            self.assertFalse(hand.execute(prompt, move).ok)
        with patch.dict(prompt.raw_data, {"display_source": (90, 72, 5, 32, tuple(range(1, 33)))}):
            self.assertFalse(hand.execute(prompt, move).ok)
        self.assertEqual(hand.a._click_button.call_count, 1)
        hand.a.execute.assert_not_called()

    def test_pending_target_diagnostics_have_no_card_identity_or_reader_error_message(self):
        hand = Clicks.__new__(Clicks)
        hand.mode, hand.target_act, hand.last_input_state = ROOM, 9, {}
        hand.room, hand.reader, hand.say = Room(1), Mock(), Mock()
        hand.rows = [dict(api="target", args=[1, 0, 0, 12], card_id=12345)]
        hand.room.s.cards = [dict(uid=77, id=12345, flags=FACE, commands=1 << 12)]
        hand.room.s.order = [dict(pos=1, uid=77)]
        snap = DuelSnapshot(in_duel=True, my_team=1, current_act_type=9, connected=True)
        snap.boards[0].mzone[0] = CardSnapshot(uid=77, cid=12345, controller=0, pos_id=0)
        hand.field_targets(snap, {77: snap.boards[0].mzone[0]})
        hand.reader.read_snapshot.return_value = snap
        self.assertIsNone(hand.prompt())
        self.assertIsNone(hand.prompt())
        hand.say.assert_called_once()
        action, state = hand.say.call_args.args
        self.assertEqual(action, "input state")
        self.assertTrue(state["field"][0]["ready"])
        self.assertFalse(state["field"][0]["native"])
        self.assertTrue(state["field"][0]["offered"])
        self.assertNotIn("12345", json.dumps(state))
        self.assertNotIn("77", json.dumps(state))
        hand.reader.read_snapshot.return_value = DuelSnapshot(error="private user path", read_failure="ValueError")
        self.assertIsNone(hand.prompt())
        self.assertEqual(hand.say.call_count, 2)
        data = hand.say.call_args.args[1]
        self.assertEqual(data["read_failure"], "ValueError")
        self.assertNotIn("private", json.dumps(data))
        hand.reader.read_snapshot.return_value = snap
        self.assertIsNone(hand.prompt())
        self.assertEqual(hand.say.call_count, 3)
        self.assertEqual(hand.say.call_args.args[1], state)

    def test_battle_menu_uses_both_public_instances_of_the_same_monster(self):
        for me in (0, 1):
            hand = Clicks.__new__(Clicks)
            hand.mode, hand.target_act = ROOM, 3
            room = hand.room = Room(me)
            room.s.cards = [dict(uid=u, id=70, commands=1, flags=FACE) for u in (21,23)]
            room.s.order = [dict(pos=me | z << 8, uid=u) for z,u in ((1,21),(3,23))]
            snap = DuelSnapshot(current_act_type=3, phase=3, my_team=me, in_duel=True)
            one = CardSnapshot(uid=21, cid=70, pos_id=1, commands=["Attack"])
            other = CardSnapshot(uid=23, cid=70, pos_id=3)
            snap.boards[0].mzone.update({1: one, 3: other})
            cards = {21:one, 23:other}
            hand.rows = [dict(api="command", args=[me, z, 0, 0], card_id=70) for z in (1,3)]
            ask = ["WaitInput", 3, 0, 2]
            reader = MasterDuelReader.__new__(MasterDuelReader)
            reader.db = Mock()
            reader.db.name_by_cid.return_value = "example"
            def menu():
                return reader._build_command_prompt(snap, 3, "Battle", me, cards, {})
            self.assertIsNone(hand.move(menu(), ask, hand.rows[1:]))
            hand.field_targets(snap, cards)
            hand.field_targets(snap, cards)
            self.assertEqual([one.commands, other.commands], [["Attack"], ["Attack"]])
            prompt = snap.prompt = menu()
            move = hand.move(prompt, ask, hand.rows[1:])
            self.assertEqual(move, dict(index=1, field_attack=[me,3,23,70]))
            hand.a = Mock()
            hand.execute(prompt, move)
            check = hand.a.execute.call_args.kwargs["sequence_check"]
            self.assertEqual(check(snap), "")
            other.face_up = False
            self.assertTrue(check(snap))
            other.face_up = True
            other.uid = 21
            self.assertTrue(check(snap))
            other.uid = 23
            for key, value in (("commands", 0), ("flags", 0), ("id", 100)):
                old = room.s.cards[1][key]
                room.s.cards[1][key] = value
                other.commands.clear()
                hand.field_targets(snap, cards)
                self.assertFalse(other.commands)
                self.assertTrue(check(snap))
                room.s.cards[1][key] = old
            for wrong in (dict(api="command",args=[1-me, 3, 0, 0],card_id=70),
                          dict(api="command",args=[me, 3, 1, 0],card_id=70),
                          dict(api="command",args=[me, 3, 0, 12],card_id=70)):
                hand.rows = [wrong]
                hand.field_targets(snap, cards)
                self.assertFalse(other.commands)

    def test_receipt_arriving_while_hovered_blocks_the_old_action(self):
        controller = Mock()
        pressed = []
        def press(check):
            check()
            pressed.append(True)
        controller.left_click.side_effect = press
        delivered = Mock(return_value=False)
        guarded = CheckedInput(controller, Mock(), advanced=delivered)
        def verify():
            delivered.return_value = True
        with self.assertRaises(Suspended):
            guarded.left_click(check=verify)
        self.assertFalse(pressed)
        delivered.return_value = False
        guarded.left_click(check=Mock())
        self.assertEqual(pressed, [True])

    def test_checks_both_battle_buttons_at_the_actual_press(self):
        def ref(key, **values):
            r = il2cpp.OwnedRef(None, key, 0)
            r.values, r.try_get = values, values.get
            return r
        for failure in ("", "wrong popup", "new card", "new attack", "changed command", "incomplete", "focus"):
            with self.subTest(failure=failure):
                actor = actuator.MasterDuelActuator.__new__(actuator.MasterDuelActuator)
                actor.reader = Mock()
                actor.reader.read_snapshot.return_value = DuelSnapshot(in_duel=True)
                buttons = ref(1)
                item = ref(2, command=0, button=ref(3))
                buttons.as_array = lambda limit: [item]
                panel = ref(4, opening=False, cmdPosition=3, cmdMax=1, buttons=buttons)
                worker = ref(5, commandOperation=ref(6, cardCommand=panel))
                actor._get_live_roots = lambda: (None, worker, ref(7), None)
                actor._find_card_button = Mock(return_value=ref(8))
                option = PromptOption(0, "attack", "monster", uid=23, pos_id=3, slot_index=0,
                                      meta=dict(is_mine=True, cmd_bit="Attack"))
                presses = []
                def click(hwnd, button, label, steps, check, **opts):
                    if label.startswith("Card"):
                        if failure == "new card":
                            actor._find_card_button.return_value = ref(9)
                        check()
                        presses.append("card")
                        panel.values.update(opening=True, cmdPosition=1 if failure=="wrong popup" else 3)
                    else:
                        if failure == "new attack":
                            item.values["button"] = ref(10)
                        if failure == "changed command":
                            item.values["command"] = 1
                        if failure == "incomplete":
                            panel.values["cmdMax"] = 2
                        check()
                        if failure == "focus":
                            raise Suspended()
                        presses.append("attack")
                    return True, ""
                actor._click_button = click
                guard = Mock(return_value="")
                with patch.object(actuator, "_vp_center", return_value=(10,10)):
                    def submit():
                        return actor._exec_card_command(1,option,[],retry=False,attack_check=guard)
                    if failure in ("new card","new attack","changed command","incomplete","focus"):
                        with self.assertRaises(Suspended if failure=="focus" else RuntimeError):
                            submit()
                    else:
                        self.assertEqual(submit()[0], not failure)
                self.assertEqual(presses, [] if failure=="new card" else ["card"] if failure else ["card","attack"])
                self.assertEqual(guard.call_count, 1 if failure in ("new card","wrong popup") else 2)

    def test_face_up_field_target_uses_the_current_name_of_the_same_public_instance(self):
        for me in (0, 1):
            for player in (0, 1):
                hand = Clicks.__new__(Clicks)
                room = hand.room = Room(me)
                hand.mode, hand.target_act = ROOM, 8
                uid, zone, printed, shown = 50 + player, 3, 121, 501
                state = dict(uid=uid, id=printed, commands=1 << 12, flags=FACE)
                state[("card",)] = shown
                room.s.cards = [state]
                room.s.order = [dict(pos=player | zone << 8, uid=uid)]
                row = dict(api="target", args=[player, zone, 0, 12], card_id=printed)
                hand.rows = [row]
                side = int(me != player)
                snap = DuelSnapshot(current_act_type=8, my_team=me)
                card = CardSnapshot(uid=uid, cid=shown, controller=side, pos_id=zone)
                snap.boards[side].mzone[zone] = card
                hand.field_targets(snap, {uid: card})
                self.assertEqual(card.commands, ["Decide"])
                option = PromptOption(0, "target", "displayed", cid=shown, uid=uid, pos_id=zone, slot_index=0,
                                      meta=dict(is_mine=me == player))
                prompt = snap.prompt = SimpleNamespace(kind="SELECT_TARGET", options=[option],
                                                        act_type=8, signature="same")
                ask = ["WaitInput", 8, 19, 2]
                move = hand.move(prompt, ask, [row])
                self.assertEqual(move, dict(index=0, field_target=[player, zone, uid, printed]))
                hand.a = Mock()
                hand.execute(prompt, move)
                check = hand.a.execute.call_args.kwargs["sequence_check"]
                self.assertEqual(check(snap), "")
                for key, bad in [(("card",), 0), (("card",), 123), ("id", 50), ("flags", 0), ("commands", 0)]:
                    with patch.dict(state, {key: bad}):
                        self.assertTrue(check(snap))
                        self.assertIsNone(hand.move(prompt, ask, [row]))
                with patch.object(card, "cid", printed):
                    self.assertTrue(check(snap))
                with patch.object(option, "cid", printed):
                    self.assertTrue(check(snap))
                with patch.object(option, "uid", uid + 2):
                    self.assertIsNone(hand.move(prompt, ask, [row]))
                with patch.object(room, "at", return_value=0):
                    self.assertTrue(check(snap))
                    self.assertIsNone(hand.move(prompt, ask, [row]))
                with patch.object(prompt, "options", [option, option]):
                    self.assertIsNone(hand.move(prompt, ask, [row]))
                self.assertEqual(row["card_id"], printed)

    def test_target_and_decide_validate_again_after_hover_before_real_press(self):
        def ref(address,**values):
            obj = il2cpp.OwnedRef(None,address,0)
            obj.values, obj.try_get = values, values.get
            return obj
        for variant in ("ok","target","button","side","index","card","decide","command","advance","preopened"):
            with self.subTest(variant=variant):
                a = actuator.MasterDuelActuator.__new__(actuator.MasterDuelActuator)
                a.reader = Mock(_pid=111)
                a.reader.ensure_connected.return_value = True,""
                a._picked_cids = set()
                a._exit_field_viewing_if_needed = a._wait_input_ready = Mock()
                opt = PromptOption(0,"target","unit",cid=44,uid=17,pos_id=2,slot_index=0,meta=dict(is_mine=False))
                from duelframe.windows.state import PendingPrompt
                prompt = PendingPrompt("test","SELECT_TARGET",8,"target","",options=[opt])
                snap = DuelSnapshot(my_team=0,in_duel=True,current_act_type=8,prompt=prompt)
                a.reader.read_snapshot.return_value = snap
                btn,confirm,buttons = ref(10),ref(11),ref(12)
                item = ref(13,button=confirm,command=12)
                buttons.as_array = lambda _: [item]
                panel = ref(14,opening=variant=="preopened",cmdPlayer=1,cmdPosition=2,cmdIndex=0,cmdMax=1,buttons=buttons)
                root = ref(15,uniqueId=17)
                op = ref(16,player=0 if variant=="preopened" else 1,position=2,index=0,cardCommand=panel,targetCard=root)
                worker = ref(17,decideOperation=op,currentActType=8)
                a._get_live_roots = lambda: (None,worker,ref(18),None)
                a._find_card_button = Mock(return_value=btn)
                mouse = Mock()
                mouse.get_client_geometry.return_value = 0,0,800,600
                valid = Mock(return_value="")
                presses = []
                a.win = CheckedInput(mouse,Mock(),advanced=lambda: variant=="advance" and bool(presses))
                a._get_pointed_addr = lambda:confirm.a if panel.values["opening"] else btn.a
                def hover(*args):
                    if panel.values["opening"]:
                        if variant == "side":
                            op.values["player"] = 0
                        if variant == "index":
                            panel.values["cmdIndex"] = 1
                        if variant == "card":
                            root.values["uniqueId"] = 33
                        if variant == "decide":
                            item.values["button"] = ref(19)
                        if variant == "command":
                            item.values["command"] = 3
                    elif variant == "button":
                        a._find_card_button.return_value = ref(21)
                    elif variant == "target":
                        valid.return_value = "field target changed"
                def press(*,check):
                    check()
                    presses.append("decide" if panel.values["opening"] else "target")
                    panel.values["opening"] = len(presses)==1
                    if len(presses)==2:
                        worker.values["currentActType"] = 0
                mouse.move_to.side_effect, mouse.left_click.side_effect = hover,press
                with patch.object(actuator,"IS_WINDOWS",True), patch.object(actuator,"_vp_center",return_value=(40,40)), \
                        patch.object(actuator.time,"sleep"):
                    outcome = a.execute(index=0,expect_signature="test",wait_next=False,sequence_check=valid)
                self.assertEqual(outcome.ok,variant=="ok",outcome.message)
                self.assertEqual(presses,["target","decide"] if variant=="ok" else []
                                 if variant in ("target","button","preopened") else ["target"])
                mouse.right_click.assert_not_called()

    def test_only_a_named_rendered_battle_target_can_fill_a_missing_command_record(self):
        for me in (0,1):
            other = 1-me
            room = Room(me)
            room.s.info.update(player=me,phase=3,turn=4)
            room.s.cards = [dict(uid=17,id=55,flags=FACE,commands=1<<12),
                            dict(uid=19,id=59,flags=FACE,commands=1<<12),
                            dict(uid=23,id=55,flags=FACE,commands=0)]
            room.s.order = [dict(pos=other | z<<8 | i<<16,uid=u)
                            for z,i,u in ((2,0,17),(6,0,19),(6,1,23))]
            room.s.order.append(dict(pos=me | 4<<8,uid=30))
            room.s.cards.append(dict(uid=30,id=90,flags=FACE,commands=1))
            room.s.attack[4] = 68
            hand = Clicks.__new__(Clicks)
            hand.room, hand.mode = room, ROOM
            attack = dict(api="command",args=[me,4,0,0],card_id=90,attack_targets=68)
            want = 4,attack["args"]
            packet = dict(armed=True,frame=dict(board=dict(turn=4,turn_player=me,my_player=me,phase=3)),
                          facts=dict(ask=["WaitInput",8,49,2],log=[["BattleAttack",me|4<<8,other,-1,0]]))
            field = dict(player=other,locate=2,index=0,face_up=True,card_id=55,turned=True,atk=2400)
            field["def"] = 200
            packet["frame"]["board"]["cards"] = [field,dict(field,locate=6,index=1)]
            for got in ((), want, (4,[me,2,0,0]), (5,[0])):
                hand._drive = Mock(return_value=got)
                hand.do(("WaitInput",3,0,2),[attack],[attack],want)
                self.assertIsNone(hand.battle_targets)
                if got in ((),want):
                    prior = hand.attacking
                    for missing in ([],[["BattleAttack",me|3<<8,other,-1,0]]):
                        hand.confirm_battle(dict(packet,facts=dict(packet["facts"],log=missing)))
                        self.assertIsNone(hand.verified_targets)
                        hand.attacking = prior
                    hand.confirm_battle(packet)
                    self.assertEqual(hand.verified_targets,(4,me,4,30,{2:17,6:19}))
                    self.assertEqual(hand.verified_values,{17:(True,2400,200)})
                    confirmed = hand.verified_values
                    hand.attacking = (*prior[:4],{2:23,6:19})  # the same name on a different instance
                    hand.confirm_battle(packet)
                    self.assertFalse(hand.verified_values)
                    hand.attacking = (*prior[:4],{2:17,6:17})
                    hand.confirm_battle(packet)
                    self.assertFalse(hand.verified_values)
                    self.assertIsNone(hand.verified_targets)
                    for invalid in ([],[field,field],[dict(field,face_up=False)],[dict(field,card_id=22)],
                                    [dict(field,index=1)],[dict(field,turned=None)]):
                        hand.attacking = prior
                        with patch.dict(packet["frame"]["board"],cards=invalid):
                            hand.confirm_battle(packet)
                        self.assertFalse(hand.verified_values)
                else:
                    self.assertIsNone(hand.attacking)
            hand.target_act = 8
            hand.battle_targets = (4,me,4,30,{2:17,6:19})
            row = dict(api="target",args=[other,2,0,12],card_id=55)
            hand.rows = [row,dict(api="target",args=[other,6,0,12],card_id=59),dict(api="pass",args=[])]
            snap = DuelSnapshot(my_team=me,connected=True,in_duel=True,inputting=True,phase=3,current_act_type=8,
                                turn=5,field_roots_complete=True,battle_visible=True)
            host = CardSnapshot(uid=19,cid=59,controller=1,pos_id=6,overlay_cids=[55])
            cards = {19:host,23:CardSnapshot(uid=23,cid=55,controller=1,pos_id=6,index=1)}
            snap.boards[1].mzone[6] = host
            match = other,2,17,55
            for roots in ([],[match,match],[match,(other,2,23,0)],[match,(other,2,23,55)],[(other,2,23,55)],
                          [(me,2,17,55)],[(other,6,17,55)],[(other,2,17,59)]):
                snap.field_roots = roots
                hand.field_targets(snap,cards)
                self.assertNotIn(17,cards)
            snap.field_roots = [match]
            for bad in (None,(4,me,4,30,{6:19}),(3,me,4,30,{2:17}),(4,other,4,30,{2:17}),
                        (4,me,4,30,{2:23}),(4,me,4,31,{2:17})):
                with patch.object(hand,"battle_targets",bad):
                    hand.field_targets(snap,cards)
                    self.assertNotIn(17,cards)
            for kw in (dict(phase=2),dict(inputting=False),dict(duel_over=True),dict(my_team=other),
                       dict(field_roots_complete=False),dict(battle_visible=False),dict(turn=4)):
                with patch.dict(vars(snap),kw):
                    hand.field_targets(snap,cards)
                    self.assertNotIn(17,cards)
            for kw in (dict(id=59),dict(flags=0),dict(commands=0)):
                with patch.dict(room.s.cards[0],kw):
                    hand.field_targets(snap,cards)
                    self.assertNotIn(17,cards)
            with patch.dict(snap.boards[1].mzone,{2:CardSnapshot(uid=25,cid=55,controller=1,pos_id=2)}):
                hand.field_targets(snap,cards)
                self.assertNotIn(17,cards)
            hand.field_targets(snap,cards)
            self.assertNotIn("field_roots", snap.to_dict())
            self.assertEqual(cards[17].commands,["Decide"])
            self.assertFalse(cards[17].rendered_stats)
            self.assertFalse({"is_attack","atk","defense","owner","org_atk","org_def"} & cards[17].to_dict().keys())
            del cards[17],snap.boards[1].mzone[2]
            hand.battle_values = confirmed
            hand.field_targets(snap,cards)
            self.assertTrue(cards[17].rendered_stats)
            self.assertEqual((cards[17].is_attack,cards[17].is_turn,cards[17].atk,cards[17].defense),
                             (False,True,2400,200))
            with patch.dict(vars(cards[17]),atk=0,defense=0):
                out = cards[17].to_dict()
                self.assertEqual((out["is_attack"],out["atk"],out["defense"]),(False,0,0))
            self.assertEqual(cards[23].commands,[])
            self.assertIs(cards[17],snap.boards[1].mzone[2])
            opt = PromptOption(0,"target","test",cid=55,uid=17,pos_id=2,slot_index=0,meta=dict(is_mine=False,rendered=True))
            prompt = snap.prompt = SimpleNamespace(kind="SELECT_TARGET",act_type=8,signature="t",options=[opt])
            result = hand.move(prompt,["WaitInput",8,49,2],[row])
            self.assertEqual(result,dict(index=0,field_target=[other,2,17,55]))
            hand.a = Mock()
            hand.execute(prompt,result)
            check = hand.a.execute.call_args.kwargs["sequence_check"]
            self.assertEqual(check(snap),"")
            # The native row may return while the pointer moves. The
            # original visible target proof must still hold.
            snap.boards[1].mzone[2] = CardSnapshot(uid=17,cid=55,controller=1,pos_id=2)
            for bad in (dict(battle_visible=False),dict(field_roots_complete=False),dict(turn=4),dict(phase=1),
                        dict(field_roots=[(other,2,23,55)])):
                with patch.dict(vars(snap),bad):
                    self.assertTrue(check(snap))
            snap.prompt = SimpleNamespace(kind="SELECT_TARGET",act_type=8,signature="other",options=[opt])
            self.assertTrue(check(snap))
            snap.prompt = prompt
            self.assertEqual(check(snap),"")
            snap.boards[1].mzone.pop(2)
            self.assertTrue(check(snap))

    def test_a_missing_target_popup_does_not_authorize_the_hud_confirm(self):
        a = actuator.MasterDuelActuator.__new__(actuator.MasterDuelActuator)
        a._exec_select_target_one = Mock(return_value=(True,""))
        a._get_live_roots = Mock(side_effect=AssertionError("unrelated HUD confirm"))
        a._click_button = Mock()
        opt = PromptOption(0,"target","unit",cid=44,uid=17,pos_id=2,slot_index=0,meta=dict(is_mine=False))
        prompt = SimpleNamespace(options=[opt],max_select=1,raw_data={})
        self.assertEqual(a._exec_select_target(1,prompt,[0],[],target_check=Mock()),(True,""))
        a._get_live_roots.assert_not_called()
        a._click_button.assert_not_called()

    def test_room_target_is_bound_by_the_live_slot_not_its_label(self):
        for me in (0, 1):
            hand = Clicks.__new__(Clicks)
            hand.room, hand.mode, hand.target_act = Mock(me=me), ROOM, 8
            hand.room.at.return_value = 91
            hand.room.card.return_value = 33
            hand.room.DuelGetCardFace.return_value = 1
            hand.room.DuelComGetCommandMask.return_value = 1 << 12
            row = dict(api="target", args=[1-me, 4, 0, 12], card_id=33)
            hand.rows = [row, dict(api="pass", args=[])]
            snap = DuelSnapshot(current_act_type=8, my_team=me)
            card = CardSnapshot(uid=91, cid=33, controller=1, pos_id=4)
            snap.boards[1].mzone[4] = card
            for field, bad in (("uid", 22), ("pos_id", 3), ("controller", 0), ("cid", 88),
                               ("index", 1), ("face_up", False)):
                with patch.object(card, field, bad):
                    hand.field_targets(snap, {91: card})
                    self.assertEqual(card.commands, [])
            hand.room.DuelComGetCommandMask.return_value = 0
            hand.field_targets(snap, {91: card})
            self.assertEqual(card.commands, [])
            hand.room.DuelComGetCommandMask.return_value = 1 << 12
            for _ in range(2):
                hand.field_targets(snap, {91: card})
            self.assertEqual(card.commands, ["Decide"])
            option = PromptOption(1, "target", "test", cid=33, uid=91, pos_id=4, slot_index=0, meta=dict(is_mine=False))
            prompt = SimpleNamespace(kind="SELECT_TARGET", options=[None, option], act_type=8, signature="original")
            prompt.options[0] = PromptOption(0, "target", "other", uid=32)
            move = hand.move(prompt, ["WaitInput", 8, 49, 2], [row])
            self.assertEqual(move, dict(index=1, field_target=[1-me, 4, 91, 33]))
            hand.a = Mock()
            hand.execute(prompt, move)
            check = hand.a.execute.call_args.kwargs["sequence_check"]
            snap.prompt = prompt
            self.assertEqual(check(snap), "")
            for field, bad in (("cid", 23), ("pos_id", 3), ("slot_index", 1), ("meta", dict(is_mine=True))):
                with patch.object(option, field, bad):
                    self.assertTrue(check(snap))
                    self.assertIsNone(hand.move(prompt, ["WaitInput", 8, 49, 2], [row]))
            with patch.object(prompt, "act_type", 9):
                self.assertTrue(check(snap))
                self.assertIsNone(hand.move(prompt, ["WaitInput", 8, 49, 2], [row]))
            with patch.object(card, "controller", 0):
                self.assertTrue(check(snap))
            option.uid = 92
            self.assertIsNone(hand.move(prompt, ["WaitInput", 8, 49, 2], [row]))

    def test_direct_wait_and_opening_timing_use_the_same_seat_guard(self):
        hand = Clicks.__new__(Clicks)
        hand.mode, hand.counts = ROOM, {"clicked": 0}
        hand.room, hand.reader, hand.net = SimpleNamespace(me=0), SimpleNamespace(_pid=19), Mock()
        hand.say, hand.tend, hand.advanced = Mock(), Mock(), Mock(return_value=False)
        hand.prompt = lambda: None
        with patch("duelframe.live.direct.Link") as link:
            direct = Direct(hand)
            link.return_value.read.return_value = None
            ready = iter((None, "answer"))
            self.assertEqual(direct.hold(lambda: next(ready), 10), "answer")
            hand.tend.assert_not_called()
            link.return_value.read.return_value = dict(mode="room", me=1)
            with self.assertRaises(OutOfSync):
                direct.hold(lambda: None, 10)
            with self.assertRaises(OutOfSync):
                direct.automatic()
            hand.tend.assert_not_called()
            link.return_value.read.side_effect = lambda key: dict(mode="room", me=0) if key == "ready" else None
            ready = iter((None, "answer"))
            self.assertEqual(direct.hold(lambda: next(ready), 10), "answer")
            hand.tend.assert_called_once_with()

    def test_overlay_blocks_a_held_button_even_when_the_game_is_active(self):
        win = Mock()
        win.require_foreground.side_effect = Suspended("covered")
        focus = Mock()
        focus.cursor.side_effect = [(1, 1), (41, 23)]
        driver = CheckedInput(win, Mock(), focus)
        driver.delivery = Mock()
        driver.move_to(41, 23)
        with self.assertRaises(Suspended):
            driver.left_click()
        win.require_foreground.assert_called_once_with(pointer=True)
        driver.delivery.assert_not_called()
        win.left_click.assert_not_called()

    def test_local_reader_uses_the_same_card_ids_and_locales(self):
        reader = MasterDuelReader()
        self.addCleanup(reader.close)
        self.addCleanup(reader.db.close)
        self.assertEqual({k: v["p"] for k, v in reader.db._cid_map.items()}, Cards.load().md)
        self.assertEqual(reader.helper_exe, Path(il2cpp.__file__).resolve().parents[2] / "DuelFrame.Reader.exe")
        for language in ("zh", "en"):
            with patch.dict("os.environ", DUELFRAME_LANG=language):
                self.assertEqual(i18n.pick_language(), language)
                self.assertEqual(i18n.check_catalog(language), ([], [], []))
        manager = DeckManager(reader, Mock())
        for action in ("delete_deck", "craft_card", "dismantle_card", "buy"):
            with self.assertRaises(ValueError):
                manager.edit_action(action, confirm=True)

    def test_reader_refuses_mismatched_process_and_reordered_response(self):
        for pid in (5, 6):
            hello = dict(ready=True, protocol=1, pid=pid)
            lines = json.dumps(hello) + "\n" + json.dumps(dict(id=9, ok=True, result=[])) + "\n"
            child = Mock(stdout=io.StringIO(lines), stdin=io.StringIO(), stderr=io.StringIO())
            child.poll.return_value = None
            with patch.object(il2cpp.subprocess, "Popen", return_value=child), self.assertRaises(RuntimeError):
                il2cpp.MemoryTransport(5, __file__).modules()
            self.assertTrue(child.stdin.closed and child.stdout.closed and child.stderr.closed)

    def test_broken_pipe_and_invalid_reader_output_close_all_pipes(self):
        hello = '{"ready":true,"pid":5,"protocol":1}\n'
        for reply in ("", "{bad", '{"ok":true,"id":1}', '{"ok":false,"id":1}', "broken"):
            with self.subTest(reply=reply):
                child = Mock(stdin=io.StringIO(), stderr=io.StringIO(), stdout=io.StringIO(hello + reply))
                child.poll.return_value = None
                if reply == "broken":
                    child.stdin.write = Mock(side_effect=BrokenPipeError)
                with patch.object(il2cpp.subprocess, "Popen", return_value=child):
                    reader = il2cpp.MemoryTransport(5, __file__)
                    with self.assertRaisesRegex(RuntimeError, "protocol failure"):
                        reader.modules()
                    self.assertTrue(reader.closed and child.stdin.closed and child.stdout.closed and child.stderr.closed)

    def test_game_text_input_requires_focus_for_each_key(self):
        win = Mock()
        win.is_foreground.return_value = False
        with patch.object(screen, "_key") as send, patch.object(screen.time, "sleep"):
            with self.assertRaises(Suspended):
                screen.replace_text(win, 7, "Deck", entered=0, submitted=0)
            send.assert_not_called()
            win.is_foreground.return_value = True
            win.require_foreground.side_effect = [None, Suspended()]
            with self.assertRaises(Suspended):
                screen.replace_text(win, 7, "Deck", entered=0, submitted=0)
            self.assertEqual(send.call_count, 2)
            send.assert_called_with(win, 0x11, up=True)
            send.reset_mock()
            win.require_foreground.side_effect = [None, None, None, None, Suspended()]
            with self.assertRaises(Suspended):
                screen.replace_text(win, 7, "Deck", entered=0, submitted=0)
            send.assert_called_with(win, ord("D"), up=True, unicode=True)
            with self.assertRaises(ValueError):
                screen.replace_text(win, 7, "Deck\n", entered=0, submitted=0)


class DrawOperation(unittest.TestCase):
    def setUp(self):
        self.op = il2cpp.OwnedRef(None, 20, 0)
        selector, items, self.button = [il2cpp.OwnedRef(None, i, 0) for i in (21, 22, 23)]
        self.state = dict(finished=False, step=4, phase=1, isScreenOperated=False, screenSelector=selector)
        self.op.try_get = self.state.get
        selector.try_get = dict(items=items).get
        items.as_list = lambda n: [self.button]
        self.worker = dict(drawOperation=self.op)
        worker = SimpleNamespace(try_get=self.worker.get)
        self.actions = actuator.MasterDuelActuator(Mock())
        self.actions._get_live_roots = lambda: (None, worker, None, None)
        self.actions._get_pointed_addr = lambda: self.button.a
        self.actions.win = Mock()
        self.actions.win.is_foreground.return_value = True
        self.actions.win.ensure_foreground.return_value = True
        self.actions.win.get_client_geometry.return_value = (0, 0, 800, 600)
        self.steps = []

    def draw(self):
        return self.actions._exec_draw(7, self.steps)[0]

    def test_draw_and_move_to_hand_are_distinct_observed_inputs(self):
        for stage in (1, 6):
            self.state["phase"] = stage
            self.assertEqual(self.actions._draw_wait_phase(), stage)
            self.assertTrue(self.draw())
            self.assertIsNone(self.actions._draw_wait_phase())
            self.assertFalse(self.draw())
            self.state["isScreenOperated"] = True
            self.assertFalse(self.draw())
            self.state["isScreenOperated"] = False
            self.assertFalse(self.draw())
        self.state["finished"] = True
        self.assertIsNone(self.actions._draw_wait_phase())
        self.assertEqual(len(self.steps), 2)
        self.assertEqual(self.actions.win.left_click.call_count, 2)
        self.assertIn("DrawFullScreen:1", self.steps[0])
        self.assertIn("DrawFullScreen:6", self.steps[1])
        self.state.update(finished=False, phase=1)
        self.assertTrue(self.draw())

    def test_no_input_during_animation_or_if_the_screen_changed(self):
        for key, value in (("phase", 2), ("finished", True), ("step", 1),
                           ("isScreenOperated", True), ("screenSelector", None)):
            with patch.dict(self.state, {key: value}):
                self.assertFalse(self.draw())
        self.actions._get_pointed_addr = lambda: 0
        self.assertFalse(self.draw())
        self.actions._get_pointed_addr = lambda: self.state.update(phase=6) or self.button.a
        self.assertFalse(self.draw())
        self.actions.win.left_click.assert_not_called()

    def test_lost_focus_or_window_movement_cancels_the_click(self):
        win = self.actions.win
        win.ensure_foreground.return_value = False
        self.assertFalse(self.draw())
        win.get_client_geometry.assert_not_called()
        win.move_to.assert_not_called()
        win.ensure_foreground.return_value = True
        win.is_foreground.side_effect = [True, False]
        self.assertFalse(self.draw())
        win.is_foreground.side_effect = None
        win.get_client_geometry.side_effect = [(0, 0, 800, 600), (100, 20, 800, 600)]
        self.assertFalse(self.draw())
        win.left_click.assert_not_called()

    def test_incomplete_snapshot_does_not_reset_a_sent_draw(self):
        self.assertTrue(self.draw())
        for state, name in ((self.state, "finished"), (self.worker, "drawOperation")):
            previous = state.pop(name)
            self.assertIsNone(self.actions._draw_wait_phase())
            state[name] = previous
            self.assertFalse(self.draw())
        self.actions.win.left_click.assert_called_once_with()

    def test_unavailable_pointer_or_rejected_click_is_not_a_receipt(self):
        self.actions.win.input_available.return_value = False
        self.assertFalse(self.draw())
        self.actions.win.left_click.assert_not_called()
        self.actions.win.input_available.return_value = True
        self.actions.win.left_click.side_effect = OSError("rejected")
        with self.assertRaises(OSError):
            self.draw()
        self.assertIsNone(self.actions._sent_draw)
        self.assertFalse(self.steps)
        self.assertEqual(self.actions._draw_wait_phase(), 1)
