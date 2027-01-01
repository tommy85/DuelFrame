"""Private confirmations whose complete public result is already in this interval."""

from . import engine as d
from .base import DECK, GRAVE, HAND, OUT
from .piles import current, resolving_link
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
            or not any(row[2] == s.him | DECK << 1 for row in (first, second))
            or any(row[2] != s.him | DECK << 1 and (row[2] >> 14 or place(row[2])[:2] != (s.him, HAND))
                   for row in (first, second))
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


def higher_links(s, start, stop, number):
    """After a destruction, follow the existing chain down to number."""
    chain = s.public.chain
    expected, running, applied = None, False, False
    for i in range(start, stop):
        kind, owner, zone, n, mid = s.want[i]
        if kind in ("TurnChange", "PhaseChange", "DuelStart", "DuelEnd"):
            return False
        if not kind.startswith("Chain"):
            continue
        if kind == "ChainStep":
            if not running or applied or n:
                return False
            applied = True
            n = expected
        elif (kind not in ("ChainRun", "ChainEnd") or expected is None and kind != "ChainEnd"
              or expected is not None and (n != expected or running != (kind == "ChainEnd"))):
            return False
        if not number < n <= len(chain):
            return False
        link = chain[n-1]
        if (link.get("player") not in (0,1) or not mid or link.get("card") != mid
                or link.get("zone") != zone or owner != link["player"]*257):
            return False
        if kind != "ChainStep":
            if not s.uids[i] or link.get("uid") != s.uids[i]:
                return False
            running, applied = kind == "ChainRun", False
            expected = n if running else n-1
    return expected == number and not running


def departed_source(s, start, source, uid):
    """The link survives the departure of its original monster.

    A new occupant, even an identical copy, is not its source. Verify
    the public field exit and the entire visible stay in the graveyard.
    """
    _, zone, number, mid = source
    p = s.him
    if (not getattr(s, "arrivals", None) or uid & 1 != p
            or len(s.public.chain) <= number):
        return False
    stay = s.seat.stays.get(uid)
    if not stay or stay[1:] != (p, GRAVE, mid):
        return False
    entry = stay[0]
    at = s.arrivals.entered.get(entry, 0) - 1
    if (not start <= at < s.cursor-5 or not s.arrivals.movement.get(entry)
            or s.arrivals.movement[entry] != s.seat.pile_entry.get(uid)
            or s.uids[at] != uid or s.want[at][:3] != ["CardMove", 6<<16, p | zone<<1 | 1<<14]
            or s.want[at][4] != mid or not s.want[at][3] >> 14 & 1
            or place(s.want[at][3])[:2] != (p, GRAVE)):
        return False
    if not higher_links(s, at+1, s.cursor-5, number):
        return False
    grave = s.pile(p, GRAVE)
    if grave.count(uid) != 1 or s.uid(p, GRAVE, grave.index(uid)) != uid:
        return False
    # The original destination was the top at that instant. A subsequent
    # revival can change the current slot but not that arrival number.
    size = len(grave)
    for i in range(s.cursor-1, at, -1):
        kind, _, old, new, _ = s.want[i]
        if kind != "CardMove":
            continue
        if s.uids[i] == uid:
            return False
        if place(new)[:2] == (p, GRAVE):
            size -= 1
            if size < 1 or place(new)[2] != size:
                return False
        if place(old)[:2] == (p, GRAVE):
            if place(old)[2] > size:
                return False
            size += 1
    return s.want[at][3] == p | GRAVE<<1 | (size-1)<<6 | 1<<14


def confirmed(s, uid, mix):
    """Only the visible actor of the resolving link can continue it."""
    if (not 0 < uid < 65536 or len(mix) != 2 or mix[0] not in ([1, 38], [1, 122])
            or s.waiting != ("RunDialog", 3, 1, uid, s.him) or s.next >= len(s.asked)):
        return False
    source = resolving_link(s.public, s.him)
    if not source or s.public.activating or s.public.locked:
        return False
    _, z, k, card = source
    if not 0 <= z < 7 or mix[1] != [5, card] or s.public.chain[k-1].get("uid") != uid:
        return False
    at, end = s.cursor, s.asked[s.next]["end"]
    start = s.asked[s.next-1]["end"] if s.next else 0
    if not 0 <= start <= at < end <= len(s.want) or at > len(s.uids):
        return False
    if s.uid(s.him, z, 0) == uid:
        if not s.e("DuelGetCardFace", s.him, z, 0) & 255:
            return False
    elif mix[0] != [1, 122] or not departed_source(s, start, source, uid):
        return False
    if s.card(uid) != card:
        return False
    proof = repeated_sets if mix[0] == [1, 38] else hand_return
    return proof(s, start, end, source, uid)


def face(s, p, z, index, instance, card):
    return bool(instance and card and s.uid(p, z, index) == instance
                and s.e("DuelGetCardFace", p, z, index) & 255 and s.card(instance) == card)


def placement_copy(s, at, uid, card):
    """The deck reservation is local. A displayed identity or known
    position takes precedence. A second unpinned copy of the publicly
    arriving name can prove use without changing either instance.
    """
    p = s.him
    reserved = s.held_by_row.get(at)
    deck = s.pile(p,DECK)
    if (uid & 1 != p or not reserved or reserved & 1 != p or uid not in deck
            or reserved not in deck or s.whose(at) not in (0,uid)):
        return False
    if uid == reserved:
        return True
    pins = s.reserved_order()
    return all(u not in pins and u not in s.shown and u not in s.public.shown[DECK][p] and s.card(u) == card
               and s.real(u) in (0,card) for u in (uid,reserved))


def visible_origin(s, at):
    """MD may display the selected stay at the top of a public pile.
    Never substitute the local top for a missing or contradictory stay.
    """
    _,_,src,_,name = s.want[at]
    p,z,i = place(src)
    if (not name or src >> 14 != 1 or p != s.him or z not in (GRAVE,OUT)
            or i >= s.e("DuelGetCardNum",p,z)):
        return False
    if getattr(s,"arrivals",None) and (proof := s.arrivals.by_row.get(at)):
        if proof[1:] != (p,z,name) or not (uid := current(s,at)):
            return False
        pile = s.pile(p,z)
        if (len(pile) != s.e("DuelGetCardNum",p,z) or pile.count(uid) != 1
                or i != len(pile)-1 and pile[i] != uid):
            return False
        i = pile.index(uid)
    else:
        uid = s.uid(p,z,i)
    return face(s,p,z,i,uid,name)


def placement_declined(s):
    """A confirmed return to hand ends the link without a placement."""
    p, at = s.him,s.cursor
    if (s.waiting != ("RunDialog",3,784,0,p) or s.e.waiting != s.waiting
            or s.next >= len(s.asked) or s.public.activating or s.public.locked):
        return False
    start = s.asked[s.next-1]["end"] if s.next else 0
    end = s.asked[s.next]["end"]
    source = resolving_link(s.public,p)
    if (not source or not (actor := s.public.chain[source[2]-1].get("uid"))
            or not 0 <= start < at <= len(s.uids) or not at+3 <= end <= len(s.want)
            or not same_link(s,at,start,source,actor)):
        return False
    move, show, finish = s.want[at:at+3]
    if move[:2] != ["CardMove",0] or place(move[3])[:2] != (p,HAND):
        return False
    index = s.e("DuelGetCardNum",p,HAND)
    return (move == ["CardMove",0,move[2],p | HAND<<1 | index<<6,move[4]]
            and show == ["CardLockon",p,HAND | index<<8,2,move[4]]
            and finish == ["ChainEnd",*source] and visible_origin(s,at))


def field_placement(s, uid, mix):
    """The mixed dialog names an incoming Field Spell. Plain 784 instead
    asks before the card is selected and also covers other Spell/Trap
    Zones. Only a public movement identifies that incoming card.
    """
    p, at = s.him, s.cursor
    named = mix is not None
    if named:
        if (not 0 < uid < 65536 or s.waiting != ("RunDialog",3,1,uid,p)
                or len(mix) != 2 or mix[0] != [1,784]):
            return False
    elif uid or s.waiting != ("RunDialog",3,784,0,p):
        return False
    if (s.e.waiting != s.waiting or s.next >= len(s.asked)
            or s.public.activating or s.public.locked):
        return False
    source = resolving_link(s.public,p)
    if not source or not (actor := s.public.chain[source[2]-1].get("uid")) or uid == actor:
        return False
    start = s.asked[s.next-1]["end"] if s.next else 0
    end = s.asked[s.next]["end"]
    if not (0 <= start < at <= len(s.uids) and at+2 <= end <= len(s.want)):
        return False
    close = at + int(s.want[at][:2] == ["CardMove",0])
    if close+2 > end:
        return False
    move = s.want[close]
    side,zone,_ = place(move[3])
    slot = side | zone << 1 | 1 << 14
    card = move[4]
    if (not card or not 7 <= zone < HAND or zone != 12 and (named or close != at)
            or move != ["CardMove",13<<16,move[2],slot,card]):
        return False
    origin = place(move[2])
    if origin[0] != p or origin[1] not in (DECK,HAND,GRAVE,OUT):
        return False
    if origin[1] == DECK:
        if move[2] != p | DECK<<1 or not s.e("DuelGetCardNum",p,DECK):
            return False
    elif named or origin[2] >= s.e("DuelGetCardNum",*origin[:2]):
        return False
    elif origin[1] == HAND:
        if move[2] >> 14:
            return False
    elif not visible_origin(s,close):
        return False
    begin = at
    if origin[1] == HAND and s.want[at-1] == ["HandShuffle",p,0,0,0]:
        # A public return to hand can include a reveal. Its index is
        # valid only until the shuffle. The placement has its own index.
        begin -= 1
        if begin > start and s.want[begin-1][0] == "CardLockon":
            begin -= 1
        if begin <= start:
            return False
        returned = s.want[begin-1]
        who, pile, i = place(returned[3])
        if (returned[:2] != ["CardMove",0] or (who,pile) != (p,HAND)
                or not returned[4] or returned[3] >> 14 or i >= s.e("DuelGetCardNum",p,HAND)
                or begin != at-1 and s.want[begin] != ["CardLockon",p,HAND | i<<8,2,returned[4]]):
            return False
    while begin > start and s.want[begin-1][0] == "CardMove":
        begin -= 1
    if not same_link(s,begin,start,source,actor):
        return False
    finish = close+1
    if origin[1] == DECK or s.want[finish][0] == "DeckShuffle":
        if s.want[finish] != ["DeckShuffle",p,0,0,0]:
            return False
        finish += 1
    if finish >= end or s.want[finish] != ["ChainEnd",*source]:
        return False
    if named and (mix[1] != [d.INS_CARD,card] or not placement_copy(s,close,uid,card)):
        return False
    count = s.e("DuelGetCardNum",side,zone)
    if close == at:
        return count == 0
    old = s.want[at]
    if count != 1 or old[2] != slot:
        return False
    prior = s.uid(side,12,0)
    if not prior:
        return False
    # A player may have put their Field Spell on the other side.
    # Its owner receives the departure, regardless of its controller.
    owner = prior & 1
    pile = place(old[3])[1]
    if pile not in (GRAVE,OUT):
        return False
    size = s.e("DuelGetCardNum",owner,pile)
    return (prior != uid and face(s,side,12,0,prior,old[4])
            and old == ["CardMove",0,slot,owner | pile<<1 | size<<6 | 1<<14,old[4]])


def paid_before_response(s, source, index, effect):
    """At ChainSet several prompts can see exactly the same state.
    Keep the entire cost together. Validate every intervening prompt
    until the first interval with a nonempty public log is reached."""
    _, zone, number, card = source
    p, end = s.him, s.cursor-3
    for j in range(s.next-1, -1, -1):
        q = s.asked[j]
        start = s.asked[j-1]["end"] if j else 0
        if q["end"] != end or not q.get("said") or not 0 <= start <= end:
            return False
        offset = start
        for block in q["said"]:
            facts = block["facts"]
            board = block["frame"]["board"]
            links = facts["chain"]
            if (facts["log_at"] != offset or facts["log"] != s.want[offset:end]
                    or facts["activating"] or facts["locked"] or facts["resolving"]
                    or len(links) != number or any(x["number"] != k or x["state"] for k, x in enumerate(links, 1))
                    or links[-1] != dict(player=p, zone=zone, number=number, card=card, effect=effect,
                                         state=0, now=[p, OUT, index], targets=[])
                    or board["my_player"] != s.me or board["counts"][p][OUT] != index+1
                    or [(x["card_id"], x["face_up"]) for x in board["cards"]
                        if (x["player"], x["locate"], x["index"]) == (p, OUT, index)] != [(card, True)]):
                return False
            offset = end
        if start != end:
            return start <= end-3
    return False


def place_another(s, mid, source, uid, start, end):
    """A pair of face-up placements including at least one from deck. The actor left
    the field as cost, so check its current banished instance."""
    p, at = s.him, s.cursor
    if (not 0 <= source[1] < 7 or at < 6 or at+3 > end or uid & 1 != p
            or not same_link(s, at-1, start, source, uid)):
        return False
    action, cost, announced = s.want[at-6:at-3]
    first, second, shuffle, close = s.want[at-1:at+3]
    origin = p | source[1] << 1 | 1 << 14
    who, zone, i = place(cost[3])
    active = s.public.chain[source[2]-1]
    effect = active.get("effect")
    if (not effect or active.get("targets") != [] or action[3] != effect << 16
            or s.e("DuelGetCardNum", p, OUT) != i+1
            or (at-6 < start and (start != at-3 or not paid_before_response(s, source, i, effect)))):
        return False
    if (action[:3] != ["CardHappen", origin, source[3]] or action[4] != source[3]
            or cost[2] not in (origin, origin | 1 << 15)
            or cost != ["CardMove", 1 << 24, cost[2], p | OUT << 1 | i << 6 | 1 << 14, source[3]]
            or announced != ["ChainSet", *source] or s.uids[at-6:at-3] != [uid]*3
            or not face(s, who, zone, i, uid, source[3]) or not mid or first[4] != mid
            or shuffle != ["DeckShuffle", p, 0, 0, 0] or close != ["ChainEnd", *source]):
        return False
    deck = p | DECK << 1
    if deck not in (first[2], second[2]):
        return False
    for row in first, second:
        z = place(row[3])[1]
        owner, pile, position = place(row[2])
        if (not 7 <= z <= 11 or not row[4]
                or row != ["CardMove", 13 << 16, row[2], p | z << 1 | 1 << 14, row[4]]):
            return False
        if row[2] != deck and ((owner, pile) != (p, HAND) or row[2] >> 14
                               or position >= s.e("DuelGetCardNum", p, HAND) + int(row is first)):
            return False
    a, b = place(first[3])[1], place(second[3])[1]
    return (a != b and s.uids[at-1] & 1 == p and s.uids[at-1] != uid
            and face(s, p, a, 0, s.uids[at-1], mid)
            and not s.e("DuelGetCardNum", p, b)
            and (second[2] != deck or s.e("DuelGetCardNum", p, DECK) > 0))


def generated_summons(s, mid, source, uid, start, end):
    """Each generated monster arrives in a separate empty zone without
    leaving a pile. Confirm the completed summons and the whole suffix."""
    p, at = s.him, s.cursor
    if not 7 <= source[1] <= 11 or not face(s, p, source[1], 0, uid, source[3]):
        return False
    begin = at
    while begin >= start+2 and s.want[begin-2][0] == "RunSpSummon" and s.want[begin-1][0] == "CutinSuccess":
        begin -= 2
    if begin == at or not same_link(s, begin, start, source, uid):
        return False
    seen, zones, i = {uid}, set(), begin
    while i+2 <= end and s.want[i][0] == "RunSpSummon":
        arrival, success = s.want[i:i+2]
        z = place(arrival[1])[1]
        if (not 0 <= z < 5 or z in zones or arrival != ["RunSpSummon", p | z << 1 | 3 << 14, 0, 0, mid]
                or success != ["CutinSuccess", p, 0, p << 12 | 5, mid]):
            return False
        zones.add(z)
        if i < at:
            new = s.uids[i]
            if new & 1 != p or new in seen or new != s.uids[i+1] or not face(s, p, z, 0, new, mid):
                return False
            seen.add(new)
        elif s.e("DuelGetCardNum", p, z):
            return False
        i += 2
    return at < i < end and s.want[i] == ["ChainEnd", *source]


def finished_transfers(s):
    """A repeated list may collect several choices before emitting any
    movement. Match each public arrival with the corresponding committed
    local choice. The deck index is private and never compared."""
    p,at = s.him,s.cursor
    more = ("RunDialog",3,83,0,p)
    selection = ("RunList",p,6,0,p)
    if (s.waiting!=more or s.e.waiting!=more or s.next>=len(s.asked)
            or s.public.said!=dict(text=58,mix=[]) or s.public.activating or s.public.locked
            or s.e.dialog()["mix"]!=[[1,113],[8,1]] or not (link:=resolving_link(s.public,p))):
        return False
    q = s.asked[s.next]
    end = q["end"]
    if not 0<=at<end<=len(s.want) or not q.get("said"):
        return False
    packet = q["said"][0]
    f = packet["facts"]
    base = f.get("log_at")
    if (type(base) is not int or not 0<=base<=at or f.get("log")!=s.want[base:end]
            or not q.get("ask") or f.get("ask")!=q["ask"] or packet["frame"]["board"].get("my_player")!=s.me):
        return False
    actor = s.public.chain[link[2]-1].get("uid")
    boundary = next((k+1 for k in range(at-1,base-1,-1) if s.want[k][0] in
                     ("ChainRun","ChainStep","ChainSet","ChainEnd","PhaseChange","TurnChange")),0)
    if not actor or s.card(actor)!=link[3] or not same_link(s,boundary,base,link,actor):
        return False
    picks,expected = [],selection
    for point in reversed(s.stack):
        if point.cursor!=at or point.next!=s.next:
            break
        if point.waiting not in (selection,more):
            break
        if point.waiting!=expected or not 1<=point.n<=len(point.ways) or not point.applied:
            return False
        calls = point.ways[point.n-1]
        if not calls or tuple(calls) not in point.applied:
            return False
        if point.waiting==more:
            if calls!=[("DuelDlgSetResult",1)]:
                return False
            expected = selection
            continue
        if len(calls[-1])!=2:
            return False
        i = calls[-1][1]
        if (type(i) is not int or not 0<=i<len(point.offer) or point.offer.count(point.offer[i])!=1
                or calls!=[("DuelListSetCardExData",i,1),("DuelListSetIndex",i)]):
            return False
        picks.append(point.offer[i])
        expected = more
    if expected!=more:
        return False
    picks.reverse()
    stop = at+len(picks)
    if (stop+2>end or s.want[stop:stop+2]!=[["DeckShuffle",p,0,0,0],["ChainEnd",*link]]
            or not all(picks) or len(set(picks))!=len(picks) or actor in picks):
        return False
    deck = s.pile(p,DECK)
    if (not all(deck) or len(set(deck))!=len(deck) or len(deck)!=s.e("DuelGetCardNum",p,DECK)
            or not set(picks).issubset(deck) or s.public.shown[DECK][p]):
        return False
    grave = s.e("DuelGetCardNum",p,GRAVE)
    for k,u in enumerate(picks):
        if (u&1!=p or not s.card(u) or grave+k>=255
                or s.want[at+k]!=["CardMove",0,p|DECK<<1,p|GRAVE<<1|(grave+k)<<6|1<<14,s.card(u)]):
            return False
    with d.aside(s.e):
        seen = []
        d.after(s.e,[("DuelDlgSetResult",0)],seen,stop_at="ChainEnd")
        events = [r for r in seen if r[0]!="CardUpdate" and r!=("DeckReset",p,DECK,0)]
        if events[len(picks):]!=[("DeckShuffle",p,0,0),("ChainEnd",p*257,link[1],actor<<16|link[2])]:
            return False
        return all(v=="CardMove" and uid==picks[k] and src&~(255<<6)==s.want[at+k][2]
                   and dst==s.want[at+k][3] for k,(v,uid,src,dst) in enumerate(events[:len(picks)]))


def another(s, kind, mix):
    """The public continuation text identifies the previous card. It
    does not, by itself, say that another card was actually chosen."""
    if (kind not in (35, 93) or s.waiting != ("RunDialog", 3, kind, 0, s.him)
            or len(mix) != 2 or mix[0] != [1, 327] or len(mix[1]) != 2 or mix[1][0] != 5
            or not mix[1][1] or s.next >= len(s.asked) or s.public.activating or s.public.locked):
        return False
    source = resolving_link(s.public, s.him)
    if not source or not (uid := s.public.chain[source[2]-1].get("uid")):
        return False
    start = s.asked[s.next-1]["end"] if s.next else 0
    end = s.asked[s.next]["end"]
    if not 0 <= start < s.cursor < end <= len(s.want) or s.cursor > len(s.uids):
        return False
    if kind == 35:
        return generated_summons(s, mix[1][1], source, uid, start, end)
    if kind == 93 and s.public.said == dict(text=450, mix=[]):
        return place_another(s, mix[1][1], source, uid, start, end)
    return False
