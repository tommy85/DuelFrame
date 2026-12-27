"""What the engine notes down of effects, read out of it while recorded duels are followed: the tables marks.json holds.

    python -m duelframe.shadow.learn <game dir> <library dir> <recording> <out.json>     # one duel
    python -m duelframe.shadow.learn --kinds <game dir> <library dir> <recording> <out.json>
    python -m duelframe.shadow.learn --join <kinds.json> <out.json>... > marks.json

lasting: by the number of a record that stands for an effect on a player and by how long it lasts, how the engine tells of it in the list of the
player it is of and in the other one's. by: by card, which such records its effects were seen to leave: number, how long, whether in the other
player's list. used: by card and line of its text what is noted down when that effect is used, in the player's list and in the one of its zone: the
number (1000 + n) and how long it lasts; null where it is not always the same. must: the effects, by card and line, that have to be activated.
"""

import collections
import json
import sys
from pathlib import Path

from . import AHEAD, needs
from . import engine as d
from .base import MONSTER
from .__main__ import seats, start

HIDDEN = "row", "unoffered", "calls", "copies"


def duel(root, library, path):
    """The recording's duel as each of its seats follows it."""
    head, asked, first = seats(path)
    for me in (0, 1):
        yield start(root, library, head, first, me), asked[me]


def bare(q):
    # Recorded answers, forecasts and either seat's metadata stay in
    # the test harness. Match the input of the live child exactly.
    said = {k: q[k] for k in ("seq", "frame")}
    said["facts"] = {k: v for k, v in q["facts"].items() if k not in AHEAD}
    return said


def uses(root, library, path):
    used, lasting, must = [], collections.Counter(), collections.Counter()
    for follower, asked in duel(root, library, path):
        s, was, before, open_ = follower.shadow, d.Public.event, {}, False

        def event(self, view, a, b, c, *more):
            nonlocal before, open_
            was(self, view, a, b, c, *more)
            if self is not s.public:
                return
            now = {("player", p): s.hung(s.players(p)) for p in (0, 1)}
            now.update({("field", p, z): s.hung(s.zone(p, z) + 8) for p in (0, 1) for z in range(13)})
            if view == "CardHappen":
                open_ = True
                used.append([b, c >> 16, []])
            if open_:
                for k, xs in now.items():
                    for t, flags, value, source, serial in xs:
                        if (
                            1000 < t < 1008
                            and (t, flags, value, source, serial) not in before.get(k, ())
                            and (k[0] == "field" or value == b or value == used[-1][0])
                        ):
                            used[-1][2].append([k[0], t - 1000, flags & 15])
            if view in ("ChainEnd", "TurnChange"):
                open_ = False
            for p in (0, 1):
                for t, flags, value, source, serial in now["player", p]:
                    if (t > 1050 or t == 1007) and source:
                        lasting[source, t, flags & 15, (flags >> 9 & 1) != p] += 1
            before = now

        d.Public.event = event
        try:
            for q in asked:
                for k, r in enumerate(q["frame"]["choices"]) if needs(q) else ():
                    if r.get("phase_item") == 1:
                        must[r["card_id"], r["text_id"] >> 16, k in (q["facts"].get("forced") or ())] += 1
                said = bare(q)
                follower.question(said)
                said.update({k: q[k] for k in HIDDEN if k in q})
                follower.answer(said)
        finally:
            d.Public.event = was
    return dict(used=used, lasting=[[*k, n] for k, n in lasting.items()], must=[[*k, n] for k, n in must.items()])


def kinds(root, library, path):
    """Each number that can be one, tried once in an engine of its own: how it is told in the list of the player it is of, and in the other one's."""
    follower, asked = next(duel(root, library, path))
    s, out = follower.shadow, {}
    follower.question(bare(asked[0]), True)
    for p in (0, 1):
        s.word(s.players(p)).value = 0
    for t in range(1000, 30020):
        for flags in 1, 2, 5:  # how long it lasts
            told = []
            for p in (0, 1):
                s.hang(s.players(p), t, flags, 77, MONSTER)
                told.append(
                    s.e.ints("DuelGetAttachedEffectList", 1024, d.C.c_ushort, ...)[:4] if s.e("DuelGetAttachedEffectList", None) > 0 else None
                )
                s.unhang(s.players(p), lambda *x: True)
            if told[0] and told[1]:
                out.setdefault(t, {})[flags] = [x[2] for x in told]
    return out


def join(kinds, paths):
    used, by, lasting = (
        collections.defaultdict(collections.Counter),
        collections.defaultdict(collections.Counter),
        json.loads(Path(kinds).read_text("utf8")),
    )
    must = collections.Counter()
    for path in paths:
        got = json.loads(Path(path).read_text("utf8"))
        for card, line, forced, n in got["must"]:
            must[card, line] += n if forced else -n
        for card, line, marks in got["used"]:
            used[card, line][json.dumps(sorted({tuple(x) for x in marks}))] += 1
        for source, t, kind, other, n in got["lasting"]:
            if str(kind) in lasting.get(str(t), ()):
                by[source][t, kind, other] += n
    table = collections.defaultdict(dict)
    for (card, line), c in sorted(used.items()):
        said = collections.Counter()
        for x, n in c.items():
            said[frozenset(map(tuple, json.loads(x))) - {("field", 5, 3)}] += n  # that one is not of the use
        (marks, n), *others = said.most_common()
        sure = n * 5 > sum(said.values()) * 4 and all(x <= marks or m * 20 < n for x, m in others)  # what had been noted down before is not anew
        table[card][line] = [sorted(x[1:] for x in marks if x[0] == where) for where in ("player", "field")] if sure else None
    told = {}
    for source, c in sorted(by.items()):
        told[source] = [k for k, _ in c.most_common(6)]
    return dict(lasting=lasting, by=told, used=table, must=sorted(k for k, n in must.items() if n > 0))


def main(args):
    if args[0] == "--join":
        return print(json.dumps(join(args[1], args[2:]), separators=(",", ":")))
    what, args = (kinds, args[1:]) if args[0] == "--kinds" else (uses, args)
    Path(args[3]).write_text(json.dumps(what(Path(args[0]), *args[1:3])), encoding="utf8")
    print("done")


if __name__ == "__main__":
    main(sys.argv[1:])
