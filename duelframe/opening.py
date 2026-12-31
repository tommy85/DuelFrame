"""Private fixed-deal fixtures for the offline engine and a local room server.

No fixture path, server order or opposing deck is part of a seat's requests.
Run from a DuelFrame source checkout. See tools/fixed_openings.md.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import gzip
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from .cards import Cards, check_md_sections
from .live.session import load_recipe
from .room import access
from . import regression

SCHEMA = "duelframe.private-opening/1"
SEATS = ("a", "b")


def fingerprint(spec):
    """Private reference only. Never include this digest in a participant request."""
    data = json.dumps(spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def trace(hasher, request, reply):
    """Bind the reference recording to the exact public conversation for one seat."""
    # Match the JSON transport, including keys that started as integers.
    body = json.loads(json.dumps([request, reply], allow_nan=False))
    hasher.update(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n")


def opening(board):
    """Return only this seat's visible starting hand in its original slots."""
    p = board["my_player"]
    if type(p) is not int or p not in (0, 1) or board["turn"] != 0 or board["counts"][p][13] != 5:
        raise ValueError("expected the initial five-card hand")
    rows = sorted((x["index"], x["card_id"]) for x in board["cards"]
                  if (x["player"], x["locate"]) == (p, 13))
    if ([i for i, _ in rows] != list(range(5)) or any(type(i) is not int for i, _ in rows) or
            any(type(mid) is not int or mid <= 0 for _, mid in rows)):
        raise ValueError("incomplete or ambiguous opening hand")
    return [mid for _, mid in rows]


def recorded(path, seat=None):
    """A single-seat journal or one of the two routed views of an offline game."""
    with gzip.open(path, "rb") as source:
        for line in source:
            item = json.loads(line)
            if seat is None and len([d for d in item.get("decks", ()) if d is not None]) > 1:
                raise ValueError("use --recording for a two-seat game")
            request = item.get("request", item)
            if "frame" not in request:
                continue
            board = request["frame"]["board"]
            if item.get("seat", board["my_player"]) != board["my_player"]:
                raise ValueError("seat and opening board disagree")
            if seat is not None and board["my_player"] != seat:
                continue
            return opening(board)
    raise ValueError("no opening board for this seat")


def base(cards, mid):
    code = cards.md[mid]
    return cards.art.get(code, code)


def order(main, cards, *, codes=(), observed=(), seed, seat):
    """Choose real copies without replacement; shuffle only the unspecified tail."""
    if codes and observed:
        raise ValueError("choose a recorded or an explicit hand")
    required = codes or observed
    if required and not 5 <= len(required) <= len(main):
        raise ValueError("supply five cards followed by any additional draws")
    if any(type(v) is not int or v <= 0 for v in required):
        raise ValueError("expected positive card numbers")
    rest, first = sorted(main), []
    for value in required:
        code = cards.art.get(value, value) if codes else base(cards, value)
        mid = next((x for x in rest if (x == value if observed else cards.md[x] == value)), None)
        if mid is None:
            mid = next((x for x in rest if base(cards, x) == code), None)
        if mid is None:
            raise ValueError(f"seat {seat}: insufficient copies at requested position {len(first)+1}")
        rest.remove(mid)
        # A recorded owner can confirm a specific alternate print. A
        # passcode-only request keeps an existing print of that card.
        first.append(value if observed else mid)
    random.Random(f"{SCHEMA}/{seed}/{seat}").shuffle(rest)
    return first + rest


def server_decks(spec, recipes, seed, first, *, cards=None):
    """Build the engine-only permutation. Never reorder the follower's recipe."""
    if (not isinstance(spec, dict) or spec.get("schema") != SCHEMA or type(seed) is not int or not 0 < seed <= 0x7FFFFFFF
            or type(spec.get("seed")) is not int or spec["seed"] != seed
            or type(first) is not bool or spec.get("first") is not first
            or not isinstance(spec.get("main"), list) or len(spec["main"]) != 2 or len(recipes) != 2
            or not isinstance(spec.get("extra"), list) or len(spec["extra"]) != 2):
        raise ValueError("wrong fixed-deal schema, seed or seats")
    if cards is None:
        cards = Cards.load()
    result = []
    for seat, (deck, main) in enumerate(zip(recipes, spec["main"])):
        if (not isinstance(deck, dict) or set(deck) != {"m", "e", "s"}
                or any(not isinstance(v, dict) or set(v) != {"ids"} for v in deck.values())):
            raise ValueError("expected the canonical participant recipe")
        recipe = deck["m"]["ids"]
        extra = deck["e"]["ids"]
        if (not isinstance(main, list) or not 5 <= len(main) <= 60
                or not isinstance(recipe, list) or recipe != sorted(main)
                or not isinstance(extra, list) or len(extra) > 15 or spec["extra"][seat] != extra
                or any(type(v) is not int or not 0 < v <= 65535
                       for items in (main, recipe, extra, spec["extra"][seat]) for v in items)
                or deck["s"]["ids"] != []):
            raise ValueError(f"incorrect fixed-deal recipe for seat {seat}")
        check_md_sections(cards,deck)
        result.append(dict(m=dict(ids=main.copy()), e=dict(ids=extra.copy()), s=dict(ids=[])))
    return result


def check_deal(engine, decks):
    """Audit the reference engine before its first callback reaches either seat."""
    from .shadow.engine import DECK, HAND
    for p, deck in enumerate(decks):
        main = deck["m"]["ids"]
        for z, want in ((HAND, main[:5]), (DECK, main[5:])):
            if engine("DuelGetCardNum", p, z) != len(want):
                raise ValueError(f"unexpected pile size in test engine for seat {p}")
            for i, mid in enumerate(want):
                uid = engine("DuelGetCardUniqueID", p, z, i)
                if not uid or engine.card(uid) != mid:
                    raise ValueError(f"fixed deal not realized for seat {p}, zone {z}, index {i}")


def prepare(folder, paths, hands, journals, recording, seed, first):
    if not any(hands) and not any(journals) and not recording:
        raise ValueError("supply at least one opening hand or journal")
    if recording and (any(hands) or any(journals)):
        raise ValueError("a two-seat recording already supplies both hands")
    cards = Cards.load()
    decks, ordered = [], []
    for p, key in enumerate(SEATS):
        deck, _ = load_recipe(paths[p], cards)
        check_md_sections(cards, deck)
        if len(deck["m"]["ids"]) < 5:
            raise ValueError("deck cannot deal five cards")
        observed = (recorded(recording, p) if recording else
                    recorded(journals[p]) if journals[p] else [])
        ordered.append(order(deck["m"]["ids"], cards, codes=hands[p], observed=observed,
                             seed=seed, seat=key))
        deck["m"]["ids"] = sorted(ordered[-1])
        decks.append(deck)
    spec = dict(schema=SCHEMA, seed=seed, first=first, main=ordered,
                extra=[d["e"]["ids"] for d in decks])
    server_decks(spec, decks, seed, first, cards=cards)
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    (folder / ".gitignore").write_text("*\n", "ascii")
    for name in ("server","library","ydk"):
        (folder / name).mkdir(mode=0o700)
    for key, deck in zip(SEATS, decks):
        regression.store_json(folder / "library" / (key+".json"), deck)
        (folder / "ydk" / (key+".ydk")).write_text(seat_ydk(cards, deck), "ascii")
    regression.store_json(folder / "server" / "deal.json", spec)
    regression.store_json(folder / "server" / "settings-fragment.json", dict(
        MultiplayerEnabled=True, MultiplayerNoShuffle=True, MultiplayerSeed=seed,
        MultiplayerCoinFlipPlayerIndex=0 if first else 1))
    return spec

def seat_ydk(cards, deck):
    out = []
    for label, section in (("#main", "m"), ("#extra", "e")):
        out.append(label)
        out.extend(map(str, sorted(cards.md[i] for i in deck[section]["ids"])))
    return "\n".join(out + ["!side", ""])


def read_case(folder):
    spec = json.loads((folder / "server" / "deal.json").read_bytes())
    decks = [json.loads((folder / "library" / (key+".json")).read_bytes()) for key in SEATS]
    cards = Cards.load()
    server_decks(spec, decks, spec["seed"], spec["first"], cards=cards)
    for key, deck in zip(SEATS, decks):
        if (folder / "ydk" / (key+".ydk")).read_text("ascii") != seat_ydk(cards, deck):
            raise ValueError("wrong participant deck or order")
    return spec


@contextmanager
def participant(url, path, agent, log, database):
    """One SDK process, one local room, one canonical recipe."""
    with tempfile.TemporaryDirectory() as tmp, log.open("xb") as stream:
        marker = Path(tmp)/"local.txt"
        marker.write_text("local", "ascii")
        deck = Path(tmp)/"own.ydk"
        deck.write_bytes(path.read_bytes())
        work = Path(tmp) / "participant"
        work.mkdir()
        shutil.copyfile(database, work / "cards.cdb")
        cmd = [sys.executable, "-B", "-u", "-m", "ladder_sdk", "play", "--server", url,
               "--ladder", "md", "--agent", str(agent.resolve()), "--name", "opening",
               "--version", "1", "--key-file", str(marker), "--parallel", "1", "--deck", str(deck)]
        with subprocess.Popen(cmd, cwd=work, stdout=stream, stderr=subprocess.STDOUT,
                              env=access.child_environment(LADDER_CACHE=tmp, PYTHONDONTWRITEBYTECODE="1")) as child:
            try:
                port = urlsplit(url).port
                until = time.monotonic() + 120
                while True:
                    if child.poll() is not None or time.monotonic() >= until:
                        raise RuntimeError(f"local SDK seat did not register, see {log}")
                    conn = HTTPConnection("127.0.0.1", port, timeout=10)
                    try:
                        conn.request("GET", "/v1/ready", headers=access.headers(access.DEFAULT_KEY))
                        if json.loads(conn.getresponse().read()).get("ready"):
                            break
                    finally:
                        conn.close()
                    time.sleep(0.1)
                yield port
            finally:
                if child.poll() is None:
                    child.terminate()


def run(args):
    folder, out = args.folder.resolve(), args.out.resolve()
    spec = read_case(folder)
    if not regression.DRIVER.is_file():
        raise ValueError("run from a source checkout containing the offline driver")
    if args.agent and (not args.cards or not args.cards.is_file()
                       or not args.agent.is_file() or args.agent_b and not args.agent_b.is_file()):
        raise ValueError("expected an SDK agent and local cards database")
    if not args.agent and (args.agent_b or args.cards):
        raise ValueError("--agent-b and --cards require --agent")
    game = out / "game.jsonl.gz"
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    (out / ".gitignore").write_text("*\n", "ascii")
    seed = spec["seed"]

    def drive(ports):
        def win(path):
            return regression.local_path(path, args.wine)
        cmd = regression.command(args) + [
            win(regression.DRIVER), win(args.game),
            *(win(folder / "library" / (key+".json")) for key in SEATS),
            str(seed), str(seed + regression.CHOICE_OFFSET), str(spec["first"]), win(game),
            ",".join(map(str, ports)) if ports else "-", "room", win(folder / "server" / "deal.json")]
        with (out / "engine.log").open("xb") as log:
            child = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=access.child_environment())
        if child.returncode:
            raise RuntimeError(f"offline duel failed, see {out / 'engine.log'}")

    if args.agent:
        from .room.server import serve
        cards = Cards.load()
        agents = [args.agent, args.agent_b or args.agent]

        def host(ports):
            if len(ports) == 2:
                return drive(ports)
            key = SEATS[len(ports)]
            logs = out / key
            logs.mkdir()
            def start(url):
                with participant(url, folder/"ydk"/(key+".ydk"), agents[len(ports)],
                                 out/(key+".log"), args.cards) as port:
                    host([*ports, port])
            serve(cards, database=args.cards, address="127.0.0.1", port=0, room=0,
                  log=lambda _: None, folder=logs, most=0, run=start, game_decks=False)

        host([])
    else:
        drive([])

    result = verify(game, spec)
    if args.agent:
        from .room.record import check
        checks = []
        for p, key in enumerate(SEATS):
            path, = (out / key).glob("*.jsonl.gz")
            verify_journal(path, spec, result, p)
            stats, issues = check(path, cards)
            if (issues or not stats["sdk_through_end"]
                    or any(stats[k] for k in ("failed","refused","amended","otherwise","broken"))):
                raise ValueError(f"SDK replay failed for seat {key}")
            checks.append(stats["questions"])
        result["sdk_questions"] = checks
    regression.store_json(out / "result.json", result)
    return result


def verify_journal(path, spec, result, seat):
    digest = hashlib.sha256()
    pending, count, outcome = None, 0, None
    with gzip.open(path, "rb") as stream:
        head = json.loads(next(stream))
        if head["duel"] != regression.duet(spec["seed"], seat) or head.get("terminal_version") != 1:
            raise ValueError("SDK journal for a different seat or protocol")
        for row in map(json.loads, stream):
            if outcome is not None:
                raise ValueError("SDK data after outcome")
            if "request" in row:
                if pending is not None:
                    raise ValueError("missing SDK row")
                pending = row["request"]
                board = pending["frame"]["board"]
                if board["my_player"] != seat or (not count and opening(board) != spec["main"][seat][:5]):
                    raise ValueError("wrong SDK opening or seat")
                count += 1
            if "row" in row or "over" in row:
                if pending is None:
                    raise ValueError("unexpected SDK row")
                trace(digest, pending, row.get("row"))
                pending = None
            if "over" in row:
                if row["over"] not in ("Win", "Lose", "Draw"):
                    raise ValueError("no verified SDK outcome")
                outcome = row["over"]
    expected = "Draw" if result["result"] == 3 else "Win" if result["result"] == seat+1 else "Lose"
    if not count or pending is not None or outcome != expected or digest.hexdigest() != result["exchanges"][seat]:
        raise ValueError("SDK journal does not match the reference conversation or outcome")


def verify(path, spec):
    with gzip.open(path, "rb") as stream:
        head = json.loads(next(stream))
        end = None
        for line in stream:
            end = line
    digest = fingerprint(spec)
    if head.get("fixed") != digest or head.get("first") is not spec["first"]:
        raise ValueError("expected the same private deal and seating")
    for p in range(2):
        if recorded(path, p) != spec["main"][p][:5]:
            raise ValueError(f"unexpected opening on seat {p}")
    # result_of checks fixed seeds, seat continuity, public events, all
    # predictions and both terminal receipts. It normally assumes A first.
    result = regression.result_of(path, dict(seed=spec["seed"], decks=list(SEATS)),
                                  generated=True, first=spec["first"], fixed=digest)
    if head.get("served"):
        result["exchanges"] = json.loads(end)["exchanges"]
    return dict(result, fixed=digest, first=SEATS[0 if spec["first"] else 1],
                opening_verified=True, through_end=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    create = commands.add_parser("prepare")
    create.add_argument("folder", type=Path)
    for key in SEATS:
        create.add_argument("--deck-"+key, type=Path, required=True)
        group = create.add_mutually_exclusive_group()
        group.add_argument("--hand-"+key, nargs="+", type=int, default=[], metavar="PASSCODE")
        group.add_argument("--journal-"+key, type=Path)
    create.add_argument("--recording", type=Path, help="two-seat offline reference game")
    create.add_argument("--seed", type=int, default=1)
    create.add_argument("--first", choices=SEATS, default="a")
    replay = commands.add_parser("run")
    replay.add_argument("folder", type=Path)
    replay.add_argument("--out", required=True, type=Path)
    replay.add_argument("--game", required=True, type=Path)
    replay.add_argument("--wine", type=Path)
    replay.add_argument("--python", type=Path)
    group = replay.add_mutually_exclusive_group(required=True)
    group.add_argument("--random", action="store_true")
    group.add_argument("--agent", type=Path)
    replay.add_argument("--agent-b", type=Path)
    replay.add_argument("--cards", type=Path)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        prepare(args.folder, (args.deck_a,args.deck_b), (args.hand_a,args.hand_b),
                (args.journal_a,args.journal_b), args.recording, args.seed, args.first == "a")
        print("Prepared a private fixture. Keep server/ separate from both participants.")
    else:
        print(json.dumps(run(args), sort_keys=True))


if __name__ == "__main__":
    main()
