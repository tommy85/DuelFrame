"""Identify a complete face-down Extra Deck as it is banished face-up."""
from __future__ import annotations

from collections import Counter
from . import engine, pending
from .base import EXTRA, EXTRA_MONSTERS, Lost, OUT
from .ledger import place


def displays(s, at):
    """Match a complete Extra Deck display inside the current observation."""
    if at != s.cursor or not 0 <= at < len(s.want):
        return False
    start = s.asked[s.next-1]["end"] if s.next else 0
    end = s.asked[s.next]["end"] if s.next < len(s.asked) else len(s.want)
    if not start <= at < end <= len(s.want):
        return False
    e, player = s.e, s.want[at][1] & 1
    count, member = pending.reveal_count(e.work), None
    if not count:
        count = pending.member_count(e.work,player)
        if not count or at <= start or not s.public.resolving:
            return False
        active = [r for r in s.public.chain if r["state"] == 1]
        if len(active) != 1:
            return False
        link = active[0]
        if (link["number"] != s.public.resolving or not link["card"] or link["player"] not in (0,1)
                or s.want[at-1] != ["ChainStep",link["player"]*257,link["zone"],0,link["card"]]):
            return False
        member = player
    if at+count > end:
        return False
    group = []
    for view,a,b,c,card in s.want[at:at+count]:
        if (view != "CardLockon" or a & 1 != player or b & 255 != EXTRA or c != 2
                or member is not None and a != player):
            return False
        group.append((b>>8,card))
    if member is not None and at+count < end:
        v,a,b,c,_ = s.want[at+count]
        if v == "CardLockon" and c == 2 and b & 255 == EXTRA and a & 1 == player:
            return False
    pile = s.pile(player, EXTRA)
    if len(set(pile)) != len(pile):
        return False
    slots = {u:s.card(u) for i,u in enumerate(pile) if not e("DuelGetCardFace",player,EXTRA,i) & 255}
    return pending.displayed(e.work,group,slots,s.public.shown[EXTRA][player],
                             player=member,protected=s.seat.stays)


def register(s, inspections, start, end):
    """Only a public multiset can be recorded. Order and UIDs are private."""
    updates = {}
    for at, owner, link, names in inspections:
        if (any(type(v) is not int for v in (at, owner, link)) or not start <= at <= end
                or owner != s.him or not 1 <= link <= 255 or not isinstance(names, list)
                or not 1 <= len(names) <= 255 or any(type(v) is not int or v <= 0 for v in names)
                or names != sorted(names)):
            raise ValueError("invalid public Extra Deck inspection")
        key, value = (len(s.asked), at, link), tuple(names)
        if key in updates and updates[key] != value or key in s.inspections and s.inspections[key] != value:
            raise ValueError("conflicting public Extra Deck inspection")
        updates[key] = value
    s.inspections.update(updates)


def verify(s, question):
    """The accepted path must have consumed each disclosure at its
    original callback. A restored seat carries its own receipt set."""
    for r in question["said"]:
        for at, owner, link, names in r["facts"].get("inspections", ()):
            key = (s.next, at, link)
            if (owner != s.him or key not in s.seat.verified_inspections
                    or s.inspections.get(key) != tuple(names)):
                raise Lost("the public Extra Deck inspection was not confirmed")


def inspected(s):
    """Bind already disclosed names before the next effect option is built.
    Do not change the order of the pile or any previously known name."""
    link = s.public.resolving
    key = (s.next, s.cursor, link)
    names = s.inspections.get(key)
    if not names:
        return
    active = [x for x in s.public.chain if x["number"] == link and x["state"] == 1]
    if (s.waiting[:3] != ("RunList", s.him, engine.FUSION_DISPLAY) or s.waiting[-1] != s.him
            or len(active) != 1 or active[0]["player"] != s.me or not active[0]["card"]):
        raise Lost("wrong link for the visible Extra Deck")
    data = s.e.list()
    pile = s.pile(s.him, EXTRA)
    items = data["items"]
    if (data["min"] or data["max"] or data["multi"] or not len(pile) == len(items) == len(names)
            or len(set(pile)) != len(pile) or {x[1] for x in items} != set(pile)
            or any(x[0] <= 0 or x[1] <= 0 or x[1] & 1 != s.him
                   or x[2] != EXTRA or x[4] & 0x803f != 0x8010 for x in items)):
        raise Lost("incomplete public Extra Deck inspection")
    remaining, unknown = Counter(names), []
    for i, uid in enumerate(pile):
        if (s.e("DuelGetCardFace", s.him, EXTRA, i) & 255 or uid in s.public.shown[EXTRA][s.him]
                or uid in s.shown or uid in s.held or s.real(uid)):
            mid = s.card(uid)
            if (remaining[mid] <= 0 or s.shown.get(uid, mid) != mid or s.real(uid) not in (0,mid)):
                raise Lost("visible Extra Deck contradicts an earlier disclosure")
            remaining[mid] -= 1
        else:
            if s.stay.get(uid, -1) >= s.cursor or (s.cursor, uid) in s.excluded:
                raise Lost("Extra Deck inspection conflicts with a reserved instance")
            unknown.append(uid)
    if any(mid not in EXTRA_MONSTERS for mid in remaining.elements()):
        raise Lost("invalid face-down Extra Deck member")
    # This is a multiset assignment to local anonymous objects only.
    # No row of the inspection identifies a physical deck position.
    for uid, mid in zip(unknown, remaining.elements()):
        s.name(uid, mid)
    for uid in pile:
        s.shown[uid] = s.card(uid)
    s.seat.verified_inspections.add(key)
    s.stats["public Extra Deck inspections"] += 1


def disclosed(s, at):
    """The same link removes one group face-down from our Extra Deck
    and publicly removes the entire other pile. All exits must be in
    this seat's current interval before any identity may be bound."""
    if not s.public.resolving or s.next >= len(s.asked):
        return None
    end = s.asked[s.next]["end"]
    if at >= end or end > len(s.want) or s.want[at][:3] != ["CardMove", 0, 2*EXTRA+s.him]:
        return None
    pile = s.pile(s.him, EXTRA)
    n = len(pile)
    if (n < 2 or at <= n or at+n >= end or not all(pile) or len(set(pile)) != n
            or s.public.shown[EXTRA][s.him] or any(u & 1 != s.him for u in pile)):
        return None
    start, stop = s.want[at-n-1], s.want[at+n]
    link = [x for x in s.public.chain if x["number"] == s.public.resolving]
    if (len(link) != 1 or link[0]["state"] != 1 or link[0]["player"] != s.me or not link[0]["card"]
            or stop[0] != "ChainEnd" or stop[1] & 1 != s.me
            or stop[2:] != [link[0]["zone"], s.public.resolving, link[0]["card"]]
            or start != ["ChainStep", stop[1], stop[2], 0, stop[4]]):
        return None
    paid = s.e("DuelGetCardNum", s.me, OUT) - n
    first = s.e("DuelGetCardNum", s.him, OUT)
    if paid < 0 or any(s.e("DuelGetCardFace", s.him, EXTRA, i) & 255 for i in range(n)):
        return None
    available = s.e("DuelGetCardNum", s.me, EXTRA)
    for i, (v, reason, src, dest, mid) in enumerate(s.want[at-n:at]):
        if (v != "CardMove" or reason or place(src) != (s.me, EXTRA, available+n-1-i)
                or place(dest) != (s.me, OUT, paid+i) or src >> 14 & 1 or dest >> 14 & 1
                or not mid or s.up(s.me, paid+i) or s.card(s.uid(s.me, OUT, paid+i)) != mid):
            return None
    names = []
    for i, (v, reason, src, dest, mid) in enumerate(s.want[at:at+n]):
        if (v != "CardMove" or reason or src != 2*EXTRA+s.him
                or place(dest) != (s.him, OUT, first+i) or not dest >> 14 & 1 or mid not in EXTRA_MONSTERS):
            return None
        names.append(mid)
    return pile, names


def order(e, pile, owner, rows):
    """Read this private permutation once, with no additional inputs.
    Do not vary its random state or try candidate permutations."""
    moved, seen = [], set()
    if e.waiting or e.events:
        return None
    with engine.aside(e):
        e.events = []
        while len(moved) < len(pile):
            state = len(moved), engine.question_state(e)
            if state in seen:
                return None
            seen.add(state)
            if e.step() or e.waiting:
                return None
            for k, a, b, c, *_ in e.events:
                view = engine.VIEWS[k]
                if view == "CardMove":
                    if (len(moved) >= len(pile) or a >> 16 or place(b)[:2] != (owner, EXTRA)
                            or c != rows[len(moved)][3] or a not in pile or a in moved):
                        return None
                    moved.append(a)
                elif view in engine.LOGGED:
                    return None
            e.events = []
    return [pile.index(u) for u in moved]


def align(s, at):
    proof = disclosed(s, at)
    if proof is None:
        return
    pile, names = proof
    source = order(s.e, pile, s.him, s.want[at:at+len(pile)])
    if source is None:
        return
    # Known returned copies retain their exact identifiers. Only
    # previously unbound cards can acquire names from these exits.
    targets = [None] * len(pile)
    anonymous = []
    for uid in pile:
        if s.free(uid):
            if (s.stay.get(uid, -1) >= at
                    or any((n, uid) in s.excluded for n in range(at, at+len(names)))):
                return
            if uid not in s.held:
                anonymous.append(uid)
                continue
        card = s.card(uid)
        if not card or s.real(uid) not in (0, card) or s.shown.get(uid, card) != card:
            return
        slots = [i for name, i in zip(names, source) if name == card]
        if len(slots) != 1 or targets[slots[0]] is not None:
            return
        targets[slots[0]] = uid
    # Keep as many earlier tentative matches as possible before
    # allocating the remaining anonymous positions.
    for name, i in zip(names, source):
        if targets[i] is None and (same := next((u for u in anonymous if s.card(u) == name), None)):
            targets[i] = same
            anonymous.remove(same)
    for name, i in zip(names, source):
        if targets[i] is None:
            uid = targets[i] = anonymous.pop(0)
            s.name(uid, name)
    for i, uid in enumerate(targets):
        j = pile.index(uid)
        if i != j:
            s.exchange(s.him, EXTRA, i, j)
            pile[i], pile[j] = pile[j], pile[i]
    s.stats["whole extra pile bound to public exits"] += 1
