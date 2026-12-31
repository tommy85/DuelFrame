"""Local results, keyed by mode and the canonical contents of our own deck."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time


def default_path():
    folder = os.environ.get("LOCALAPPDATA")
    return Path(folder) / "DuelFrame" / "results.sqlite3" if folder else None


class History:
    """An opening and its result update one row, even if reported twice.

    The database holds no account identifiers, player or deck names, or
    card lists. The generated duel ID never comes from the other player.
    """

    def __init__(self, path, mode, deck):
        self.path, self.mode, self.deck = path, mode, deck

    def update(self, duel=None, coin=None, result=None):
        if (self.mode not in ("room", "ranked", "solo") or not isinstance(self.deck, str) or not self.deck
                or result not in (None, "Win", "Lose", "Draw") or coin not in (None, "heads", "tails")
                or self.mode == "solo" and coin is not None
                or duel is None and (coin is not None or result is not None)
                or duel is not None and (not isinstance(duel, str) or not duel)):
            raise ValueError("invalid duel statistics")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=0.25)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS results (
                duel TEXT PRIMARY KEY, mode TEXT NOT NULL, deck TEXT NOT NULL,
                started INTEGER NOT NULL, coin TEXT, result TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS by_deck ON results(mode, deck, started DESC)")
            if duel is not None:
                # Keep the first confirmed outcome. A collision or a
                # contradictory observation is reported, never overwritten.
                changed = db.execute("""INSERT INTO results VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(duel) DO UPDATE SET
                      coin = coalesce(results.coin, excluded.coin),
                      result = coalesce(results.result, excluded.result)
                    WHERE results.mode = excluded.mode AND results.deck = excluded.deck
                      AND (results.coin IS NULL OR excluded.coin IS NULL OR results.coin = excluded.coin)
                      AND (results.result IS NULL OR excluded.result IS NULL OR results.result = excluded.result)""",
                    (duel, self.mode, self.deck, time.time_ns(), coin, result))
                if changed.rowcount != 1:
                    raise ValueError("conflicting result for an existing duel")
            else:
                # Use one snapshot for totals, recent results and toss groups.
                db.execute("BEGIN")

            def totals(where, *args):
                values = db.execute("""SELECT count(*), count(coin),
                    coalesce(sum(coin='heads'), 0), coalesce(sum(result='Win'), 0),
                    coalesce(sum(result='Lose'), 0), coalesce(sum(result='Draw'), 0)
                    FROM results WHERE """ + where, args).fetchone()
                started, known, heads, won, lost, drawn = values
                return dict(started=started, known=known, heads=heads, tails=known-heads,
                            won=won, lost=lost, drawn=drawn, games=won+lost+drawn)

            by_toss = {}
            if self.mode != "solo":
                by_toss = {key: dict(won=0, lost=0, drawn=0, games=0)
                           for key in ("heads", "tails", "unknown")}
                for coin_side, won, lost, drawn in db.execute(
                        """SELECT coin, sum(result='Win'), sum(result='Lose'), sum(result='Draw')
                           FROM results WHERE mode=? AND deck=? AND result IS NOT NULL GROUP BY coin""",
                        (self.mode, self.deck)):
                    by_toss[coin_side or "unknown"] = dict(won=won, lost=lost, drawn=drawn, games=won+lost+drawn)
            recent = [r[0] for r in db.execute(
                """SELECT result FROM results WHERE mode=? AND deck=? AND result IS NOT NULL
                   ORDER BY started DESC, duel DESC LIMIT 10""", (self.mode, self.deck))]
            return dict(event="stats", mode=self.mode, overall=totals("mode IN ('room','ranked')"),
                        selected=totals("mode=?", self.mode), deck=totals("mode=? AND deck=?", self.mode, self.deck),
                        by_toss=by_toss, recent=recent, toss=coin, result=result)

    def report(self, *args, **kwargs):
        if self.path is None:
            return
        try:
            stats = self.update(*args, **kwargs)
        except (OSError, sqlite3.Error, ValueError) as error:
            # A local storage problem cannot interrupt a duel.
            stats = dict(event="stats_error", code=type(error).__name__)
        print(json.dumps(stats, separators=(",", ":")), flush=True)


def main(argv=None):
    """Refresh the dashboard from the game, without contacting the inference server."""
    from ..cards import Cards
    from .session import active_deck
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("solo", "room", "ranked"))
    parser.add_argument("--stop", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--history", type=Path, default=default_path())
    args = parser.parse_args(argv)
    if not args.stop or not args.stop.exists():
        deck = active_deck(args.mode)
        History(args.history, args.mode, Cards.load().md_key(deck)).report()
