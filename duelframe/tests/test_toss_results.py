"""Toss history is scoped to the active list and settled games."""
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from duelframe.live.history import History


class TossResults(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "results.sqlite3"
        self.history = History(self.path, "room", "deck")

    def test_existing_results_need_no_migration(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE results (
                duel TEXT PRIMARY KEY, mode TEXT NOT NULL, deck TEXT NOT NULL,
                started INTEGER NOT NULL, coin TEXT, result TEXT)""")
            db.executemany("INSERT INTO results VALUES (?, 'room', 'deck', ?, ?, ?)", [
                ("a", 1, "heads", "Win"), ("b", 2, "heads", "Draw"),
                ("c", 3, "tails", "Lose"), ("d", 4, "tails", "Win"),
                ("e", 5, None, "Win"), ("f", 6, "tails", None)])
        History(self.path, "room", "other").update("g", "tails", "Lose")
        solo = History(self.path, "solo", "deck").update("h", result="Win")
        self.assertEqual(solo["by_toss"], {})
        self.assertEqual(solo["deck"]["won"], 1)
        state = json.loads(json.dumps(self.history.update()))
        self.assertEqual(state["by_toss"], {
            "heads": dict(won=1, lost=0, drawn=1, games=2),
            "tails": dict(won=1, lost=1, drawn=0, games=2),
            "unknown": dict(won=1, lost=0, drawn=0, games=1)})
        self.assertEqual(state["deck"]["tails"], 3)
        self.assertEqual(state["deck"]["games"], 5)
        for key in ("won", "lost", "drawn", "games"):
            self.assertEqual(sum(group[key] for group in state["by_toss"].values()), state["deck"][key])

    def test_results_and_choice_can_arrive_in_either_order(self):
        empty = dict(won=0, lost=0, drawn=0, games=0)
        self.assertEqual(self.history.update()["by_toss"], dict(heads=empty, tails=empty, unknown=empty))
        self.history.update("a", result="Win")
        self.history.update("b", "tails")
        self.assertEqual(self.history.update()["by_toss"]["unknown"]["won"], 1)
        self.history.update("a", "heads")
        self.history.update("b", result="Draw")
        for _ in range(2):
            state = self.history.update("a", "heads", "Win")
            self.assertEqual(state["by_toss"]["unknown"], empty)
            self.assertEqual(state["by_toss"]["heads"], dict(won=1, lost=0, drawn=0, games=1))
            self.assertEqual(state["by_toss"]["tails"], dict(won=0, lost=0, drawn=1, games=1))
        with self.assertRaises(ValueError):
            self.history.update("a", "tails", "Win")
        self.assertEqual(self.history.update(), {**state, "toss": None, "result": None})
