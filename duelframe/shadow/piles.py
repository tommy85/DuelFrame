"""Public arrival numbers for the lifetime of an exposed pile card."""

from .base import DECK, GRAVE, OUT
from .ledger import place


def exposed(slot):
    zone = slot >> 1 & 31
    return zone == GRAVE or zone == OUT and slot >> 14 & 1


class Arrivals:
    def __init__(self):
        self.count = 0
        self.moves = 0
        self.movement = {}
        self.visible = {}
        self.by_row = {}

    def copy(self):
        """Recorded values are immutable. Stage the next interval
        without mutating the last successfully received history."""
        result = Arrivals()
        result.count, result.moves = self.count, self.moves
        result.movement, result.visible = self.movement.copy(), self.visible.copy()
        result.by_row = self.by_row.copy()
        return result

    def __deepcopy__(self, memo):
        return self.copy()

    def read(self, start, rows, pairs):
        """Validate absolute offsets against this interval and its history.
        Older recordings contain no references. Count their arrivals too."""
        refs, previous = {}, start-1
        for item in pairs:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                raise ValueError("expected an event and an arrival")
            n, entry = item
            if (type(n) is not int or type(entry) is not int or entry <= 0
                    or not previous < n < start+len(rows)):
                raise ValueError("invalid public pile reference")
            refs[n], previous = entry, n
        for n, row in enumerate(rows, start):
            view, a, b, c, name = row
            if n in refs:
                entry = refs[n]
                if view == "CardLockon" and c == 0:
                    zone = a & 1, b & 255
                elif view == "CardFlipTurn" and place(a)[1] == OUT and not exposed(a):
                    zone = place(a)[:2]
                elif view in ("CardHappen", "CardMove") and name and exposed(slot := a if view == "CardHappen" else b):
                    zone = place(slot)[:2]
                else:
                    raise ValueError("not a public pile action")
                origin = self.visible.get(entry)
                if not origin or origin[:2] != zone or name and origin[2] != name:
                    raise ValueError("invalid public pile origin")
                self.by_row[n] = (entry, *zone, 0 if view == "CardFlipTurn" else origin[2])
                if view in ("CardMove", "CardFlipTurn"):
                    del self.visible[entry]
            elif view == "CardMove" and exposed(b) or view == "CardFlipTurn" and place(a)[1] == OUT and not exposed(a):
                # With legacy data we can no longer certify the duration
                # of an indistinguishable stay across an unlabelled exit.
                zone = place(b if view == "CardMove" else a)[:2]
                self.visible = {i: v for i, v in self.visible.items()
                                if v[:2] != zone or name and v[2] != name}
            if view == "CardMove" and exposed(c) or view == "CardFlipTurn" and place(a)[1] == OUT and exposed(a):
                self.count += 1
                if view == "CardMove":
                    self.moves += 1
                    self.movement[self.count] = self.moves
                if name:
                    self.visible[self.count] = (*place(c if view == "CardMove" else a)[:2], name)


def current(shadow, n):
    """Resolve a public number against the shadow's own visible stays."""
    history = getattr(shadow, "arrivals", None)
    proof = history and history.by_row.get(n)
    if not proof or not proof[-1]:
        return None
    entry, p, z, name = proof
    possible = [u for i, u in enumerate(shadow.pile(p, z)) if shadow.seat.stays.get(u) == proof
                and shadow.card(u) == name
                and (z == GRAVE or shadow.up(p, i))]
    if len(possible) == 1:
        return possible[0]


def selection(shadow, cards, low, high, multi, taken):
    """Bind a selection only within the currently observed interval.
    Adjacent lists can share the same promoted slot. Stop at the first
    target outside this menu, and never change the legal count."""
    if taken or shadow.next >= len(shadow.asked) or not cards:
        return None
    start = shadow.cursor
    stop = shadow.asked[shadow.next]["end"]
    if not 0 <= start < stop <= len(shadow.want) or shadow.want[start][0] != "CardLockon":
        return None
    if shadow.want[start][3] == 1:
        return highlighted_returns(shadow, cards, low, high) if multi else None
    if shadow.want[start][3]:
        return None
    result = []
    for n in range(start, stop):
        if shadow.want[n][0] != "CardLockon" or shadow.want[n][3]:
            break
        uid = current(shadow, n)
        if not uid:
            return None
        _, _, zone, name = shadow.arrivals.by_row[n]
        matches = [i for i, row in enumerate(cards) if row[1] == uid]
        if not matches:
            break
        if len(matches) != 1 or matches[0] in result or tuple(cards[matches[0]][:3]) != (name, uid, zone):
            return None
        result.append(matches[0])
        if not multi or len(result) == high:
            break
    if result and low <= len(result) <= high and (multi or low == high == 1):
        return result


def highlighted_returns(shadow, cards, low, high):
    """Each selected card is highlighted and then put back into its
    owner's deck. Only a complete, publicly identified group qualifies."""
    start, stop = shadow.cursor, shadow.asked[shadow.next]["end"]
    if not 0 <= start < stop <= len(shadow.want):
        return None
    picks, used, sizes = [], set(), {}
    at = start
    while at < stop and shadow.want[at][0] == "CardLockon":
        if at+1 >= stop or len(picks) == high:
            return None
        _, p, pos, kind, disclosed = shadow.want[at]
        zone, top = pos & 255, pos >> 8
        view, how, old, new, name = shadow.want[at+1]
        if (p not in (0, 1) or zone not in (GRAVE, OUT) or kind != 1 or disclosed not in (0, name)
                or view != "CardMove" or how or not name or place(old) != (p, zone, top)
                or not exposed(old) or place(new)[:2] != (p, DECK)):
            return None
        if (p, zone) not in sizes:
            sizes[p, zone] = len(shadow.pile(p, zone))
        sizes[p, zone] -= 1
        if top != sizes[p, zone]:
            return None
        uid = current(shadow, at+1)
        if not uid or uid in used:
            return None
        matches = [i for i, item in enumerate(cards) if item[1] == uid]
        if len(matches) != 1 or tuple(cards[matches[0]][:3]) != (name, uid, zone):
            return None
        used.add(uid)
        picks.append(matches[0])
        at += 2
    if at < stop and shadow.want[at][0] == "CardMove":
        return None  # the group can include a departure without a highlight
    if len(picks) >= 2 and low <= len(picks) <= high:
        return picks
