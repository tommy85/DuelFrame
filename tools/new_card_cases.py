"""Deterministic local two-seat regression on the 2027-01 MD card pool."""
import argparse
import gzip
import json
from pathlib import Path
from shutil import copyfile

from duelframe import Cards, opening
from duelframe.live.decks import check_deck
from duelframe.live.session import load_recipe
from duelframe.room import record

FIXTURES = Path(__file__).resolve().with_name("fixtures")
FILL = (10069180, 10651797, 11155484, 11593137, 12682213, 13486638, 14972952,
        17751597, 18158393, 19252988, 19688343, 20140382, 21834870, 14315573, 69247929)


def prepare(root, case, cards):
    paths, hands = [], []
    for key in "ab":
        plan = dict(case[key])
        top = list(plan.pop("top"))
        while len(top) < 6:
            top.append(next(c for c in FILL if c not in top))
        deck = top[:]
        for card in FILL:
            deck.extend([card] * min(40-len(deck), 3-deck.count(card)))
        if len(deck) != 40:
            raise ValueError("invalid fixture size")
        path = root / (key + ".ydk")
        path.write_text("#main\n" + "\n".join(map(str, deck)) + "\n#extra\n!side\n", "ascii")
        check_deck(load_recipe(path, cards)[0], cards)
        paths.append(path)
        hands.append(top)
        copyfile(FIXTURES / "participant.py", root / (key + ".py"))
        (root / (key + ".json")).write_text(json.dumps(plan), "utf-8")
    opening.prepare(root / "case", paths, hands, [None, None], None, 330, True)


def evidence(game, name, case, cards):
    events = [[], []]
    with gzip.open(game) as f:
        next(f)  # Recording header, including the facts format version.
        for x in map(json.loads, f):
            if x.get("facts") is not None:
                events[x["seat"]].extend(x["facts"]["log"])
            if x.get("end"):
                for seat, room in enumerate(x["rooms"]):
                    events[seat].extend(room["terminal"]["log"])
    for side, rows in enumerate(events):
        def links(kind, code):
            return [r[3] for r in rows if r[0] == kind and cards.md.get(r[4]) == code]

        chain = links("ChainSet", case["code"])
        expected = case["link"]
        # The continuous effect activates again at each subsequent Standby Phase.
        if "excluded" in case:
            first = next(i for i,r in enumerate(rows) if r[0]=="ChainSet" and cards.md.get(r[4])==case["code"])
            repeats = sum(r[0]=="PhaseChange" and r[2]==1 for r in rows[first:])
            if not repeats:
                raise ValueError("missing standby activation")
        else:
            repeats = 0
        if (chain != ([expected] * (1+repeats) if expected else [])
                or chain != links("ChainEnd", case["code"])):
            raise ValueError(f"{name} seat {side}: wrong activation or resolution {chain}")
        if name in ("highest-attack", "normal-only", "redirect-armor"):
            if not any(r[:3] == ["BattleAttack", 1, 0] for r in rows):
                raise ValueError("attack declaration was not observed")
        if name in ("four-face-up", "five-face-up") and links("ChainSet", 14558127) != [2]:
            raise ValueError("missing hand trigger")
        destruction = [r for r in rows if r[:2] == ["CardMove", 6 << 16] and r[2] & 1]
        if len(destruction) != case["destruction"]:
            raise ValueError(f"{name} seat {side}: wrong number destroyed")
        if "excluded" in case:
            for player, count in enumerate(case["excluded"]):
                moves = [r for r in rows if r[:3] == ["CardMove", 0, 30+player] and r[3] & 63 == 34+player]
                if len(moves) != count or any(r[3] >> 14 or bool(r[4]) != (side == player) for r in moves):
                    raise ValueError(f"{name} seat {side}: incorrect hidden exits or visibility")
    if name == "four-face-up":
        journal, = (game.parent / "a").glob("*.jsonl.gz")
        expected = bytes.fromhex("0f00000101010000000001040001")
        for request, steps in record.parts(record.lines(journal)):
            if request and (request.get("facts") or {}).get("ask")==["WaitInput",8,49,2]:
                messages = [bytes.fromhex(m) for step in steps for m in step.get("news",())]
                if not messages or messages[-1]!=expected or [s["response"] for s in steps if "response" in s]!=["0100"]:
                    raise ValueError("single defending monster did not reach the SDK")
                break
        else:
            raise ValueError("missing attack target selection")


def main():
    cases = json.loads((FIXTURES / "md_202701.json").read_text("utf-8"))
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", action="append", choices=cases)
    for key in ("out", "game", "cards", "wine", "python"):
        cli.add_argument("--"+key, type=Path, required=key in ("out", "game", "cards"))
    args = cli.parse_args()
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (args.out / ".gitignore").write_text("*\n", "ascii")
    cards = Cards.load()
    for name in args.case or cases:
        folder = args.out / name
        folder.mkdir(mode=0o700)
        prepare(folder, cases[name], cards)
        run = argparse.Namespace(**vars(args))
        run.folder, run.out = folder / "case", folder / "result"
        run.agent, run.agent_b = folder / "a.py", folder / "b.py"
        result = opening.run(run)
        evidence(run.out / "game.jsonl.gz", name, cases[name], cards)
        print(name, result["sdk_questions"], result["finish"], flush=True)


if __name__ == "__main__":
    main()
