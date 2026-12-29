"""Private confirmations whose complete public result is already in this interval."""

from .base import DECK, GRAVE, HAND
from .piles import resolving_link
from .ledger import place


def shown_set(block, player):
    """A set from deck, shown in place and turned back down. The initial
    move and the final cover are anonymous, including after a shuffle."""
    move, put, show, lock, cover = block
    p, zone, index = place(move[3])
    slot = player | zone << 1
    if (p == player and 7 <= zone <= 11 and not index and show[4]
            and move == ["CardMove", 11 << 16, player | DECK << 1, slot, 0]
            and put == ["CardSet", player, zone, 0, 0]
            and show == ["CardFlipTurn", slot | 1 << 14, 1, 4, show[4]]
            and lock == ["CardLockon", player, zone, 2, show[4]]
            and cover == ["CardFlipTurn", slot, 0, 4, 0]):
        return zone


def same_link(s, begin, start, source, uid):
    return (begin >= start + 2 and s.uids[begin-2] == uid
            and s.want[begin-2:begin] == [["ChainRun", *source],
                                        ["ChainStep", source[0], source[1], 0, source[3]]])


def repeated_sets(s, start, end, source, uid):
    """Every completed set still occupies its original slot. Each
    remaining set uses an empty slot before the advertised shuffle."""
    p, at = s.him, s.cursor
    if s.public.said != dict(text=54, mix=[]):
        return False
    begin = at
    while begin >= start+5 and shown_set(s.want[begin-5:begin], p) is not None:
        begin -= 5
    if begin == at or not same_link(s, begin, start, source, uid):
        return False
    seen, mask, remaining, i = set(), 0, 0, begin
    while i+5 <= end and (zone := shown_set(s.want[i:i+5], p)) is not None:
        if mask & 1 << zone:
            return False
        mask |= 1 << zone
        count = s.e("DuelGetCardNum", p, zone)
        if i < at:
            placed = s.uids[i]
            if (not placed or placed == uid or placed in seen or placed != s.uids[i+3]
                    or count != 1 or s.uid(p, zone, 0) != placed or s.e("DuelGetCardFace", p, zone, 0) & 255
                    or s.card(placed) != s.want[i+3][4]):
                return False
            seen.add(placed)
        else:
            if count != 0:
                return False
            remaining += 1
        i += 5
    return (0 < remaining <= s.e("DuelGetCardNum", p, DECK) and i+3 <= end
            and s.want[i:i+3] == [["MonstShuffle", p, mask, 0, 0], ["DeckShuffle", p, 0, 0, 0],
                                  ["ChainEnd", *source]])


def remaining_hand(s, end):
    """Compare the exact ordered survivors against our next observation.
    Do not infer identity across a hand shuffle or a new arrival."""
    p = s.me
    hand = s.pile(p, HAND)
    if (not hand or not all(hand) or len(set(hand)) != len(hand)
            or s.e("DuelGetCardNum", p, HAND) != len(hand)
            or any(s.uid(p, HAND, i) != u for i, u in enumerate(hand))):
        return False
    cards = [s.card(u) for u in hand]
    for view, a, b, c, mid in s.want[s.cursor:end]:
        if view == "HandShuffle" and a == p:
            return False
        if view != "CardMove":
            continue
        if place(c)[:2] == (p, HAND):
            return False
        if place(b)[:2] == (p, HAND):
            index = place(b)[2]
            if not mid or index >= len(cards) or cards.pop(index) != mid:
                return False
    board = s.asked[s.next]["said"][0]["frame"]["board"]
    return (board["my_player"] == p and board["counts"][p][HAND] == len(cards)
            and sorted((x["index"], x["card_id"]) for x in board["cards"]
                       if x["player"] == p and x["locate"] == HAND) == list(enumerate(cards)))


def hand_return(s, start, end, source, uid):
    """A public payment, lock on our hand slot and return to deck.
    Confirm the resulting hand before choosing the private alternative."""
    p, at = s.me, s.cursor
    if (s.public.said != dict(text=58, mix=[]) or at+4 > end
            or not same_link(s, at-3, start, source, uid)):
        return False
    first, second, reset, lock, move, shuffle, finish = s.want[at-3:at+4]
    if (reset != ["DeckShuffle", s.him, 0, 0, 0]
            or any(row[:2] != ["CardMove", 0] or not row[4] or not row[3] >> 14 & 1
                   or place(row[3])[:2] != (s.him, GRAVE) for row in (first, second))
            or sorted((place(first[2])[:2], place(second[2])[:2])) != [(s.him, HAND), (s.him, DECK)]
            or place(second[3])[2] != place(first[3])[2]+1):
        return False
    # Only use the two face-up arrivals in the public graveyard. Never
    # consult the contents of the hand or deck they came from.
    grave = s.pile(s.him, GRAVE)
    paid = s.uids[at-3:at-1]
    if (len(grave) < 2 or len(grave) != s.e("DuelGetCardNum", s.him, GRAVE)
            or not all(paid) or len(set(paid)) != 2 or uid in paid or grave[-2:] != paid
            or place(first[3])[2] != len(grave)-2 or any(
                s.uid(s.him, GRAVE, place(row[3])[2]) != u or s.card(u) != row[4]
                for u, row in zip(paid, (first, second)))):
        return False
    index = place(move[2])[2]
    return (lock == ["CardLockon", p, HAND | index << 8, 1, 0]
            and move == ["CardMove", 0, p | HAND << 1 | index << 6, p | DECK << 1, move[4]]
            and shuffle == ["DeckShuffle", p, 0, 0, 0]
            and finish == ["ChainEnd", *source] and remaining_hand(s, end))


def confirmed(s, uid, mix):
    """Only the visible actor of the resolving link can continue it."""
    if (not 0 < uid < 65536 or len(mix) != 2 or mix[0] not in ([1, 38], [1, 122])
            or s.waiting != ("RunDialog", 3, 1, uid, s.him) or s.next >= len(s.asked)):
        return False
    source = resolving_link(s.public, s.him)
    if not source or s.public.activating or s.public.locked:
        return False
    _, z, k, card = source
    if (not 0 <= z < 7 or mix[1] != [5, card] or s.public.chain[k-1].get("uid") != uid
            or s.uid(s.him, z, 0) != uid or not s.e("DuelGetCardFace", s.him, z, 0) & 255
            or s.card(uid) != card):
        return False
    at, end = s.cursor, s.asked[s.next]["end"]
    start = s.asked[s.next-1]["end"] if s.next else 0
    if not 0 <= start <= at < end <= len(s.want) or at > len(s.uids):
        return False
    proof = repeated_sets if mix[0] == [1, 38] else hand_return
    return proof(s, start, end, source, uid)
