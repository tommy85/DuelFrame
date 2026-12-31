"""Offline rematch tests. No UI, network service or game is required."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Object
import unittest
from unittest.mock import Mock, patch

from duelframe.live import __main__ as app
from duelframe.live.events import RANKED, ROOM, RoomEnded, Snapshot
from duelframe.live.focus import Focus, Suspended
from duelframe.live.clicks import CheckedInput
from duelframe.live.series import Series, next_button, result_button, reward_button, turn_button
from duelframe.live.session import turn_of


def button(group, path, label):
    return Object(group=group, go_path=path, match_label=label, texts=[], btn_ptr=123, btn_ref=object())


def screen(name, *buttons, text=(), ended=False):
    return Object(top_view=name, buttons=buttons, dialog_texts=text, dialog_stack=[], content_stack=[name], connected=True,
                  in_duel=ended, duel_over=ended)


class Rematch(unittest.TestCase):
    def test_background_wait_excludes_elapsed_time_and_does_not_take_focus(self):
        gate = Focus.__new__(Focus)
        gate.hwnd, gate.pause, gate.off = 77, None, 0.0
        gate.windows, gate.stop, gate.report, gate.api = Mock(), Mock(), Mock(), Mock()
        gate.api.IsIconic.return_value = False
        gate.api.GetForegroundWindow.return_value = 22
        client = CheckedInput(gate.windows, gate.stop, gate)
        with patch("duelframe.live.focus.time.monotonic", return_value=10) as now:
            self.assertFalse(gate.active())
            with self.assertRaises(Suspended):
                client.ensure_foreground(77)
            gate.windows.ensure_foreground.assert_not_called()
            now.return_value = 80
            self.assertEqual(gate.now(), 10)
            gate.api.GetForegroundWindow.return_value = 77
            self.assertTrue(gate.active())
            self.assertEqual(gate.now(), 10)
            now.return_value = 82
            self.assertEqual(gate.now(), 12)
            self.assertEqual(gate.report.call_count, 2)

    def test_nudge_is_corrected_before_exactly_one_click(self):
        driver, gate = Mock(), Mock()
        client = CheckedInput(driver, Mock(), gate)
        client.move_to(5, 6)
        gate.cursor.side_effect = [(7, 5), (5, 6)]
        client.left_click()
        driver.left_click.assert_called_once()
        self.assertEqual([row.args for row in driver.move_to.call_args_list], [(5, 6), (5, 6)])

    def test_ydk_preference_matches_agent_ladder(self):
        for text, expected in [
            ("#main\n1\n!side", "first"), ("\ufeff#turn:second\n#main\n1", "second"),
            ("#main\r\n1\r\n# turn: x\r\n#Turn : FIRST\r\n", "first"),
            ("#turn：second", "second"), ("#TURN\t : SECOND\n#turn:first", "second"),
            ("#turn:first\n#turn:second", "first"), ("#name:second\n#turn : second", "second"),
        ]:
            self.assertEqual(turn_of(text), expected)
        for text in ("#turn:", "#turn:2nd", "#turn:invalid\n#turn:second"):
            with self.assertRaisesRegex(ValueError, "#turn"):
                turn_of(text)

    def setUp(self):
        self.entry = button("Room", "EntryButtonGroup/ButtonEntry", "Begin Duel")
        self.duel = button("ColosseumInfo", "ButtonDuel", "DUEL")
        self.ok = button("DuelEndMessage", "ButtonGroupTween/NextButton", "OK")
        self.next = button("DuelResult", "ButtonNext", "Next")
        self.result = screen("DuelClient", self.ok, button("DuelEndMessage", "Name/ProfileCardButton", "OK"), ended=True)
        self.reward = screen("DuelResultViewController", self.next)
        self.room = screen("RoomViewController", self.entry)
        self.ranked = screen("ColosseumInfoViewController", self.duel, text=["Standard"])
        self.confirmed = dict(shadow=dict(through_end=True), changed=0, unforeseen=0)

    def test_mode_and_authorization(self):
        for args in (["--mode", "ranked"], ["--mode", "solo"], ["--mode", "solo", "--continuous"]):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                app.main(["--game", ".", "--deck", "missing.ydk"] + args)
        for mode in (9, 7):
            with self.assertRaises(ValueError):
                Snapshot(mode)

    def test_only_seated_begin_and_standard_ranked(self):
        self.assertIs(next_button(self.room, ROOM), self.entry)
        self.assertIsNone(next_button(self.room, RANKED))
        self.assertIsNone(next_button(self.ranked, ROOM))
        self.assertIs(next_button(self.ranked, RANKED), self.duel)
        for wrong in ("ENTRY", "Standing by", "Cancel"):
            self.entry.match_label = wrong
            self.assertIsNone(next_button(self.room, ROOM))
        self.ranked.dialog_stack = ["Dialog"]
        self.assertIsNone(next_button(self.ranked, RANKED))
        self.ranked.dialog_stack = []
        self.ranked.dialog_texts = ["Duelist Cup"]
        self.assertIsNone(next_button(self.ranked, RANKED))
        with self.assertRaises(ValueError):
            next_button(screen("ColosseumInfoViewController", self.duel, self.duel, text=["标准"]), RANKED)

    def test_result_only(self):
        self.assertIs(result_button(self.result), self.ok)
        self.result.duel_over = False
        self.assertIsNone(result_button(self.result))
        self.assertIsNone(reward_button(self.result))
        self.assertIs(reward_button(self.reward), self.next)
        self.reward.dialog_stack = ["MessageDialog"]
        self.assertIsNone(reward_button(self.reward))
        go_back = button("DuelResultGroup", "MenuButtons/BackButton", "Return to menu")
        save = button("DuelResultGroup", "MenuButtons/SaveButton", "Save Duel")
        self.assertIs(reward_button(screen("DuelResultViewController", save, go_back)), go_back)
        self.assertIsNone(reward_button(screen("DuelResultViewController", save)))
        duel = button("ColosseumInfo", "TemplateDeckButton/ButtonPlay", "DUEL")
        rating = button("ColosseumInfo", "ButtonContent/HighlightButton", "Enter Rating Duels")
        self.assertIs(next_button(screen("ColosseumInfoViewController", rating, duel, text=["Standard"]), RANKED), duel)

    def test_toss(self):
        first = button("Toss", "ButtonFirst", "Going First")
        second = button("Toss", "ButtonSecond", "Going Second")
        toss = screen("PvpMenuMatchingViewController", second, first)
        self.assertIsNone(turn_button(toss, RANKED, True))
        self.assertIs(turn_button(toss, RANKED, True, standard=True), second)
        self.assertIsNone(turn_button(toss, ROOM, False))
        toss.top_view = "PvpMenuMatchingViewController_Room"
        self.assertIs(turn_button(toss, ROOM, False), first)
        toss.dialog_stack = ["Error"]
        self.assertIsNone(turn_button(toss, ROOM, False))

    def test_toss_after_manual_start_does_not_require_auto_rematch(self):
        first = button("Toss", "ButtonFirst", "Going First")
        second = button("Toss", "ButtonSecond", "Going Second")
        for mode, page in ((RANKED, "PvpMenuMatchingViewController"), (ROOM, "PvpMenuMatchingViewController_Room")):
            for order, target in ((False, first), (True, second)):
                for rematch in (False, True):
                    s = Series.__new__(Series)
                    s.mode, s.second, s.started, s.next_poll = mode, order, rematch, 0
                    s.chosen = s.matched = False
                    s.read = Mock(side_effect=[self.ranked if mode == RANKED else self.room,
                                               screen(page, text=["Standard"] if mode == RANKED else []),
                                               screen("DuelStartViewController", first, second),
                                               screen("DuelStartViewController", first, second)])
                    s.click = Mock()
                    s.toss()
                    s.next_poll = 0
                    s.toss()
                    s.click.assert_not_called()
                    s.next_poll = 0
                    s.toss()
                    s.next_poll = 0
                    s.toss()
                    s.click.assert_called_once_with(target, "后攻" if order else "先攻")
                    self.assertEqual(s.started, rematch)

    def test_shared_matching_controller_needs_a_continuous_standard_lobby(self):
        first, second = button("Toss", "ButtonFirst", ""), button("Toss", "ButtonSecond", "")
        match = "PvpMenuMatchingViewController"
        blocked = screen(match)
        blocked.dialog_stack = ["Error"]
        cup = screen("ColosseumInfoViewController", self.duel, text=["Duelist Cup"])
        moved = screen(match, first, second)
        moved.content_stack = ["RoomViewController", match]
        for path in ([], [cup], [self.ranked, cup], [self.ranked, blocked], [self.ranked, moved],
                     [self.ranked, screen("Unknown")], [self.ranked, self.room],
                     [self.ranked, screen(match, first, second, text=["Duelist Cup"])]):
            s = Series.__new__(Series)
            s.mode, s.second, s.started = RANKED, True, False
            s.chosen = s.matched = s.standard = False
            s.click = Mock()
            screens = [*path, screen(match, first, second), screen("DuelStartViewController", first, second)]
            s.read = Mock(side_effect=screens)
            for _ in screens:
                s.next_poll = 0
                s.toss()
            s.click.assert_not_called()

    def test_room_toss_survives_the_empty_lobby_transition_only(self):
        first = button("DuelEntry", "RootCanChoice/ButtonFirst", "Going First")
        second = button("DuelEntry", "RootCanChoice/ButtonSecond", "Going Second")
        for prefer_second in (False, True):
            for interrupted in (False, True):
                s = Series.__new__(Series)
                s.mode, s.second, s.started = ROOM, prefer_second, False
                s.chosen = s.matched = False
                s.click = Mock(return_value=True)
                active = screen("DuelStartViewController", first, second)
                active.content_stack = ["HomeViewController", "ColosseumViewController",
                                        "RoomViewController", "DuelStartViewController"]
                reset = [button("Room", "EntryButtonGroup/ButtonEntry", "Begin Duel")] if interrupted else []
                s.read = Mock(side_effect=[screen("PvpMenuMatchingViewController_Room"),
                                           screen("RoomViewController", *reset), active, active])
                for _ in range(4):
                    s.next_poll = 0
                    s.toss()
                if interrupted:
                    s.click.assert_not_called()
                else:
                    s.click.assert_called_once_with(second if prefer_second else first, "后攻" if prefer_second else "先攻")

    def test_toss_does_not_take_another_modes_or_opponents_choice(self):
        first, second = button("Toss", "ButtonFirst", ""), button("Toss", "ButtonSecond", "")
        s = Series.__new__(Series)
        s.mode, s.second, s.started = RANKED, True, False
        s.chosen = s.matched = False
        s.click = Mock()
        s.read = Mock(side_effect=[
            screen("PvpMenuMatchingViewController_Room", first, second),
            screen("DuelStartViewController", first, second),
            screen("PvpMenuMatchingViewController", first, second, text=["对手正在选择"]),
            screen("PvpMenuMatchingViewController", first, second, first),
        ])
        for _ in range(4):
            s.next_poll = 0
            s.toss()
        s.click.assert_not_called()

    def test_room_toss_after_table_reappears_requires_the_same_room_parent(self):
        first = button("DuelEntry", "RootCanChoice/ButtonFirst", "Going First")
        second = button("DuelEntry", "RootCanChoice/ButtonSecond", "Going Second")
        leave = button("Room", "EntryButtonGroup/ButtonLeave", "Leave")
        deck = button("Room", "ButtonDeck/ButtonDeck", "Deck")
        for parent, lobby, allowed in (("RoomViewController", [self.entry, leave], True),
                                       ("RoomViewController", [self.entry, leave, deck], False),
                                       ("ColosseumInfoViewController", [self.entry, leave], False),
                                       ("HomeViewController", [self.entry, leave], False)):
            s = Series.__new__(Series)
            s.mode, s.second, s.started = ROOM, True, False
            s.chosen = s.matched = False
            s.click = Mock(return_value=True)
            toss = screen("DuelStartViewController", first, second)
            toss.content_stack = ["HomeViewController", parent, toss.top_view]
            steps = [screen("PvpMenuMatchingViewController_Room"), screen("RoomViewController"),
                     screen("RoomViewController", *lobby), screen("Unknown"), toss, toss]
            s.read = Mock(side_effect=steps)
            for _ in steps:
                s.next_poll = 0
                s.toss()
            if allowed:
                s.click.assert_called_once_with(second, "后攻")
            else:
                s.click.assert_not_called()

    @patch("duelframe.live.series.time.sleep")
    def test_user_starts_first_game_and_repeated_results_never_double_click(self, sleep):
        s = Series.__new__(Series)
        s.mode, s.pid, s.check, s.say = RANKED, 8, Mock(), Mock()
        s.driver = Mock()
        s.driver.reader._pid = 8
        s.driver._click_button.return_value = True, ""
        s.started = s.chosen = s.dismissed = False
        s.next_poll = 0
        s.driver.read_ui.side_effect = [self.ranked, self.result, self.result, self.reward, self.reward, self.ranked, self.ranked]
        s.toss()
        s.driver._click_button.assert_not_called()
        with self.assertRaises(RuntimeError):
            s.leave_result(dict(self.confirmed, shadow={}))
        s.driver._click_button.assert_not_called()
        s.leave_result(self.confirmed)
        s.start_next()
        self.assertEqual([call.args[1] for call in s.driver._click_button.call_args_list],
                         [self.ok.btn_ref, self.next.btn_ref, self.duel.btn_ref])
        with self.assertRaises(RuntimeError):
            s.start_next()

    def test_stop_between_matches(self):
        s = Series.__new__(Series)
        s.mode, s.check, s.started, s.driver = ROOM, Mock(side_effect=RoomEnded("stopped")), False, Mock()
        with self.assertRaises(RoomEnded):
            s.start_next()
        s.driver._click_button.assert_not_called()

    def test_score_animation_retires_close_without_dismissing_the_next_button(self):
        s = Series.__new__(Series)
        s.pid, s.check, s.say, s.driver = 11, Mock(), Mock(), Mock()
        s.driver._click_button.return_value = False, "no hover"
        fading = button("DuelResultScoreGroup", "ScoreRewardSelector/CloseButton", "Close")
        back = button("DuelResultGroup", "MenuButtons/BackButton", "Return to menu")
        s.read = Mock(return_value=screen("DuelResultViewController", back))
        self.assertFalse(s.click(fading, "score"))
        self.assertIsNone(s.driver.win.delivery)
        self.assertEqual(s.driver._click_button.call_count, 1)
        with self.assertRaises(RuntimeError):
            s.click(back, "still present")

    def test_two_duels_have_distinct_records_and_one_manual_start(self):
        with TemporaryDirectory() as tmp, patch.object(app, "room") as room, patch.object(app, "Service"), \
                patch.object(app, "load_recipe", return_value=({}, "second")), \
                patch("duelframe.live.diagnose.server"), patch.object(app, "say"):
            seen = []

            def result(args, deck, service, again):
                self.assertTrue(args.second)
                seen.append((args.duel, args.record, again))
                if again:
                    args.stop.touch()

            room.side_effect = result
            app.main(["--deck", "deck.json", "--game", ".", "--mode", "ranked", "--konami-authorized",
                      "--out", tmp, "--continuous"])
            self.assertEqual([x[2] for x in seen], [False, True])
            self.assertNotEqual(seen[0][0], seen[1][0])
            self.assertNotEqual(seen[0][1], seen[1][1])
            self.assertEqual(seen[0][1].parent, Path(tmp))

    def test_no_ydk_or_server_picker_and_each_match_snapshots_the_actual_deck(self):
        with TemporaryDirectory() as tmp, patch.object(app, "room") as room, patch.object(app, "Service") as service, \
                patch.object(app, "active_deck", side_effect=["one", "two"]) as read, \
                patch.object(app, "load_recipe") as files, patch.object(app, "say"):
            seen = []

            def result(args, deck, client, again):
                seen.append((deck, args.second))
                if again:
                    args.stop.touch()

            room.side_effect = result
            app.main(["--game", ".", "--mode", "room", "--turn", "second", "--out", tmp, "--continuous"])
            self.assertEqual(seen, [("one", True), ("two", True)])
            self.assertEqual(service.return_value.prepare.call_count, 2)
            self.assertEqual(read.call_count, 2)
            files.assert_not_called()
