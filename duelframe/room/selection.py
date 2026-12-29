"""Native YGOPro selection order with a reversible mapping to MD rows."""

from . import wire


def ordered(rows, cards, turn, me, stats):
    """Keep distinct entries, including repeated printings and unknown backs.

    The turn player comes first. Pile addresses are absolute SDK addresses,
    independent of the order in which MD displays or promotes the cards.
    Only cards in the selecting player's deck get synthetic sequences.
    """
    def key(pair):
        _, (code, player, loc, index, position) = pair
        if loc & wire.OVERLAY:
            return player != turn, wire.OVERLAY, index, position
        if loc == wire.DECK and player == me:
            if position & wire.OPEN:
                return player != turn, loc, 1, -index
            # A concealed deck displays a sorted menu. No list position
            # can be used to reconstruct the player's future draws.
            info = stats.get(code)
            kind = (info[0] & 7) if info else 0
            level = (info[3] & 255) if kind == 1 else 0
            return player != turn, loc, 0, -kind, level, -code
        if loc in (wire.DECK, wire.GRAVE, wire.REMOVED, wire.EXTRA):
            index = -index
        return player != turn, loc, index

    items = sorted(zip(rows, cards, strict=True), key=key)
    return [row for row, _ in items], deck_sequences([card for _, card in items], me)


def deck_sequences(cards, me, start=0):
    """The core numbers our own deck across both sections of one
    SelectUnselect prompt, without reordering the selected suffix."""
    result = []
    for card in cards:
        if card[1] == me and card[2] == wire.DECK:
            card = (*card[:3], start, card[4])
            start += 1
        result.append(card)
    return result
