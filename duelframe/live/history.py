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


def _totals(db, where, *args):
    values = db.execute("""SELECT count(*), count(coin),
        coalesce(sum(coin='heads'), 0), coalesce(sum(result='Win'), 0),
        coalesce(sum(result='Lose'), 0), coalesce(sum(result='Draw'), 0)
        FROM results WHERE """ + where, args).fetchone()
    started, known, heads, won, lost, drawn = values
    return dict(started=started, known=known, heads=heads, tails=known-heads,
                won=won, lost=lost, drawn=drawn, games=won+lost+drawn)


def _scope(db, mode):
    return dict(mode=mode, selected=_totals(db, "mode=?", mode),
                overall=_totals(db, "mode IN ('room','ranked')"))


def _scores(db, mode, deck):
    by_toss = {}
    if mode != "solo":
        by_toss = {key: dict(won=0, lost=0, drawn=0, games=0)
                   for key in ("heads", "tails", "unknown")}
        for coin_side, won, lost, drawn in db.execute(
                """SELECT coin, sum(result='Win'), sum(result='Lose'), sum(result='Draw')
                   FROM results WHERE mode=? AND deck=? AND result IS NOT NULL GROUP BY coin""",
                (mode, deck)):
            by_toss[coin_side or "unknown"] = dict(won=won, lost=lost, drawn=drawn, games=won+lost+drawn)
    recent = [r[0] for r in db.execute(
        """SELECT result FROM results WHERE mode=? AND deck=? AND result IS NOT NULL
           ORDER BY started DESC, duel DESC LIMIT 10""", (mode, deck))]
    return dict(deck_key=deck, deck=_totals(db, "mode=? AND deck=?", mode, deck), by_toss=by_toss, recent=recent)


def recent_decks(path, mode):
    """Return up to 20 distinct lists by last start, without the game or a service."""
    if mode not in ("room", "ranked", "solo"):
        raise ValueError("invalid duel mode")
    if not path or not path.is_file():
        return dict(mode=mode, lists=[])
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=0.25)) as db:
        db.execute("BEGIN")
        tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "results" not in tables:
            return dict(mode=mode, lists=[])
        lists = []
        for deck, started in db.execute(
                """SELECT deck, max(started) AS latest FROM results
                   WHERE mode=? GROUP BY deck ORDER BY latest DESC, deck LIMIT 20""", (mode,)):
            label = None
            if "deck_labels" in tables:
                label = db.execute("SELECT label FROM deck_labels WHERE mode=? AND deck=?", (mode, deck)).fetchone()
            lists.append(dict(_scores(db, mode, deck), name=label[0] if label else "",
                              last=time.strftime("%Y-%m-%d", time.localtime(started / 1e9))))
        return dict(_scope(db, mode), lists=lists)


class History:
    """An opening and its result update one row, even if reported twice.

    The optional local label is never sent to the model. No player names,
    account identifiers or card lists are needed for these statistics.
    """

    def __init__(self, path, mode, deck, label=None):
        self.path, self.mode, self.deck = path, mode, deck
        self.label = ' '.join(label.split())[:120] if isinstance(label, str) else ''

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
            if self.label:
                db.execute("""CREATE TABLE IF NOT EXISTS deck_labels (
                    mode TEXT NOT NULL, deck TEXT NOT NULL, label TEXT NOT NULL, PRIMARY KEY(mode,deck))""")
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

            if self.label:
                # A read of an existing list may supply its missing name. It
                # must never count as a start or move a list up the ranking.
                db.execute("""INSERT INTO deck_labels (mode,deck,label)
                    SELECT ?,?,? WHERE EXISTS (SELECT 1 FROM results WHERE mode=? AND deck=?)
                    ON CONFLICT(mode,deck) DO UPDATE SET label=excluded.label""",
                    (self.mode, self.deck, self.label, self.mode, self.deck))
            return dict(event="stats", **_scope(db, self.mode), **_scores(db, self.mode, self.deck),
                        toss=coin, result=result)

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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("solo", "room", "ranked"))
    parser.add_argument("--stop", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--history", type=Path, default=default_path())
    parser.add_argument("--recent", action="store_true", help="read local deck history without the game")
    args = parser.parse_args(argv)
    if args.stop and args.stop.exists():
        return
    if args.recent:
        print(json.dumps(recent_decks(args.history, args.mode), separators=(",", ":")))
        return
    from ..cards import Cards
    from .session import active_deck
    names = []
    deck = active_deck(args.mode, on_name=names.append)
    History(args.history, args.mode, Cards.load().md_key(deck), names[0] if names else None).report()
