"""Order a local hand summon whose HUD opens the zone panel before cost.

Only the seat's already chosen command and payments are executed. A
private prediction never advances the follower's public event cursor.
"""

from collections import Counter
from copy import deepcopy

from . import engine as d
from .ledger import place


def public_step(before, after, me, tributes=()):
    """No new hidden identity or opponent choice can enter the plan."""
    board, current = before["frame"]["board"], after["frame"]["board"]
    if (current["my_player"] != me or board["my_player"] != me
            or any(current[k] != board[k] for k in ("turn", "turn_player", "phase", "lp"))
            or any(current["counts"][me][z] != board["counts"][me][z] for z in (d.DECK, d.EXTRA))):
        return False
    for key in ("extra", "hand", "chain", "happened", "activating", "resolving"):
        if before["facts"].get(key) != after["facts"].get(key):
            return False
    def other(b):
        return [x for x in b["cards"] if x["player"] != me]

    def names(b):
        return Counter(x["card_id"] for x in b["cards"] if x["player"] == me and x["card_id"])

    expected = list(other(board))
    counts = list(board["counts"][1-me])
    for src, dest, printed in tributes:
        player, zone, index = src
        if (player != 1-me or not 0 <= zone < 7 or index or counts[zone] != 1
                or dest[0] != player or dest[1] not in (d.GRAVE, d.BANISHED) or dest[2] != counts[dest[1]]):
            return False
        matches = [x for x in expected if x["locate"] == zone]
        if (len(matches) != 1 or not printed or not matches[0].get("face_up") or matches[0].get("overlay")
                or matches[0].get("index") != 0 or matches[0].get("card_id") != printed):
            return False
        expected.remove(matches[0])
        counts[zone] = 0
        counts[dest[1]] += 1
        expected.append(dict(player=player, locate=dest[1], index=dest[2], face_up=True, card_id=printed))
    if tributes:
        expected.sort(key=lambda x:(x["locate"], x["index"]))
    return counts == list(current["counts"][1-me]) and expected == other(current) and not names(current) - names(board)


def next_request(s, current, index, subject, paid):
    """One native transition in the isolated state. Only payments
    selected on the local side may move before the zone question."""
    e, seat, me = s.e, s.seat, s.me
    choices = current["frame"]["choices"]
    if type(index) is not int or not 0 <= index < len(choices):
        raise ValueError("not an offered summon step")
    row = choices[index]
    if row["api"] == "target":
        at = tuple(row["args"][:3])
        if at in paid:
            raise ValueError("the same payment was requested twice")
        if at[0] != me:
            shown = [x for x in current["frame"]["board"]["cards"]
                     if (x["player"], x["locate"], x["index"]) == at]
            if (len(row["args"]) != 4 or row["args"][3] != 12 or at[0] != 1-me or not 0 <= at[1] < 7
                    or at[2] or not row.get("card_id") or len(shown) != 1 or not shown[0].get("face_up")
                    or shown[0].get("card_id") != row["card_id"]):
                return None
        paid[at] = (row.get("card_id"), s.uid(*at) if at[0] != me else None, False)
    elif row["api"] not in ("command", "finish", "dialog"):
        return None
    seen = []
    ask = d.after(e, s.answer(dict(current, row=index)), seen)
    if not ask or e.waiting[-1] != me:
        return None
    tributes = []
    selected, repeated = set(),{}
    fresh = tuple(row["args"][:3]) if row["api"] == "target" else None
    for view, a, b, c in seen:
        if view == "CardMove":
            old, new = place(b), place(c)
            if old not in paid or new[0] != old[0] or new[1] not in (d.GRAVE, d.BANISHED):
                return None
            name, uid, _ = paid.pop(old)
            if old[0] != me:
                # A hand summon may explicitly Tribute an opposing
                # face-up monster. Its owner keeps it in a public pile.
                # No other change to that player's board is predicted.
                if (not uid or a & 0xffff != uid or a >> 16 != 8 or not b >> 14 & 1
                        or not c >> 14 & 1 or s.card(uid) != name):
                    return None
                tributes.append((old, new, name))
                if old in repeated and not repeated.pop(old):
                    return None
        elif view == "CutinSummon":
            if repeated:
                return None
            selected = {pos for pos,(_,_,marked) in paid.items()
                        if marked and a == me and type(subject) is int and 0 < subject == c}
        elif view == "TributeSet" and a != me:
            # The position/zone window can open after a monster is
            # marked for release, before the actual CardMove. Bind the
            # native mark to the already selected public instance.
            pos = (a,b,0)
            if a != 1-me or not 0 <= b < 7 or not c or pos not in paid:
                return None
            name, uid, marked = paid[pos]
            if uid != c:
                return None
            if marked:
                # The summon animation can repeat the mark of an
                # already selected monster. Never count it twice, or
                # let the repeat alone reserve a still-occupied slot.
                if pos not in selected or pos in repeated:
                    return None
                repeated[pos] = False
            elif pos != fresh:
                return None
            else:
                fresh = None
            paid[pos] = name,uid,True
        elif view == "TributeRun" and a != me and repeated:
            pos = a,b,0
            if pos not in repeated or repeated[pos] or paid[pos][1] != c:
                return None
            repeated[pos] = True
        elif view == "TributeReset":
            if repeated:
                return None
            selected.clear()
            fresh = None
            # The engine can clear the selection before the next
            # question. A later move still needs its own receipt.
            for pos,(name,uid,marked) in paid.items():
                if marked:
                    paid[pos] = name,uid,False
        elif view in d.LOGGED or view in ("RunDice", "RunCoin"):
            return None
        s.public.event(view, a, b, c)
        seat.event(view, a, b, c, me)
    s.waiting = e.waiting
    seat.prompt = seat.earlier() or seat.prompt
    view, kind, card, detail = seat.prompt
    # A local tribute confirmation can precede choosing face-up
    # monsters on the other field. It must not name any hidden card.
    confirmation = (view, kind, card, detail) == ("RunDialog", 3, 1, 0)
    if not confirmation and (view != "WaitInput" or kind not in (7, 8) or kind == 7 and card != subject):
        return None
    s.said = out = seat.request(True)
    if repeated or not out["armed"] or not public_step(current, out, me, tributes):
        return None
    # after() already advanced through every event in this batch.
    # CardMove above has consumed any monster that actually left.
    for pos,(name,uid,marked) in paid.items():
        if marked and (not uid or s.uid(*pos) != uid or s.card(uid) != name):
            return None
    if confirmation:
        asking = out["facts"].get("asking") or {}
        if (asking.get("card") or asking.get("at") or any(k not in (1, 8) for k, _ in asking.get("mix", ()))
                or not all(r["api"] == "dialog" and r["args"] in ([0], [1]) for r in out["frame"]["choices"])):
            return None
        return out
    visible = {(x["player"], x["locate"], x["index"]): x["card_id"]
               for x in out["frame"]["board"]["cards"] if x["player"] == me or x.get("face_up")}
    for option in out["frame"]["choices"]:
        if kind == 8 and option["api"] in ("pass", "finish"):
            continue
        if option["api"] != "target":
            return None
        player, zone, slot, action = option["args"]
        if player not in (0, 1) or action != 12 or not 0 <= zone <= d.HAND or kind == 7 and (zone >= 7 or slot):
            return None
        if player != me and (zone >= 7 or slot or kind == 7 and option["card_id"]):
            return None
        if player != me and kind == 7 and (count := out["frame"]["board"]["counts"][player][zone]):
            pos = player,zone,slot
            entry = paid.get(pos)
            if not entry or not entry[2] or count != 1:
                return None
            name,uid,_ = entry
            if (not uid or visible.get(pos) != name or s.uid(*pos) != uid or s.card(uid) != name):
                return None
        if kind == 8 and (not option["card_id"] or visible.get((player, zone, slot)) != option["card_id"]):
            return None
    return out


def preview(follower, index):
    """Yield each payment once. send() accepts only the selected row.
    Closing the generator restores the original command window.
    """
    s, q = follower.shadow, follower.last
    if not follower.pending or q["facts"]["ask"][:2] != ["WaitInput", 2]:
        raise ValueError("expected a pending main-phase command")
    choices = q["frame"]["choices"]
    if type(index) is not int or not 0 <= index < len(choices) or choices[index]["api"] != "command":
        raise ValueError("not a summon command")
    args = choices[index]["args"]
    if args[:2] != [s.me, d.HAND] or args[3] not in (2, 4, 6):
        raise ValueError("not a hand summon")
    prior = getattr(s, "said", None)
    try:
        with d.aside(s.e), s.isolated():
            s.follow(q)
            if s.apart(q):
                raise ValueError("summon command does not match the current window")
            s.force.rest()
            # Room omits some native-only notices. Retain the current
            # client's caption until a new dialog actually supplies one.
            s.public.said = q["facts"].get("said")
            s.public.notice = q["facts"].get("notice")
            s.seat.log, s.seat.told, s.seat.events = [], len(s.want), []
            subject, paid = s.seat.subject(args), {}
            while (q := next_request(s, q, index, subject, paid)) is not None:
                if q["facts"]["ask"][:2] == ["WaitInput", 7]:
                    return deepcopy(q)
                index = yield deepcopy(q)
    finally:
        s.said = prior
