"""The cards of a duel where YGOPro has them.

Master Duel and YGOPro number the zones each in their own way, and a card in a hand or a pile may have another place in one than in
the other. This keeps the cards as a client of YGOPro's knows them. It is asked by Master Duel's places, a player, a zone and an
index, and gives YGOPro's: player, location, sequence, position; a material's position is its place among those of its monster.
"""

from __future__ import annotations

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


def spot(zone):
    """A zone's location, and the sequence there where it holds one card."""
    return (MZONE, zone) if zone < 7 else (SZONE, zone - 7) if zone < 13 else (PILES[zone], None)


class Field:
    def __init__(self, first):
        self.first = first  # Master Duel's number of the player who goes first, who is YGOPro's player 0
        self.zones, self.piles = {}, {(p, location): [] for p in (0, 1) for location in PILES.values()}
        self.left = {}  # the monster that left a zone last: its materials go after it, each on its own
        self.promoted = {}  # public pile order when MD has raised one of several same-print cards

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
            cards = next((x.under for x in hosts if any(y.code == code for y in x.under)), hosts[0].under if hosts else [])
            index -= 1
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
        elif pile is not None:
            del pile[sequence]
            order = self.promoted.get((player, location))
            if order is not None and card in order:
                order.remove(card)
        else:
            del self.zones[player, location, sequence]
            if card.under:
                self.left[player ^ self.first, sequence] = card
        return at

    def put(self, card, player, zone, position, bottom=False):
        """Puts a card that is nowhere to a place, and returns that: on top of a deck or at its bottom, at the end of a pile, but
        before the face-up cards of an Extra Deck where it lies face-down."""
        location, sequence = spot(zone)
        player, card.position = player ^ self.first, position
        if sequence is not None:
            self.zones[player, location, sequence] = card
        else:
            pile = self.piles[player, location]
            at = 0 if bottom else len(pile)
            if location == EXTRA and position != OPEN:
                at -= sum(x.position == OPEN for x in pile)
            pile.insert(at, card)
            order = self.promoted.get((player, location))
            if order is not None:
                order.insert(at, card)
        return self.place(card)

    def attach(self, card, host):
        """Puts a card under a monster, and returns where it was and where it is."""
        was = self.take(card)
        host.under.append(card)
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
        """A display index in a hidden Extra Deck lasts only for that
        display. Preserve an earlier public identity in its SDK slot.
        Different rows of one display require different objects."""
        return next((x for name in (code, 0) for x in self.pile(player, 14)
                     if x.code == name and x not in used and not x.position & OPEN), None)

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
