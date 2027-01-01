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
        extra = plan.pop("extra", [])
        while len(top) < 6:
            top.append(next(c for c in FILL if c not in top))
        deck = top[:]
        for card in FILL:
            deck.extend([card] * min(40-len(deck), 3-deck.count(card)))
        if len(deck) != 40:
            raise ValueError("invalid fixture size")
        path = root / (key + ".ydk")
        path.write_text("#main\n" + "\n".join(map(str, deck)) + "\n#extra\n"
                        + "".join(f"{card}\n" for card in extra) + "!side\n", "ascii")
        check_deck(load_recipe(path, cards)[0], cards)
        paths.append(path)
        hands.append(top)
        copyfile(FIXTURES / "participant.py", root / (key + ".py"))
        (root / (key + ".json")).write_text(json.dumps(plan), "utf-8")
    opening.prepare(root / "case", paths, hands, [None, None], None, 330, True)


def target_and_tribute(game, cards):
    """Check both output rows and the visible consequences of their selection."""
    by_seat = [[], []]
    with gzip.open(game) as source:
        for item in map(json.loads, source):
            if isinstance(item.get("facts"), dict) and item["facts"].get("ask"):
                by_seat[item["seat"]].append(item)
    a, b = by_seat
    targets = [r for r in a if r["facts"]["ask"] == ["WaitInput", 9, 59, 0]]
    if len(targets) != 1:
        raise ValueError("missing unique equip request")
    target = targets[0]
    choices = target["frame"]["choices"]
    if ([(c["api"], c["args"], cards.md.get(c["card_id"])) for c in choices] != [
            ("target", [0, 0, 0, 12], 89631139), ("target", [0, 3, 0, 12], 89631139)]
            or target["row"] != 1):
        raise ValueError("expected the second copy in monster zone four")
    if not any([[0, 7, 0], [0, 3, 0]] in r["facts"].get("equips", [])
               for r in a if r["seq"] > target["seq"]):
        raise ValueError("equipment did not attach to the selected instance")
    dialogs = [(i, (r["facts"].get("asking") or {}).get("mix"), r["frame"]["choices"][r["row"]]["args"])
               for i, r in enumerate(b) if r["facts"]["ask"][:3] == ["RunDialog", 3, 1]]
    if (len(dialogs) != 2 or dialogs[1][0] != dialogs[0][0] + 1
            or not dialogs[0][1] or dialogs[0][1][0] != [1, 501] or dialogs[0][2] != [0]
            or dialogs[1][1:] != ([[1, 336], [8, 2]], [1])):
        raise ValueError("expected consecutive single-tribute No and two-tribute Yes")
    if not any(event[0] == "RunSummon" and cards.md.get(event[4]) == 82159583
               for r in b[dialogs[1][0]+1:] for event in r["facts"]["log"]):
        raise ValueError("missing tribute summon")
    # The SDK chooses the summon method once. The next binary dialog
    # confirms that cost in MD and must not create a second SDK decision.
    for seat, expected in (("a", [(target, ["0101"])]),
                           ("b", [(b[dialogs[0][0]], ["00000000"]), (b[dialogs[1][0]], [])])):
        journal, = (game.parent / seat).glob("*.jsonl.gz")
        replies = [(request["seq"], [step["response"] for step in steps if "response" in step])
                   for request, steps in record.parts(record.lines(journal))
                   if request and any(request["seq"] == q["seq"] for q, _ in expected)]
        if replies != [(q["seq"], responses) for q, responses in expected]:
            raise ValueError(f"unexpected SDK answers for seat {seat}")


def fusion_evidence(game, case, cards):
    from duelframe.md.seat import lookup
    from duelframe.room import wire
    spec = case["fusion"]
    n = len(spec["moves"])
    data = lookup()[0]
    # Only the historical r3 fixture predates the shared operation.
    # Missing output in a newly generated table must fail the test.
    if data["source"]["scripts"] == "08d48c68492f94530dabca6f1ff1e971fa1d5ef15db1eb8e183b8de151fc05a8":
        return
    if data["system"].get(str(case["code"]),{}).get(str(spec["source"])) != 1169:
        raise ValueError("missing shared fusion description")
    for side, folder in enumerate("ab"):
        journal, = (game.parent / folder).glob("*.jsonl.gz")
        messages = [bytes.fromhex(m) for _, steps in record.parts(record.lines(journal))
                    for step in steps for m in step.get("news", ())]
        start = next(i for i,m in enumerate(messages)
                     if m[0] == wire.CHAINING and int.from_bytes(m[1:5],"little") == case["code"])
        stop = next(i for i,m in enumerate(messages[start:],start) if m[0] == wire.CHAIN_SOLVED)
        batch = messages[start:stop]
        if int.from_bytes(batch[0][-5:-1],"little") != 1169:
            raise ValueError("wrong fusion activation description")
        if not side:
            questions = [m for m in batch if m[0] in (wire.SELECT_CARD,wire.SELECT_UNSELECT_CARD)]
            if (len(questions) != n+1 or questions[0][0] != wire.SELECT_CARD
                    or any(m[:7] != bytes([26,0,0,0,n,n,n-i]) or m[7+8*(n-i)] != i
                           for i,m in enumerate(questions[1:]))):
                raise ValueError("wrong native fusion questions or selected subset")
        moves = [m for m in batch if m[0] == wire.MOVE and m[10] == wire.GRAVE]
        visible = [m for m in batch if m[0] == wire.BECOME_TARGET]
        reveals = [m for m in batch if m[0] == wire.CONFIRM_CARDS]
        counts = [] if not side and spec.get("deck") else [spec["shown"]]
        if ([int.from_bytes(m[1:5],"little") for m in moves] != spec["moves"]
                or [m[3] for m in reveals] != counts or len(visible) != spec["visible"]
                or any(batch.index(m) >= batch.index(moves[0]) for m in reveals+visible)
                or not any(m[0] == wire.SPSUMMONING and int.from_bytes(m[1:5],"little") == spec["summon"]
                           for m in batch)):
            raise ValueError(f"incorrect material order or disclosure for seat {side}")


def evidence(game, name, case, cards):
    if name == "target-and-tribute":
        return target_and_tribute(game, cards)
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
            if "target_history" in case:
                selected = [[r[1] & 1, cards.md.get(r[4])] for i, r in enumerate(rows[:first])
                            if r[0] == "ChainSet" and i and rows[i-1][0] == "CardLockon" and rows[i-1][3] == 0]
                if selected != case["target_history"]:
                    raise ValueError(f"{name} seat {side}: wrong target selection history")
            repeats = sum(r[0]=="PhaseChange" and r[2]==1 for r in rows[first:])
            if not repeats:
                raise ValueError("missing standby activation")
        else:
            repeats = 0
        if (chain != ([expected] * (1+repeats) if expected else [])
                or chain != links("ChainEnd", case["code"])):
            raise ValueError(f"{name} seat {side}: wrong activation or resolution {chain}")
        if name in ("highest-attack", "normal-only", "redirect-armor", "redirect-with-target"):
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
    if "fusion" in case:
        fusion_evidence(game, case, cards)
    if "native_banish" in case:
        from duelframe.room import wire
        from duelframe.room.scripts import scripts
        # Compare native MOVE packets for both seats, without giving either
        # participant access to the reference deal or the other player's cards.
        for side, folder in enumerate("ab"):
            journal, = (game.parent / folder).glob("*.jsonl.gz")
            messages = [bytes.fromhex(m) for _, steps in record.parts(record.lines(journal))
                        for step in steps for m in step.get("news", ())]
            for owner, expected in enumerate(case["native_banish"]):
                exits = [m for m in messages if m[0] == wire.MOVE and m[5:7] == bytes([owner,wire.DECK])
                         and m[9:11] == bytes([owner,wire.REMOVED])]
                codes = [int.from_bytes(m[1:5], "little") for m in exits]
                if ([m[11] for m in exits] != list(range(len(expected)))
                        or any(m[12] != wire.CLOSED for m in exits)
                        or side != owner and any(codes)):
                    raise ValueError(f"{name} seat {side}: inconsistent banished backs")
                if side == owner and scripts().get("deck_order") and codes != expected:
                    raise ValueError(f"{name} seat {side}: deck exits do not follow native order")
    if name in ("redirect-armor", "redirect-with-target"):
        from duelframe.room import wire
        from duelframe.room.scripts import scripts
        with gzip.open(game) as f:
            next(f)
            widths = [len(r["frame"]["choices"]) for r in map(json.loads,f)
                      if r.get("seat") == 0 and (r.get("facts") or {}).get("ask", [])[:2] == ["RunDialog", 6]]
        if widths != [1 + int(name == "redirect-with-target")]:
            raise ValueError("battle response menu did not match the fixture")
        if str(case["code"]) in scripts().get("other_target", {}):
            journal, = (game.parent / "b").glob("*.jsonl.gz")
            messages = [bytes.fromhex(m) for _, steps in record.parts(record.lines(journal))
                        for step in steps for m in step.get("news", ())]
            hint = wire.say(wire.HINT, "2BI", wire.CHOSEN, 0, case["code"] * 16)
            if messages.count(hint) != widths[0]-1:
                raise ValueError("only a real battle option may be announced")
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
