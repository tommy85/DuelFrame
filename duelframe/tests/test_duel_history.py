import io
import sqlite3
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.cards import Cards
from duelframe.live.events import ROOM
from duelframe.live.history import History
from duelframe.live.series import Series
from duelframe.windows.ui_tree import collect_go_texts


class DuelStats(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "scores" / "results.sqlite3"
        self.s = History(self.path, "room", "one")

    def test_started_then_confirmed_counts_once_and_survives_restart(self):
        self.s.update("a", "heads")
        self.s.update("a", "heads", "Win")
        self.s.update("a", "heads", "Win")
        self.s.update("b", "tails", "Lose")
        self.s.update("c", None, "Draw")
        self.s.update("d", "heads")
        self.s.update("e")
        same = History(self.path, "room", "one").update()
        self.assertEqual(same["deck"], dict(started=5, games=3, won=1, lost=1, drawn=1,
                                              known=3, heads=2, tails=1))
        self.assertEqual(same["recent"], ["Draw", "Lose", "Win"])
        with self.assertRaises(ValueError):
            self.s.update("a", "tails", "Win")
        with self.assertRaises(ValueError):
            self.s.update("a", "heads", "Lose")
        self.assertEqual(self.s.update(), same)

    def test_split_by_mode_and_deck_but_overall_only_includes_online(self):
        self.s.update("room-one", "heads", "Win")
        History(self.path, "room", "two").update("room-two", "tails", "Draw")
        History(self.path, "ranked", "one").update("rank", "heads", "Lose")
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO results VALUES ('old','solo','one',0,NULL,'Win')")
        with self.assertRaises(ValueError):
            History(self.path, "solo", "one").update("room-one", "tails")
        state = self.s.update()
        self.assertEqual([state[k]["games"] for k in ("deck","selected","overall")], [1,2,3])
        self.assertEqual(state["overall"]["heads"], 2)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT result FROM results WHERE duel='old'").fetchone(), ("Win",))

    def test_alternate_printings_and_order_are_one_list(self):
        cards = Cards([[3], [4], [5]], artworks=[(20, 3)])
        key = cards.deck_key([4, 3], [5])
        History(self.path, "room", key).update("game", "tails", "Win")
        for main, extra, games in [([20,4],[5],1), ([3,4,4],[5],0), ([3,4],[],0), ([3,5],[4],0)]:
            self.assertEqual(History(self.path, "room", cards.deck_key(main, extra)).update()["deck"]["games"], games)

    def test_a_storage_error_cannot_abort_the_game(self):
        self.path.parent.mkdir()
        self.path.mkdir()
        with redirect_stdout(io.StringIO()) as output:
            self.s.report("one", "heads", "Win")
        self.assertIn("stats_error", output.getvalue())


class TossObservation(unittest.TestCase):
    def setUp(self):
        self.s = s = Series.__new__(Series)
        s.mode, s.second, s.chosen, s.matched = ROOM, True, False, True
        s.standard, s.room_matched, s.coin, s.coin_conflict = False, True, None, False
        s.say = Mock()
        s.click = Mock(return_value=True)
        self.ui = SimpleNamespace(connected=True, top_view="DuelStartViewController",
                                  dialog_stack=[], dialog_texts=[], buttons=[], in_duel=False, duel_over=False,
                                  content_stack=["RoomViewController", "DuelStartViewController"], toss=None)
        s.read = Mock(return_value=self.ui)

    def tick(self):
        self.s.next_poll = 0
        with patch("duelframe.live.series.active", return_value=True):
            self.s.toss()

    def test_the_chooser_can_go_second_and_still_have_heads(self):
        self.s.matched = False
        self.ui.toss = "heads"
        self.ui.buttons = [SimpleNamespace(match_label="", texts=[], go_path="RootCanChoice/Button"+name)
                           for name in ("First", "Second")]
        self.tick()
        self.tick()
        self.s.click.assert_called_once_with(self.ui.buttons[1], "后攻")
        self.assertEqual(self.s.coin, "heads")
        self.s.say.assert_called_once_with("toss", "heads")

    def test_opponents_choice_is_observed_without_pressing_a_button(self):
        self.tick()
        self.assertIsNone(self.s.coin)
        self.ui.toss = "tails"
        self.tick()
        self.tick()
        self.assertEqual(self.s.coin, "tails")
        self.s.click.assert_not_called()
        self.s.say.assert_called_once_with("toss", "tails")

    def test_menu_from_another_mode_or_conflicting_evidence_stays_unknown(self):
        self.ui.toss = "heads"
        self.ui.content_stack = ["ColosseumInfoViewController", self.ui.top_view]
        self.tick()
        self.assertIsNone(self.s.coin)
        self.ui.content_stack[0] = "RoomViewController"
        self.s.room_matched = True
        self.ui.dialog_texts = ["Your opponent is choosing whether to go first or second"]
        self.tick()
        self.assertIsNone(self.s.coin)
        self.s.click.assert_not_called()

    def test_conflicting_roots_override_still_visible_buttons(self):
        self.ui.toss = "conflict"
        self.ui.buttons = [SimpleNamespace(match_label="", texts=[], go_path="RootCanChoice/Button"+name)
                           for name in ("First", "Second")]
        self.tick()
        self.assertIsNone(self.s.coin)
        self.s.click.assert_not_called()

    def test_selector_scan_visits_both_branches_after_text_quota(self):
        ctx = Mock()
        # Two active root markers below the same transform.
        memory = {0x1020: 0x2000, 0x1030: 1, 0x2008: 0x3000, 0x3048: 0x4000, 0x3058: 2,
                  0x4000: 0x5000, 0x4008: 0x6000, 0x5020: 0x7000, 0x6020: 0x8000}
        ctx.ptr.side_effect = lambda p: memory.get(p, 0)
        labels = {0x7000: "RootCanChoice", 0x8000: "RootCantChoice"}
        flags = set()
        with patch("duelframe.windows.ui_tree.go_is_active", return_value=True), \
                patch("duelframe.windows.ui_tree._valid_ptr", side_effect=bool), \
                patch("duelframe.windows.ui_tree.go_name", side_effect=lambda c, p: labels.get(p, "")):
            values = collect_go_texts(ctx, 0x1000, _out=["x"]*16, _toss=flags)
        self.assertEqual(len(values), 16)
        self.assertEqual(flags, set(labels.values()))

    def test_aborted_attempt_does_not_lend_a_choice_to_the_next_game(self):
        self.ui.toss = "tails"
        self.tick()
        self.assertEqual(self.s.coin, "tails")
        self.s.chosen = True
        self.ui.toss, self.ui.top_view = None, "RoomViewController"
        self.tick()
        self.assertIsNone(self.s.coin)
        self.assertFalse(self.s.chosen)
        self.ui.top_view = "PvpMenuMatchingViewController_Room"
        self.tick()
        self.ui.top_view, self.ui.toss = "DuelStartViewController", "heads"
        self.tick()
        self.assertEqual(self.s.coin, "heads")
