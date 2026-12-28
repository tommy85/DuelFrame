"""Identify a complete face-down Extra Deck as it is banished face-up."""
from __future__ import annotations

from . import engine
from .base import EXTRA, EXTRA_MONSTERS, OUT
from .ledger import place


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
