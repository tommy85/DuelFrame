"""The cards of a duel where YGOPro has them.

Master Duel and YGOPro number the zones each in their own way, and a card in a hand or a pile may have another place in one than in
the other. This keeps the cards as a client of YGOPro's knows them. It is asked by Master Duel's places, a player, a zone and an
index, and gives YGOPro's: player, location, sequence, position; a material's position is its place among those of its monster.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .wire import CLOSED, DECK, EXTRA, GRAVE, HAND, MZONE, OPEN, OVERLAY, REMOVED, SZONE

PILES = {13: HAND, 14: EXTRA, 15: DECK, 16: GRAVE, 17: REMOVED}  # by Master Duel's zone


@dataclass(eq=False)
class Card:
    code: int = 0  # 0 for one the seat was not told
    position: int = CLOSED
    reason: int = 0  # of its last move, as YGOPro's flags
    status: int = 0
    under: list = field(default_factory=list)  # Xyz materials
    counters: dict = field(default_factory=dict)  # by Master Duel's kinds
    kinds: dict = field(default_factory=dict)  # by those the numbers they were told under
    now: tuple = (0, 0)  # attack and defense
    arrival: int = 0  # positive for a public move, negative for a flip to face-up banished
    pile_name: int = 0  # name in that pile only
    back: int = 0  # one-based entrance row while banished face-down
    extra_stay: int = 0  # one-based entrance row while in the face-up Extra Deck
    enabled_at: int = 0  # public registration order of the initial Extra Deck, hand or field
    md_under: list | None = None  # same objects as under, when MD assigns different addresses

    def materials(self):
        """MD addresses the former host before its transferred materials."""
        if self.md_under is None:
            return self.under
        if len(self.md_under)!=len(self.under) or set(self.md_under)!=set(self.under):
            raise ValueError("invalid transfer of Xyz materials")
        return self.md_under


def spot(zone):
    """A zone's location, and the sequence there where it holds one card."""
    return (MZONE, zone) if zone < 7 else (SZONE, zone - 7) if zone < 13 else (PILES[zone], None)


class Field:
    def __init__(self, first):
        self.first = first  # Master Duel's number of the player who goes first, who is YGOPro's player 0
        self.enable_sequence = 0
        self.zones, self.piles = {}, {(p, location): [] for p in (0, 1) for location in PILES.values()}
        self.left = {}  # the monster that left a zone last: its materials go after it, each on its own
        self.promoted = {}  # public pile order when MD has raised one of several same-print cards
        self.extra_shown = ({}, {})  # MD disclosure ordinal -> card, never a hidden deck index

    def pile(self, player, zone):
        return self.piles[player ^ self.first, PILES[zone]]

    def on(self, player, zone):
        """The card of a zone on the field."""
        return self.zones.get((player ^ self.first, *spot(zone)))

    def find(self, player, zone, index, code=0):
        """The card at a place, None where there is none: by its index, unless that one has another name than the card is told by.
        Where in a deck a card is Master Duel does not tell, nor where in the other player's Extra Deck: there it is by its name,
        or the first without one, from the top of a deck. A banished card without a name is not one of the face-up ones: it was put at
        the end of the pile as it was used."""
        if zone < 13:
            card = self.on(player, zone)
            if not index:
                return card
            hosts = [x for x in (card, self.left.get((player, zone))) if x]
            host = next((x for x in hosts if any(y.code==code for y in x.under)),hosts[0] if hosts else None)
            cards = host.materials() if host else []
            index -= 1
            if host and host.md_under is not None:
                if not 0<=index<len(cards) or code and cards[index].code not in (0,code):
                    raise ValueError("departure disagrees with transferred material")
                return cards[index]
        else:
            cards = self.pile(player, zone)
            order = self.promoted.get((player ^ self.first, PILES[zone]))
            if order is not None and 0 <= index < len(order) and order[index] in cards:
                chosen = order[index]
                if chosen.code == code or zone == 17 and not code and not chosen.position & OPEN:
                    return chosen
            if zone == 15:
                cards = cards[::-1]
        told = 0 <= index < len(cards) and not (zone in (14, 15) and not index)
        if told and (cards[index].code in (0, code) or not code and zone != 17):
            return cards[index]
        return next((x for name in (code, 0) for x in cards if x.code == name), cards[index if told else 0] if cards else None)

    def place(self, card):
        """Where a card is, None for one that is nowhere."""
        for (player, location, sequence), x in self.zones.items():
            if x is card:
                return player, location, sequence, card.position
            if card in x.under:
                return player, location | OVERLAY, sequence, x.under.index(card)
        for (player, location), pile in self.piles.items():
            for sequence, x in enumerate(pile):
                if x is card:
                    return player, location, sequence, card.position
                if card in x.under:
                    return player, location | OVERLAY, sequence, x.under.index(card)
        return None

    def take(self, card):
        """Takes a card away from where it is, and returns where that was."""
        at = self.place(card)
        if at is None:
            return None
        player, location, sequence, index = at
        pile = self.piles.get((player, location & ~OVERLAY))
        if location & OVERLAY:
            host = pile[sequence] if pile is not None else self.zones[player, location & ~OVERLAY, sequence]
            del host.under[index]
            if host.md_under is not None:
                host.md_under.remove(card)
                if host.md_under==host.under:
                    host.md_under = None
        elif pile is not None:
            del pile[sequence]
            if location == EXTRA:
                self.extra_shown[player ^ self.first].clear()
            order = self.promoted.get((player, location))
            if order is not None and card in order:
                order.remove(card)
        else:
            del self.zones[player, location, sequence]
            if card.under:
                self.left[player ^ self.first, sequence] = card
        return at

    def enable(self, card):
        if not card.code:
            card.enabled_at = 0
            return
        self.enable_sequence += 1
        card.enabled_at = self.enable_sequence

    def put(self, card, player, zone, position, bottom=False):
        """Puts a card that is nowhere to a place, and returns that: on top of a deck or at its bottom, at the end of a pile, but
        before the face-up cards of an Extra Deck where it lies face-down."""
        location, sequence = spot(zone)
        player, card.position = player ^ self.first, position
        card.enabled_at = 0
        if location == HAND or sequence is not None and position & OPEN:
            self.enable(card)
        if sequence is not None:
            self.zones[player, location, sequence] = card
        else:
            pile = self.piles[player, location]
            at = 0 if bottom else len(pile)
            if location == EXTRA and position != OPEN:
                at -= sum(x.position == OPEN for x in pile)
            if location == EXTRA:
                self.extra_shown[player ^ self.first].clear()
            pile.insert(at, card)
            order = self.promoted.get((player, location))
            if order is not None:
                order.insert(at, card)
        return self.place(card)

    def attach(self, card, host):
        """Puts a card under a monster, and returns where it was and where it is."""
        was = self.take(card)
        host.under.append(card)
        if host.md_under is not None:
            host.md_under.append(card)
        return was, self.place(card)

    def slots(self, player, zone, codes, *, down=None):
        """The sequence of each of a pile's cards, given by their names in Master Duel's order, 0 for one without. None where they
        are not the cards that are there."""
        pile = self.pile(player, zone)
        if zone == 17 and down or zone == 14 and down is not None:
            order = self.promoted.get((player ^ self.first, PILES[zone]))
            if (order and len(order) == len(pile) == len(codes) and set(order) == set(pile)
                    and all(bool(x.position & OPEN) == (i not in down) and code in (0,x.code)
                            for i,(x,code) in enumerate(zip(order,codes)))):
                return [pile.index(x) for x in order]
        if zone in (14,17) and down and len(down) < len(codes):
            # Promoting a public card can move it past a concealed copy
            # of the same printing. Match each face before inferring flips.
            slots = [None] * len(codes)
            for up in (True, False):
                source = [i for i, x in enumerate(pile) if bool(x.position & OPEN) == up]
                if up and zone == 14:
                    # Our closed cards can be sorted independently of
                    # the public suffix. Keep a proved promotion even
                    # when that hidden prefix uses another order.
                    previous = self.promoted.get((player ^ self.first, EXTRA))
                    if previous and len(previous) == len(pile) and set(previous) == set(pile):
                        source = [pile.index(x) for x in previous if x.position & OPEN]
                target = [i for i in range(len(codes)) if (i not in down) == up]
                order = self.match_slots([pile[i] for i in source], [codes[i] for i in target])
                if order is None:
                    break
                for i, k in zip(target, order):
                    slots[i] = source[k]
            else:
                return slots
        return self.match_slots(pile, codes)

    @staticmethod
    def match_slots(pile, codes):
        if len(pile) != len(codes):
            return None
        if all(code in (0, x.code) or not x.code for code, x in zip(codes, pile)):
            return list(range(len(codes)))
        # Reserve disclosed copies before assigning anonymous slots. With
        # every name known, consume same-name copies in SDK order, including
        # when one happens to occupy its destination before a shuffle.
        left = {k: x.code for k, x in enumerate(pile)}
        out = [None] * len(codes)
        partial = not all(codes) or not all(left.values())
        for i in sorted((i for i, code in enumerate(codes) if code), key=lambda i: partial and codes[i] != left[i]):
            code = codes[i]
            k = i if partial and left.get(i) == code else next((j for j, name in left.items() if name == code), None)
            if k is not None:
                del left[k]
                out[i] = k
        for i in sorted((i for i, at in enumerate(out) if at is None), key=lambda i: (not codes[i], i not in left)):
            candidates = (j for j, name in left.items() if not name or not codes[i])
            k = min(candidates, key=lambda j: (i != j, j), default=None)
            if k is None:
                return None
            del left[k]
            out[i] = k
        return out

    def hidden_extra(self, player, code, used):
        """Preserve an earlier public identity in its SDK slot.
        Different rows of one display require different objects."""
        return next((x for name in (code, 0) for x in self.pile(player, 14)
                     if x.code == name and x not in used and not x.position & OPEN), None)

    def disclosed_face(self, player, code, entry):
        """One continuous public stay. A display cannot promote a back."""
        faces = [x for x in self.pile(player,14) if x.code == code and x.position & OPEN
                 and (not entry or x.extra_stay == entry)]
        if type(entry) is not int or entry < 0 or not code or len(faces) != 1:
            raise ValueError("ambiguous face-up Extra Deck highlight")
        return faces[0]

    def confirm_extra(self, player, members, *, face_only=(), origins=None):
        """Assign one SDK object per display ordinal until the pile changes.
        The owner's list can have an independent order, including duplicates.
        Plan the entire group before changing a single visible binding.
        """
        pile = self.pile(player,14)
        shown = self.extra_shown[player].copy()
        used = set(shown.values())
        if len(used) != len(shown) or any(x not in pile for x in used):
            raise ValueError("stale Extra Deck disclosure")
        if len({ordinal for ordinal,_ in members}) != len(members):
            raise ValueError("duplicate Extra Deck disclosure")
        if origins:
            if not origins.keys() <= dict(members).keys():
                raise ValueError("unexpected Extra Deck arrival")
            for ordinal, code in members:
                if ordinal in origins:
                    entry = origins[ordinal]
                    obj = self.disclosed_face(player,code,entry)
                    if (not entry or ordinal in shown and shown[ordinal] is not obj
                            or ordinal not in shown and obj in used):
                        raise ValueError("conflicting Extra Deck arrival")
                    shown[ordinal] = obj
                    used.add(obj)
        # Count the whole group before assigning an ordinal. A different
        # name can require the only anonymous back, regardless of display order.
        free = [x for x in pile if x not in used]
        unknown = sum(not x.code and not x.position & OPEN for x in free)
        required = Counter(code for i,code in members if i not in shown)
        named = Counter(x.code for x in free if x.code)
        mandatory = sum((required - named).values())
        if mandatory > unknown:
            raise ValueError("insufficient Extra Deck copies")
        chosen = []
        for ordinal,code in members:
            if not code or not 0 <= ordinal < len(pile):
                raise ValueError("invalid Extra Deck disclosure")
            obj = shown.get(ordinal)
            if obj is None:
                face = [x for x in free if x.code == code and x.position & OPEN]
                if face:
                    # A reveal ordinal is not evidence of a second hidden
                    # copy of an already public Pendulum monster.
                    if named[code] != 1 or required[code] != 1 or (mandatory < unknown and code not in face_only):
                        raise ValueError("ambiguous Extra Deck face")
                    obj = face[0]
                else:
                    obj = self.hidden_extra(player,code,used)
                shown[ordinal] = obj
                used.add(obj)
            if code in face_only and (obj is None or not obj.position & OPEN):
                raise ValueError("missing face-up Main Deck Pendulum Monster")
            if obj is None or obj.code not in (0,code) or obj in chosen:
                raise ValueError("conflicting Extra Deck disclosure")
            chosen.append(obj)
        self.extra_shown[player].update(shown)
        for obj,(_,code) in zip(chosen,members):
            obj.code = code
        return chosen

    def reveal_extra(self, player, shown):
        """Use the same synthetic sequences for CONFIRM_CARDS and the
        following MOVE. The entire face-down portion must be displayed.
        Face-up cards may be present at the same time and stay put."""
        pile = self.pile(player, 14)
        if not shown or set(shown) != {i for i, x in enumerate(pile) if not x.position & OPEN}:
            return
        codes = [shown.get(i, x.code) for i, x in enumerate(pile)]
        order = self.slots(player, 14, codes)
        if order is None or not all(codes) or any(i != k for i, k in enumerate(order) if i not in shown):
            return
        pile[:] = [pile[k] for k in order]
        for x, code in zip(pile, codes):
            x.code = code
