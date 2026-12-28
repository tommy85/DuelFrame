"""Short-lived constraints on anonymous cards in the private simulator.

Printed names in a visible menu or a recorded event never come from here.
The ledger, saved answers and both players' observable state are unchanged.
"""

import ctypes as C

from .base import DECK, DISTINCT_MONSTER, EXTRA, FUSION_LEVELS, GRAVE, HAND, LARGE, LOW, MONSTER, TRAP
from .ledger import place


def comparison_over(s, at, end):
    """Each player exposed a deck card, both cards left and the two
    shuffles end this link. No further comparison is pending."""
    if at < 6 or at + 3 > end or not s.public.resolving:
        return False
    first, second, finish = s.want[at:at+3]
    links = [x for x in s.public.chain if x["number"] == s.public.resolving]
    if (first[:2] != ["DeckShuffle", s.me] or second[:2] != ["DeckShuffle", s.him]
            or finish[0] != "ChainEnd" or finish[3] != s.public.resolving or len(links) != 1
            or (links[0]["state"], links[0]["player"], links[0]["zone"], links[0]["card"]) !=
               (1, finish[1] & 1, finish[2], finish[4])):
        return False
    mine, other, a, b, start, done = s.want[at-6:at]
    if (mine[:4] != ["CardLockon", s.me, DECK, 2] or other[:4] != ["CardLockon", s.him, DECK, 2]
            or not mine[4] or not other[4] or start[0] != "LifeDamage" or start[2] >= 0
            or start[3:] != [1, 0] or done != [*start[:3], 0, 0]):
        return False
    shown = {s.me: mine[4], s.him: other[4]}
    for view, reason, origin, dest, name in (a, b):
        player, zone, index = place(origin)
        if (view != "CardMove" or zone != DECK or index or player not in shown or not origin >> 14 & 1
                or name and name != shown[player] or place(dest)[0] != player):
            return False
        if player == start[1]:
            if place(dest)[1] != GRAVE or name != shown[player] or reason >> 16 & 255 != 6:
                return False
        elif place(dest)[1] != HAND or reason >> 16 & 255 != 11:
            return False
        del shown[player]
    return start[1] in (0, 1)


def payment(s, at, end):
    """Match the public fee to the announced field effect and link.
    Eligibility can be checked as the preceding phase or summon ends,
    before the command itself, and while selecting its payment."""
    row = s.want[at]
    if row[0] in ("PhaseChange", "CutinSuccess"):
        if at + 1 >= end or row[1] & 1 != s.him:
            return None
        at += 1
        if s.want[at][0] != "CardHappen":
            return None
    elif row[0] == "CardMove" and row[1] >> 24 & 1:
        if not at:
            return None
        at -= 1
    n = s.activation_at(at)
    if n is None or n + 3 > end:
        return None
    effect, cost, link = s.want[n:n+3]
    p, z, index = place(effect[1])
    if (p != s.him or z >= HAND or index or not effect[1] >> 14 & 1 or not effect[3] >> 16
            or not effect[4] or cost[0] != "CardMove" or not cost[1] >> 24 & 1
            or place(cost[2])[0] != p or place(cost[3])[:2] != (p, GRAVE)
            or link[0] != "ChainSet" or link[1] & 1 != p or link[2] != z or link[4] != effect[4]
            or link[3] != len(s.public.chain) + 1):
        return None
    # A spell activated from the hand has not yet reached its destination.
    location = place(s.want[at][2]) if n > at and s.want[at][0] == "CardMove" else (p, z, index)
    uid = s.uid(*location)
    if not uid or s.card(uid) != effect[4] or row[0] == "CutinSuccess" and row[4] != effect[4]:
        return None
    if row[0] == "CutinSuccess" and (not s.cursor or s.want[s.cursor-1][0] not in ("RunSummon", "RunSpSummon")
            or place(s.want[s.cursor-1][1]) != (p, z, index)):
        return None
    if n < s.cursor and (s.public.activating or {}).get("uid") != uid:
        return None
    payer_slot = place(cost[2])
    # The cost slot is reported after the spell has left the hand.
    if payer_slot[1] == HAND:
        payer_slot = s.was(payer_slot, n + 1 - s.cursor)
    payer = s.uid(*payer_slot)
    if (not payer or payer == uid or not cost[4] or s.card(payer) != cost[4]
            or place(cost[3])[2] != s.e("DuelGetCardNum", p, GRAVE)):
        return None
    return z, cost


def paid_link(paid, debit, link, player, zone, card):
    """Both halves of the same LP payment, followed by link one."""
    return (paid[0] == "LifeDamage" and paid[1] == player and paid[2] < 0 and paid[3:] == [513, 0]
            and debit == ["LifeDamage", player, paid[2], 512, 0]
            and link[0] == "ChainSet" and link[1] & 1 == player and link[2:] == [zone, 1, card])


def first_source(s, player, zone, card):
    if s.public.chain or s.public.resolving:
        return False
    uid = s.uid(player, zone, 0)
    announced = s.public.activating
    return bool(uid and s.card(uid) == card and (not announced or announced.get("uid") == uid))


def paid_flip(s, at, end):
    """A continuous trap can activate a search at the same time as it
    is flipped. The public cost proves eligibility, even if its search
    cannot be evaluated on anonymous cards."""
    start = end - 5
    if start < 0 or not start <= at <= start+2 or end > len(s.want):
        return False
    flip, effect, paid, debit, link = s.want[start:end]
    player, zone, index = place(flip[1])
    if (player != s.him or not 7 <= zone < HAND or index or not flip[1] >> 14 & 1
            or flip[0] != "CardFlipTurn" or flip[2:4] != [1, 0] or not flip[4]
            or effect != ["CardHappen", flip[1], flip[4], 0, flip[4]]
            or not paid_link(paid, debit, link, player, zone, flip[4])):
        return False
    return first_source(s, player, zone, flip[4])


def prior_fusion(s, at, end):
    """A confirmed grave target may require an eligible Extra Deck
    monster before the target can even appear. A previous public Fusion
    Summon by this same effect supplies a temporary compatibility class.
    No named card is added to the opponent's recorded deck."""
    start = end - 5
    if start < 0 or not start <= at < end-1 or end > len(s.want):
        return None
    effect, paid, debit, lock, link = s.want[start:end]
    p, z, index = place(effect[1])
    if (effect[0] != "CardHappen" or p != s.him or z >= 7 or index or not effect[1] >> 14 & 1
            or not effect[4] or not effect[3] >> 16 or effect[2] != effect[4]
            or not paid_link(paid, debit, link, p, z, effect[4])
            or lock[0] != "CardLockon" or lock[1] != p or lock[2] & 255 != GRAVE or lock[3:] != [0, 0]
            or not first_source(s, p, z, effect[4]) or not s.asked[s.next].get("said")):
        return None
    q = s.asked[s.next]["said"][0]
    chain = q["facts"]["chain"]
    top = lock[2] >> 8
    if (len(chain) != 1 or chain[0]["number"] != 1 or chain[0]["state"] or chain[0]["card"] != effect[4]
            or chain[0]["zone"] != z or chain[0]["player"] != p or chain[0]["effect"] != effect[3] >> 16
            or chain[0]["targets"] != [[p, GRAVE, top]]):
        return None
    pile = [s.card(u) for u in s.pile(p, GRAVE)]
    visible = sorted((x["index"], x["card_id"]) for x in q["frame"]["board"]["cards"]
                     if (x["player"], x["locate"]) == (p, GRAVE) and x["face_up"])
    if (len(pile) != top+1 or visible != list(enumerate(pile)) or not pile[-1] or pile.count(pile[-1]) != 1):
        return None
    for i in range(start-1, 3, -1):
        finish = s.want[i]
        if finish[0] != "ChainEnd" or finish[1] & 1 != p or finish[4] != pile[-1]:
            continue
        move, summon, success = s.want[i-3:i]
        step = i-4
        while step >= 0 and s.want[step][0] == "CardMove":
            step -= 1
        if (step >= 0 and s.want[step] == ["ChainStep", finish[1], finish[2], 0, finish[4]]
                and move[:2] == ["CardMove", 3 << 16] and place(move[2])[:2] == (p, EXTRA)
                and place(move[3])[0] == p and place(move[3])[1] < 7 and move[4]
                and summon == ["RunSpSummon", move[3], 0, 0, move[4]] and success[:2] == ["CutinSuccess", p]
                and success[3] & 0x800 and success[4] == move[4]):
            return move[4]
    return None


def constraints(s):
    """Return local witness classes only for the current public event."""
    if s.next >= len(s.asked):
        return {}
    at, end = s.cursor, s.asked[s.next]["end"]
    if not 0 <= at < end <= len(s.want):
        return {}
    p = s.him

    def anonymous(zone, default):
        shown = s.public.shown[zone][p]
        pile = s.pile(p, zone)
        if len(set(pile)) != len(pile):
            return []
        def unrestricted(uid):
            way = s.way(uid)
            return not way or not (s.book.must(way) or any(s.book.never.get(stay) for stay in s.book.ways[way]))
        return [uid for i, uid in enumerate(pile)
                if uid and uid not in shown and s.card(uid) == default and s.loose(uid)
                and (at, uid) not in s.excluded and unrestricted(uid)
                and (zone == DECK or not s.e("DuelGetCardFace", p, zone, i) & 255)]

    if s.public.resolving:
        if comparison_over(s, at, end):
            # A default monster cannot start another mandatory comparison.
            return {u: TRAP for u in anonymous(DECK, MONSTER)}
        return {}
    if (product := prior_fusion(s, at, end)) and (slots := anonymous(EXTRA, LARGE)):
        return {slots[0]: product}
    paid = payment(s, at, end)
    if paid is None:
        return {}
    source, move = paid
    slot = place(move[2])
    reason = move[1] >> 16 & 255
    if slot[1] == HAND and reason == 10 and DISTINCT_MONSTER:
        # One placeholder repeated through the deck would incorrectly
        # rule out a pair of different names or different Levels.
        deck = anonymous(DECK, MONSTER)
        if len(deck) >= 2:
            return {deck[-1]: DISTINCT_MONSTER}
    if (7 <= source < HAND and reason == 8 and slot[1] < 7 and not slot[2]
            and move[2] >> 14 & 1 and s.e("DuelGetCardFace", *slot) & 255):
        # The public Tribute fixes the Level at the moment it is paid.
        level = s.e.basic(*slot)[9]
        if level in FUSION_LEVELS and (extra := anonymous(EXTRA, LARGE)):
            return {extra[0]: FUSION_LEVELS[level]}
    return {}


def evaluate(s, replace, operation):
    """Revert just our temporary names, including on an exception.
    Keep the actual rule changes and pile movement made by the operation."""
    if not replace:
        return operation()

    def write(names):
        memory = bytearray(C.string_at(s.at, LOW))
        for uid, card in names.items():
            s.rename(memory, uid, card)
        C.memmove(s.at, bytes(memory), LOW)

    original = {u: s.card(u) for u in replace}
    active = getattr(s, "temporary", None)
    if active is not None:
        raise RuntimeError("nested anonymous checks")
    write(replace)
    s.temporary = original
    try:
        return operation()
    finally:
        s.temporary = None
        # A disclosure through name() removes its entry. Preserve any
        # other name the engine has installed itself in the meantime.
        write({u: old for u, old in original.items() if s.card(u) == replace[u]})
