"""The follower as a process of its own, and the check of it on recorded duels:

    python -m duelframe.shadow <game dir>
    python -m duelframe.shadow <game dir> <library dir> <recording> <out.json> [--trace <seat> <first request> <last>]

The first takes JSON lines with operations start, question, summon, answer, trigger and finish.
Answers with ack=true receive immediate confirmation. The second follows a recording as a duel would be: each answer is told after its question, and what is known only
once a choice has begun is compared with what the recording has of it. --trace writes down each step for some requests of a seat.
"""

import gzip
import json
import lzma
import os
import sys
import time
import traceback
from pathlib import Path

from . import AHEAD, Follower, alike
from . import engine as d
from .placement import preview


def serve(root):
    follower, pending, late, plan = None, None, None, None
    step, command = 0, None
    out = os.fdopen(os.dup(1), "w", encoding="utf8", buffering=1)
    os.dup2(2, 1)  # what the engine may print goes to the errors
    for line in sys.stdin:
        seq = None
        try:
            said = json.loads(line)
            op = said.pop("op")
            if op == "start":
                if follower is not None:
                    raise ValueError("a duel has already started")
                follower, got = Follower(root, **said), dict(started=True)
            elif op == "stop":
                break
            elif follower is None:
                raise ValueError("start a duel first")
            elif op == "question":
                q = said["q"]
                seq = q["seq"]
                got = dict(seq=seq, **follower.question(q))
                pending = q
                step, command = 0, None
                if late:
                    got, late = dict(got, error=late), None
            elif op == "trigger":
                from .trigger import projected
                seq = said.get("seq")
                if pending is not None or set(said) != {"seq"} or type(seq) is not int:
                    raise ValueError("expected the preceding submitted trigger")
                got = dict(seq=seq,rows=projected(follower,seq))
            elif op == "summon":
                seq = said.pop("seq")
                if pending is None or seq != pending["seq"] or set(said) != {"row"}:
                    raise ValueError("expected the pending hand summon")
                if not step:
                    command = said["row"]
                    plan = preview(follower, command)
                if plan is None:
                    raise ValueError("no further payment is pending")
                try:
                    request = plan.send(said["row"] if step else None)
                except StopIteration as last:
                    request, plan = last.value, None
                step += 1
                got = dict(seq=seq, step=step, request=request)
            elif op == "answer":
                ack = said.pop("ack", False)
                try:
                    seq = said.pop("seq")
                    if not pending or pending["seq"] != seq or said.keys() - {"row", "unoffered", "calls", "copies"}:
                        raise ValueError("not an answer to this question")
                    if plan is not None:
                        plan.close()
                        plan = None
                    if step and said.get("row") != command:
                        raise ValueError("the submitted summon differs from the planned command")
                    pending.update(said)
                    follower.answer(pending)
                    pending = None
                except Exception:
                    if ack:
                        raise
                    late = "the answer before: " + traceback.format_exc()[-1500:]
                if not ack:
                    continue
                got = dict(answered=seq)
            elif op == "finish":
                got = dict(error=late) if late else follower.finish(said.get("terminal"))
                out.write(json.dumps(got) + "\n")
                break
            else:
                raise ValueError("unknown shadow operation")
        except Exception:
            got = dict(seq=seq, error=traceback.format_exc()[-1500:])
        out.write(json.dumps(got) + "\n")
    if plan is not None:
        plan.close()
    out.close()


def seats(path):
    """Each seat's questions in order: the requests with what was answered, the ones its client answered by itself among them; its first board."""
    with (lzma if str(path).endswith(".xz") else gzip).open(path, "rt", encoding="utf8") as f:
        head, *rows = map(json.loads, f)
    from .audit import endings
    head["_terminal"] = endings(rows)
    out, first = {0: [], 1: []}, {}
    for r in rows:
        if "frame" in r:
            first.setdefault(r["seat"], r["frame"]["board"])
        if r.get("facts") and (r.get("row") is not None or "unoffered" in r or "copies" in r):
            out[r["seat"]].append(r)
    return head, out, first


def start(root, library, head, first, me):
    """The follower of a recording's seat: its head has the decks, or their names in the library; first: the seats' first boards."""
    deck, n = head["decks"][me], first[me]["counts"][1 - me]
    deck = deck if isinstance(deck, dict) else json.loads((Path(library) / (deck + ".json")).read_text("utf8"))
    counts = head.get("counts", {}).get(str(me)) or (n[d.DECK] + n[d.HAND], n[d.EXTRA])
    return Follower(root, deck, me, head["first"], counts, bool(head.get("room")))


def check(root, library, path, dest, trace=None):
    head, asked, first = seats(path)
    result, begun, hidden = [], time.perf_counter(), ("row", "unoffered", "calls", "copies")
    for me in (0, 1):
        terminal = head["_terminal"].get(me)
        if not asked[me] and terminal is None or trace and trace[0] != me:
            continue
        follower, lost, done = start(root, library, head, first, me), None, 0
        for k, q in enumerate(asked[me]):
            if trace:
                if q["seq"] > trace[2]:
                    return
                follower.shadow.say = (lambda *x: print(*x, flush=True)) if q["seq"] >= trace[1] else None
                if follower.shadow.say:
                    rows = len(follower.shadow.want)
                    print(
                        *["     row %d %s" % (rows + i, r) for i, r in enumerate(q["facts"]["log"])],
                        "Q %d %s" % (q["seq"], q["facts"]["ask"]),
                        sep="\n",
                        flush=True,
                    )
            frame, board = q["frame"], q["frame"]["board"]
            said = {k: q[k] for k in ("seq", "frame")}
            said["facts"] = {k: v for k, v in q["facts"].items() if k not in AHEAD}
            if q.get("events"):
                from .display import blind_markers
                if markers := [e for e in blind_markers(q) if e["player"]==me]:
                    said["events"] = markers
            real = q.get("engine_ahead", {k: q["facts"][k] for k in AHEAD if k in q["facts"]})
            labelled = head.get("reference", bool(head.get("seed")) or "engine_ahead" in q)
            got = follower.question(said, terminal is None and k == len(asked[me]) - 1)
            mine, lost, done = got.pop("ahead", None), got.get("behind", lost), done + ("behind" not in got)
            row = dict(
                seat=me,
                seq=q["seq"],
                w=frame["window"],
                k=frame["subtype"],
                turn=board["turn"],
                phase=board["phase"],
                own=board["turn_player"] == me,
                **{"needs": [], **got},
            )
            if labelled and set(real) - set(row["needs"]):
                row["unasked"] = [row["needs"], sorted(real)]
            if not labelled and row["needs"]:
                row["unlabelled"] = True
                row["prediction"] = mine
            elif mine is not None:
                same = {x: alike(mine.get(x)) == alike(real.get(x)) for x in AHEAD if x in mine or x in real}
                row["ahead"] = [[x, right, *([] if right else [mine.get(x), real.get(x)])] for x, right in same.items()]
            said.update({k: q[k] for k in hidden if k in q})
            follower.answer(said)
            result.append(row)
        try:
            tail = follower.finish(terminal)
        except Exception as err:
            tail = dict(error=repr(err)[:900])
            lost = lost or tail["error"]
        result.append(dict(seat=me, stats=dict(follower.shadow.stats), lost=lost, done=done, of=len(asked[me]), tail=tail))
    Path(dest).write_text(json.dumps(result), encoding="utf8")
    print(len(result), round(time.perf_counter() - begun, 1), "s", [(r["done"], r["of"], r["lost"]) for r in result if "of" in r])


def main(args):
    if len(args) == 1:
        return serve(args[0])
    check(*args[:4], trace=list(map(int, args[5:8])) if args[4:5] == ["--trace"] else None)


if __name__ == "__main__":
    main(sys.argv[1:])
