"""Short-lived constraints on anonymous cards in the private simulator.

Printed names in a visible menu or a recorded event never come from here.
The ledger, saved answers and both players' observable state are unchanged.
"""

import ctypes as C
from functools import lru_cache

from ..cards import ATTRIBUTES, RACES
from . import engine as d, piles, public_costs, targets
from .base import (
    COUNTER_SAMPLE, COUNTER_TYPES,
    CARD_TYPES, DECK, DISTINCT_MONSTER, EXTRA, FUSION_LEVELS, GRAVE, HAND, LARGE, LOW, MONSTER,
    EXTRA_MONSTERS, FUSION_GROUPS, OUT, PRINTED, SERIES, SYNCHROS, TRAP, TUNERS,
    MONSTER_TRAITS, NORMAL_TRAITS, REFERENCED_FUSIONS, REFERENCED_MONSTERS, XYZ_LISTED, XYZ_PRODUCTS, XYZ_RANKS, Lost,
)
from .ledger import place


def one_trait(a,b):
    """Exactly one of Attribute, Type, Level, ATK and DEF in common."""
    return len(a) == len(b) == 5 and sum(x==y for x,y in zip(a,b)) == 1


@lru_cache(maxsize=None)
def comparison_class(traits):
    """A normal representative used only during a private eligibility
    check. The printed name is never bound to the hand or to the log."""
    return next((mid for mid,values in NORMAL_TRAITS.items() if one_trait(values,traits)),None)


def two_disclosures(s, at, end, *, added=False):
    """One deck card is shown and excluded face down, another is
    shown as it enters the hand. The original hand payment stays hidden."""
    p = s.him
    if (at < 2 or at+7 > end or end > len(s.want)
            or s.next and s.asked[s.next-1]["end"] > at-2
            or s.want[at][:4] != ["CardLockon",p,DECK,2]
            or not (link := piles.resolving_link(s.public,p))
            or s.want[at-2:at] != [["ChainRun",*link],["ChainStep",p*257,link[1],0,link[3]]]):
        return None
    first,paid,add,shown,removed,shuffle,close = s.want[at:at+7]
    old = place(paid[2])
    index = old[2]
    one,two = first[4],shown[4]
    if (one not in MONSTER_TRAITS or two not in MONSTER_TRAITS
            or not one_trait(MONSTER_TRAITS[one],MONSTER_TRAITS[two])
            or paid[:2] != ["CardMove",0] or paid[4] or old[:2] != (p,HAND) or not paid[2] >> 14 & 1
            or add[:3] != ["CardMove",11<<16,p | DECK<<1] or add[4]
            or removed[:3] != ["CardMove",0,p | DECK<<1] or removed[4]
            or shuffle != ["DeckShuffle",p,0,0,0] or close != ["ChainEnd",*link]):
        return None
    hand,out,deck = (s.pile(p,z) for z in (HAND,OUT,DECK))
    size = len(out)-int(added)
    last = len(hand)-1+int(added)
    if (size < 0 or not 0 <= index <= last or len(deck)<2 or not all(hand+out+deck)
            or len(set(hand+out+deck)) != len(hand)+len(out)+len(deck)
            or paid[2] != p | HAND<<1 | index<<6 | 1<<14
            or paid[3] != p | OUT<<1 | size<<6 or removed[3] != paid[3]+64
            or add[3] != p | HAND<<1 | last<<6
            or shown != ["CardLockon",p,last<<8 | HAND,2,two]):
        return None
    if not {one,two} <= {s.card(u) for u in deck if u & 1 == p}:
        return None
    if added:
        # At the second prompt the first revealed card is still in
        # the deck and the old hand payment is face down in exile.
        shown_uids = s.public.shown[DECK][p]
        if (len(shown_uids) != 1 or not any(n == 0 and u == s.uids[at] and u in deck
                                           and u & 1 == p and s.card(u) == one
                                           for u,n in shown_uids.items())
                or s.up(p,size) or out[size] & 1 != p or s.uids[at+1] != out[size]):
            return None
        return out[size],index,one,two
    if hand[index] & 1 != p or s.uid(*old) != hand[index]:
        return None
    return hand[index],index,one,two


def disclosed_index(s, cards):
    if s.next >= len(s.asked) or s.waiting != ("RunList",s.him,6,0,s.him):
        return None
    second = s.public.said == dict(text=51,mix=[])
    if not second and s.public.said != dict(text=293,mix=[]):
        return None
    proof = two_disclosures(s,s.cursor-2 if second else s.cursor,s.asked[s.next]["end"],added=second)
    if not proof:
        return None
    mid = proof[3 if second else 2]
    hits = [i for i,(name,_,_) in enumerate(cards) if name == mid]
    if len(hits) != 1:
        return None
    i, = hits
    _,uid,z = cards[i]
    if (z == DECK and uid and uid & 1 == s.him and uid in s.pile(s.him,DECK)
            and sum(x[1] == uid for x in cards) == 1 and s.card(uid) == mid):
        return i


def eligible_comparison(s, proof):
    uid,index,one,_ = proof
    if ((s.cursor,uid) in s.excluded or s.e("DuelGetHandCardOpen",s.him,index) & 255
            or uid & 1 != s.him):
        return False
    known = s.real(uid)
    if known:
        return (known == s.card(uid) and known in MONSTER_TRAITS
                and one_trait(MONSTER_TRAITS[known],MONSTER_TRAITS[one]))
    original = (getattr(s,"temporary",None) or {}).get(uid,s.card(uid))
    way = s.way(uid)
    return (original == MONSTER and s.loose(uid)
            and not (way and (s.book.must(way) or any(s.book.never.get(k) for k in s.book.ways[way])))
            and comparison_class(MONSTER_TRAITS[one]) is not None)


def comparison_payment(s, calls=None):
    if (not s.waiting or s.waiting[:2] != ("WaitInput",8) or s.waiting[3:] != (0,s.him)
            or s.next >= len(s.asked) or s.public.said != dict(text=341,mix=[])):
        return {}
    end = s.asked[s.next]["end"]
    proof = two_disclosures(s,s.cursor,end)
    if (not proof or calls is not None and calls != [("DuelComDoCommand",s.him,HAND,proof[1],12)]
            or s.public.chain[s.public.resolving-1]["card"] != s.waiting[2]):
        return {}
    uid,index,one,_ = proof
    if s.real(uid) or not eligible_comparison(s,proof):
        return {}
    if (name := comparison_class(MONSTER_TRAITS[one])) and name != MONSTER:
        return {uid:name}
    return {}


def hidden_hand_summon(s):
    """A private hand choice can be followed immediately by a public
    face-down summon. Only the source index and destination are known.
    The preceding hand shuffle disconnects earlier indices.
    """
    p,at = s.him,s.cursor
    if (not 5 <= at < len(s.want) or s.want[at-1] != ["HandShuffle",p,0,0,0]
            or s.next >= len(s.asked) or s.waiting != s.e.waiting
            or s.waiting[:2] != ("WaitInput",8) or s.waiting[3:] != (0,p)
            or s.public.locked or s.public.activating):
        return None
    q = s.asked[s.next]
    if (not at+4 <= q["end"] <= len(s.want) or not q.get("said")
            or s.next and s.asked[s.next-1]["end"] > at-5):
        return None
    f = q["said"][0]["facts"]
    base = f.get("log_at")
    mid = s.waiting[2]
    link = [257*p,HAND,1,mid]
    if (not mid or len(s.public.chain)!=1 or piles.resolving_link(s.public,p) != link
            or s.public.chain[0].get("targets") != []
            or type(base) is not int or not 0 <= base <= at-5 or f.get("log") != s.want[base:q["end"]]):
        return None
    action,start,run,step = s.want[at-5:at-1]
    source = s.public.chain[0].get("uid")
    effect = s.public.chain[0].get("effect")
    if (not source or not effect or s.uids[at-5:at-2] != [source]*3 or s.card(source)!=mid
            or action != ["CardHappen",action[1],mid,effect<<16,mid]
            or place(action[1])[:2] != (p,HAND) or action[1]>>14 != 1
            or start != ["ChainSet",*link] or run != ["ChainRun",*link]
            or step != ["ChainStep",257*p,HAND,0,mid]):
        return None
    move,summon,success,close = s.want[at:at+4]
    old,new = move[2:4]
    owner,zone,i = place(old)
    if (move != ["CardMove",3<<16,old,new,0] or old>>14 or (owner,zone) != (p,HAND)
            or i >= s.e("DuelGetCardNum",p,HAND) or place(action[1])[2] >= s.e("DuelGetCardNum",p,HAND)
            or new>>14 != 2 or place(new)[0]!=p or place(new)[1]>=5 or place(new)[2]
            or s.uid(*place(new)) or summon != ["RunSpSummon",new,0,0,0]
            or success != ["CutinSuccess",p,0,0x84,0] or close != ["ChainEnd",*link]):
        return None
    hand = s.pile(p,HAND)
    if (len(hand)!=s.e("DuelGetCardNum",p,HAND) or source not in hand or not all(hand)
            or len(set(hand))!=len(hand) or any(u&1!=p for u in hand)
            or any(s.uid(p,HAND,k) != u for k,u in enumerate(hand))):
        raise Lost("inconsistent hand at the recorded face-down summon")
    return i


def align_hidden_hand_summon(s):
    """Reserve the observed exit before saving the generated menu.
    If the current occupant is ineligible, only a unique uncommitted
    tail of this shuffle may take its place. Never rename a card.
    """
    i = hidden_hand_summon(s)
    if i is None:
        return False
    p,b,at = s.him,s.book,s.cursor
    hand = s.pile(p,HAND)
    if s.e("DuelComGetCommandMask",p,HAND,i)&d.TARGET:
        return False
    t = b.about[at]
    m = b.mixed[t] if t else None
    if m is None:
        return False
    row,stays = b.shuffles[m]
    source = s.public.chain[0]["uid"]
    if (row != at-1 or len(stays)!=len(hand) or stays[i] != t or b.kind[t]!="n"
            or b.name[t] or hand[i] == source or (at,hand[i]) in s.excluded
            or hand[i] in s.held or s.stay.get(hand[i],-1)>=at
            or hand[i] in s.seat.visible or hand[i] in s.seat.stays
            or [s.owner(b.of[v]) for v in stays] != hand
            or any(s.e("DuelGetHandCardOpen",p,i)&255 or s.e("DuelGetCardFace",p,HAND,i)&255 for i in range(len(hand)))):
        return False
    options = []
    for j,u in enumerate(hand):
        w = b.of[stays[j]]
        if (j == i or u == source or not s.loose(u) or (at,u) in s.excluded
                or u in s.seat.stays or u in s.seat.visible
                or not s.e("DuelComGetCommandMask",p,HAND,j)&d.TARGET):
            continue
        rest = b.ways[w][b.cut(w,m):]
        if not any(b.name[x] or b.kind[x] or b.never.get(x) for x in rest):
            options.append(j)
    if len(options)!=1:
        return False
    j, = options
    expected = hand.copy()
    expected[i],expected[j] = expected[j],expected[i]
    stats = s.stats.copy()
    committed = False
    try:
        s.exchange(p,HAND,i,j)
        if (s.pile(p,HAND) != expected or s.uid(p,HAND,i) != expected[i]
                or not s.e("DuelComGetCommandMask",p,HAND,i)&d.TARGET
                or s.e.waiting != s.waiting or not s.hand_swap(m,stays,hand,i,j)):
            return False
        committed = True
    finally:
        if not committed:
            s.exchange(p,HAND,i,j)
            s.stats.clear()
            s.stats.update(stats)
    s.stats["hand exit bound by the shuffled summon"] += 1
    return True


def anonymous_companions(s, hand, possible, m):
    """An older recording can omit a single hand disclosure. Several
    copies are one anonymous choice only if exchanging them changes no
    observed history or constraint through any subsequent shuffle.
    No identity is inferred from the position of a simulator placeholder.
    """
    book = s.book
    blocked = set(book.excluded)
    for prior in book.excluded.values():
        blocked.update(prior)
    # During a replay the ledger may already contain later observations.
    # They can disprove interchangeability, never supply a private name.
    seen = set(book.about[book.shuffles[m][0]+1:])
    reserved = {u for row,u in s.excluded if row >= s.cursor}
    shuffles = set()
    for j,w in possible:
        u = hand[j]
        path = book.ways[w]
        suffix = path[book.cut(w,m):]
        if (u in reserved or s.real(u) or not s.loose(u) or s.card(u) != MONSTER or seen.intersection(suffix)
                or any(book.name[k] or book.kind[k] or book.never.get(k) or k in blocked
                       or k in book.confirmed_names or k in book.entries or k in book.meant for k in path)):
            return False
        shuffles.add(tuple(book.mixed[k] for k in suffix))
    return len(shuffles) == 1


def shuffled_comparison(s):
    """A previously shown card can be incompatible with the first
    disclosure. Require one compatible history or a single class of
    indistinguishable anonymous companions from the same shuffle."""
    at,p = s.cursor,s.him
    if (s.next >= len(s.asked) or s.public.said != dict(text=341,mix=[])
            or not (proof := two_disclosures(s,at,s.asked[s.next]["end"]))
            or s.waiting != ("WaitInput",8,s.public.chain[s.public.resolving-1]["card"],0,p)):
        return False
    old,i,one,_ = proof
    book,x = s.book,s.way(old)
    stay = book.about[at+1]
    m = book.mixed[stay]
    if (not x or not stay or m is None or not 0 <= book.shuffles[m][0] < at
            or s.want[book.shuffles[m][0]][:2] != ["HandShuffle",p] or book.of[stay] != x
            or s.owner(x) != old or old in s.held or s.stay.get(old,-1) >= at
            or s.e("DuelGetHandCardOpen",p,i) & 255 or s.e("DuelGetCardFace",p,HAND,i) & 255
            or s.real(old) != s.card(old) or s.real(old) not in MONSTER_TRAITS
            or one_trait(MONSTER_TRAITS[s.real(old)],MONSTER_TRAITS[one])):
        return False
    left = book.cut(x,m)
    a = book.ways[x]
    if not any(book.name[k] for k in a[:left]) or any(book.name[k] for k in a[left:]):
        return False
    possible = []
    hand = s.pile(p,HAND)
    for j,u in enumerate(hand):
        if (i == j or u & 1 != p or not (y := s.way(u)) or s.mixed(x,y) != m or s.owner(y) != u
                or u in s.held or s.stay.get(u,-1) >= at or (at,u) in s.excluded
                or s.e("DuelGetHandCardOpen",p,j) & 255 or s.e("DuelGetCardFace",p,HAND,j) & 255
                or u in s.seat.visible or u in s.seat.stays
                or not s.e("DuelComGetCommandMask",p,HAND,j) & d.TARGET):
            continue
        right,b = book.cut(y,m),book.ways[y]
        if not book.sound(a[:left]+b[right:]) or not book.sound(b[:right]+a[left:]):
            continue
        if s.real(u):
            if (s.real(u) != s.card(u) or s.real(u) not in MONSTER_TRAITS
                    or not one_trait(MONSTER_TRAITS[s.real(u)],MONSTER_TRAITS[one])):
                continue
        elif (u in s.seat.met or u in s.told or u in s.shown
              or not s.loose(u) or s.card(u) != MONSTER or not comparison_class(MONSTER_TRAITS[one])
              or any(book.kind[k] or book.never.get(k) for k in b[:right]+a[left:])):
            continue
        possible.append((j,y))
    if not possible or len(possible) > 1 and not anonymous_companions(s,hand,possible,m):
        return False
    j,y = possible[0]
    if any(k >= at and u in (old,hand[j]) for k,u in s.excluded):
        return False
    # The old slot can be unselectable. Validate the command on the
    # actual replacement before committing either side of the exchange.
    expected = hand.copy()
    expected[i],expected[j] = expected[j],expected[i]
    stats = s.stats.copy()
    s.exchange(p,HAND,i,j)
    committed = False
    try:
        if (s.pile(p,HAND) != expected or s.uid(p,HAND,i) != expected[i]
                or not s.e("DuelComGetCommandMask",p,HAND,i) & d.TARGET):
            return False
        book.trade(m,x,y)
        committed = True
    finally:
        if not committed:
            s.exchange(p,HAND,i,j)
            s.stats.clear()
            s.stats.update(stats)
    s.stats["hand comparison bound at prior shuffle"] += 1
    return True


def comparison_over(s, at, end):
    """Both revealed monsters left, one to the hand and one destroyed.
    Damage may be prevented. A deck with at most one card does not
    require a shuffle. The same link must end without another choice.
    """
    if at < 4 or at >= end or not s.public.resolving or s.want[at][0] not in ("DeckShuffle","ChainEnd"):
        return False
    active = piles.resolving_link(s.public,s.me) or piles.resolving_link(s.public,s.him)
    if not active:
        return False
    # The resolving player shows and shuffles first on both seats.
    actor,last = active[0]&1,at
    peer = 1-actor
    for p in (actor,peer):
        if last < end and s.want[last] == ["DeckShuffle",p,0,0,0]:
            last += 1
        elif s.e("DuelGetCardNum",p,DECK) not in (0,1):
            return False
    if last >= end or s.want[last] != ["ChainEnd",*active]:
        return False
    stop,damage = at,None
    if s.want[at-1][0] == "LifeDamage":
        start,done = s.want[at-2:at]
        if (at < 6 or start[0] != "LifeDamage" or start[1] not in (0,1) or start[2] >= 0
                or start[3:] != [1,0] or done != [*start[:3],0,0]):
            return False
        stop,damage = at-2,start[1]
    first, second, a, b = s.want[stop-4:stop]
    if (first[:4] != ["CardLockon", actor, DECK, 2] or second[:4] != ["CardLockon", peer, DECK, 2]
            or not first[4] or not second[4]):
        return False
    # Adjacent equal names still refer to separate instances.
    source = s.uids[stop-4:stop-2]
    if len(source) != 2 or any(not uid or uid&1 != player or s.card(uid) != name
            or CARD_TYPES.get(name) != 1 for uid,player,name in zip(source,(actor,peer),(first[4],second[4]))):
        return False
    shown = {actor: (first[4],source[0]), peer: (second[4],source[1])}
    destroyed = None
    for n,(view, reason, origin, dest, name) in enumerate((a,b),stop-2):
        player, zone, index = place(origin)
        if (view != "CardMove" or zone != DECK or index or player not in shown or not origin >> 14 & 1
                or s.uids[n] != shown[player][1] or name and name != shown[player][0] or place(dest)[0] != player):
            return False
        if place(dest)[1] == GRAVE and not reason:
            # A revealed card that cannot enter the hand can instead
            # go to the grave by rule. The other one is still destroyed.
            if name != shown[player][0] or dest>>14 != 1:
                return False
        elif place(dest)[1] == GRAVE:
            if destroyed is not None or name != shown[player][0] or reason >> 16 & 255 != 6:
                return False
            destroyed = player
        elif place(dest)[1] != HAND or reason >> 16 & 255 != 11:
            return False
        del shown[player]
    return destroyed is not None and damage in (None,destroyed)


def unobserved_monsters(s):
    """Temporary class changes apply only to unreserved placeholders."""
    return [u for u in available(s,DECK,MONSTER) if u&1 == s.him and u not in s.seat.stays
            and u not in s.seat.visible and not s.way(u)]


def placed_from_hand(s,base,uid,placement,packet):
    """The seat saw the card in hand before placing it. No draw, deck
    payment or further hand movement intervenes in this transaction."""
    if not s.next or s.asked[s.next-1]["end"]!=base or not s.asked[s.next-1].get("said"):
        return False
    previous = s.asked[s.next-1]["said"][-1]
    prior = previous["frame"]["board"]
    board = packet["frame"]["board"]
    p = s.me
    hand = s.e("DuelGetCardNum",p,HAND)
    deck = s.pile(p,DECK)
    origin = place(placement[2])
    if (origin[:2]!=(p,HAND) or origin[2]>hand or not deck or uid in deck
            or len(set(deck))!=len(deck) or not all(deck)
            or s.e("DuelGetCardNum",p,DECK)!=len(deck) or not open_hand(prior,origin,placement[4])
            or prior["counts"][p][HAND]!=hand+1 or board["counts"][p][HAND]!=hand
            or any(b["counts"][p][DECK]!=len(deck) for b in (prior,board))
            or any(prior.get(k)!=board.get(k) for k in ("turn","turn_player","phase","my_player"))):
        return False
    placing = previous["facts"].get("placing")
    return not placing or (placing.get("at")==list(origin) and placing.get("card")==placement[4])


def open_hand(board,slot,mid):
    return [x["card_id"] for x in board["cards"] if (x["player"],x["locate"],x["index"])==slot]==[mid]


def empty_deck_check(s,at,end,*,nomination=False):
    """Our untargeted activation finished without taking any card.
    While checking this link, a deck made entirely of anonymous normal
    placeholders cannot establish the presence of a matching monster.
    Do not infer the opposing deck list or change any persistent name.
    """
    if (at < 3 or at not in (end-3,end-2) or len(s.public.chain) != 1
            or s.public.resolving != 1 or s.public.locked or s.public.activating):
        return {}
    active = piles.resolving_link(s.public,s.me)
    if not active or s.public.chain[0].get("targets") != []:
        return {}
    p,z,_,card = active
    uid = s.public.chain[0].get("uid")
    if (not 7 <= z < HAND or not uid or s.uid(s.me,z,0) != uid or s.card(uid) != card
            or not s.e("DuelGetCardFace",s.me,z,0)&255):
        return {}
    run,step,finish,move = s.want[end-4:end]
    if (run != ["ChainRun",*active] or step != ["ChainStep",p,z,0,card] or finish != ["ChainEnd",*active]
            or move[:3] != ["CardMove",12<<16,1<<14 | z<<1 | s.me] or move[4] != card
            or not move[3]>>14&1 or place(move[3])[:2] != (s.me,GRAVE) or s.uids[end-4] != uid):
        return {}
    q = s.asked[s.next]
    if not q.get("said"):
        return {}
    packet = q["said"][0]
    f,board = packet["facts"],packet["frame"]["board"]
    direct = q["ask"]==["WaitInput",2,0,2]
    base = end-4
    if direct:
        # Without an explicit no-card notice, first require the engine
        # to have raised a conflicting mandatory nomination. A silent
        # link by itself says nothing about the opposing deck.
        base -= 3
        effect = s.public.chain[0].get("effect")
        if (base<0 or not effect or not nomination and (end-2,uid) not in s.absent_nominations
                or packet["frame"].get("window")!="WaitInput" or packet["frame"].get("subtype")!=2
                or f.get("said")!=dict(text=275,mix=[]) or board["turn_player"]!=s.me
                or board["phase"] not in (2,4) or s.uids[base:end-3]!=[uid]*4):
            return {}
        placement,announce,start = s.want[base:end-4]
        if (placement!=["CardMove",4<<16,placement[2],move[2],card] or placement[2]>>14
                or not placed_from_hand(s,base,uid,placement,packet) or start!=["ChainSet",*active]
                or announce!=["CardHappen",move[2],card,effect<<16,card]
                or f.get("happened",[])[-1:]!=[dict(player=s.me,zone=z,card=card,effect=effect,turn=board["turn"])]):
            return {}
    elif nomination or q["ask"]!=["RunDialog",4,1,1] or f.get("said")!=dict(text=13,mix=[]):
        return {}
    count = s.e("DuelGetCardNum",s.me,GRAVE)
    if (f.get("ask") != q["ask"]
            or f.get("chain") != [] or f.get("resolving") is not None or f.get("activating") is not None
            or f.get("locked") != [] or f.get("hand") != []
            or f.get("log_at") != base or f.get("log") != s.want[base:end]
            or board.get("my_player") != s.me or board.get("turn") != s.e("DuelGetTurnNum")
            or board.get("phase") != s.e("DuelGetCurrentPhase") or board.get("turn_player") != s.e("DuelWhichTurnNow")
            or board["counts"][s.me][z] or board["counts"][s.me][GRAVE] != count+1
            or place(move[3])[2] != count or any(c["player"]==s.me and c["locate"]==z for c in board["cards"])
            or [(c.get("face_up"),c.get("card_id")) for c in board["cards"]
                if (c["player"],c["locate"],c["index"]) == (s.me,GRAVE,count)] != [(True,card)]):
        return {}
    deck = s.pile(s.him,DECK)
    if (not deck or len(deck) != board["counts"][s.him][DECK] or len(deck) != s.e("DuelGetCardNum",s.him,DECK)
            or deck != unobserved_monsters(s) or uid in deck):
        return {}
    return dict.fromkeys(deck,TRAP)


def absent_nomination(s):
    """Our next public window already follows the end of the link.
    Correct a false existence check, never answer a fabricated menu."""
    at = s.cursor
    if (s.next>=len(s.asked) or at+2!=s.asked[s.next]["end"] or s.public.said!=dict(text=59,mix=[])
            or not empty_deck_check(s,at,at+2,nomination=True)):
        return False
    marker = at,s.public.chain[0]["uid"]
    if marker in s.absent_nominations:
        return False
    menu = s.e.list()
    items = menu["items"]
    pile = s.pile(s.me,DECK)
    if (menu["multi"] or menu["min"]!=1 or menu["max"]!=1 or not items
            or len({row[1] for row in items})!=len(items)
            or any(row[2]!=DECK or not row[1] or row[1] not in pile or s.card(row[1])!=row[0]
                   or CARD_TYPES.get(row[0])!=1 for row in items)):
        return False
    s.absent_nominations.add(marker)
    return True


def after_equips(s, start, end, cost):
    """Only actual attached cards can fall with the Tributed host.
    Each returns to the graveyard of its own original owner."""
    p,z,i = place(cost[2])
    if (cost[:2] != ["CardMove",(1<<24) | (8<<16)] or not cost[2] & cost[3] & (1<<14)
            or p != s.him or z >= 7 or i or not (host := s.uid(p,z,i))
            or host & 1 != p or not s.e("DuelGetCardFace",p,z,i) & 255):
        return None
    attached = {u for u,v in s.public.equips.items() if v == host}
    paid = set()
    offsets = [0,0]
    offsets[p] = 1
    for n in range(start,end):
        row = s.want[n]
        if row[0] == "ChainSet":
            return row if paid and paid == attached else None
        _,_,old,new,mid = row
        holder,slot,depth = place(old)
        if (row[:2] != ["CardMove",6<<16] or not 7 <= slot <= 11 or depth or not mid
                or not old & new & (1<<14) or not s.e("DuelGetCardFace",holder,slot,0) & 255
                or not (uid := s.uid(holder,slot,0)) or uid == host or uid in paid or uid not in attached
                or s.card(uid) != mid):
            return None
        owner = uid & 1
        if place(new) != (owner,GRAVE,s.e("DuelGetCardNum",owner,GRAVE)+offsets[owner]):
            return None
        paid.add(uid)
        offsets[owner] += 1
    return None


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
    equipped = link[:2] == ["CardMove",6<<16]
    if equipped:
        if ((s.next and s.asked[s.next-1]["end"] > n) or end > len(s.want)
                or not 7 <= z <= 11 or effect[2] != effect[4]):
            return None
        link = after_equips(s,n+2,end,cost)
        if not link:
            return None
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
    if equipped and n < s.cursor and s.public.activating != dict(
            uid=uid,player=p,zone=z,card=effect[4],effect=effect[3]>>16):
        return None
    payer_slot = place(cost[2])
    # The cost slot is reported after the spell has left the hand.
    if payer_slot[1] == HAND:
        payer_slot = s.was(payer_slot, n + 1 - s.cursor)
    payer = s.uid(*payer_slot)
    if (not payer or payer == uid or not cost[4] or s.card(payer) != cost[4]
            or place(cost[3])[2] != s.e("DuelGetCardNum", p, GRAVE)):
        return None
    if (not equipped and cost[1] == (1<<24 | 8<<16) and payer_slot[1] < 7
            and payer in getattr(s.public,"equips",{}).values()):
        return None
    return z, cost, effect[4] if effect[2] == effect[4] else None


def recovered_field_cost(s,at,end):
    """A second activation of the same monster pays the face-up field
    card after recovering a monster. The public recovery establishes a
    shared class without disclosing a different hand card."""
    n,p = end-3,s.him
    if (n<6 or not n<=at<=n+1 or end>len(s.want) or s.next>=len(s.asked)
            or s.want[n][0]!="CardHappen" or s.want[n+1][:2]!=["CardMove",1<<24]
            or place(s.want[n+1][2])!=(p,12,0) or s.public.chain or s.public.resolving or s.public.locked):
        return None
    q = s.asked[s.next]
    if (not q.get("said") or q["end"]!=end or not s.next or s.asked[s.next-1]["end"]!=n):
        return None
    action,paid,link = s.want[n:end]
    z,mid,effect = place(action[1])[1],action[4],action[3]>>16
    where = 1<<14 | z<<1 | p
    cost = paid[4]
    key = [p*257,z,1,mid]
    if (z>=7 or not effect or mid not in PRINTED or not PRINTED[mid][0]&1
            or action!=["CardHappen",where,mid,effect<<16,mid] or link!=["ChainSet",*key]
            or paid[2]!=p | 12<<1 | 1<<14 or PRINTED.get(cost,(0,))[0]&0x80002!=0x80002):
        return None
    packet = q["said"][0]
    facts,board = packet["facts"],packet["frame"]["board"]
    source,payer = s.uid(p,z,0),s.uid(p,12,0)
    active = dict(player=p,zone=z,card=mid,effect=effect,uid=source)
    grave = s.e("DuelGetCardNum",p,GRAVE)
    if (not source or not payer or source==payer or payer&1!=p
            or s.e("DuelGetCardNum",p,12)!=1 or not s.e("DuelGetCardFace",p,12,0)&255
            or s.card(payer)!=cost
            or s.public.activating!=(active if at>n else None) or at>n and s.uids[n]!=source
            or facts.get("log_at")!=n or facts.get("log")!=s.want[n:end] or facts.get("ask")!=q["ask"]
            or facts.get("locked")!=[] or facts.get("resolving") is not None or facts.get("activating") is not None
            or board.get("turn")!=s.e("DuelGetTurnNum") or board.get("turn_player")!=p
            or s.e("DuelWhichTurnNow")!=p or board.get("phase") not in (2,4)
            or board["phase"]!=s.e("DuelGetCurrentPhase")
            or facts.get("chain")!=[dict(player=p,zone=z,number=1,card=mid,effect=effect,
                                        now=[p,z,0],state=0,targets=[])]
            or board.get("my_player")!=s.me or board["counts"][p][12] or board["counts"][p][GRAVE]!=grave+1
            or visible_object(s,board,(p,z,0),source)!=mid
            or paid[3]!=p | GRAVE<<1 | grave<<6 | 1<<14):
        return None
    received = [x for x in board["cards"] if x["player"]==p and
                (x["locate"]==12 or x["locate"]==GRAVE and x["index"]==grave)]
    if len(received)!=1 or received[0]["locate"]!=GRAVE or received[0]["face_up"] is not True or received[0]["card_id"]!=cost:
        return None
    run,step,move,show,close,mix = s.want[n-6:n]
    found,hand = move[4],s.pile(p,HAND)
    u = s.uids[n-4]
    i = place(move[3])[2]
    if (run!=["ChainRun",*key] or step!=["ChainStep",257*p,z,0,mid]
            or close!=["ChainEnd",*key] or mix!=["HandShuffle",p,0,0,0]
            or s.uids[n-6]!=source or s.uids[n-2]!=source or s.uids[n-3]!=u
            or move[:3]!=["CardMove",0,paid[3]]
            or not (entry:=s.arrivals.by_row.get(n-4)) or entry[1:]!=(p,GRAVE,found)
            or move[3]!=p | HAND<<1 | i<<6 or show!=["CardLockon",p,HAND | i<<8,2,found]
            or len(hand)!=s.e("DuelGetCardNum",p,HAND) or len(hand)!=board["counts"][p][HAND]
            or not all(hand) or len(hand)!=len(set(hand)) or source in hand or payer in hand
            or i!=len(hand)-1 or u not in hand or u&1!=p or s.card(u)!=found or s.real(u)!=found
            or found not in PRINTED or not PRINTED[found][0]&1):
        return None
    traits = PRINTED[mid][1:3]
    if all(traits) and traits==PRINTED[found][1:3]:
        return payer,cost,traits


def disclosed_hand_cost(s, at):
    """A publicly completed payment proves this particular slot qualified.

    The simulator can reject a real cost when it checks a later operation
    against anonymous cards. Use the paid instance for that one check only.
    The next link and the whole resulting grave must already be observed.
    Return None outside this payment form and zero on conflicting evidence.
    A broader search must not turn a contradiction into a permission.
    """
    if (s.next >= len(s.asked) or not 0 < at < len(s.want)-1
            or s.want[at][:2] != ["CardMove",1<<24]):
        return None
    q = s.asked[s.next]
    p = s.him
    cost, link = s.want[at:at+2]
    if (q["end"] != at+2 or place(cost[2])[:2] != (p,HAND) or place(cost[3])[:2] != (p,GRAVE)
            or link[0] != "ChainSet"):
        return None
    active = s.public.activating
    if (not q.get("said") or not active or s.public.resolving is not None
            or s.public.locked or s.public.chain or active["player"] != p or not active["effect"]):
        return 0
    i, mid = place(cost[2])[2], cost[4]
    if (not mid or cost[2] != p | HAND << 1 | i << 6
            or link != ["ChainSet",p*257,active["zone"],1,active["card"]]):
        return 0
    # Follow the visible source to the announced position. An unrelated
    # cost, a gap or even a different copy breaks the proof.
    start = s.asked[s.next-1]["end"] if s.next else 0
    n = at-1
    while n >= start and s.want[n][0] == "CardMove":
        n -= 1
    if n < start:
        return 0
    source, caller = active["card"], active["uid"]
    position = s.want[n][1]
    if (not caller or caller & 1 != p or s.uids[n] != caller or not source
            or s.want[n] != ["CardHappen",position,source,active["effect"]<<16,source]
            or place(position)[:2] != (p,active["zone"]) or not position >> 14 & 1):
        return 0
    for k in range(n+1,at):
        move = s.want[k]
        dest = move[3]
        if (s.uids[k] != caller or move != ["CardMove",1<<24,position,dest,source]
                or not dest >> 14 & 1 or dest & 1 != p or place(dest)[1] not in (GRAVE,OUT)):
            return 0
        position = dest
    packet = q["said"][0]
    facts = packet["facts"]
    confirmed = s.arrival_link(packet,link)
    board = packet["frame"]["board"]
    if (not confirmed or confirmed.get("effect") != active["effect"]
            or confirmed.get("targets") != [] or confirmed.get("now") != list(place(position))
            or facts.get("locked") != [] or facts.get("activating") is not None
            or facts.get("resolving") is not None
            or not visible_source(s,board,confirmed["now"],caller,source)):
        return 0
    hand, grave = s.pile(p,HAND), s.pile(p,GRAVE)
    if (len(hand) != board["counts"][p][HAND]+1 or len(set(hand)) != len(hand) or not 0 <= i < len(hand)
            or cost[3] != p | GRAVE << 1 | len(grave) << 6 | 1 << 14):
        return 0
    uid = hand[i]
    if (not uid or uid & 1 != p or uid == active["uid"] or s.card(uid) != mid
            or s.whose(at) != uid or (at,uid) in s.excluded
            or not piles.visible_order(s,packet,p,GRAVE,[*grave,uid],payments={uid:at})):
        return 0
    return uid


def paid_link(paid, debit, link, player, zone, card, number=1):
    """Both halves of the same LP payment, followed by this link."""
    return (paid[0] == "LifeDamage" and paid[1] == player and paid[2] < 0 and paid[3:] == [513, 0]
            and debit == ["LifeDamage", player, paid[2], 512, 0]
            and link[0] == "ChainSet" and link[1] & 1 == player and link[2:] == [zone, number, card])


def visible_source(s, board, slot, uid, mid, *, exposed=True):
    """Validate a public link source before using its reported location."""
    return bool(mid and visible_object(s,board,slot,uid,exposed=exposed) == mid)


def visible_object(s,board,slot,uid,*,exposed=True):
    """Read the printing only after the address, handle and public face
    have been established. A target can be stale or face-down."""
    if not isinstance(slot,(list,tuple)) or len(slot) != 3 or any(type(x) is not int for x in slot) or not uid:
        return 0
    player, zone, index = slot
    if (player not in (0,1) or not (0 <= zone < HAND or zone in (GRAVE,OUT))
            or index < 0 or zone < HAND and index):
        return 0
    size = board["counts"][player][zone]
    if (type(size) is not int or not index < size or size != s.e("DuelGetCardNum",player,zone)
            or s.uid(player,zone,index) != uid
            or exposed and zone != GRAVE and not s.e("DuelGetCardFace",player,zone,index) & 255):
        return 0
    cells = [c for c in board["cards"]
             if (c["player"],c["locate"],c["index"]) == (player,zone,index)]
    if len(cells) != 1 or cells[0]["face_up"] is not True or not cells[0]["card_id"]:
        return 0
    mid = cells[0]["card_id"]
    return mid if s.card(uid) == mid else 0


def activation_window(s, board, at, *, debit=0):
    """Compare the timing and both LP totals at a public response."""
    timing = s.battle_steps.get(at)
    if board["phase"] == 3:
        if timing is None or timing != d.battle_step(s.e):
            return False
    elif timing is not None:
        return False
    lp = [s.e("DuelGetLP",side) for side in (0,1)]
    lp[s.him] += debit
    return lp[s.him] >= 0 and board["lp"] == lp


def field_response(s, at, *, paid):
    """An opponent responds immediately to our last link, either
    with an exposed monster or by paying LP as a trap is flipped.
    Require all existing links and the new response in the next frame."""
    if (not 0 <= at < len(s.want) or s.next >= len(s.asked) or not s.public.chain
            or s.public.resolving or s.public.locked):
        return 0
    q = s.asked[s.next]
    end = q["end"]
    start = end - (5 if paid else 2)
    if (start < 1 or end > len(s.want) or not q.get("said")
            or not start <= at <= start+(2 if paid else 0)
            or s.next and s.asked[s.next-1]["end"] >= start):
        return 0
    p = s.him
    action, link = s.want[start+int(paid)],s.want[end-1]
    owner,z,i = place(action[1])
    mid, effect = action[4],action[3] >> 16
    number = len(s.public.chain)+1
    if (owner != p or i or not mid or action != ["CardHappen",1<<14 | z<<1 | p,mid,effect<<16,mid]
            or link != ["ChainSet",257*p,z,number,mid]):
        return 0
    if paid:
        flip, _, fee, debit, _ = s.want[start:end]
        if (not 7 <= z <= 11 or effect or CARD_TYPES.get(mid) != 4
                or flip != ["CardFlipTurn",action[1],1,0,mid]
                or not paid_link(fee,debit,link,p,z,mid,number)):
            return 0
    elif z >= 7 or not effect or CARD_TYPES.get(mid) != 1:
        return 0
    uid = s.uid(p,z,0)
    up = bool(s.e("DuelGetCardFace",p,z,0) & 255)
    active = dict(player=p,zone=z,uid=uid,card=mid,effect=effect)
    if (not uid or uid & 1 != p or s.card(uid) != mid
            or (not paid or at == start+2) and not up or paid and at == start and up
            or s.public.activating != (active if at == start+2 else None)
            or at == start+2 and s.uids[at-1] != uid):
        return 0
    packet = q["said"][0]
    facts, frame = packet["facts"],packet["frame"]
    board = frame["board"]
    prev = s.public.chain[-1]
    if (prev["player"] != s.me or s.uids[start-1] != prev["uid"]
            or s.want[start-1] != ["ChainSet",257*s.me,prev["zone"],number-1,prev["card"]]
            or q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or facts.get("locked") != [] or facts.get("resolving") is not None
            or facts.get("activating") is not None or not facts.get("happened")
            or facts["happened"][-1] != dict(player=p,zone=z,turn=board["turn"],card=mid,effect=effect)
            or board["my_player"] != s.me or board["turn"] != s.e("DuelGetTurnNum")
            or board["phase"] != s.e("DuelGetCurrentPhase") or board["turn_player"] != s.e("DuelWhichTurnNow")
            or not visible_source(s,board,(p,z,0),uid,mid,exposed=not paid or at == start+2)):
        return 0
    if not activation_window(s,board,start+int(paid),debit=fee[2] if paid else 0):
        return 0
    lower = facts.get("chain",())
    if len(lower) != number or lower[-1] != dict(player=p,zone=z,number=number,card=mid,
                                                 effect=effect,state=0,now=[p,z,0],targets=[]):
        return 0
    seen = {uid}
    for k,(local,shown) in enumerate(zip(s.public.chain,lower),1):
        if (not isinstance(shown,dict) or local["number"] != k or local["state"] != 0
                or local["targets"] or shown.get("targets") != [] or local["uid"] in seen
                or any(local[key] != shown.get(key) for key in ("player","zone","number","card","effect","state"))
                or not visible_source(s,board,shown.get("now"),local["uid"],local["card"])):
            return 0
        seen.add(local["uid"])
    return uid


def first_source(s, player, zone, card):
    if s.public.chain or s.public.resolving:
        return False
    uid = s.uid(player, zone, 0)
    announced = s.public.activating
    return bool(uid and s.card(uid) == card and (not announced or announced.get("uid") == uid))


def lower_field_links(s, start, board, links, trigger, payer):
    """Reconcile earlier live links, their public field locations and
    their original target handles. A target can be the trap just flipped.
    No prior target may have already changed slots or left the field."""
    live = s.public.chain
    if len(links) != len(live):
        return False
    if not live:
        return True
    previous = live[-1]
    if (not start or previous["player"] != s.me or s.uids[start-1] != previous.get("uid")
            or s.want[start-1] != ["ChainSet",s.me*257,previous["zone"],len(live),previous["card"]]):
        return False
    # The complete adjacent group is authoritative. A tail of the
    # announced locks could omit the very card being responded to.
    locked = previous["targets"]
    before = start-2-len(locked)
    if (before >= 0 and s.want[before][0] == "CardLockon" and s.want[before][3] == 0
            or len({target["uid"] for target in locked}) != len(locked)
            or len({tuple(target["slot"]) for target in locked}) != len(locked)):
        return False
    for distance,target in enumerate(reversed(locked),2):
        side,zone,index = target["slot"]
        if (distance > start or s.uids[start-distance] != target["uid"]
                or s.want[start-distance] != ["CardLockon",side,zone | index<<8,0,0]):
            return False
    for i,(local,shown) in enumerate(zip(live,links),1):
        side,z,uid = local["player"],local["zone"],local["uid"]
        origin = [side,z,0]
        if (i != local["number"] or local["state"] or uid in (trigger,payer) or not 0 <= z < HAND
                or shown.get("now") != origin or not visible_source(s,board,origin,uid,local["card"])
                or any(shown.get(k) != local[k] for k in ("number","player","zone","card","effect","state"))
                or not isinstance(shown.get("targets"),list) or len(local["targets"]) != len(shown["targets"])):
            return False
        for locked,slot in zip(local["targets"],shown["targets"]):
            if (list(locked["slot"]) != slot or not 0 <= slot[1] < HAND or locked["uid"] == payer
                    or not visible_object(s,board,slot,locked["uid"],exposed=locked["uid"]!=trigger)):
                return False
    return True


def tribute_on_flip(s, at, end):
    """A trap's initial activation has no numbered effect yet. A
    publicly paid Tribute and its matching link prove the hidden
    deck check passed, including when our response will negate it."""
    start = end-4
    if (not 0 <= start <= at <= start+2 or end > len(s.want) or s.next >= len(s.asked)
            or s.next and s.asked[s.next-1]["end"] > start
            or s.public.resolving or getattr(s.public,"locked",None) != []):
        return False
    q = s.asked[s.next]
    if q["end"] != end or not q.get("said") or q.get("ask") != ["RunDialog",4,1,3]:
        return False
    p = s.him
    flip,act,move,link = s.want[start:end]
    _,z,_ = place(flip[1])
    _,source,_ = place(move[2])
    mid,paid = flip[4],move[4]
    number = len(s.public.chain)+1
    if (not 7 <= z <= 11 or not 0 <= source < 7 or CARD_TYPES.get(mid) != 4
            or flip != ["CardFlipTurn",p | z<<1 | 1<<14,1,0,mid]
            or act != ["CardHappen",flip[1],mid,0,mid]
            or move[:2] != ["CardMove",1<<24 | 8<<16] or not paid
            or place(move[2]) != (p,source,0) or move[2]>>14 not in (1,3)
            or link != ["ChainSet",p*257,z,number,mid]):
        return False
    packet = q["said"][0]
    frame,facts = packet["frame"],packet["facts"]
    board = frame["board"]
    uid,payer = s.uid(p,z,0),s.uid(p,source,0)
    active = dict(uid=uid,player=p,zone=z,card=mid,effect=0)
    if (not uid or not payer or uid == payer or uid&1 != p or payer&1 != p
            or at == start and s.e("DuelGetCardFace",p,z,0)&255
            or at == start+2 and (s.uids[at-1] != uid or not s.e("DuelGetCardFace",p,z,0)&255)
            or s.public.activating != (active if at==start+2 else None)
            or s.e("DuelGetCardNum",p,source) != 1 or not s.e("DuelGetCardFace",p,source,0)&255
            or s.card(payer) != paid or payer in s.public.equips.values()
            or (frame["window"],frame["subtype"]) != ("RunDialog",4) or facts["ask"] != q["ask"]
            or board["my_player"] != s.me or board["turn"] != s.e("DuelGetTurnNum")
            or board["phase"] != s.e("DuelGetCurrentPhase") or board["turn_player"] != s.e("DuelWhichTurnNow")
            or facts.get("locked") != [] or facts.get("activating") is not None or facts.get("resolving") is not None
            or not facts.get("chain") or facts["chain"][-1] !=
               dict(number=number,player=p,zone=z,card=mid,effect=0,state=0,targets=[],now=[p,z,0])
            or not lower_field_links(s,start,board,facts["chain"][:-1],uid,payer)
            or not facts.get("happened") or facts["happened"][-1] !=
               dict(player=p,zone=z,turn=board["turn"],card=mid,effect=0)
            or not visible_source(s,board,(p,z,0),uid,mid,exposed=False)
            or not activation_window(s,board,start+1)
            or board["counts"][p][source] or any((c["player"],c["locate"]) == (p,source) for c in board["cards"])):
        return False
    grave = s.pile(p,GRAVE)
    return (move[3] == p | GRAVE<<1 | len(grave)<<6 | 1<<14
            and piles.visible_order(s,packet,p,GRAVE,[*grave,payer],payments={payer:start+2}))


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


def visible_extra(s, board, facts, extra):
    """The advertised face-up part has exactly the same slots in the
    simulator. An anonymous witness may only use another slot."""
    p = s.him
    visible = facts.get("extra")
    count = board.get("counts")
    return (count is not None and type(count[p][EXTRA]) is int and len(extra) == count[p][EXTRA]
            and all(extra) and len(set(extra)) == len(extra)
            and isinstance(visible,list) and all(isinstance(x,list) and len(x) == 3
                and all(type(n) is int for n in x) and x[0] in (0,1) for x in visible)
            and [x for x in visible if x[0] == p] ==
                [[p,i,s.card(u)] for i,u in enumerate(extra) if s.e("DuelGetCardFace",p,EXTRA,i) & 255])


def paid_response(s, packet, start, at):
    """A paid activation on top of an existing chain. Prove all
    earlier sources and targets before relying on the new lock."""
    p = s.him
    lower = s.public.chain
    if (not lower or not start or s.public.resolving or s.public.locked
            or s.next and start <= s.asked[s.next-1]["end"]):
        return False
    action, fee, _, lock, link = s.want[start:start+5]
    _, z, _ = place(action[1])
    number, mid, effect = len(lower)+1, action[4], action[3] >> 16
    uid = s.uid(p,z,0)
    active = dict(player=p,zone=z,uid=uid,card=mid,effect=effect)
    prev = lower[-1]
    q = s.asked[s.next]
    facts, frame = packet["facts"],packet["frame"]
    board = frame["board"]
    if (not uid or uid & 1 != p or s.card(uid) != mid or action[3] != effect << 16
            or action[1] not in (p | z<<1 | 1<<14,p | z<<1 | 3<<14)
            or link != ["ChainSet",257*p,z,number,mid]
            or s.public.activating != (active if at > start else None)
            or at > start and s.uids[start] != uid
            or prev.get("player") != s.me or s.uids[start-1] != prev.get("uid")
            or s.want[start-1] != ["ChainSet",257*s.me,prev["zone"],number-1,prev["card"]]
            or q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or facts.get("locked") != [] or facts.get("activating") is not None or facts.get("resolving") is not None
            or not facts.get("happened") or facts["happened"][-1] !=
               dict(player=p,zone=z,turn=board["turn"],card=mid,effect=effect)
            or board.get("my_player") != s.me or board.get("turn") != s.e("DuelGetTurnNum")
            or board.get("phase") != s.e("DuelGetCurrentPhase") or board.get("turn_player") != s.e("DuelWhichTurnNow")
            or not visible_source(s,board,(p,z,0),uid,mid)):
        return False
    timing = s.battle_steps.get(start)
    if board["phase"] == 3:
        if timing is None or timing != d.battle_step(s.e):
            return False
    elif timing is not None:
        return False
    lp = [s.e("DuelGetLP",side) for side in (0,1)]
    if at <= start+2:
        lp[p] += fee[2]
    if lp[p] < 0 or board["lp"] != lp:
        return False
    ref = getattr(getattr(s,"arrivals",None),"by_row",{}).get(start+3)
    if (not ref or ref[1:3] != (p,GRAVE) or CARD_TYPES.get(ref[3]) not in (2,4)
            or [r for r in facts.get("pile_refs",()) if start <= r[0] < start+5] != [[start+3,ref[0]]]
            or facts["chain"][-1] != dict(player=p,zone=z,number=number,card=mid,effect=effect,
                                           state=0,now=[p,z,0],targets=[[p,GRAVE,lock[2]>>8]])):
        return False
    return pending_links(s,board,facts["chain"][:-1],uid)


def pending_links(s,board,earlier,uid,*,grave_before=()):
    """Only use an observed response if the unresolved sources and
    targets below it still refer to the same public objects."""
    if len(earlier) != len(s.public.chain):
        return False
    seen = {uid}
    for k,(local,shown) in enumerate(zip(s.public.chain,earlier),1):
        if (not isinstance(shown,dict) or local["number"] != k or local["state"] != 0 or local["uid"] in seen
                or any(local[key] != shown.get(key) for key in ("player","zone","number","card","effect","state"))
                or not visible_source(s,board,shown.get("now"),local["uid"],local["card"])
                or shown.get("targets") != [list(t["slot"]) for t in local["targets"]]):
            return False
        for t in local["targets"]:
            player,zone,index = t["slot"]
            if (zone == GRAVE and player == s.him and 0 <= index < len(grave_before)
                    and grave_before[index] == t["uid"] and s.uid(player,zone,index) == t["uid"]):
                # Caller verified the entire pile plus the new payment.
                continue
            if zone >= HAND or index or not visible_object(s,board,t["slot"],t["uid"]):
                return False
        seen.add(local["uid"])
    return True


def synchro_material(s, before, slot, uid, mid, grave):
    """A public Synchro Summon can demonstrate the class of a Tuner
    without identifying any unrevealed Extra Deck object."""
    p = s.him
    for k in range(before-1,1,-1):
        view,a,b,c,name = s.want[k]
        if view in ("TurnChange","PhaseChange","ChainEnd","CardSwap","MonstShuffle"):
            return None
        if view in ("CardMove","CardFlipTurn") and (s.uids[k]==uid
                or view=="CardMove" and slot in (place(b),place(c))):
            return None
        if view != "CutinSuccess":
            continue
        move,announce = s.want[k-2:k]
        if (a != p or b or not c&0x800 or name != mid or s.uids[k-2:k+1] != [uid]*3
                or move[:3] != ["CardMove",3<<16,p | EXTRA<<1]
                or place(move[3]) != slot or not move[3]>>14&1 or move[4]!=mid
                or announce != ["RunSpSummon",move[3],0,0,mid]):
            return None
        first = s.public.chain[0]
        if (k+1>=before or not first["effect"] or s.uids[k+1]!=uid
                or s.want[k+1]!=["CardHappen",move[3],mid,first["effect"]<<16,mid]):
            return None
        samples,members,origins = [],[],set()
        for j in range(k-3,-1,-1):
            v,reason,old,new,card = s.want[j]
            owner,z,i = place(old)
            if (v != "CardMove" or reason or owner != p or z >= 7 or i
                    or place(new)[:2] != (p,GRAVE) or not old & new & 1<<14):
                break
            obj = s.uids[j]
            stay = s.seat.stays.get(obj)
            if (not obj or obj&1 != p or obj==uid or obj in members or z in origins
                    or obj not in grave or not card or s.card(obj)!=card or not stay
                    or new != (1<<14 | (len(grave)-1-len(members))<<6 | GRAVE<<1 | p)
                    or stay[1:] != (p,GRAVE,card) or s.arrivals.entered.get(stay[0]) != j+1):
                return None
            members.append(obj)
            origins.add(z)
            if card in TUNERS and card in SYNCHROS:
                samples.append(card)
        if len(members)<2 or len(samples)!=1:
            return None
        # The first link may have raised an earlier grave target over
        # the materials. Check each numbered promotion in event order.
        order = [u for u in grave if u not in members] + members[::-1]
        first_set = False
        for j in range(k+2,before):
            v,x,y,z,card = s.want[j]
            if v=="ChainSet" and z==1:
                if first_set or s.uids[j]!=uid or (x,y,card)!=(257*p,slot[1],mid):
                    return None
                first_set = True
            loc = (x&1,y&255,y>>8) if v=="CardLockon" else place(x)
            if v=="CardMove" and (p,GRAVE) in (place(y)[:2],place(z)[:2]):
                return None
            if v not in ("CardLockon","CardHappen") or loc[:2]!=(p,GRAVE):
                continue
            obj = piles.current(s,j)
            if (not obj or obj!=s.uids[j] or obj not in order or loc[2]>=len(order)
                    or loc[2]!=len(order)-1 and order[loc[2]]!=obj):
                return None
            if loc[2]==len(order)-1:
                order.remove(obj)
                order.append(obj)
        return samples[0] if first_set and order==grave else None


def repeat_payment(s, at, end):
    """A newly summoned monster is targeted during its first chain and
    responds with a different effect, paying a set Spell or Trap. The
    observed activation proves eligibility before the actual summon is
    disclosed. Use a public material only for this local predicate."""
    start,p = end-3,s.him
    if (start < 3 or at not in (start,start+1) or len(getattr(s.public,'chain',()))<2
            or s.public.resolving or s.public.locked or not getattr(s,"arrivals",None)
            or s.next and s.asked[s.next-1]["end"] >= start):
        return {}
    action,fee,link = s.want[start:end]
    owner,z,index = slot = place(action[1])
    mid,effect = action[4],action[3]>>16
    if (mid not in SYNCHROS or not effect or owner!=p or z>=7 or index
            or action[1]>>14 not in (1,3) or action!=["CardHappen",action[1],mid,effect<<16,mid]
            or link!=["ChainSet",257*p,z,len(s.public.chain)+1,mid]):
        return {}
    first,prev = s.public.chain[0],s.public.chain[-1]
    uid = s.uid(*slot)
    active = dict(player=p,zone=z,uid=uid,card=mid,effect=effect)
    if (not uid or uid&1!=p or first["uid"]!=uid or first["effect"]==effect
            or (first["player"],first["zone"],first["card"])!=(p,z,mid)
            or prev["player"]!=s.me or not any(t["uid"]==uid and tuple(t["slot"])==slot for t in prev["targets"])
            or s.uids[start-1]!=prev["uid"]
            or s.want[start-1]!=["ChainSet",257*s.me,prev["zone"],len(s.public.chain),prev["card"]]
            or s.public.activating!=(active if at>start else None)
            or at>start and s.uids[start]!=uid):
        return {}
    q = s.asked[s.next]
    if q.get("ask") != ["RunDialog",4,1,3] or not q.get("said"):
        return {}
    packet = q["said"][0]
    facts,frame = packet["facts"],packet["frame"]
    board = frame["board"]
    pile = s.pile(p,GRAVE)
    player,cost,i = origin = place(fee[2])
    if (player!=p or not 7<=cost<=11 or i or fee[2]>>14 or CARD_TYPES.get(fee[4]) not in (2,4)
            or fee != ["CardMove",1<<24,fee[2],1<<14 | len(pile)<<6 | GRAVE<<1 | p,fee[4]]
            or not (paid:=s.uid(*origin)) or paid&1!=p or paid==uid or s.card(paid)!=fee[4]
            or s.e("DuelGetCardFace",*origin)&255 or s.e("DuelGetCardNum",p,cost)!=1
            or board["counts"][p][cost] or any((x["player"],x["locate"])==(p,cost) for x in board["cards"])
            or board["my_player"]!=s.me or board["turn"]!=s.e("DuelGetTurnNum")
            or board["turn_player"]!=s.e("DuelWhichTurnNow") or board["phase"] not in (2,4)
            or board["phase"]!=s.e("DuelGetCurrentPhase") or facts.get("ask")!=q["ask"]
            or frame["window"]!="RunDialog" or frame["subtype"]!=4 or facts.get("locked")!=[]
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or not visible_source(s,board,slot,uid,mid) or not facts.get("happened")
            or facts["happened"][-1]!=dict(player=p,zone=z,turn=board["turn"],card=mid,effect=effect)
            or not piles.visible_order(s,packet,p,GRAVE,pile+[paid],payments={paid:start+1})):
        return {}
    chain = facts.get("chain")
    if (not chain or chain[-1]!=dict(player=p,zone=z,card=mid,number=len(chain),effect=effect,
                                    state=0,now=list(slot),targets=[])
            or not pending_links(s,board,chain[:-1],paid,grave_before=pile)):
        return {}
    sample = synchro_material(s,start,slot,uid,mid,pile)
    if not sample:
        return {}
    extra = s.pile(p,EXTRA)
    if (not visible_extra(s,board,facts,extra) or set(extra).intersection(pile+[paid,uid])
            or any(x["player"]==p and x["locate"]==EXTRA and
                   [p,x["index"],x["card_id"]] not in facts["extra"] for x in board["cards"])):
        return {}
    free = [u for u in available(s,EXTRA,LARGE) if u not in s.seat.stays]
    return {free[0]:sample} if free else {}


def fusion_on_flip(s,at,end):
    """An opponent flipped a continuous trap and we received the
    response to that very link. A previously witnessed Fusion Summon
    in the same series can supply its eligibility class at this check.
    Keep the original extra pile and its unknown identities intact.
    """
    p = s.him
    if (at+1 != end or at < 3 or s.want[at][0] != "ChainSet" or not s.public.chain
            or s.public.resolving or s.public.locked or not s.public.activating):
        return {}
    q = s.asked[s.next]
    if q.get("ask") != ["RunDialog",4,1,3] or not q.get("said"):
        return {}
    prior,flip,happen,link = s.want[at-3:end]
    _,player,z,number,mid = link
    active = s.public.activating
    uid = active.get("uid")
    prev = s.public.chain[-1]
    if (player != 257*p or not 7 <= z < HAND or not mid or not uid or uid&1 != p
            or number != len(s.public.chain)+1 or prev.get("player") != s.me
            or prior != ["ChainSet",257*s.me,prev["zone"],number-1,prev["card"]]
            # The flip has no UID in the native log. The immediately
            # adjacent activation and the current slot do have it.
            or s.uids[at-3] != prev.get("uid") or s.uids[at-2] not in (0,uid) or s.uids[at-1] != uid
            or flip != ["CardFlipTurn",1<<14|z<<1|p,1,0,mid]
            or happen != ["CardHappen",flip[1],mid,0,mid]
            or active != dict(player=p,zone=z,uid=uid,card=mid,effect=0)
            or PRINTED.get(mid,(0,))[0]&0x20004 != 0x20004 or not SERIES.get(mid)):
        return {}
    packet = q["said"][0]
    frame,facts = packet["frame"],packet["facts"]
    board = frame["board"]
    chain = facts.get("chain",())
    offset = facts.get("log_at")
    if (type(offset) is not int or not 0 <= offset <= at-2 or facts.get("log") != s.want[offset:end]
            or facts.get("ask") != q["ask"] or facts.get("locked") != [] or facts.get("activating") is not None
            or facts.get("resolving") is not None or len(chain) != number
            or chain[-1] != dict(player=p,zone=z,number=number,card=mid,effect=0,state=0,now=[p,z,0],targets=[])
            or board.get("my_player") != s.me or board.get("phase") not in (2,4)
            or board["phase"] != s.e("DuelGetCurrentPhase") or board.get("turn") != s.e("DuelGetTurnNum")
            or board.get("turn_player") != s.e("DuelWhichTurnNow")
            or (frame.get("window"),frame.get("subtype")) != ("RunDialog",4)
            or [(r.get("api"),r.get("args"),r.get("card_id")) for r in frame.get("choices",())]
               != [("dialog",[1],mid),("dialog",[0],mid)]
            or not visible_source(s,board,(p,z,0),uid,mid) or not pending_links(s,board,chain[:-1],uid)):
        return {}
    # Only an earlier public Extra Deck exit and its own successful
    # summon support a class. An incidental mention is insufficient.
    products = {s.first(x) for group in SERIES[mid] for x in FUSION_GROUPS.get(group,())}
    prior_types = set()
    for k in range(2,at-3):
        event,owner,unused,flags,name = s.want[k]
        if (event != "CutinSuccess" or owner != p or unused or not flags&0x800 or not name
                or s.first(name) not in products):
            continue
        move,summon = s.want[k-2:k]
        dst = move[3]
        handle = s.uids[k]
        if (handle and handle&1 == p and s.uids[k-2:k] == [handle,handle]
                and move == ["CardMove",3<<16,p | EXTRA<<1,dst,name] and dst>>14 in (1,3)
                and place(dst)[0] == p and place(dst)[1] < 7 and not place(dst)[2]
                and summon == ["RunSpSummon",dst,0,0,name]):
            prior_types.add(s.first(name))
    extra = s.pile(p,EXTRA)
    if (not prior_types or len(extra) != s.e("DuelGetCardNum",p,EXTRA)
            or not visible_extra(s,board,facts,extra)):
        return {}
    slots = [u for u in available(s,EXTRA,LARGE)
             if u&1 == p and u not in s.seat.stays and u not in s.seat.visible and not s.way(u)]
    needed = sorted(prior_types - {s.first(s.card(u)) for u in extra if u not in slots})
    return dict(zip(slots,needed)) if len(needed)<=len(slots) else {}


def prior_fusion(s, at, end):
    """A confirmed grave target may require an eligible Extra Deck
    monster before the target can even appear. A previous public Fusion
    Summon by this same effect supplies a temporary compatibility class.
    No named card is added to the opponent's recorded deck."""
    start = end - 5
    if (start < 0 or not start <= at < end-1 or end > len(s.want)
            or s.next and start < s.asked[s.next-1]["end"]):
        return None
    effect, paid, debit, lock, link = s.want[start:end]
    p, z, index = place(effect[1])
    number = len(s.public.chain)+1
    if (effect[0] != "CardHappen" or p != s.him or z >= 7 or index or not effect[1] >> 14 & 1
            or not effect[4] or not effect[3] >> 16 or effect[2] != effect[4]
            or not paid_link(paid, debit, link, p, z, effect[4], number)
            or lock[0] != "CardLockon" or lock[1] != p or lock[2] & 255 != GRAVE or lock[3:] != [0, 0]
            or not s.asked[s.next].get("said")):
        return None
    active = s.public.activating or {}
    if any(k in active and active[k] != value
           for k,value in dict(player=p,zone=z,card=effect[4],effect=effect[3] >> 16).items()):
        return None
    q = s.asked[s.next]["said"][0]
    chain = q["facts"]["chain"]
    top = lock[2] >> 8
    if len(chain) != number:
        return None
    if number > 1:
        if not paid_response(s,q,start,at):
            return None
    elif (not first_source(s,p,z,effect[4]) or chain[0]["number"] != 1 or chain[0]["state"] or chain[0]["card"] != effect[4]
          or chain[0]["zone"] != z or chain[0]["player"] != p or chain[0]["effect"] != effect[3] >> 16
          or chain[0].get("now",[p,z,0]) != [p,z,0] or chain[0]["targets"] != [[p, GRAVE, top]]):
        return None
    target = promoted_pile(s,q,lock,(),start+3)
    if not target:
        return None
    extra = s.pile(p,EXTRA)
    if (len(extra) != s.e("DuelGetCardNum",p,EXTRA)
            or not visible_extra(s,q["frame"]["board"],q["facts"],extra)
            or s.uid(p,z,0) in extra or set(extra).intersection(s.pile(p,GRAVE))):
        return None
    for i in range(start-1, 3, -1):
        finish = s.want[i]
        if finish[0] != "ChainEnd" or finish[1] & 1 != p or finish[4] != target[1]:
            continue
        move, summon, success = s.want[i-3:i]
        step = i-4
        while step >= 0 and s.want[step][0] == "CardMove":
            step -= 1
        if (step >= 0 and s.want[step] == ["ChainStep", finish[1], finish[2], 0, finish[4]]
                and move[:3] == ["CardMove", 3 << 16, p | EXTRA << 1]
                and place(move[3])[0] == p and place(move[3])[1] < 7 and not place(move[3])[2]
                and move[3] >> 14 in (1,3) and PRINTED.get(move[4],(0,))[0] & 0x41 == 0x41
                and summon == ["RunSpSummon", move[3], 0, 0, move[4]] and success[:3] == ["CutinSuccess", p, 0]
                and success[3] & 0x800 and success[4] == move[4]):
            return move[4]
    return None


def promoted_pile(s, packet, lock, after, row):
    """An activation target is moved to the top of its public pile.
    A later prompt can also contain cards newly appended to that pile."""
    p = s.him
    zone = lock[2] & 255
    if zone not in (GRAVE, OUT):
        return None
    members = s.pile(p, zone)
    size = len(members)
    if (not size or not all(members) or len(set(members)) != size
            or lock != ["CardLockon", p, (size - 1) << 8 | zone, 0, 0]):
        return None
    # A face-down bystander is an opaque position. Only a public
    # arrival can identify the selected card in a mixed banished pile.
    pile = []
    for i,uid in enumerate(members):
        if zone == OUT and not s.up(p,i):
            pile.append(None)
        elif mid := s.card(uid):
            pile.append(mid)
        else:
            return None
    history = getattr(s,"arrivals",None)
    if None in pile and (not history or row not in history.by_row):
        return None
    appended = []
    for view, a, b, c, name in after:
        if (view in ("CardSwap", "MonstShuffle")
                or view in ("CardHappen", "CardFlipTurn") and place(a)[:2] == (p, zone)
                or view == "CardLockon" and (a & 1, b & 255) == (p, zone)
                or view == "CardMove" and place(b)[:2] == (p, zone)):
            return None
        if view == "CardMove" and place(c)[:2] == (p, zone):
            if not name or not c >> 14 & 1 or place(c)[2] != size + len(appended):
                return None
            appended.append(name)
    board = packet["frame"]["board"]
    grave = [x for x in board["cards"] if (x["player"], x["locate"]) == (p, zone)]
    if not all(type(x["index"]) is int and (
            x["face_up"] is True and x["card_id"]
            or zone == OUT and x["face_up"] is False and x["card_id"] == 0) for x in grave):
        return None
    visible = sorted(((x["index"], x["card_id"] if x["face_up"] else None) for x in grave),
                     key=lambda pair: pair[0])
    counts = board.get("counts")
    if counts is not None and (not isinstance(counts, (list, tuple)) or len(counts) != 2
                               or not isinstance(counts[p], (list, tuple)) or len(counts[p]) <= zone
                               or type(counts[p][zone]) is not int or counts[p][zone] != len(visible)):
        return None
    if (len(visible) != size + len(appended)
            or [k for k, _ in visible] != list(range(len(visible)))):
        return None
    target = visible[size-1][1]
    if not target:
        return None
    if history and row in history.by_row:
        if history.by_row[row][1:] != (p,zone,target):
            return None
        uid = piles.current(s,row)
        if not uid or uid not in members:
            return None
        i = members.index(uid)
        # The movement counter excludes face-up flips. Check the
        # independent serial recorded by each snapshot, including when
        # two copies still have the same printing after promotion.
        order = members[:i] + members[i+1:] + [uid]
        slots, numbers = set(), set()
        for item in packet["facts"].get("pile_names",()):
            if not isinstance(item,(tuple,list)) or len(item) not in (5,6):
                return None
            if tuple(item[:2]) != (p,zone):
                continue
            k, printed = item[2:4]
            if (any(type(n) is not int for n in item) or k in slots or not 0 <= k < len(visible)
                    or not printed or visible[k][1] != printed or item[4] <= 0):
                return None
            slots.add(k)
            if len(item) == 5:
                continue
            serial = item[5]
            if item[4] == printed or serial <= 0 or serial in numbers:
                return None
            if k < size:
                stay = s.seat.stays.get(order[k])
                if (not stay or stay[1:] != (p,zone,printed)
                        or getattr(history,"movement",{}).get(stay[0]) != serial
                        or s.seat.pile_entry.get(order[k]) != serial):
                    return None
            elif serial in s.seat.pile_entry.values():
                return None
            numbers.add(serial)
    else:
        if pile.count(target) != 1:
            return None
        i = pile.index(target)
    if [code for _, code in visible] != pile[:i] + pile[i+1:] + [target] + appended:
        return None
    return i, target


def xyz_options(s, source, target, zone):
    """An Xyz referring to a spell by name, or the next Rank of the
    same series as a publicly targeted monster. These are properties
    of the printed cards, not identities assigned to the opponent."""
    shared = SERIES.get(source, frozenset()) & SERIES.get(target, frozenset())
    if not shared:
        return set()
    if zone < 7 and CARD_TYPES.get(source) == 1 and CARD_TYPES.get(target) == 2:
        return {mid for mid in XYZ_LISTED.get(target, ()) if shared & SERIES.get(mid, frozenset())}
    if not (7 <= zone < HAND and CARD_TYPES.get(source) == 2 and CARD_TYPES.get(target) == 1):
        return set()
    p = s.him
    bases = [(target, XYZ_RANKS[target])] if target in XYZ_RANKS else []
    for z in range(7):
        uid = s.uid(p, z, 0)
        if not uid or not s.e("DuelGetCardFace", p, z, 0) & 255:
            continue
        mid = s.card(uid)
        if mid in XYZ_RANKS and shared & SERIES.get(mid, frozenset()):
            rank = s.e.basic(p, z, 0)[10]
            if rank:
                bases.append((mid, rank))
    if len({rank for _, rank in bases}) != 1:
        return set()
    # A revived Xyz can itself belong to several series. Its higher
    # Rank may belong to a different one of those printed series.
    return {product for mid, rank in bases for group in SERIES[mid]
            for product in XYZ_PRODUCTS.get((group, rank + 1), ())}


def later_links(rows, chain):
    """A disabled first link may be followed by a different chain before
    this seat is asked. Match all its open links to the next observation."""
    return follow_links(rows, chain, [], set())


def material_timing(s, rows):
    """The current effect has started. The public materials must be
    used after the chain, or during an effect that actually resolves."""
    n = s.public.resolving
    if not n or not piles.resolving_link(s.public,s.him):
        return False
    active = [(x["player"],x["zone"],x["number"],x["card"]) for x in s.public.chain[:n]]
    disabled = set()
    for view,_,_,number,card in s.want[s.begin(s.cursor):s.cursor]:
        if view == "CardDisable" and number <= n:
            if not 1 <= number < n or active[number-1][3] != card:
                return False
            disabled.add(number)
    return follow_links(rows, None, active, disabled)


def follow_links(rows, chain, active, disabled):
    """Consume a public sequence of links, starting either at a chain
    boundary or inside the current link. A material group can also be
    the next operation of a running link."""
    running = stepped = resolving = bool(active)
    for view, a, b, n, card in rows:
        if active and view in ("TurnChange", "PhaseChange", "DuelEnd"):
            return False
        if view == "ChainSet":
            if resolving or n != len(active)+1 or not card:
                return False
            active.append((a & 1, b, n, card))
        elif view == "ChainRun":
            if running or not active or active[-1] != (a & 1, b, n, card):
                return False
            running = resolving = True
        elif view == "ChainStep":
            if (not running or stepped or n or len(active) in disabled
                    or active[-1] != (a & 1, b, len(active), card)):
                return False
            stepped = True
        elif view == "CardDisable":
            if (not running or not 1 <= n <= len(active) or n in disabled
                    or n == len(active) and stepped or active[n-1][3] != card):
                return False
            disabled.add(n)
        elif view == "ChainEnd":
            if not running or active.pop() != (a & 1, b, n, card):
                return False
            running = stepped = False
            resolving = bool(active)
            disabled.discard(n)
    if chain is None:
        return not active or running and stepped
    return (not running and not disabled and all(x.get("state") == 0 for x in chain)
            and active == [(x["player"], x["zone"], x["number"], x["card"]) for x in chain])


def published_target(s, start, marker, end, *, materials=0):
    """Check a field activation and its target against the received
    public snapshot, including a first link immediately negated."""
    if start < 0 or marker+2 > end or s.want[start][0] != "CardHappen":
        return None
    effect = s.want[start]
    lock, link = s.want[marker:marker+2]
    player, zone, index = place(effect[1])
    card, number = effect[4], effect[3] >> 16
    if (lock[0] != "CardLockon" or lock[2] & 255 not in (GRAVE, OUT) or not card or not number
            or player != s.him or zone >= HAND or index or not effect[1] >> 14 & 1
            or effect[2] != card or link != ["ChainSet", player * 257, zone, 1, card]
            or not s.asked[s.next].get("said") or not first_source(s, player, zone, card)
            or not s.e("DuelGetCardFace", player, zone, 0) & 255):
        return None
    packet = s.asked[s.next]["said"][0]
    board = packet["frame"]["board"]
    if board.get("my_player") != s.me or "chain" not in packet["facts"]:
        return None
    chain = packet["facts"]["chain"]
    after = s.want[marker+2:end]
    target = promoted_pile(s, packet, lock, after, marker)
    if not target:
        return None
    field = [x for x in board["cards"] if (x["player"], x["locate"]) == (player, zone)]
    counts = board.get("counts")
    moved = False
    if not after:
        if (len(chain) != 1 or chain[0].get("number") != 1 or chain[0].get("state") != 0
                or chain[0].get("now") != [player, zone, 0] or chain[0].get("effect") != number
                or chain[0].get("card") != card or chain[0].get("player") != player or chain[0].get("zone") != zone
                or chain[0].get("targets") != [[player, lock[2] & 255, lock[2] >> 8]]):
            return None
    elif (after[:3] != [["ChainRun", *link[1:]], ["CardDisable", 0, 0, 1, card], ["ChainEnd", *link[1:]]]
          or not later_links(after[3:], chain)):
        return None
    else:
        for view, _, b, c, mid in after[3:]:
            if view != "CardMove":
                continue
            if place(c) == (player, zone, 0):
                return None
            if place(b) == (player, zone, 0):
                if moved or not b >> 14 & 1 or mid != card:
                    return None
                moved = True
    if (len(field) != int(not moved) or counts is not None and counts[player][zone] != len(field)+materials
            or field and (field[0]["index"] or not field[0]["face_up"] or field[0]["card_id"] != card)):
        return None
    return card, target[1], zone


def paid_grave(s, at, end):
    """Allow the same private eligibility check while paying LP.
    The observed target is a public spell or trap, not a deck list."""
    if (not 0 <= at < end <= len(s.want) or s.next >= len(s.asked)
            or s.asked[s.next]["end"] != end or s.cursor != at):
        return False
    row = s.want[at]
    if row[0] == "LifeDamage" and row[3] in (512,513):
        start = at - (1 if row[3] == 513 else 2)
    elif row[0] == "CardLockon":
        start = at - 3
    else:
        return False
    if (start < 0 or start+5 > end or s.next and start < s.asked[s.next-1]["end"]
            or not getattr(s,"arrivals",None) or start+3 not in s.arrivals.by_row):
        return False
    effect, paid, debit, lock, link = s.want[start:start+5]
    p,z,i = place(effect[1])
    active = s.public.activating or {}
    if (z >= 7 or i or p != s.him or lock[2] & 255 != GRAVE or not active.get("uid")
            or not paid_link(paid,debit,link,p,z,effect[4])
            or (active.get("player"),active.get("zone"),active.get("card"),active.get("effect")) !=
               (p,z,effect[4],effect[3] >> 16)):
        return False
    proof = published_target(s,start,start+3,end)
    return bool(proof and CARD_TYPES.get(proof[1]) in (2,4))


def xyz_target(s, at, end):
    """Use a temporary class representative for the eligibility check
    of an already published target. Never select or identify a product."""
    start = at - int(s.want[at][0] == "CardLockon")
    proof = published_target(s,start,start+1,end)
    if not proof:
        return None
    card, target, zone = proof
    player = s.him
    options = xyz_options(s, card, target, zone)
    # If there is already a disclosed product of this class, the
    # simulator can check it directly without an anonymous witness.
    if not options or any(s.first(s.card(u)) in options for u in s.pile(player, EXTRA)):
        return None
    return min(options)


def referenced_target(s, at, end):
    """An Xyz summon opens a link on a particular face-up pile card.
    Its single printed reference, in the same series and at the host's
    Rank, can supply the required class only for this targeting check."""
    start = end-3
    if (start < 3 or at not in (start,start+1) or s.want[start][0] != "CardHappen"
            or s.want[start-1][0] != "CutinSuccess" or s.want[start+1][0] != "CardLockon"
            or getattr(s.public,"locked",None) != []
            or s.next and s.asked[s.next-1]["end"] > start-3
            or not s.asked[s.next].get("said") or not getattr(s,"arrivals",None)):
        return {}
    p = s.him
    summon,call,success,act,lock,link = s.want[start-3:end]
    src = act[4]
    owner,z,i = place(act[1])
    if (src not in XYZ_RANKS or owner != p or z >= 7 or i
            or summon != ["CardMove",3<<16,p | EXTRA << 1,act[1],src]
            or call != ["RunSpSummon",act[1],0,0,src] or success != ["CutinSuccess",p,0,0x805,src]
            or act[0] != "CardHappen" or lock[0] != "CardLockon" or lock[2] & 255 not in (OUT,GRAVE)
            or link != ["ChainSet",p*257,z,1,src] or not (target := piles.current(s,start+1))):
        return {}
    uid = s.uid(p,z,0)
    mid = s.card(target)
    named = REFERENCED_MONSTERS.get(mid)
    if (not named or mid not in MONSTER_TRAITS or mid == named
            or not SERIES.get(src,set()).intersection(SERIES.get(mid,()),SERIES.get(named,()))
            or MONSTER_TRAITS[named][2] != XYZ_RANKS[src] or s.e.basic(p,z,0)[10] != XYZ_RANKS[src]
            or not uid or uid == target or uid & 1 != p or target & 1 != p
            or s.uids[start-3:at] != [uid]*(at-start+3)):
        return {}
    packet = s.asked[s.next]["said"][0]
    board, facts = packet["frame"]["board"], packet["facts"]
    active = dict(player=p,zone=z,uid=uid,card=src,effect=act[3] >> 16)
    if (s.public.activating != (active if at > start else None)
            or not visible_source(s,board,(p,z,0),uid,src)
            or facts.get("pile_refs",[]).count([start+1,s.arrivals.by_row[start+1][0]]) != 1):
        return {}
    host, = [c for c in board["cards"] if (c["player"],c["locate"],c["index"]) == (p,z,0)]
    n = host.get("overlay")
    if (type(n) is not int or n <= 0 or s.e("DuelGetThisCardOverlayNum",p,z) != n
            or host.get("rank") != XYZ_RANKS[src]
            or board["counts"][p][z] != n+1 or board["counts"][p][DECK] != s.e("DuelGetCardNum",p,DECK)
            or published_target(s,start,start+1,end,materials=n) != (src,mid,z)):
        return {}
    under = [s.uid(p,z,j+1) for j in range(n)]
    lists = [x.get("under") for x in facts.get("field",()) if x.get("at") == [p,z]]
    if (not all(under) or len(set([uid,target,*under])) != n+2
            or len(lists) != 1 or not isinstance(lists[0],list) or len(lists[0]) != n
            or any(type(c) is not int or c <= 0 for c in lists[0])
            or any(not s.e("DuelGetCardFace",p,z,j+1) & 255 for j in range(n))
            or lists[0] != [s.card(u) for u in under]):
        return {}
    slots = available(s,DECK,MONSTER)
    if (not slots or any(s.first(s.card(u)) == named for u in s.pile(p,DECK))
            or any(s.up(p,i) and s.first(s.card(u)) == named for i,u in enumerate(s.pile(p,OUT)))):
        return {}
    return {slots[0]:named}


def grave_tuner(s, at, end):
    """A disclosed Tuner and a second face-up monster supply an
    eligibility class. The opponent's actual Extra Deck stays unknown."""
    start = end-3
    if (start < 0 or at not in (start, start+1) or s.public.resolving or s.public.chain
            or not s.asked[s.next].get("said")):
        return None
    action, lock, link = s.want[start:end]
    p, z, i = place(action[1])
    source = action[4]
    if (action[0] != "CardHappen" or p != s.him or z != GRAVE or not action[1] >> 14 & 1
            or not action[3] >> 16 or action[2] != source or source not in TUNERS
            or lock != ["CardLockon",p,i << 8 | GRAVE,0,0]
            or link != ["ChainSet",p*257,GRAVE,1,source]):
        return None
    packet = s.asked[s.next]["said"][0]
    board, chain = packet["frame"]["board"], packet["facts"].get("chain", ())
    pile = s.pile(p, GRAVE)
    counts = board.get("counts")
    if (not i or len(pile) != i+1 or len(set(pile)) != len(pile) or board.get("my_player") != s.me
            or not isinstance(counts, (list, tuple)) or len(counts) != 2
            or not isinstance(counts[p], (list, tuple)) or len(counts[p]) <= GRAVE
            or type(counts[p][GRAVE]) is not int or counts[p][GRAVE] != len(pile)
            or not isinstance(chain, (list, tuple)) or len(chain) != 1 or not isinstance(chain[0], dict)
            or chain[0].get("number") != 1 or chain[0].get("state") != 0 or chain[0].get("player") != p
            or chain[0].get("card") != source or chain[0].get("effect") != action[3] >> 16
            or chain[0].get("zone") != GRAVE or chain[0].get("now") != [p,GRAVE,i-1]
            or chain[0].get("targets") != [[p,GRAVE,i]]):
        return None
    visible = []
    for x in board.get("cards", ()):
        if (x.get("player"), x.get("locate")) != (p, GRAVE):
            continue
        if (x.get("face_up") is not True or type(x.get("index")) is not int
                or type(x.get("card_id")) is not int or x["card_id"] <= 0):
            return None
        visible.append((x["index"], x["card_id"]))
    visible.sort()
    before = list(map(s.card, pile))
    if len(visible) != len(pile) or not all(before) or before.count(source) != 1:
        return None
    target = visible[-1][1]
    if (target in TUNERS or before.count(target) != 1 or target not in PRINTED
            or s.public.activating and s.public.activating.get("uid") != pile[before.index(source)]):
        return None
    after = [name for name in before if name not in (target,source)] + [source, target]
    if visible != list(enumerate(after)):
        return None
    race, total = PRINTED[source][2], 0
    for mid in (source, target):
        kind, _, _, level = PRINTED[mid]
        if not kind & 1 or kind & (0x800000 | 0x4000000) or not level & 255:
            return None
        current = s.e.basic(p, GRAVE, before.index(mid))
        if (not race or not isinstance(current, (list, tuple)) or len(current) < 7
                or type(current[6]) is not int or RACES.get(current[6]) != race):
            return None
        total += level & 255
    options = {mid for mid in SYNCHROS if PRINTED[mid][2] == race and PRINTED[mid][3] & 255 == total}
    if options and not any(s.card(u) in options for u in s.pile(p, EXTRA)):
        return min(options)


def available(s, zone, default):
    """Free placeholders not already named or restricted by other observations."""
    p, at = s.him, s.cursor
    shown = s.public.shown[zone][p] if zone != HAND else ()
    named = getattr(getattr(s, "seat", None), "met", ()) if zone == EXTRA else ()
    pile = s.pile(p, zone)
    if len(set(pile)) != len(pile):
        return []
    def unrestricted(uid):
        way = s.way(uid)
        return not way or not (s.book.must(way) or any(s.book.never.get(stay) for stay in s.book.ways[way]))
    return [uid for i, uid in enumerate(pile)
            if uid and uid not in shown and uid not in named and s.loose(uid)
            and (at, uid) not in s.excluded and unrestricted(uid)
            and (zone != HAND or not s.e("DuelGetHandCardOpen", p, i) & 255)
            and (zone == DECK or not s.e("DuelGetCardFace", p, zone, i) & 255)
            and (default is None or s.card(uid) == default)]


def delayed_command(s, at, board):
    """An end-phase trigger can also be ordered after other effects,
    on either turn. Match the public timing boundary and the simulator's
    pending-effect command immediately preceding its confirmation."""
    if not s.next or len(s.stack) < 2:
        return False
    prior = s.asked[s.next-1]
    if (prior["end"] != at-1 or prior.get("ask") != ["WaitInput",4,0,2]
            or not prior.get("said")):
        return False
    packet = prior["said"][0]
    frame, facts = packet["frame"], packet["facts"]
    previous = frame["board"]
    if (frame.get("window") != "WaitInput" or frame.get("subtype") != 4
            or facts.get("ask") != prior["ask"] or facts.get("chain") != []
            or facts.get("locked") != [] or facts.get("activating") is not None
            or facts.get("resolving") is not None
            or any(previous.get(k) != board[k] for k in ("my_player","turn","turn_player","phase","counts"))):
        return False
    command = s.stack[-2]
    if (command.cursor != at-1 or command.next != s.next
            or command.waiting != ("WaitInput",4,0,2,s.him)
            or not 1 <= command.n <= len(command.ways)):
        return False
    calls = command.ways[command.n-1]
    offered = command.offer
    if (len(calls) != 1 or len(calls[0]) != 5 or not offered
            or calls[0][:3] != ("DuelComDoCommand", s.him, d.NOWHERE)
            or calls[0][4] != 3 or type(calls[0][3]) is not int or not 0 <= calls[0][3] < len(offered)):
        return False
    item = offered[calls[0][3]]
    # Delayed actions can carry a name without an instance. The
    # following confirmation supplies the instance in that case.
    return (len(item) == 6 and all(type(n) is int for n in item)
            and item[0] == s.want[at-1][4] and item[1] in (0,s.uids[at-1])
            and item[2:] == (d.NOWHERE,0,0,0))


def delayed_controller(s,packet,at,uid,mid):
    """The instance can belong to this seat and still have resolved
    under the opponent's control. Verify that public stay on this turn."""
    p = s.him
    board,facts = packet["frame"]["board"],packet["facts"]
    base = facts.get("log_at")
    if type(base) is not int or not 0<=base<at or facts.get("log")!=s.want[base:at]:
        return False
    for n in range(at-2,1,-1):
        view,side,z,number,name = s.want[n]
        if view=="TurnChange":
            break
        if view!="ChainEnd" or s.uids[n]!=uid:
            continue
        start = s.begin(n)
        close = next((i+1 for i in range(n,at-1)
                      if s.want[i][0]=="ChainEnd" and s.want[i][3]==1),None)
        if (side!=257*p or not 0<=z<7 or name!=mid or not number or s.uids[n-2]!=uid
                or s.want[n-2:n]!=[["ChainRun",side,z,number,mid],["ChainStep",side,z,0,mid]]
                or close is None or not later_links(s.want[start:close],[])
                or not s.same_monster(s.want[n+1:at-1],(p,z))
                or visible_object(s,board,(p,z,0),uid)!=mid):
            return False
        for j in range(n-3,start,-1):
            row = s.want[j]
            if row[0] in ("TurnChange","PhaseChange") or row[0]=="ChainEnd" and row[3]==1:
                break
            if row[0]!="ChainSet" or row[3]!=number:
                continue
            effect = s.want[j-1][3]>>16
            return (row==["ChainSet",side,z,number,mid] and s.uids[j-1:j+1]==[uid,uid]
                    and effect>0 and s.want[j-1]==["CardHappen",p | z<<1 | 1<<14,mid,effect<<16,mid]
                    and s.same_monster(s.want[j+1:n-2],(p,z))
                    and dict(turn=board["turn"],player=p,zone=z,card=mid,effect=effect)
                    in facts.get("happened",[])[:-1])
        return False
    return False


def empty_phase_transfer(s, at):
    """The next timing question follows a delayed end-phase effect
    with no intervening move, reveal or shuffle. A deck made entirely
    of placeholder monsters must not create an unobserved search."""
    p = s.him
    if (not 1 <= at <= len(s.want) or s.public.chain
            or s.public.activating or s.public.resolving or s.public.locked or not s.stack):
        return {}
    mid = s.want[at-1][4]
    q = s.asked[s.next]
    if (not mid or s.want[at-1] != ["CardHappen",2*d.NOWHERE+p,mid,0,mid]
            or q["end"] != at or q["ask"] != ["RunDialog",4,1,1] or not q.get("said")):
        return {}
    uid = s.uids[at-1]
    last = s.stack[-1]
    if (not uid or s.card(uid) != mid
            or last.cursor != at or last.next != s.next or not last.waiting
            # The confirmation callback is addressed to seat zero for
            # either player. The subject's seat is in the high word.
            or last.waiting != ("RunDialog",2,1,p<<16 | uid,0)
            or not 1 <= last.n <= len(last.ways) or last.ways[last.n-1] != [("DuelDlgSetResult",1)]):
        return {}
    packet = q["said"][0]
    board = packet["frame"]["board"]
    facts = packet["facts"]
    entered = (at >= 2 and s.want[at-2] == ["PhaseChange",p,5,0,0] and board["turn_player"] == p
               and (not s.next or s.asked[s.next-1]["end"] <= at-2))
    if (packet["frame"].get("window") != "RunDialog" or packet["frame"].get("subtype") != 4
            or facts.get("ask") != q["ask"] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or not facts.get("happened") or facts["happened"][-1] !=
               dict(turn=board["turn"],player=p,zone=d.NOWHERE,card=mid,effect=0)
            or board["my_player"] != s.me or board["turn_player"] not in (s.me,p) or board["phase"] != 5
            or s.e("DuelWhichTurnNow") != board["turn_player"] or s.e("DuelGetCurrentPhase") != 5
            or s.e("DuelGetTurnNum") != board["turn"] or facts.get("chain") != []
            or not entered and not delayed_command(s,at,board)
            or uid&1!=p and not delayed_controller(s,packet,at,uid,mid)
            or any(board["counts"][p][z] != s.e("DuelGetCardNum",p,z) for z in (DECK,HAND,GRAVE,OUT))):
        return {}
    slots = available(s,DECK,MONSTER)
    if not slots or len(slots) != board["counts"][p][DECK]:
        return {}
    return {u:TRAP for u in slots}


def spent_backrow(s,board,n,start,closed):
    """A resolved spell or trap can leave before a new trigger.
    Match its particular instance at resolution and in the grave."""
    if not 0<=start<closed<=n<s.cursor or n>=len(s.uids):
        return 0
    view,flags,old,new,name = s.want[n]
    owner,z,i = place(old)
    dst = place(new)
    uid = s.uids[n]
    if (view!="CardMove" or flags!=12<<16 or not name or old>>14!=1 or i or not 7<=z<HAND
            or new>>14!=1 or dst[:2]!=(owner,GRAVE) or not uid
            or not any(s.want[k][0]=="ChainEnd" and s.want[k][1:3]==[257*owner,z]
                       and s.want[k][4]==name and s.uids[k]==uid for k in range(start,closed))
            or visible_object(s,board,dst,uid)!=name):
        return 0
    return uid


def after_summon_cleanup(s,start,n,end):
    """A response to the new link also acknowledges the previous
    spell's exit and the exact face-up banished payment."""
    q = s.asked[s.next]
    if (n<start+2 or n+3!=end or not q.get("said") or s.want[n-2][0]!="ChainEnd"
            or s.want[n-2][3]!=1):
        return False
    packet = q["said"][0]
    facts,board = packet["facts"],packet["frame"]["board"]
    effect,cost,link = s.want[n:end]
    p,z,_ = place(effect[1])
    dest = place(cost[3])
    payer = place(cost[2])
    if (facts.get("log_at")!=start or facts.get("log")!=s.want[start:end]
            or facts.get("ask")!=q["ask"] or board.get("my_player")!=s.me
            or facts.get("chain")!=[dict(player=p,zone=z,number=1,card=link[4],effect=effect[3]>>16,
                                        now=list(dest if payer==(p,z,0) else (p,z,0)),state=0,targets=[])]
            or board["counts"][p][OUT]!=dest[2]+1):
        return False
    if payer!=(p,z,0) and visible_object(s,board,(p,z,0),s.uid(p,z,0))!=effect[4]:
        return False
    if payer[1]==HAND:
        if board["counts"][p][HAND]!=s.e("DuelGetCardNum",p,HAND)-1:
            return False
    elif (board["counts"][p][payer[1]]
          or any((c["player"],c["locate"])==payer[:2] for c in board["cards"])):
        return False
    shown = [c for c in board["cards"] if (c["player"],c["locate"],c["index"])==dest]
    return (len(shown)==1 and shown[0]["face_up"] is True and shown[0]["card_id"]==cost[4]
            and bool(spent_backrow(s,board,n-1,n-2,n-1)))


def summoned_payment(s, at, end):
    """A summoned monster pays a visible hand or field card.
    A shared printed class gives a temporary witness for the cost mask.
    The payment may be the source itself or a different instance."""
    if (not 0 <= at < end <= len(s.want) or s.public.chain or s.public.resolving
            or s.want[at][0] not in ("CardHappen", "CardMove")):
        return None
    n = at - int(s.want[at][0] == "CardMove")
    start = s.asked[s.next-1]["end"] if s.next else 0
    if n < start+2 or n+3 > end:
        return None
    effect, cost, link = s.want[n:n+3]
    p, z, index = place(effect[1])
    mid = effect[4]
    if (effect[0] != "CardHappen" or p != s.him or z >= 7 or index
            or effect[1] != (1<<14 | z<<1 | p) or mid != effect[2] or not effect[3] >> 16
            or mid not in MONSTER_TRAITS or cost[:2] != ["CardMove",1<<24]
            or cost[4] not in MONSTER_TRAITS or not cost[3] >> 14 & 1
            or cost[3] != (1<<14 | s.e("DuelGetCardNum",p,OUT)<<6 | OUT<<1 | p)
            or link != ["ChainSet",257*p,z,1,mid]):
        return None
    traits = MONSTER_TRAITS[mid][:3]
    slot = owner, zone, i = place(cost[2])
    if (not all(traits) or traits != MONSTER_TRAITS[cost[4]][:3] or owner != p
            or not (zone == HAND and not cost[2] >> 14 & 1
                    or zone < 7 and not i and cost[2] >> 14 & 1)):
        return None
    uid, payer = s.uid(p,z,0), s.uid(*slot)
    active = dict(player=p,zone=z,uid=uid,card=mid,effect=effect[3]>>16)
    removed = s.pile(p,OUT)
    if (not uid or not payer or uid & 1 != p or payer & 1 != p
            or s.card(uid) != mid or s.card(payer) != cost[4]
            or len(removed) != place(cost[3])[2] or len(set(removed)) != len(removed)
            or uid in removed or payer in removed or at > n and s.uids[n] != uid
            or not s.e("DuelGetCardFace",p,z,0) & 255
            or zone < 7 and not s.e("DuelGetCardFace",*slot) & 255
            or (uid == payer) != (slot == (p,z,0))
            or s.public.activating != (active if at > n else None)):
        return None
    for k in range(n-1,start,-1):
        row = s.want[k]
        if row[0] == "CutinSuccess":
            summon = s.want[k-1]
            if (s.uids[k-1] == s.uids[k] == uid and row[1:3] == [p,0] and row[4] == mid
                    and (summon[0] == "RunSummon" and row[3] == 0
                         or summon[0] == "RunSpSummon" and row[3] & 255 in (4,132))
                    and summon[1] in (effect[1],effect[1] | 1<<15) and summon[2:] == [0,0,mid]):
                return slot, traits
        elif row[0] == "CardMove":
            if k==n-1 and row[1]==12<<16 and after_summon_cleanup(s,start,n,end):
                continue
            if row[1] != 3<<16 or place(row[2]) == (p,z,0) or place(row[3]) == (p,z,0):
                break
        elif row[0] == "ChainEnd":
            if row[3] != 1:
                break
        elif row[0] not in ("RunSpSummon","DeckShuffle","HandShuffle"):
            break


def destroyed_target(s, at, end):
    """A confirmed field trigger targets the specific monster just
    destroyed. Test the lower-level class of the shared series while
    opening that target menu. No hand name survives the check."""
    start = end-3
    if (start < 1 or at not in (start,start+1) or end > len(s.want)
            or not s.asked[s.next].get("said") or not getattr(s,"arrivals",None)
            or s.public.chain or s.public.resolving or getattr(s.public,"locked",None) != []):
        return {}
    action, lock, link = s.want[start:end]
    p = s.him
    zone = 12  # field zone
    source, effect = action[4],action[3] >> 16
    if (not effect or PRINTED.get(source,(0,))[0] & 0x80002 != 0x80002
            or action != ["CardHappen",1<<14|zone<<1|p,source,effect<<16,source]
            or link != ["ChainSet",257*p,zone,1,source] or lock[0] != "CardLockon"
            or lock[2] & 255 != GRAVE):
        return {}
    q = s.asked[s.next]
    packet = q["said"][0]
    facts,frame = packet["facts"],packet["frame"]
    board = frame["board"]
    uid = s.uid(p,zone,0)
    active = dict(player=p,zone=zone,uid=uid,card=source,effect=effect)
    if (not uid or uid & 1 != p or s.public.activating != (active if at > start else None)
            or at > start and s.uids[start] != uid or not visible_source(s,board,(p,zone,0),uid,source)
            or q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or facts.get("locked") != [] or facts.get("activating") is not None or facts.get("resolving") is not None
            or not facts.get("happened") or facts["happened"][-1] !=
               dict(player=p,zone=zone,turn=board["turn"],card=source,effect=effect)
            or board.get("turn") != s.e("DuelGetTurnNum") or board.get("phase") != s.e("DuelGetCurrentPhase")
            or board.get("turn_player") != s.e("DuelWhichTurnNow")
            or board["phase"] not in (2,4)):
        return {}
    target = piles.current(s,start+1)
    if (not target or target & 1 != p or not published_target(s,start,start+1,end)
            or [r for r in facts.get("pile_refs",()) if start <= r[0] < end] !=
               [[start+1,s.arrivals.by_row[start+1][0]]]):
        return {}
    mid = s.card(target)
    kind,_,_,level = PRINTED.get(mid,(0,0,0,0))
    groups = SERIES.get(source,frozenset()).intersection(SERIES.get(mid,()))
    if (not kind & 1 or kind & (0x800000 | 0x4000000 | 0x4000)
            or (level & 255) <= 1 or len(groups) != 1):
        return {}
    # Require this exact public entrance in the current observation,
    # with no intervening return of the same printed copy.
    lower = s.asked[s.next-1]["end"] if s.next else 0
    grave = s.pile(p,GRAVE)
    position = len(grave)
    for i in range(start-1,lower-1,-1):
        view,how,old,new,name = s.want[i]
        if view not in ("CardMove","RunSpSummon","CutinSuccess","ChainEnd"):
            return {}
        if view != "CardMove":
            continue
        if place(old)[:2] == (p,GRAVE):
            return {}
        if place(new)[:2] != (p,GRAVE):
            if s.uids[i] == target:
                return {}
            continue
        position -= 1
        if (position < 0 or new != (p | GRAVE<<1 | position<<6 | 1<<14)
                or s.uids[i] != grave[position] or not name or name != s.card(grave[position])):
            return {}
        if grave[position] == target:
            owner,z,index = place(old)
            if how != 6<<16 or owner != p or z >= 7 or index or not old >> 14 & 1:
                return {}
            break
    else:
        return {}
    hand = s.pile(p,HAND)
    if (not hand or not all(hand) or len(set(hand)) != len(hand)
            or uid in hand or uid in grave or set(hand).intersection(grave)
            or board["counts"][p][HAND] != len(hand) or s.e("DuelGetCardNum",p,HAND) != len(hand)
            or facts.get("hand") != [] or any(s.e("DuelGetHandCardOpen",p,i) & 255 for i in range(len(hand)))):
        return {}
    available_hand = []
    for u in hand:
        way = s.way(u)
        if (u & 1 == p and s.loose(u) and s.card(u) == MONSTER and (at,u) not in s.excluded
                and not (way and (s.book.must(way) or any(s.book.never.get(t) for t in s.book.ways[way])))):
            available_hand.append(u)
    if not available_hand:
        return {}
    options = {m for m,(_,_,lv,_,_) in MONSTER_TRAITS.items() if 0 < lv < (level & 255)
               and PRINTED[m][0] in (0x11,0x21) and groups.intersection(SERIES.get(m,()))}
    if options and not any(s.card(u) in options for u in hand+grave):
        return {available_hand[0]: min(options)}
    return {}


def complete_recruits(s, at):
    """Several distinct levels are summoned straight from the deck.
    The complete public group is already available in the shadow. Extra
    anonymous candidates must not create another forced placement."""
    p = s.him
    if (at<2 or at>=len(s.want) or s.want[at][:3]!=["CardMove",3<<16,p | DECK<<1]
            or not (link:=piles.resolving_link(s.public,p))
            or s.want[at-2:at]!=[["ChainRun",*link],["ChainStep",257*p,link[1],0,link[3]]]
            or not (received:=targets.current_interval(s))):
        return False
    facts,end = received
    if facts["log_at"]>at-2:
        return False
    positions,levels,used = {},set(),set()
    deck = s.pile(p,DECK)
    k = at
    while k+3<=end and s.want[k][:3]==["CardMove",3<<16,p | DECK<<1]:
        move,call,success = s.want[k:k+3]
        dst,name = move[3:]
        owner,z,i = place(dst)
        level = PRINTED.get(name,(0,0,0,0))[3]&255
        uid = s.held_by_row.get(k)
        if (not level or level in levels or name not in TUNERS or z>=7 or i or owner!=p or z in positions
                or dst>>14 not in (1,3) or s.e("DuelGetCardNum",p,z)
                or call!=["RunSpSummon",dst,0,0,name] or success!=["CutinSuccess",p,0,132,name]
                or not uid or uid not in deck or uid in used or uid&1!=p or s.card(uid)!=name):
            return False
        positions[z] = name
        used.add(uid)
        levels.add(level)
        k += 3
    if (len(levels)<2 or k+2>end
            or s.want[k:k+2]!=[["DeckShuffle",p,0,0,0],["ChainEnd",*link]]):
        return False
    board = s.asked[s.next]["said"][0]["frame"]["board"]
    delta,_ = pile_delta(s.want[at:end],p,DECK)
    if board["counts"][p][DECK]!=len(deck)+delta:
        return False
    for event,a,b,c,name in s.want[k+2:end]:
        if event=="CardMove":
            owner,z,i = place(b)
            if owner==p and z in positions and not i:
                if positions.pop(z)!=name or not b>>14&1:
                    return False
            owner,z,i = place(c)
            if owner==p and z in positions and not i:
                return False
        elif event in ("CardSwap","MonstShuffle"):
            return False
    return all(targets.open_copy(board,(p,z,0),name) for z,name in positions.items())


def summon_classes(source, names):
    """Shared printed series can offer both Synchro and Xyz summons.
    Keep only products of the public Levels. Treat each alternative as
    a local eligibility class, never as the name of a hidden card."""
    groups = SERIES.get(source, frozenset())
    levels = set()
    for mid in names:
        kind, _, _, level = PRINTED.get(mid, (0,0,0,0))
        if not kind & 1 or kind & (0x800000 | 0x4000000) or not level & 255:
            return ()
        groups = groups.intersection(SERIES.get(mid, ()))
        levels.add(level & 255)
    tuners = sum(mid in TUNERS for mid in names)
    if not 0 < tuners < len(names) or len(groups) != 1 or len(levels) != 1:
        return ()
    group, = groups
    level, = levels
    ranks = XYZ_PRODUCTS.get((group,level))
    if not ranks:
        return ()
    # One Tuner plus one or more non-Tuners, all of the same Level.
    totals = {level*n for n in range(2,len(names)-tuners+2)}
    synchros = {mid for mid in SYNCHROS if group in SERIES.get(mid,()) and PRINTED[mid][3] & 255 in totals}
    return tuple(sorted(synchros | ranks)) if synchros else ()


def grave_branches(s, at, end):
    """A trap announces its branch and then locks a group one by one.
    Every later lock must still have the same private choices as the
    first one. The confirmed link terminates the current observation."""
    p = s.him
    if (end < 6 or at >= end-1 or s.want[at][0] not in ("CardFlipTurn","CardHappen","RunDialog","CardLockon")
            or s.want[end-1][0] != "ChainSet" or s.public.resolving
            or not s.asked[s.next].get("said") or not getattr(s,"arrivals",None)):
        return {}
    lower = s.asked[s.next-1]["end"] if s.next else 0
    marker = end-2
    while marker >= lower and s.want[marker][0] == "CardLockon":
        marker -= 1
    if marker < lower+2 or marker > end-4 or at < marker-2:
        return {}
    flip, action, notice = s.want[marker-2:marker+1]
    owner, zone, index = place(flip[1])
    source, effect = flip[4], action[3] >> 16
    number = len(s.public.chain)+1
    if (owner != p or not 7 <= zone <= 11 or index or not effect or CARD_TYPES.get(source) != 4
            or flip != ["CardFlipTurn",1<<14 | zone<<1 | p,1,0,source]
            or action != ["CardHappen",flip[1],source,effect<<16,source]
            or notice != ["RunDialog",p,4,1<<16 | source,0]
            or s.want[end-1] != ["ChainSet",257*p,zone,number,source]):
        return {}
    uid = s.uid(p,zone,0)
    active = dict(player=p,zone=zone,uid=uid,card=source,effect=effect)
    # The flip callback precedes updating the field. By the time
    # CardHappen has been processed the source must be face up.
    up = bool(s.e("DuelGetCardFace",p,zone,0) & 255)
    if (not uid or uid & 1 != p or s.card(uid) != source
            or s.e("DuelGetCardNum",p,zone) != 1 or at == marker-2 and up or at >= marker and not up
            or s.public.activating != (active if at >= marker else None)
            or at >= marker and s.uids[marker-1] != uid):
        return {}
    q = s.asked[s.next]
    packet = q["said"][0]
    frame, facts = packet["frame"],packet["facts"]
    board = frame["board"]
    pile = s.pile(p,GRAVE)
    size = len(pile)
    receipt = s.arrival_link(packet,s.want[end-1])
    if (not receipt or not size or q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or receipt.get("effect") != effect or receipt.get("now") != [p,zone,0]
            or receipt.get("targets") != [[p,GRAVE,size-1]] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or not facts.get("happened") or facts["happened"][-1] !=
               dict(turn=board["turn"],player=p,zone=zone,card=source,effect=effect)
            or board["counts"][p][zone] != 1 or s.e("DuelGetTurnNum") != board["turn"]
            or [(c["index"],c["card_id"],c["face_up"] is True) for c in board["cards"]
                if (c["player"],c["locate"]) == (p,zone)] != [(0,source,True)]):
        return {}
    if s.public.chain:
        below = s.public.chain[-1]
        if (marker < lower+3 or s.uids[marker-3] != below["uid"]
                or s.want[marker-3] != ["ChainSet",below["player"]*257,below["zone"],number-1,below["card"]]
                or facts["chain"][-1] != receipt
                or not pending_links(s,board,facts["chain"][:-1],uid)):
            return {}
    picked, refs = [], []
    for k in range(marker+1,end-1):
        if (s.want[k] != ["CardLockon",p,(size-1)<<8 | GRAVE,0,0]
                or not (u := piles.current(s,k)) or u not in pile or u in picked
                or s.arrivals.by_row[k][1:] != (p,GRAVE,s.card(u)) or k < at and s.uids[k] != u):
            return {}
        picked.append(u)
        refs.append([k,s.arrivals.by_row[k][0]])
    done = picked[:max(0,at-marker-1)]
    if ([r for r in facts.get("pile_refs",()) if marker < r[0] < end] != refs
            or s.public.locked != [dict(slot=(p,GRAVE,size-1),uid=u) for u in done]
            or done and pile[-len(done):] != done
            or not piles.visible_order(s,packet,p,GRAVE,[u for u in pile if u not in picked]+picked)):
        return {}
    products = summon_classes(source, [s.card(u) for u in picked])
    extra = s.pile(p,EXTRA)
    if (not products or not visible_extra(s,board,facts,extra) or set(extra).intersection(pile)
            or uid in extra or uid in pile):
        return {}
    present = {s.first(s.card(u)) for u in extra}
    required = [m for m in products if s.first(m) not in present]
    slots = available(s,EXTRA,LARGE)
    return dict(zip(slots,required)) if len(slots) >= len(required) else {}


def anonymous_before_disclosure(s):
    """A later disclosure after a hand shuffle cannot make that name
    eligible at an earlier reveal. Restore anonymity for this public
    cost only. Do not exchange the two instances or change the ledger.
    """
    p,at = s.him,s.cursor
    if (s.waiting != ("RunDialog",3,351,0,p) or s.e.waiting != s.waiting
            or at < 1 or s.next >= len(s.asked) or not s.public.activating
            or s.public.chain or s.public.resolving or s.public.locked):
        return {}
    q = s.asked[s.next]
    if (not at+5 <= q["end"] <= len(s.want) or not q.get("said")
            or s.next and s.asked[s.next-1]["end"] > at-1):
        return {}
    facts = q["said"][0]["facts"]
    base = facts.get("log_at")
    if (type(base) is not int or not 0 <= base <= at-1 or facts.get("log") != s.want[base:q["end"]]):
        return {}
    active = s.public.activating
    z,uid,mid,effect = (active[k] for k in ("zone","uid","card","effect"))
    action,show,link,shuffle,run,step = s.want[at-1:at+5]
    if (active["player"] != p or not 7 <= z < HAND or not mid or not effect or not uid or uid&1 != p
            or s.uids[at-1] != uid or s.uid(p,z,0) != uid or s.card(uid) != mid
            or not s.e("DuelGetCardFace",p,z,0)&255 or s.e.dialog()["mix"] != [[1,595],[5,mid]]
            or action != ["CardHappen",1<<14|z<<1|p,mid,effect<<16,mid]
            or show[:2] != ["CardLockon",p] or show[2]&255 != HAND or show[3] != 2 or not show[4]
            or link != ["ChainSet",257*p,z,1,mid] or shuffle != ["HandShuffle",p,0,0,0]
            or run != ["ChainRun",257*p,z,1,mid] or step != ["ChainStep",257*p,z,0,mid]):
        return {}
    hand,slot,name = s.pile(p,HAND),show[2]>>8,show[4]
    if (not 0 <= slot < len(hand) or not all(hand) or len(hand) != len(set(hand)) or uid in hand
            or len(hand) != s.e("DuelGetCardNum",p,HAND) or s.public.showing
            or any(u&1 != p or s.e("DuelGetHandCardOpen",p,i)&255
                   or s.e("DuelGetCardFace",p,HAND,i)&255 for i,u in enumerate(hand))
            or s.card(hand[slot]) != name or name == MONSTER):
        return {}
    b = s.book
    revealed = b.about[at]
    if (not revealed or b.name[revealed] != name or s.owner(b.of[revealed]) != hand[slot]
            or s.way(hand[slot]) != b.of[revealed] or (at,hand[slot]) in s.excluded
            or not b.sound(b.ways[b.of[revealed]][:b.ways[b.of[revealed]].index(revealed)+1])):
        return {}
    unknown = {}
    for u in hand[:slot]:
        if s.card(u) != name:
            continue
        w = s.way(u)
        if (not w or u in s.held or u in s.shown or s.stay.get(u,-1) >= at or (at,u) in s.excluded
                or s.owner(w) != u or b.of[revealed] == w):
            return {}
        # A card can have several stays already. All of them must
        # still be anonymous before the post-disclosure shuffle.
        prior = [t for t in b.ways[w] if b.mixed[t] is None or b.shuffles[b.mixed[t]][0] <= at]
        if (not prior or any(b.name[t] or b.kind[t] or b.never.get(t) for t in prior)
                or any(x[0] == "CardLockon" and x[4] and s.uids[i] == u for i,x in enumerate(s.want[:at]))):
            return {}
        # The other name must originate in a separate public reveal
        # already delivered in this interval, after this very shuffle.
        later = next((i for i in range(at+5,q["end"]) if s.want[i][:2] == ["CardLockon",p]
                      and s.want[i][2]&255 == HAND and s.want[i][3:] == [2,name]
                      and b.about[i] and b.of[b.about[i]] == w),None)
        if later is None or b.name[b.about[later]] != name:
            return {}
        history = b.ways[w][:b.ways[w].index(b.about[later])+1]
        extension = history[len(prior):]
        if (not extension or b.shuffles[b.mixed[extension[0]]][0] != at+2
                or not b.sound(history) or any(b.mixed[t] is None
                    or not at < b.shuffles[b.mixed[t]][0] < later
                    or s.want[b.shuffles[b.mixed[t]][0]] != shuffle for t in extension)):
            return {}
        unknown[u] = MONSTER
    return unknown


def shown_cost(s):
    """The hand cost itself, the confirmed field effect and the
    subsequent shuffle have all been announced before the next prompt."""
    at, p = s.cursor, s.him
    if (not 0 < at < len(s.want) or s.next >= len(s.asked)
            or s.next and s.asked[s.next-1]["end"] > at-1):
        return None
    q = s.asked[s.next]
    if (q["end"] != at+3 or at+3 > len(s.want) or not q.get("said") or not s.public.activating
            or s.public.chain or s.public.resolving or s.public.locked):
        return None
    action, show, link, shuffle = s.want[at-1:at+3]
    z, mid, n = place(action[1])[1],action[4],action[3]>>16
    if (not 7 <= z <= 11 or not mid or not n or action != ["CardHappen",1<<14|z<<1|p,mid,n<<16,mid]
            or show[:2] != ["CardLockon",p] or show[2] & 255 != HAND or show[3] != 2 or not show[4]
            or link != ["ChainSet",257*p,z,1,mid] or shuffle != ["HandShuffle",p,0,0,0]):
        return None
    source = s.uids[at-1]
    if (not source or source & 1 != p
            or s.public.activating != dict(player=p,zone=z,uid=source,card=mid,effect=n)):
        return None
    packet = q["said"][0]
    frame, facts = packet["frame"],packet["facts"]
    board = frame["board"]
    hand, slot, card = s.pile(p,HAND), show[2]>>8, show[4]
    if (q["ask"] != ["RunDialog",4,1,3] or frame.get("window") != "RunDialog"
            or frame.get("subtype") != 4 or facts.get("ask") != q["ask"] or facts.get("hand") != []
            or facts.get("chain") != [dict(player=p,zone=z,card=mid,effect=n,number=1,
                                           state=0,now=[p,z,0],targets=[])]
            or facts.get("locked") != [] or facts.get("activating") is not None
            or facts.get("resolving") is not None or not facts.get("happened")
            or facts["happened"][-1] != dict(turn=board["turn"],player=p,zone=z,card=mid,effect=n)
            or board["my_player"] != s.me or board["turn"] != s.e("DuelGetTurnNum")
            or board["phase"] not in (2,4) or board["phase"] != s.e("DuelGetCurrentPhase")
            or board["turn_player"] != p or s.e("DuelWhichTurnNow") != p
            or board["lp"] != [s.e("DuelGetLP",side) for side in (0,1)]
            or not visible_source(s,board,(p,z,0),source,mid)
            or not 0 <= slot < len(hand) or len(hand) != board["counts"][p][HAND]
            or not all(hand) or len(set(hand)) != len(hand) or source in hand
            or hand[slot] & 1 != p or s.card(hand[slot]) != card or s.real(hand[slot]) != card):
        return None
    return hand,slot,mid


def align_shown_cost(s, word):
    """The simulator can automatically present the first eligible
    copy. At its reveal callback, put that same instance in the public
    slot only if two indistinguishable copies shared the last shuffle."""
    p, uid = s.him, word & 0xffff
    if (word >> 16 != p or not s.stack or not uid or uid & 1 != p
            or s.e.waiting != ("RunDialog",2,590,word,0) or not s.public.showing
            or s.public.showing[:2] != (p,HAND) or not (proof := shown_cost(s))):
        return False
    hand,slot,_ = proof
    twin, other = hand[slot],s.public.showing[2]
    prev = s.stack[-1]
    if (uid == twin or not 0 <= other < len(hand) or hand[other] != uid
            or s.trail[-2:] != [("HandOpen",p,2,uid),("CardLockon",p,other<<8|HAND,2)]
            or prev.cursor != s.cursor or prev.next != s.next or prev.waiting != ("RunDialog",3,351,0,p)
            or not 1 <= prev.n <= len(prev.ways) or prev.ways[prev.n-1] != [("DuelDlgSetResult",1)]
            or s.card(twin) != s.card(uid) or s.real(uid) != s.card(uid)
            or [i for i in range(len(hand)) if s.e("DuelGetHandCardOpen",p,i) & 255] != [other]):
        return False
    x,y = s.way(uid),s.way(twin)
    book, m = s.book,s.mixed(x,y)
    if (m is None or s.owner(x) != uid or s.owner(y) != twin or uid in s.held or twin in s.held
            or s.want[book.shuffles[m][0]] != ["HandShuffle",p,0,0,0]):
        return False
    # A name learned at this very disclosure (or in a later stay)
    # cannot establish that both copies were known before the shuffle.
    for way in (x,y):
        before = book.ways[way][:book.cut(way,m)]
        if {book.name[t] for t in before if book.name[t]} != {s.card(uid)}:
            return False
    old = book.ways[x][book.cut(x,m)]
    new = book.ways[y][book.cut(y,m)]
    if (new != book.about[s.cursor] or book.name[new] != s.card(uid) or book.name[old]
            or s.stay.get(uid,-1) >= s.cursor or s.stay.get(twin,-1) >= s.cursor
            or any(book.about[k] in (old,new) for k in range(book.shuffles[m][0]+1,s.cursor))):
        return False
    if not s.hand_swap(m,[old,new],[uid,twin],0,1):
        return False
    s.exchange(p,HAND,other,slot)
    s.stats["hand disclosure bound at confirmation"] += 1
    return True


def detached_search(s, at, end):
    """A hidden search can narrow the simulator's detach menu.

    Require the complete material payment and a unique printed subseries
    with enough different Main Deck names. Only free placeholders may
    supply the missing options while evaluating this one eligibility test.
    """
    if (not at or at+3 > end or s.want[at][:2] != ["CardMove",1<<24]
            or s.want[at+1][:2] != ["CardMove",1<<24] or s.want[at-1][0] != "CardHappen"
            or not (active := s.public.activating) or s.public.chain or s.public.locked or s.public.resolving):
        return {}
    p = s.him
    z,uid,mid = (active[k] for k in ("zone","uid","card"))
    count = end-1-at
    if (not 0 <= z < 7 or mid not in XYZ_RANKS or active["player"] != p
            or at > len(s.uids) or s.uids[at-1] != uid or uid & 1 != p
            or s.want[end-1] != ["ChainSet",p*257,z,1,mid] or not s.asked[s.next].get("said")):
        return {}
    packet = s.asked[s.next]["said"][0]
    facts,board = packet["facts"],packet["frame"]["board"]
    link = s.arrival_link(packet,s.want[end-1])
    host = s.pile(p,z)
    if (not link or link.get("targets") != [] or link.get("now") != [p,z,0] or link.get("effect") != active["effect"]
            or len(host) <= count or host[0] != uid or len(set(host)) != len(host)
            or board["counts"][p][z] != len(host)-count or board["counts"][p][DECK] != s.e("DuelGetCardNum",p,DECK)
            or any(not s.e("DuelGetCardFace",p,z,k) & 255 for k in range(len(host)))):
        return {}
    items = [[s.card(u),u,z] for u in host[1:]]
    picked = s.detach_cost(items,1,len(items),facts.get("said"))
    if (not picked or len(picked) != count or any(not name for name,_,_ in items)
            or any(r[2]>>14 != 1 or place(r[3])[:2] != (p,GRAVE) for r in s.want[at:end-1])):
        return {}
    left = [c for i,(c,_,_) in enumerate(items) if i not in picked]
    rows = [x for x in board["cards"] if (x["player"],x["locate"]) == (p,z)]
    if (len(rows) != 1 or rows[0]["index"] or not rows[0]["face_up"] or rows[0]["card_id"] != mid
            or rows[0].get("overlay") != len(left)
            or [x.get("under") or [] for x in facts.get("field",()) if x.get("at")==[p,z]] != [left]):
        return {}
    paid = [items[i][1] for i in picked]
    if not piles.visible_order(s,packet,p,GRAVE,s.pile(p,GRAVE)+paid,
                               payments={u:at+i for i,u in enumerate(paid)}):
        return {}
    parents = {g for g in SERIES.get(mid,()) if 0 < g < 4096}
    if not parents:
        return {}
    groups = {}
    for card,tags in SERIES.items():
        if card not in PRINTED or card in EXTRA_MONSTERS or PRINTED[card][0] & 0x4000:
            continue
        for tag in tags:
            if tag >= 4096 and tag & 4095 in parents:
                groups.setdefault(tag,set()).add(s.first(card))
    eligible = [v for v in groups.values() if len(v)>=count]
    if len(eligible) != 1:
        return {}
    options = eligible[0]
    deck = s.pile(p,DECK)
    present = options.intersection(s.first(s.card(u)) for u in deck)
    needed = count-len(present)
    slots = available(s,DECK,MONSTER)
    if not 0 < needed <= len(slots):
        return {}
    changes = dict(zip(slots[:needed],sorted(options-present)))
    after = options.intersection(changes[u] if u in changes else s.first(s.card(u)) for u in deck)
    return changes if len(after) >= count else {}


def original_level_payment(s, at, end):
    """A face-up source can send itself and hand monsters as one cost.
    Constrain only the anonymous eligibility check, using the printed
    Levels and common Type of the publicly paid group. A name in a
    later search or a response to this link is never consulted.
    """
    if (not 0 < at or not at+2 <= end <= len(s.want) or s.want[at][:2] != ["CardMove",1<<24]
            or place(s.want[at][3])[:2] != (s.him,GRAVE) or not 0 <= s.next < len(s.asked)
            or end != s.asked[s.next]["end"] or s.asked[s.next].get("ask") != ["RunDialog",4,1,3]
            or s.public.chain or s.public.resolving or getattr(s.public,"locked",None) != []
            or not (active := s.public.activating) or not s.asked[s.next].get("said")):
        return {}
    p = s.him
    z,uid,mid,effect = (active[k] for k in ("zone","uid","card","effect"))
    packet = s.asked[s.next]["said"][0]
    facts,board = packet["facts"],packet["frame"]["board"]
    if (not 0 <= z < 7 or not uid or uid & 1 != p or active["player"] != p or not effect
            or facts.get("ask") != s.asked[s.next]["ask"]
            or (packet["frame"].get("window"),packet["frame"].get("subtype")) != ("RunDialog",4)
            or not facts.get("happened") or facts["happened"][-1] != dict(turn=board["turn"],player=p,zone=z,card=mid,effect=effect)
            or mid not in MONSTER_TRAITS or s.card(uid) != mid or s.uid(p,z,0) != uid
            or not s.e("DuelGetCardFace",p,z,0)&255 or s.e("DuelGetCardNum",p,z) != 1
            or s.want[end-1] != ["ChainSet",257*p,z,1,mid] or facts.get("said") != dict(text=58,mix=[])
            or facts.get("locked") != [] or facts.get("resolving") or facts.get("activating")
            or board["my_player"] != s.me or board["turn_player"] != p or s.e("DuelWhichTurnNow") != p
            or board["turn"] != s.e("DuelGetTurnNum") or board["phase"] != s.e("DuelGetCurrentPhase")
            or board["phase"] not in (2,4) or board["counts"][p][z]
            or any(x["player"] == p and x["locate"] == z for x in board["cards"])):
        return {}
    start = at
    while start > 0 and s.want[start-1][:2] == ["CardMove",1<<24]:
        start -= 1
    if (not start or s.next and s.asked[s.next-1]["end"] > start-1
            or s.want[start-1] != ["CardHappen",p | z<<1 | 1<<14,mid,effect<<16,mid]
            or s.uids[start-1] != uid):
        return {}
    hand,grave = list(s.pile(p,HAND)),list(s.pile(p,GRAVE))
    offset = len(grave) - (at-start)
    if (offset<0 or not all(hand+grave) or len(set([*hand,*grave,uid])) != len(hand)+len(grave)+1
            or board["counts"][p][DECK] != s.e("DuelGetCardNum",p,DECK)):
        return {}
    race,level = MONSTER_TRAITS[mid][1:3]
    if not race or not level:
        return {}
    payments = {}
    for n in range(start,end-1):
        view,flags,src,dst,name = s.want[n]
        if (view != "CardMove" or flags != 1<<24
                or dst != p | GRAVE<<1 | (offset+n-start)<<6 | 1<<14):
            return {}
        if n == end-2:
            if src >> 14 not in (1,3) or place(src) != (p,z,0) or name != mid:
                return {}
            u = uid
        else:
            _,zone,i = place(src)
            if (zone != HAND or src != p | HAND<<1 | i<<6 or name not in MONSTER_TRAITS
                    or MONSTER_TRAITS[name][1] != race or not MONSTER_TRAITS[name][2]):
                return {}
            level += MONSTER_TRAITS[name][2]
            if n < at:
                u = grave[offset+n-start]
                if i >= len(hand)+at-n or s.uids[n] != u:
                    return {}
            else:
                if i >= len(hand):
                    return {}
                u = hand.pop(i)
            if u & 1 != p or s.card(u) != name or s.real(u) != name:
                return {}
        if n >= at:
            payments[u] = n
            grave.append(u)
    link = s.arrival_link(packet,s.want[end-1])
    if (not link or link.get("effect") != effect or link.get("now") != [p,GRAVE,len(grave)-1]
            or link.get("targets") != [] or board["counts"][p][HAND] != len(hand)
            or not piles.visible_order(s,packet,p,GRAVE,grave,payments=payments)):
        return {}
    deck = s.pile(p,DECK)
    if (len(deck) != board["counts"][p][DECK] or any(not u or u&1 != p for u in deck)
            or len(set(deck)) != len(deck) or set(deck).intersection(grave+hand)):
        return {}
    slots = available(s,DECK,MONSTER)
    if not slots or any(MONSTER_TRAITS.get(s.card(u),())[1:3] == (race,level) for u in deck):
        return {}
    sample = next((card for card,values in NORMAL_TRAITS.items() if values[1:3] == (race,level)),None)
    return {slots[0]:sample} if sample else {}


def tribute_level(s, at, end):
    """A field monster Tributes itself and other face-up monsters.
    Preserve the current Level sum only if each visible payer's current
    Type agrees with the source's printed Type. A shared temporary Type
    change alone cannot establish a private recruitment class. A
    Pendulum Monster can arrive face-up in the Extra Deck instead of
    appending to the grave. Each pile has its own arrival indices."""
    p = s.him
    if (end < 4 or at >= end-1 or s.want[at][0] not in ("CardHappen","CardMove")
            or s.want[end-1][0] != "ChainSet" or not s.asked[s.next].get("said")
            or s.public.chain or s.public.locked or s.public.resolving):
        return None
    start = at-int(s.want[at][0] == "CardMove")
    if start < 0 or start+4 > end or s.next and s.asked[s.next-1]["end"] > start:
        return None
    action = s.want[start]
    z, mid, effect = place(action[1])[1],action[4],action[3]>>16
    if (z >= 7 or not mid or not effect or action != ["CardHappen",1<<14|z<<1|p,mid,effect<<16,mid]
            or s.want[end-1] != ["ChainSet",257*p,z,1,mid]
            or s.want[start+1][:2] != ["CardMove",1<<24 | 8<<16]):
        return None
    uid = s.uid(p,z,0)
    active = dict(player=p,zone=z,uid=uid,card=mid,effect=effect)
    if (not uid or uid & 1 != p or s.card(uid) != mid or at > start and s.uids[start] != uid
            or s.public.activating != (active if at > start else None)):
        return None
    pile = s.pile(p,GRAVE)
    paid, zones, total = {}, set(), 0
    grave,pendulums,extra = {},[],None
    race = PRINTED.get(mid,(0,0,0))[2]
    for n,(view,flags,src,dst,name) in enumerate(s.want[start+1:end-1],start+1):
        owner,zone,i = place(src)
        if (view != "CardMove" or flags != (1<<24 | 8<<16) or owner != p or zone >= 7 or i
                or not src >> 14 & 1 or zone in zones or not name or s.e("DuelGetCardNum",p,zone) != 1
                or not (u := s.uid(p,zone,0)) or u & 1 != p or u in paid or u in pile
                or (zone == z) != (u == uid)
                or s.card(u) != name or not s.e("DuelGetCardFace",p,zone,0) & 255):
            return None
        basic = s.e.basic(p,zone,0)
        if (not race or len(basic) < 10 or RACES.get(basic[6]) != race or not 1 <= basic[9] <= 12
                or not PRINTED.get(name,(0,))[0] & 1):
            return None
        if place(dst)[1] == EXTRA:
            if not PRINTED[name][0]&0x1000000:
                return None
            if extra is None:
                extra = s.pile(p,EXTRA)
            size = len(extra)+len(pendulums)
            if dst != (1<<14 | size<<6 | EXTRA<<1 | p):
                return None
            pendulums.append([p,size,name])
        else:
            if dst != (1<<14 | (len(pile)+len(grave))<<6 | GRAVE<<1 | p):
                return None
            grave[u] = n
        paid[u] = list(place(dst))
        zones.add(zone)
        total += basic[9]
    if uid not in paid or total > 12:
        return None
    deck = s.pile(p,DECK)
    if (not deck or any(not u or u & 1 != p for u in deck)
            or len(set(deck)) != len(deck) or set(deck).intersection(pile+list(paid))):
        return None
    q = s.asked[s.next]
    packet = q["said"][0]
    frame, facts = packet["frame"],packet["facts"]
    board = frame["board"]
    if (q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or facts.get("locked") != [] or facts.get("activating") is not None
            or facts.get("resolving") is not None or not facts.get("happened")
            or facts["happened"][-1] != dict(turn=board["turn"],player=p,zone=z,card=mid,effect=effect)
            or facts.get("chain") != [dict(player=p,zone=z,card=mid,effect=effect,number=1,state=0,
                                           now=paid[uid],targets=[])]
            or board["turn_player"] != p or board["phase"] not in (2,4) or s.e("DuelWhichTurnNow") != p
            or board["turn"] != s.e("DuelGetTurnNum") or board["phase"] != s.e("DuelGetCurrentPhase")
            or any(board["counts"][p][j] for j in zones)
            or any(c["player"] == p and c["locate"] in zones for c in board["cards"])
            or len(deck) != board["counts"][p][DECK]
            or not piles.visible_order(s,packet,p,GRAVE,pile+list(grave),payments=grave)):
        return None
    if extra is not None:
        if (len(extra) != s.e("DuelGetCardNum",p,EXTRA) or not all(extra) or len(set(extra)) != len(extra)
                or any(u&1 != p for u in extra) or set(extra).intersection(pile+list(paid)+deck)
                or board["counts"][p][EXTRA] != len(extra)+len(pendulums)
                or not isinstance(facts.get("extra"),list)):
            return None
        open_cards = [[p,i,s.card(u)] for i,u in enumerate(extra) if s.e("DuelGetCardFace",p,EXTRA,i)&255]
        if (any(not isinstance(r,list) or len(r)!=3 or any(type(x) is not int for x in r)
                or r[0] not in (0,1) for r in facts["extra"])
                or [r for r in facts["extra"] if r[0]==p] != open_cards+pendulums):
            return None
    return race,total


def next_rank(s, mid):
    """Only a single printed class can witness the next Rank.
    Attribute, race and every printed set must still apply. Require a
    strict sub-series, not another unrelated monster of that Rank."""
    groups = SERIES.get(mid)
    rank = XYZ_RANKS.get(mid)
    if not groups or not rank or mid not in PRINTED or not all(PRINTED[mid][1:3]):
        return None
    def covers(g,base):
        return g & 0xfff == base & 0xfff and g & base == base
    # A printed parent already implied by a more specific set is
    # redundant. Retaining that child is not a further restriction.
    specific = {b for b in groups if not any(g != b and covers(g,b) for g in groups)}
    candidates = set()
    for other, value in XYZ_RANKS.items():
        if (value != rank+1 or other not in PRINTED
                or PRINTED[other][1:3] != PRINTED[mid][1:3]):
            continue
        related = SERIES.get(other,())
        if not all(any(covers(g,base) for g in related) for base in specific):
            continue
        if any(g != base and covers(g,base) for g in related for base in specific):
            candidates.add(s.first(other))
    if len(candidates) == 1:
        return next(iter(candidates))


@lru_cache(maxsize=None)
def different_level_fusion(attribute,race,level):
    """A non-effect Fusion represents a class, not a name in a deck."""
    return min((m for m in EXTRA_MONSTERS if m in PRINTED
                and PRINTED[m][:3]==(0x41,attribute,race)
                and PRINTED[m][3]&255 not in (0,level)),default=0)


def copied_target(s,at,end):
    """After paying LP and sending a Spell, the engine must still offer
    the announced monster. Only the target check can use an anonymous
    Extra Deck representative. It is restored before the chain resolves."""
    p = s.him
    if (at+2!=end or at<6 or s.want[at][0]!="CardLockon" or not s.asked[s.next].get("said")
            or s.public.chain or s.public.resolving or s.public.locked or not s.public.activating):
        return {}
    announce,choice,paid,done,send,shuffle,lock,close = s.want[at-6:end]
    actor,z,i = source = place(announce[1])
    mid,effect = announce[4],announce[3]>>16
    price,spell = paid[2],send[4]
    other,dest = lock[1:3]
    if (actor!=p or z>=7 or i or not mid or effect<=0 or CARD_TYPES.get(mid)!=1
            or announce!=["CardHappen",1<<14 | z<<1 | p,mid,effect<<16,mid]
            or choice!=["RunDialog",p,4,(effect-1)<<16 | mid,0]
            or price>=0 or paid!=["LifeDamage",p,price,513,0] or done!=["LifeDamage",p,price,512,0]
            or CARD_TYPES.get(spell)!=2 or send[:3]!=["CardMove",1<<24,DECK<<1 | p]
            or shuffle!=["DeckShuffle",p,0,0,0] or other not in (0,1) or not 0<=dest<7 or lock[3:]!=[0,0]
            or close!=["ChainSet",257*p,z,1,mid] or s.waiting not in (None,("WaitInput",9,spell,0,p))
            or s.e.waiting!=s.waiting):
        return {}
    q = s.asked[s.next]
    packet = q["said"][0]
    frame,f = packet["frame"],packet["facts"]
    board = frame["board"]
    start = f.get("log_at")
    target = other,dest,0
    counts = board["counts"][p]
    size = counts[GRAVE]
    if (q["ask"]!=["RunDialog",4,1,3] or f.get("ask")!=q["ask"]
            or (frame["window"],frame["subtype"])!=("RunDialog",4) or board["my_player"]!=s.me
            or type(start) is not int or not 0<=start<=at-6 or f.get("log")!=s.want[start:end]
            or s.next and s.asked[s.next-1]["end"]!=start
            or f.get("resolving") is not None or f.get("activating") is not None or f.get("locked")!=[]
            or f.get("chain")!=[dict(number=1,player=p,zone=z,card=mid,effect=effect,state=0,
                                    targets=[list(target)],now=list(source))]
            or f.get("happened",[])[-1:]!=[dict(turn=board["turn"],player=p,zone=z,card=mid,effect=effect)]
            or (board["turn"],board["turn_player"],board["phase"],board["lp"][p])!=(
                s.e("DuelGetTurnNum"),s.e("DuelWhichTurnNow"),s.e("DuelGetCurrentPhase"),s.e("DuelGetLP",p))
            or board["turn_player"]!=p or board["phase"] not in (2,4) or size<1
            or any(s.e("DuelGetCardNum",p,j)!=counts[j] for j in (GRAVE,DECK,EXTRA))
            or send[3]!=1<<14 | (size-1)<<6 | GRAVE<<1 | p):
        return {}
    user,cost = s.uids[at-6],s.uids[at-2]
    uid = s.uid(*target)
    if (not cost or cost&1!=p or len({uid,user,cost})!=3 or s.held_by_row.get(at-2)!=cost
            or s.public.activating!=dict(player=p,zone=z,card=mid,effect=effect,uid=user)
            or visible_object(s,board,source,user)!=mid or visible_object(s,board,place(send[3]),cost)!=spell
            or not (name:=visible_object(s,board,target,uid))):
        return {}
    stay = s.seat.stays.get(cost)
    if (not stay or stay[1:]!=(p,GRAVE,spell) or s.arrivals.entered.get(stay[0])!=at-1
            or not (mark:=s.arrivals.movement.get(stay[0])) or s.seat.pile_entry.get(cost)!=mark
            or not piles.visible_order(s,packet,p,GRAVE,s.pile(p,GRAVE))):
        return {}
    basic = s.e.basic(*target)
    fields = [v for v in f.get("field",[]) if v["at"]==list(target[:2])]
    occupant = next(x for x in board["cards"] if (x["player"],x["locate"],x["index"])==target)
    attribute,race,level = ATTRIBUTES.get(basic[7]),RACES.get(basic[6]),basic[9]
    if (not attribute or not race or not 0<level<=255 or basic[10]
            or not PRINTED.get(name,(0,))[0]&0x20 or occupant.get("level")!=level or occupant.get("rank")
            or len(fields)!=1 or fields[0].get("attribute")!=basic[7] or fields[0].get("type")!=basic[6]):
        return {}
    pile = s.pile(p,EXTRA)
    if (not visible_extra(s,board,f,pile) or any(u&1!=p or u in (user,cost,uid) for u in pile)):
        return {}
    slots = [u for u in available(s,EXTRA,LARGE) if u not in s.seat.stays and u not in s.seat.visible
             and u not in s.seat.met and not s.way(u) and u not in s.told]
    sample = slots and different_level_fusion(attribute,race,level)
    if not sample or any(s.card(u)==sample for u in pile):
        return {}
    return {slots[0]:sample}


def copied_xyz(s,at,end):
    """A grave spell banishes itself and pays the exact disclosed
    hand spell. The completed link has summoned one Xyz monster.
    Reproduce its eligibility checks without binding a second product."""
    start = end-10
    if (start < 0 or not start <= at <= start+6 or end > len(s.want)
            or s.next and start < s.asked[s.next-1]["end"]
            or s.want[start][0] != "CardHappen" or s.want[start+1][:2] != ["CardMove",1<<24]
            or not s.asked[s.next].get("said") or not getattr(s,"arrivals",None)):
        return {}
    p = s.him
    action,banish,cost,link,run,step,move,summon,success,finish = s.want[start:end]
    source,spell,product = action[4],cost[4],move[4]
    owner,z,index = place(move[3])
    effect = action[3] >> 16
    if (not effect or CARD_TYPES.get(source) != 2 or CARD_TYPES.get(spell) != 2
            or not SERIES.get(source,frozenset()).intersection(SERIES.get(spell,()))
            or product not in XYZ_RANKS or owner != p or z >= 7 or index or move[3] >> 14 not in (1,3)
            or action[2:4] != [source,effect<<16] or banish[2] != action[1] or banish[4] != source
            or cost[:2] != ["CardMove",1<<24] or place(cost[2])[:2] != (p,HAND) or cost[2] >> 14
            or cost[3] != action[1] or link != ["ChainSet",p*257,GRAVE,1,source]
            or run != ["ChainRun",*link[1:]] or step != ["ChainStep",p*257,GRAVE,0,source]
            or move[:3] != ["CardMove",3<<16,p|EXTRA<<1]
            or summon != ["RunSpSummon",move[3],0,0,product]
            or success != ["CutinSuccess",p,0,0x804,product] or finish != ["ChainEnd",*link[1:]]):
        return {}
    q = s.asked[s.next]
    packet = q["said"][0]
    facts,frame = packet["facts"],packet["frame"]
    board = frame["board"]
    counts = board["counts"][p]
    proof = s.arrivals.by_row.get(start)
    if (not proof or proof[1:] != (p,GRAVE,source) or s.arrivals.by_row.get(start+1) != proof
            or [r for r in facts.get("pile_refs",()) if start <= r[0] < end] !=
               [[start,proof[0]],[start+1,proof[0]]]
            or board["my_player"] != s.me or board["turn_player"] != p or s.e("DuelWhichTurnNow") != p
            or board["turn"] != s.e("DuelGetTurnNum") or board["phase"] != s.e("DuelGetCurrentPhase")
            or board["phase"] not in (2,4) or counts[z] != 1 or s.e("DuelGetCardNum",p,z)
            or q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or facts.get("chain") != [] or facts.get("locked") != [] or facts.get("hand") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or not facts.get("happened") or facts["happened"][-1] !=
               dict(player=p,zone=GRAVE,turn=board["turn"],card=source,effect=effect)
            or [(c["index"],c["face_up"] is True,c["card_id"],c.get("rank"),c.get("overlay"))
                for c in board["cards"] if (c["player"],c["locate"]) == (p,z)]
               != [(0,True,product,XYZ_RANKS[product],0)]):
        return {}
    offset = at-start
    hand,grave,out,extra = (s.pile(p,k) for k in (HAND,GRAVE,OUT,EXTRA))
    together = hand+grave+out+extra
    if (not all(together) or len(together) != len(set(together))
            or any(len(cards) != s.e("DuelGetCardNum",p,k)
                   for k,cards in ((HAND,hand),(GRAVE,grave),(OUT,out),(EXTRA,extra)))
            or len(extra) != counts[EXTRA]+1 or len(hand) != counts[HAND]+int(offset <= 2)
            or len(grave) != counts[GRAVE]-int(offset == 2) or len(out) != counts[OUT]-int(offset <= 1)
            or not counts[GRAVE] or not counts[OUT] or not all(s.up(p,i) for i in range(len(out)))
            or action[1] != (1<<14 | (counts[GRAVE]-1)<<6 | GRAVE<<1 | p)
            or banish[3] != (1<<14 | (counts[OUT]-1)<<6 | OUT<<1 | p)):
        return {}
    caller = piles.current(s,start) if offset <= 1 else s.uids[start]
    where = place(cost[2])[2]
    if where > counts[HAND]:
        return {}
    paid = hand[where] if offset <= 2 else s.uids[start+2]
    if (not caller or not paid or caller & 1 != p or paid & 1 != p
            or s.card(caller) != source or s.card(paid) != spell
            or offset and s.uids[start] != caller
            or offset == 1 and (not grave or grave[-1] != caller)
            or offset >= 2 and (not out or out[-1] != caller or s.uids[start+1] != caller)
            or offset >= 3 and (not grave or grave[-1] != paid)
            or not piles.visible_order(s,packet,p,GRAVE,[u for u in grave if u not in (caller,paid)]+[paid],
                                       payments={paid:start+2})
            or not piles.visible_order(s,packet,p,OUT,[u for u in out if u != caller]+[caller],
                                       payments={caller:start+1})):
        return {}
    active = dict(player=p,zone=GRAVE,uid=caller,card=source,effect=effect)
    expected = [dict(active,number=1,state=int(offset>=5),targets=[])] if offset >= 4 else []
    if (s.public.activating != (active if 1 <= offset <= 3 else None)
            or s.public.locked or s.public.chain != expected or s.public.resolving != (1 if offset >= 5 else None)
            or offset >= 4 and s.uids[start+3] != caller or offset >= 5 and s.uids[start+4] != caller):
        return {}
    # The only named product has already been reserved by the public
    # summon. No revealed or otherwise constrained slot can be a witness.
    reserved = [u for u in extra if s.card(u) == product]
    if (len(reserved) != 1 or reserved[0] not in s.held or reserved[0] & 1 != p
            or not isinstance(facts.get("extra"),list)
            or any(not isinstance(x,list) or len(x) != 3 or any(type(v) is not int for v in x)
                   or x[0] != s.me for x in facts["extra"])
            or any(s.e("DuelGetCardFace",p,EXTRA,i) & 255 for i in range(len(extra)))):
        return {}
    other = next_rank(s,product)
    if other and not any(s.first(s.card(u)) == other for u in extra) and (free := available(s,EXTRA,LARGE)):
        return {free[0]:other}
    return {}


def replacement_recovery(rows,p,mid,hand_size):
    """Follow a closed recovery link from its own Run/Step to its End.
    A deck disclosure names a new hand position. Further departures
    use the compacted addresses, not just the net change in size."""
    key = [257*p,GRAVE,1,mid]
    if (hand_size<0 or len(rows)<5 or rows[1:4]!=[["ChainSet",*key],["ChainRun",*key],
                                                ["ChainStep",257*p,GRAVE,0,mid]]):
        return False
    hand = [None]*hand_size
    added = False
    i = 4
    while i<len(rows):
        row = rows[i]
        if row==["ChainEnd",*key]:
            return rows[i+1:] in ([],[["HandShuffle",p,0,0,0]])
        if row==["DeckShuffle",p,0,0,0]:
            if not added:
                return False
            added = False
        elif row[:2]==["CardMove",11<<16]:
            index = len(hand)
            if i+1>=len(rows) or row[2:]!=[p | DECK<<1,p | HAND<<1 | index<<6,0]:
                return False
            show = rows[i+1]
            if not show[4] or show!=["CardLockon",p,HAND | index<<8,2,show[4]]:
                return False
            hand.append(show[4])
            added = True
            i+=1
        elif row[:2]==["CardMove",10<<16]:
            owner,z,index = place(row[2])
            if (owner!=p or z!=HAND or index>=len(hand) or row[2]>>14 not in (0,1) or not row[4]
                    or not row[2]>>14 and hand[index] is None
                    or hand[index] not in (None,row[4]) or place(row[3])[:2]!=(p,GRAVE)):
                return False
            hand.pop(index)
        else:
            return False
        i+=1
    return False


def discarded_replacement(s,at,end,packet,pos,mid):
    """The non-chain payment can go to the grave and immediately
    start a separate effect. Check the public stay independently of
    any further hand changes made by that effect."""
    from .payments import resolved_grave
    p = s.him
    board,facts = packet["frame"]["board"],packet["facts"]
    grave = s.pile(p,GRAVE)
    dest = p | GRAVE<<1 | len(grave)<<6 | 1<<14
    key = s.seat.stay_count+1
    after = s.want[at+5:end]
    delta,_ = pile_delta(after,p,HAND)
    if (s.want[at+4]!=["CardMove",10<<16,pos|1<<14,dest,mid]
            or s.arrivals.movement.get(key)!=s.seat.pile_serial+1
            or s.e("DuelGetCardNum",p,GRAVE)!=len(grave) or s.arrivals.entered.get(key)!=at+5
            or board["counts"][p][HAND]!=s.e("DuelGetCardNum",p,HAND)-1+delta
            or facts.get("locked")!=[] or facts.get("activating") is not None or facts.get("resolving") is not None):
        return False
    if after:
        effect = after[0][3]>>16
        if (not effect or len(after)<2 or after[0]!=["CardHappen",dest,mid,effect<<16,mid]
                or s.battle_steps.get(at+5,(3,4))!=(3,4)
                or s.arrivals.by_row.get(at+5)!=(key,p,GRAVE,mid)
                or [x for x in facts.get("pile_refs",()) if x[0]==at+5]!=[[at+5,key]]
                or after[1]!=["ChainSet",p*257,GRAVE,1,mid]):
            return False
        if len(after)==2:
            if facts.get("chain")!=[dict(player=p,zone=GRAVE,number=1,card=mid,effect=effect,
                                         state=0,now=list(place(dest)),targets=[])]:
                return False
        else:
            # Subsequent retrievals or discards do not refund the
            # original payment. No second battle belongs to this check.
            if (facts.get("chain")!=[] or not replacement_recovery(after,p,mid,s.e("DuelGetCardNum",p,HAND)-1)):
                return False
    elif facts.get("chain"):
        return False
    return resolved_grave(s,packet,end,s.pile(p,DECK),grave)


def hand_replacement(s,at,end):
    """A public, non-chain replacement identifies the actual hand
    position before the damage and even before a lethal finish."""
    p = s.him
    if (at<0 or not at+5<=end<=len(s.want) or s.want[at][0]!="CardHappen"
            or s.public.chain or s.public.resolving):
        return None
    trigger,battle,damage,applied,result = s.want[at:at+5]
    _,pos,mid,_,_ = trigger
    owner,z,i = place(pos)
    if ((owner,z)!=(p,HAND) or not mid or pos>>14 or trigger!=["CardHappen",pos,mid,0,mid]
            or battle[0]!="BattleRun" or battle[4] or battle[p+1]<=0
            or damage!=["LifeDamage",p,-battle[p+1],257,0]
            or applied!=["LifeDamage",p,-battle[p+1],256,0] or s.next>=len(s.asked)):
        return None
    q = s.asked[s.next]
    if q["end"]!=end or not q.get("said"):
        return None
    packet = q["said"][0]
    board,facts = packet["frame"]["board"],packet["facts"]
    base = facts.get("log_at")
    if (board.get("my_player")!=s.me or type(base) is not int or not 0<=base<=at
            or s.next and s.asked[s.next-1]["end"]>at
            or facts.get("log")!=s.want[base:end] or facts.get("ask")!=q["ask"]
            or d.battle_step(s.e)!=(3,3) or s.battle_steps.get(at,(3,3))!=(3,3)):
        return None
    lp = s.e("DuelGetLP",p)
    before = s.e("DuelGetCardNum",p,OUT)
    paid = battle[p+1]<lp
    discard = paid and result[:2]==["CardMove",10<<16]
    if (lp<=0 or battle[s.me+1] or board["phase"]!=3 or board["turn"]!=s.e("DuelGetTurnNum")
            or board["turn_player"]!=s.e("DuelWhichTurnNow")
            or board["lp"][s.me]!=s.e("DuelGetLP",s.me) or board["lp"][s.me]<=0
            or board["lp"][p]!=max(0,lp-battle[p+1])
            or not discard and board["counts"][p][HAND]!=s.e("DuelGetCardNum",p,HAND)-paid
            or board["counts"][p][OUT]!=before+(paid and not discard)):
        return None
    if not paid:
        if (at+5!=end or end!=len(s.want) or s.next+1!=len(s.asked) or result!=["DuelEnd",2-p,1,0,0]
                or q["ask"]!=result[:4]):
            return None
    elif discard:
        if not discarded_replacement(s,at,end,packet,pos,mid):
            return None
    else:
        dst = p | OUT<<1 | before<<6 | 1<<14
        cells = [c for c in board["cards"] if (c["player"],c["locate"],c["index"])==(p,OUT,before)]
        if (result!=["CardMove",0,pos | 1<<14,dst,mid] or len(cells)!=1
                or cells[0]["face_up"] is not True or cells[0]["card_id"]!=mid):
            return None
        # The newly banished card can start a different link before
        # this seat receives priority. Match that arrival separately.
        if end>at+5:
            effect = s.want[at+5][3]>>16
            if (not effect or s.want[at+5:end]!=[["CardHappen",dst,mid,effect<<16,mid],
                                                  ["ChainSet",257*p,OUT,1,mid]]
                    or s.arrivals.by_row.get(at+5)!=(s.seat.stay_count+1,p,OUT,mid)
                    or facts.get("chain")!=[dict(player=p,zone=OUT,number=1,card=mid,effect=effect,
                                                state=0,now=[p,OUT,before],targets=[])]):
                return None
        elif facts.get("chain"):
            return None
    hand = s.pile(p,HAND)
    if (not 0<=i<len(hand)==s.e("DuelGetCardNum",p,HAND) or not all(hand) or len(hand)!=len(set(hand))
            or hand[i]&1!=p or s.uid(p,HAND,i)!=hand[i] or s.card(hand[i])!=mid or s.real(hand[i])!=mid):
        return None
    return hand[i],mid


def other_hand_roles(s,at,end):
    """Keep the proven instance. Only an unbound duplicate created by
    the private engine may be suppressed during this eligibility check."""
    proof = hand_replacement(s,at,end)
    if not proof:
        return {}
    uid,mid = proof
    return {u:MONSTER for u in available(s,HAND,mid) if u!=uid and u&1==s.him and not s.real(u)}


def final_replacement(s, at, end):
    """Lethal damage can end the duel after an accepted replacement
    but before its payment is displayed. Only the public source and
    the completed battle can establish that an eligible class existed.
    """
    if (end-at != 5 or end != len(s.want) or s.next+1 != len(s.asked)
            or s.want[at][0] != "CardHappen" or s.public.chain or s.public.resolving):
        return {}
    trigger, battle, damage, applied, finish = s.want[at:end]
    _, pos, name, flags, printed = trigger
    p, zone, index = place(pos)
    question = s.asked[s.next]
    if (p != s.him or zone >= HAND or index or pos != p | zone << 1
            or not printed or printed != name or flags or not (products := REFERENCED_FUSIONS.get(name))
            or battle[0] != "BattleRun" or battle[p+1] <= 0 or battle[4]
            or damage != ["LifeDamage",p,-battle[p+1],257,0]
            or applied != ["LifeDamage",p,-battle[p+1],256,0]
            or finish != ["DuelEnd",2-p,1,0,0] or question["ask"] != finish[:4]):
        return {}
    e = s.e
    board = question["said"][0]["frame"]["board"]
    step = d.battle_step(e)
    extra = s.pile(p,EXTRA)
    if (not step or step[0] != 3 or s.battle_steps.get(at,step) != step
            or board["phase"] != 3 or board["turn_player"] != e("DuelWhichTurnNow")
            or board["my_player"] != 1-p or e("DuelGetTurnNum") != board["turn"]
            or not len(extra) == board["counts"][p][EXTRA] == e("DuelGetCardNum",p,EXTRA)
            or type(board["counts"][p][EXTRA]) is not int
            or not 0 < e("DuelGetLP",p) <= battle[p+1] or board["lp"][p] != 0
            or e("DuelGetLP",1-p) != board["lp"][1-p] or board["lp"][1-p] <= 0):
        return {}
    uid = s.uid(p,zone,0)
    shown = s.seat.visible.get(uid)
    if (not shown or uid in extra or not visible_source(s,board,(p,zone,0),uid,name)
            or (shown["player"],shown["locate"],shown["index"],shown["card_id"]) != (p,zone,0,name)
            or not shown["face_up"] or any(s.first(s.card(u)) in products for u in extra)):
        return {}
    slots = [u for u in available(s,EXTRA,LARGE)
             if u & 1 == p and u not in s.seat.stays and u not in s.seat.visible]
    return {slots[0]:products[0]} if slots else {}


def pile_delta(rows,p,z):
    """Net change from observed moves, keeping the distinction
    between no transfer and a transfer that preserves pile size."""
    delta = 0
    touched = False
    for v,a,b,c,_ in rows:
        if v == "CardMove":
            out,into = place(b)[:2] == (p,z),place(c)[:2] == (p,z)
            delta += int(into)-int(out)
            touched |= out or into
    return delta,touched


def private_check(s,packet,after,z):
    """Use only untouched anonymous slots. An open hand or Extra
    Deck position is still public at the next observation unless
    the intervening moves changed that pile."""
    p = s.him
    board,facts = packet["frame"]["board"],packet["facts"]
    delta,moved = pile_delta(after,p,z)
    order = s.pile(p,z)
    if (not order or len(order) != s.e("DuelGetCardNum",p,z) or not all(order)
            or len(set(order)) != len(order) or any(u&1 != p for u in order)
            or board["counts"][p][z] != len(order)+delta):
        return False
    if z == DECK:
        return True
    if any(x["player"]==p and x["locate"]==z and x.get("card_id") for x in board["cards"]):
        return False
    if z == EXTRA:
        if moved:
            return isinstance(facts.get("extra"),list) and not any(r[0]==p for r in facts["extra"])
        return visible_extra(s,board,facts,order)
    if moved or any(r[:2]==["HandShuffle",p] for r in after):
        return False
    return facts.get("hand") == [[i,s.card(u)] for i,u in enumerate(order)
                                 if s.e("DuelGetHandCardOpen",p,i)&255]


def paid_or_targeted_exit(s,marker,end,p,zone,mid,serial):
    """A later exit in this interval is evidence for the exact
    recorded arrival, never a new copy with the same name."""
    if not serial:
        return False
    for i in range(marker+5,end):
        v,_,src,_,code = s.want[i]
        if v == "CardMove" and place(src)[:2]==(p,zone) and code==mid:
            if s.arrivals.by_row.get(i)==(serial,p,zone,mid):
                return True
    return False


def proved_source(s,board,rows,p,z,uid,mid):
    """The same observed face remains unless a public move takes
    that source away. Later occupants do not identify it."""
    for v,_,src,dst,code in rows:
        if v == "CardMove":
            if place(src)==(p,z,0):
                return bool(src>>14 & 1 and code==mid)
            if place(dst)==(p,z,0):
                return False
    return visible_source(s,board,(p,z,0),uid,mid,exposed=False)


def disabled_action(s, at, end):
    """The first link was disabled without resolving. Its recorded
    payment or target still proves the private check was satisfiable.
    Keep the action local to its link and check any subsequent moves
    up to the current snapshot. None means an unrelated prompt,
    False means conflicting evidence and prohibits a weaker fallback."""
    row = s.want[at]
    if row[0] not in ("CardFlipTurn","CardHappen","LifeDamage","CardLockon","CardMove"):
        return None
    if row[0] == "CardMove" and row[1] != 1<<24:
        return None
    if s.public.chain or s.public.resolving or getattr(s.public,"locked",()):
        return None
    lower = s.asked[s.next-1]["end"] if s.next else 0
    n = at + int(row[0] == "CardFlipTurn")
    if n >= end:
        return None
    while n > lower and s.want[n][0] in ("CardLockon","LifeDamage","CardMove"):
        n -= 1
    if n < lower or s.want[n][0] != "CardHappen" or n+6 > end:
        return None
    _,slot,mid,mask,printed = s.want[n]
    p,z,i = place(slot)
    if (p != s.him or z >= HAND or i or slot >> 14 not in (1,3) or mask <= 0 or mask & 65535
            or not mid or mid != printed or not s.asked[s.next].get("said")):
        return None
    link = ["ChainSet",p*257,z,1,mid]
    # A target can be preceded by a confirmed LP cost.
    paid = paid_link(s.want[n+1],s.want[n+2],link,p,z,mid)
    k = n + (4 if paid else 2)
    if (at >= k or k+4 > end or s.want[k:k+4] !=
            [link,["ChainRun",*link[1:]],["CardDisable",0,0,1,mid],["ChainEnd",*link[1:]]]):
        return None
    packet = s.asked[s.next]["said"][0]
    facts = packet.get("facts",{})
    board = packet.get("frame",{}).get("board",{})
    counts = board.get("counts")
    if counts is None:
        return None
    after = s.want[k+4:end]
    if (board.get("my_player") != s.me or len(counts)!=2 or any(len(x)<=OUT for x in counts)
            or "chain" not in facts or not later_links(after,facts["chain"])):
        return False
    uid = s.uid(p,z,0)
    active = dict(player=p,zone=z,uid=uid,card=mid,effect=mask>>16)
    flip = n>lower and s.want[n-1] == ["CardFlipTurn",slot,1,0,mid]
    # The flip callback can precede the field update. Its public
    # printing must already be known before using a closed source.
    if (not uid or uid&1 != p or s.e("DuelGetCardNum",p,z) != 1
            or at<n and (not flip or s.e("DuelGetCardFace",p,z,0)&255)
            or at>=n and not flip and not s.e("DuelGetCardFace",p,z,0)&255
            or at>n and (s.uids[n] != uid or not s.e("DuelGetCardFace",p,z,0)&255)
            or s.public.activating != (active if at>n else None) or s.card(uid) != mid
            or not proved_source(s,board,s.want[n+1:end],p,z,uid,mid)):
        return False
    view,a,b,c,name = s.want[k-1]
    if view == "CardLockon":
        zone = b & 255
        history = getattr(s,"arrivals",None)
        proof = history and history.by_row.get(k-1)
        if zone not in (GRAVE,OUT):
            return None
        if (a!=p or c or name or not proof or proof[1:3] != (p,zone)
                or [r for r in facts.get("pile_refs",()) if r[0]==k-1] != [[k-1,proof[0]]]
                or b>>8 != s.e("DuelGetCardNum",p,zone)-1 or not (target := piles.current(s,k-1))
                or target&1 != p or target==uid or target in s.pile(p,EXTRA)
                or not private_check(s,packet,after,EXTRA)):
            return False
        delta,_ = pile_delta(after,p,zone)
        if counts[p][zone] != (b>>8)+1+delta:
            return False
        if not paid_or_targeted_exit(s,k-1,end,p,zone,proof[3],proof[0]):
            promoted = promoted_pile(s,packet,s.want[k-1],after,k-1)
            if not promoted or promoted[1]!=proof[3]:
                return False
        return mid,z,zone,proof[3]
    if view == "CardMove" and not paid:
        payer_owner,origin,index = place(b)
        owner,zone,position = place(c)
        if (a != 1<<24 or not name or owner != p or payer_owner != p or origin >= HAND or index
                or zone != (OUT if origin<7 else GRAVE) or b>>14 not in (1,3) or c>>14 != 1
                or position != s.e("DuelGetCardNum",p,zone) or s.e("DuelGetCardNum",p,origin)!=1
                or not s.e("DuelGetCardFace",p,origin,0)&255):
            return False
        payer = s.uid(p,origin,0)
        private = DECK if origin<7 else HAND
        if (not payer or payer&1 != p or s.card(payer) != name or (uid==payer) != (z==origin)
                or payer in s.pile(p,private) or not private_check(s,packet,after,private)):
            return False
        delta,_ = pile_delta(after,p,zone)
        if counts[p][zone] != position+1+delta:
            return False
        _,refilled = pile_delta(after,p,origin)
        if not refilled and (counts[p][origin] or any(
                (x["player"],x["locate"])==(p,origin) for x in board["cards"])):
            return False
        arrivals = getattr(getattr(s,"arrivals",None),"entered",{})
        serial = next((x for x,n in arrivals.items() if n==k),None)
        if not paid_or_targeted_exit(s,k-1,end,p,zone,name,serial):
            if not piles.visible_order(s,packet,p,zone,[*s.pile(p,zone),payer],payments={payer:k-1}):
                return False
        return mid,z,origin,name


def disabled_classes(s, at, end):
    """Derive temporary eligibility from the public pair. No candidate
    names are written to the ledger, the model input or the opponent's deck."""
    proof = disabled_action(s,at,end)
    if proof is None:
        return None
    if not proof:
        return {}
    mid,z,zone,target = proof
    kind,attribute,race,_ = PRINTED.get(mid,(0,0,0,0))
    if zone in (GRAVE,OUT):
        products = xyz_options(s,mid,target,z)
        # A Fusion monster copying a public spell or trap of its
        # series can require a legal Fusion in the closed Extra Deck.
        if kind&0x41 == 0x41 and CARD_TYPES.get(target) in (2,4):
            shared = SERIES.get(mid,frozenset()).intersection(SERIES.get(target,()))
            products.update(x for g in shared for x in FUSION_GROUPS.get(g,()))
        if not products:
            return {}
        known = {s.first(s.card(u)) for u in s.pile(s.him,EXTRA)}
        missing = sorted(products-known)
        slots = available(s,EXTRA,LARGE)
        return dict(zip(slots,missing)) if len(slots)>=len(missing) else {}
    if z>=7 or not kind&1 or not race:
        return {}
    if zone<7:
        # The field payment shares the recruit's public class.
        traits = MONSTER_TRAITS.get(mid)
        if not traits or traits[:3] != MONSTER_TRAITS.get(target,())[:3] or not all(traits[:3]):
            return {}
        sample = next((i for i,v in NORMAL_TRAITS.items() if v[:3] == traits[:3]),None)
        slots = available(s,DECK,MONSTER)
    else:
        # For a face-up spell or trap paid by a monster, allow one
        # normal-summonable hand representative of its Attribute and Type.
        if CARD_TYPES.get(target) not in (2,4):
            return {}
        sample = next((i for i,v in NORMAL_TRAITS.items() if v[:2]==(attribute,race) and 1<=v[2]<=4),None)
        slots = available(s,HAND,MONSTER)
    return {slots[0]:sample} if sample and slots and sample!=MONSTER else {}


def witnessed_grave_start(s,start,end,active,board,facts):
    """Tie a resolution to an activation even if our seat was asked
    to respond in between. Only accepted packets with the same open
    link and no intervening public event can bridge the two intervals."""
    serial = s.arrivals.by_row[start][0]
    source = [[start,serial]]
    refs = [r for r in facts.get("pile_refs",()) if start<=r[0]<end]
    if not s.next or s.asked[s.next-1]["end"]<=start:
        return refs==source
    if refs:
        return False
    begin = s.next
    while begin and s.asked[begin-1]["end"]>start:
        begin -= 1
    slot = list(place(s.want[start][1]))
    link = dict(player=s.him,zone=GRAVE,number=1,card=active["card"],effect=active["effect"],
                state=0,now=slot,targets=[])
    for i in range(begin,s.next):
        q = s.asked[i]
        if q["end"]!=start+2 or not q.get("said"):
            return False
        for j,packet in enumerate(q["said"]):
            state,reported = packet["frame"]["board"],packet["facts"]
            ask = reported.get("ask")
            if (not isinstance(ask,list) or len(ask)!=4 or ask!=q.get("ask")
                    or any(type(n) is not int for n in ask[1:])
                    or [packet["frame"].get("window"),packet["frame"].get("subtype")]!=ask[:2]
                    or not (ask==["WaitInput",5,0,2] and reported.get("asking") is None
                            or ask[:3]==["RunDialog",4,1] and ask[3] in (0,1,2,3,4)
                            and (reported.get("asking") or {}).get("text")==1)
                    or reported.get("chain")!=[link] or reported.get("locked")!=[]
                    or reported.get("activating") is not None or reported.get("resolving") is not None
                    or reported.get("hand")!=[] or state.get("my_player")!=s.me
                    or any(x["player"]==s.him and x["locate"] in (HAND,DECK)
                           and (x.get("face_up") is not False or x.get("card_id")!=0) for x in state["cards"])
                    or any(state.get(k)!=board[k] for k in ("turn","turn_player","phase","counts"))
                    or [r for r in reported.get("pile_refs",()) if r[0]>=start]!=(source if i==begin and not j else [])
                    or not piles.visible_order(s,packet,s.him,GRAVE,s.pile(s.him,GRAVE))):
                return False
    return True


def empty_grave_resolution(s,at,end):
    """An announced grave effect can finish without any selection.
    A normal placeholder with its own Type can falsely guarantee a
    recruit. Only remove this accidental match from fully anonymous
    hands and decks during the observed empty resolution."""
    p = s.him
    start = end-5
    if (start<0 or at not in (end-2,end-1) or s.public.resolving!=1
            or len(s.public.chain)!=1
            or not s.asked[s.next].get("said") or not getattr(s,"arrivals",None)):
        return {}
    action,link,run,step,finish = s.want[start:end]
    active = s.public.chain[0]
    mid,uid = active.get("card"),active.get("uid")
    if (not uid or uid&1!=p or not mid or not active.get("effect") or active.get("targets")!=[]
            or piles.resolving_link(s.public,p)!=[257*p,GRAVE,1,mid]
            or s.public.activating or s.public.locked
            or action!=["CardHappen",action[1],mid,active["effect"]<<16,mid]
            or action[1]>>14!=1 or place(action[1])[:2]!=(p,GRAVE)
            or place(action[1])[2]>=s.e("DuelGetCardNum",p,GRAVE) or s.uid(*place(action[1]))!=uid
            or link!=["ChainSet",257*p,GRAVE,1,mid] or run!=["ChainRun",*link[1:]]
            or step!=["ChainStep",257*p,GRAVE,0,mid] or finish!=["ChainEnd",*link[1:]]
            or s.uids[start:start+3]!=[uid]*3 or piles.current(s,start)!=uid):
        return {}
    race = PRINTED.get(mid,(0,0,0))[2]
    if not race or CARD_TYPES.get(mid)!=1 or race!=MONSTER_TRAITS[MONSTER][1]:
        return {}
    packet = s.asked[s.next]["said"][0]
    board,facts = packet["frame"]["board"],packet["facts"]
    if (board.get("my_player")!=s.me or not board.get("counts") or facts.get("chain")!=[]
            or board.get("turn") != s.e("DuelGetTurnNum") or board.get("turn_player") != s.e("DuelWhichTurnNow")
            or board.get("phase") != s.e("DuelGetCurrentPhase")
            or facts.get("resolving") is not None or facts.get("activating") is not None
            or facts.get("locked")!=[] or facts.get("hand")!=[]
            or any(x["player"]==p and x["locate"] in (HAND,DECK)
                   and (x.get("face_up") is not False or x.get("card_id")!=0) for x in board["cards"])
            or not witnessed_grave_start(s,start,end,active,board,facts)
            or not facts.get("happened") or facts["happened"][-1]!=dict(turn=board["turn"],
                 player=p,zone=GRAVE,card=mid,effect=active["effect"])
            or not piles.visible_order(s,packet,p,GRAVE,s.pile(p,GRAVE))):
        return {}
    roles = {}
    for z in (HAND,DECK):
        group = s.pile(p,z)
        if len(group)!=board["counts"][p][z] or len(group)!=s.e("DuelGetCardNum",p,z):
            return {}
        # A slot may retain a prior provisional printing after its last
        # binding has expired. The same public absence applies only to
        # free copies of the matching Type, never a known or held card.
        slots = available(s,z,None)
        if (len(slots)!=len(group) or set(slots)!=set(group) or roles.keys() & set(slots)
                or any(s.card(u)!=MONSTER and (s.way(u)
                       or MONSTER_TRAITS.get(s.card(u),(0,0))[1]!=race) for u in slots)
                or any(u&1!=p or u==uid or u in s.seat.stays or u in getattr(s.seat,"visible",{}) for u in slots)):
            return {}
        roles.update(dict.fromkeys(slots,TRAP))
    return roles


def unresolved_hand_candidate(s, at, end):
    """An earlier shuffle split the hand and a concealed set monster.

    A name known before the split does not prove which pile it is in.
    If this resolution summoned only numbered grave entries, keep the
    ambiguous hand slot out of its mandatory continuation. Never assign
    the name to the set monster or exchange their individual histories.
    """
    p = s.him
    if (at < 2 or at+7 > end or s.public.said != dict(text=285,mix=[])
            or s.public.locked or s.public.activating or not s.stack
            or s.stack[-1].waiting != ("RunList",p,6,0,p)):
        return {}
    link = piles.resolving_link(s.public,p)
    if (not link or s.want[at-2:at] != [["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]
            or not s.uids[at-2] or s.public.chain[link[2]-1]["uid"] != s.uids[at-2]):
        return {}
    q = s.asked[s.next]
    if not q.get("said"):
        return {}
    packet = q["said"][0]
    facts,board = packet["facts"],packet["frame"]["board"]
    base = facts.get("log_at")
    if (type(base) is not int or not 0 <= base <= at-2 or facts.get("log") != s.want[base:end]
            or facts.get("hand") or board["my_player"] != s.me):
        return {}
    hand = s.pile(p,HAND)
    grave = list(s.pile(p,GRAVE))
    if (not hand or not all(hand+grave) or len(set(hand+grave)) != len(hand+grave)
            or len(hand) != board["counts"][p][HAND]
            or any(x["player"] == p and x["locate"] == HAND and x["card_id"] for x in board["cards"])):
        return {}
    k = at
    group,names,refs,zones = [],set(),[],set()
    while k+3 <= end and s.want[k][:2] == ["CardMove",3<<16]:
        move,confirm,success = s.want[k:k+3]
        src,dst,name = move[2:]
        side,z,index = place(dst)
        offset = place(src)[2]
        u = piles.current(s,k)
        if (not u or u&1 != p or not name or s.first(name) in names
                or src != p|GRAVE<<1|offset<<6|1<<14 or offset >= len(grave) or grave[offset] != u
                or side != p or z >= 7 or z in zones or index or dst>>14 not in (1,3)
                or not s.same_monster(s.want[k+3:end],(p,z))
                or board["counts"][p][z] != 1 or s.uid(p,z,0)
                or [(x["index"],x["card_id"],x["face_up"]) for x in board["cards"]
                    if x["player"] == p and x["locate"] == z] != [(0,name,True)]
                or confirm != ["RunSpSummon",dst,0,0,name] or success != ["CutinSuccess",p,0,0x84,name]):
            return {}
        grave.pop(offset)
        group.append(u)
        names.add(s.first(name))
        zones.add(z)
        refs.append([k,s.arrivals.by_row[k][0]])
        k += 3
    if (len(group) < 2 or k >= end or s.want[k] != ["ChainEnd",*link]
            or [x for x in facts.get("pile_refs",()) if at <= x[0] < k] != refs
            or len(grave) != board["counts"][p][GRAVE]
            or sorted((x["index"],x["card_id"]) for x in board["cards"]
                      if x["player"] == p and x["locate"] == GRAVE and x["face_up"]) !=
               list(enumerate(s.card(u) for u in grave))):
        return {}
    # The local selector asks once per member before moving any.
    prior = []
    for point in reversed(s.stack):
        if point.cursor != at or point.waiting != ("RunList",p,6,0,p):
            break
        if point.next != s.next or not point.offer or not 1 <= point.n <= len(point.ways):
            return {}
        calls = point.ways[point.n-1]
        if not calls or len(calls) != 2 or calls[1][0] != "DuelListSetIndex":
            return {}
        row = calls[1][1]
        if not 0 <= row < len(point.offer) or calls[0] != ("DuelListSetCardExData",row,1):
            return {}
        prior.append(point.offer[row])
    if (not prior or len(prior)>len(group) or prior[::-1] != group[:len(prior)]
            or not set(group) <= set(point_offer := s.stack[-len(prior)].offer)):
        return {}
    candidates = [(i,u) for i,u in enumerate(hand)
                  if u in point_offer and s.first(s.card(u)) not in names]
    if len(candidates) != 1:
        return {}
    i,u = candidates[0]
    if u&1 != p or s.e("DuelGetCardFace",p,HAND,i)&255 or s.e("DuelGetHandCardOpen",p,i)&255:
        return {}
    return {u:TRAP} if concealed_alternative(s,u,board,end) else {}


def concealed_alternative(s, u, board, end):
    """A currently concealed monster and a hand card can still have
    exchanged places at a shared hand shuffle. Check both histories."""
    p,book = s.him,s.book
    x = s.way(u)
    linked = {x["uid"] for x in s.public.chain}
    linked.update(t["uid"] for x in s.public.chain for t in x["targets"])

    def fixed(uid):
        return (uid in s.held or uid in s.shown or uid in linked or (s.cursor,uid) in s.excluded
                or not s.card(uid) or s.real(uid) != s.card(uid))

    if not x or s.owner(x) != u or fixed(u):
        return False
    for z in range(7):
        v = s.uid(p,z,0)
        if (not v or v&1 != p or s.e("DuelGetCardFace",p,z,0)&255 or fixed(v)
                or board["counts"][p][z] != 1
                or [(c["index"],c["card_id"],c["face_up"]) for c in board["cards"]
                    if (c["player"],c["locate"]) == (p,z)] != [(0,0,False)]):
            continue
        y = s.way(v)
        m = s.mixed(x,y)
        if m is None or not y or s.owner(y) != v or book.shuffles[m][0] >= s.cursor:
            continue
        row = book.shuffles[m][0]
        if s.want[row] != ["HandShuffle",p,0,0,0]:
            continue
        a,b = book.ways[x],book.ways[y]
        left,right = book.cut(x,m),book.cut(y,m)
        if (book.kind[b[right]] not in ("m","m1","m2") or any(book.name[t] for t in a[left:]+b[right:])
                or not book.sound(a) or not book.sound(b)
                or not book.sound(a[:left]+b[right:]) or not book.sound(b[:right]+a[left:])):
            continue
        moves = [(n,r) for n,r in enumerate(s.want[row+1:s.cursor],row+1)
                 if s.uids[n] in (u,v) and r[0] in ("CardMove","CardSwap","CardHappen","CardLockon","CardFlipTurn")]
        if len(moves) != 1:
            continue
        n,move = moves[0]
        if (s.uids[n] == v and book.about[n] == b[right] and move[:2] == ["CardMove",5<<16]
                and place(move[2])[:2] == (p,HAND) and not move[2]>>14
                and move[3:] == [p|z<<1|2<<14,0]
                and s.same_monster(s.want[n+1:end],(p,z))
                and all(s.suits(s.card(candidate),book.kind[b[right]]) for candidate in (u,v))):
            return True
    return False


def excess_exclusion(e, player, anonymous):
    """Check one private engine step for an additional deck exclusion.
    Do not retain the step or alter the current command or pending reply.
    """
    from . import pending
    if e.events or e.waiting:
        return False
    with d.aside(e):
        e.events = []
        if (e.step() or e.waiting or any(d.VIEWS[x[0]]!="CardUpdate" for x in e.events)
                or not pending.word(e.work,pending.LENGTH)):
            return False
        # The queued operation encodes the source pile, face-down flag
        # and instance. Never suppress a departure of an identified card.
        command = pending.word(e.work,pending.QUEUE)
        data = pending.word(e.work,pending.QUEUE+4)
        return (command == (0x40000032 | (2*DECK+player)<<15)
                and data & 0xffff == 0x80 and data >> 16 in anonymous)


def completed_exclusions(s, at, end):
    """Stop a deck filter at the public end of a face-down banishment.

    The simulator checks the remaining deck again after each departure.
    A placeholder may still qualify despite both observed pile counts
    and the next public event ruling out any further removals.
    """
    p = s.him

    def departure(row):
        return (row[:2] == ["CardMove",0] and row[2] >> 1 == DECK
                and row[3] >> 14 == 0 and place(row[3])[:2] == (row[2]&1,OUT))

    if s.want[at][0] != "DeckShuffle" and not departure(s.want[at]):
        return {}
    start = s.asked[s.next-1]["end"] if s.next else 0
    first = stop = at
    while first > start and departure(s.want[first-1]):
        first -= 1
    while stop < end and departure(s.want[stop]):
        stop += 1
    if first == stop or any(row[2]&1 == p for row in s.want[at:stop]):
        return {}
    group = s.want[first:stop]
    owners = list(dict.fromkeys(row[2]&1 for row in group))
    after = stop + len(owners)
    if (after > end or s.want[stop:after] != [["DeckShuffle",owner,0,0,0] for owner in owners]
            or after < end and s.want[after][0]=="DeckShuffle"):
        return {}
    link = piles.resolving_link(s.public,s.me) or piles.resolving_link(s.public,p)
    if not link:
        return {}
    step = next((i for i in range(first-1,start-1,-1) if s.want[i][0] in
                 ("ChainRun","ChainStep","ChainEnd","ChainSet")),start)
    if step <= start or s.want[step-1:step+1] != [
            ["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]:
        return {}
    packets = s.asked[s.next].get("said")
    if not packets:
        return {}
    packet = packets[0]
    board, facts = packet["frame"]["board"],packet["facts"]
    if (board["my_player"] != s.me or facts.get("log_at") != start or facts.get("log") != s.want[start:end]
            or any(r[0]=="CardMove" and any(place(x)[1] in (DECK,OUT) for x in r[2:4])
                   for r in s.want[after:end])):
        return {}
    for side in (s.me,p):
        counts = board["counts"][side]
        pending = sum(r[2]&1 == side for r in s.want[at:stop])
        if (s.e("DuelGetCardNum",side,DECK) != counts[DECK]+pending
                or s.e("DuelGetCardNum",side,OUT) != counts[OUT]-pending):
            return {}
        exits = [r for r in group if r[2]&1 == side]
        for j,r in enumerate(exits,counts[OUT]-len(exits)):
            cells = [x for x in board["cards"] if (x["player"],x["locate"],x["index"])==(side,OUT,j)]
            if (place(r[3])[2]!=j or len(cells)!=1 or cells[0]["face_up"]
                    or cells[0]["card_id"]!=r[4] or bool(r[4])!=(side==s.me)):
                return {}
    roles = {u:TRAP for u in available(s,DECK,MONSTER) if u & 1 == p and not s.way(u)
             and u not in s.seat.met and u not in s.seat.visible and u not in s.seat.stays and u not in s.told}
    return roles if roles and excess_exclusion(s.e,p,roles) else {}


def previous_fusion_class(s, at, end, zone, source, cost, attribute):
    """The same visible source sent a Fusion from the Extra Deck in the
    immediately preceding link. It can witness the source's series for
    the eligibility check, even if the released monster is unrelated."""
    start,p = end-3,s.him
    if (start<4 or not start<=at<=start+1 or not s.asked[s.next].get("said")
            or s.public.chain or s.public.resolving or s.public.locked
            or not 7<=zone<12 or not SERIES.get(source)):
        return {}
    run,step,send,close,action,paid,link = s.want[start-4:end]
    mid = send[4]
    if (not mid or not SERIES[source].intersection(SERIES.get(mid,()))
            or mid not in EXTRA_MONSTERS or PRINTED[mid][0]&0x41!=0x41
            or PRINTED[mid][1] in (0,attribute) or paid!=cost or not action[3]>>16
            or action!=["CardHappen",1<<14|zone<<1|p,source,action[3]>>16<<16,source]
            or link!=["ChainSet",257*p,zone,1,source] or run!=["ChainRun",*link[1:]]
            or step!=["ChainStep",257*p,zone,0,source] or close!=["ChainEnd",*link[1:]]
            or send[:3]!=["CardMove",0,EXTRA<<1|p] or paid[1]!=1<<24|8<<16):
        return {}
    uid = s.uid(p,zone,0)
    pile = s.pile(p,GRAVE)
    if (not pile or not uid or uid&1!=p or s.uids[start-4:start]!=[uid,0,pile[-1],uid]
            or s.card(pile[-1])!=mid or send[3]!=1<<14|(len(pile)-1)<<6|GRAVE<<1|p
            or paid[3]!=send[3]+64 or place(paid[2])[1]>=7
            or s.public.activating!=(dict(player=p,zone=zone,card=source,effect=action[3]>>16,uid=uid)
                                     if at>start else None)):
        return {}
    q = s.asked[s.next]
    packet = q["said"][0]
    facts,board = packet["facts"],packet["frame"]["board"]
    expected = dict(player=p,zone=zone,number=1,card=source,effect=action[3]>>16,
                    state=0,now=[p,zone,0],targets=[])
    extra = s.pile(p,EXTRA)
    if (q.get("ask")!=["RunDialog",4,1,3] or facts.get("ask")!=q["ask"]
            or facts.get("log_at")!=start or facts.get("log")!=s.want[start:end]
            or facts.get("chain")!=[expected] or board.get("my_player")!=s.me
            or not visible_source(s,board,(p,zone,0),uid,source)
            or board["counts"][p][place(paid[2])[1]] or board["counts"][p][GRAVE]!=len(pile)+1
            or [(x["index"],x["card_id"]) for x in board["cards"]
                if x["player"]==p and x["locate"]==GRAVE and x["index"]>=len(pile)-1 and x["face_up"]]
                != [(len(pile)-1,mid),(len(pile),paid[4])]
            or not visible_extra(s,board,facts,extra) or s.e("DuelGetCardNum",p,EXTRA)!=len(extra)
            or any(s.card(u)==mid for u in extra)):
        return {}
    slots = [u for u in available(s,EXTRA,LARGE) if u&1==p and not s.way(u)
             and u not in s.seat.stays and u not in s.seat.visible and u not in s.told]
    return {slots[0]:mid} if slots else {}


def trigger_products(s, at):
    """Trigger menus are built as the first link opens. Delayed replay can
    already have the public receipt for the next trigger in the group.
    Never use a reply from an outstanding or later decision."""
    p = s.him
    if (s.public.resolving or getattr(s.public,"locked",None)!=[] or not s.next<len(s.asked)
            or not 0<=at<s.asked[-1]["end"]<=len(s.want) or s.want[at][0] not in ("CardHappen","ChainSet")
            or at in getattr(s,"battle_steps",{})):
        return {}
    n = at
    if s.want[n][0]=="ChainSet":
        if n==0:
            return {}
        n -= 1
    # Only adjacent declarations, with no cost, target or resolution.
    while n+1<s.asked[-1]["end"]:
        action,link = s.want[n:n+2]
        side,z,i = place(action[1])
        mid,effect = action[4],action[3]>>16
        if (not mid or not effect or action!=["CardHappen",action[1],mid,effect<<16,mid]
                or action[1]>>14 not in (1,3) or link!=["ChainSet",side*257,z,link[3],mid]
                or link[3]<1):
            return {}
        if side==p:
            break
        n += 2
    else:
        return {}
    if link[3]<2 or z not in (*range(7),GRAVE) or not SERIES.get(mid):
        return {}
    first = n-2*(link[3]-1)
    if first<0 or at<first:
        return {}
    # Each observed link must also be present in the seat's snapshot.
    cursor = s.asked[s.next-1]["end"] if s.next else 0
    for q in s.asked[s.next:]:
        if not q.get("said") or not cursor<=q["end"]<=len(s.want):
            return {}
        packet = q["said"][0]
        f = packet["facts"]
        if (f.get("log_at")!=cursor or f.get("log")!=s.want[cursor:q["end"]]
                or f.get("ask")!=q.get("ask") or packet["frame"]["board"].get("my_player")!=s.me):
            return {}
        if q["end"]>=n+2:
            break
        cursor = q["end"]
    else:
        return {}
    facts,board = packet["facts"],packet["frame"]["board"]
    offset = facts.get("log_at")
    chain = facts.get("chain",())
    if (type(offset) is not int or not 0<=offset<=n or facts.get("log")!=s.want[offset:q["end"]]
            or facts.get("ask")!=q.get("ask") or board.get("my_player")!=s.me or len(chain)!=link[3]
            or q["end"] not in (n+2,n+3) or q["end"]==n+3 and s.want[n+2]!=["ChainRun",*link[1:]]
            or not visible_extra(s,board,facts,s.pile(p,EXTRA))
            or len(s.public.chain)!=(at-first)//2):
        return {}
    keys = ("player","zone","number","card","effect","state")
    if any(any(a.get(k)!=b.get(k) for k in keys) for a,b in zip(s.public.chain,chain)):
        return {}
    pending = s.public.activating
    if at==first+2*len(s.public.chain):
        if pending:
            return {}
    elif not pending or any(pending.get(k)!=chain[len(s.public.chain)].get(k)
                            for k in ("player","zone","card","effect")):
        return {}
    for j,x in enumerate(chain,1):
        addr = x.get("now")
        if (not addr or len(addr)!=3 or addr[:2]!=[x["player"],x["zone"]]
                or x["number"]!=j or x["targets"] or x["state"]!=int(j==len(chain) and q["end"]==n+3)):
            return {}
        call,begin = s.want[first+2*j-2:first+2*j]
        if (call[0]!="CardHappen" or place(call[1])!=tuple(addr)
                or call[2:]!=[x["card"],x["effect"]<<16,x["card"]]
                or begin!=["ChainSet",257*x["player"],x["zone"],j,x["card"]]):
            return {}
    if z==GRAVE:
        uid = piles.current(s,n)
        if (not uid or uid&1!=p or i+1!=len(s.pile(p,z)) or mid not in XYZ_RANKS
                or not piles.top_arrival(s,packet,n,p,z,i,uid,mid)):
            return {}
    else:
        uid = s.uid(p,z,0)
        if (i or not uid or uid&1!=p or s.card(uid)!=mid or not s.e("DuelGetCardFace",p,z,0)&255
                or not PRINTED.get(mid,(0,))[0]&0x4000000 or not targets.open_copy(board,(p,z,0),mid)):
            return {}
    choices = trigger_classes(mid)
    return anonymous_products(s,choices)


@lru_cache(maxsize=None)
def trigger_classes(mid):
    groups = SERIES.get(mid,())
    if not groups or mid not in PRINTED:
        return ()
    return tuple(sorted(x for x in EXTRA_MONSTERS if x!=mid and x in PRINTED
                        and groups.intersection(SERIES.get(x,()))
                        and PRINTED[x][1:3]==PRINTED[mid][1:3]
                        and (mid not in XYZ_RANKS or XYZ_RANKS.get(x)==XYZ_RANKS[mid])))


def anonymous_products(s, choices):
    if not choices:
        return {}
    existing = {s.first(s.card(u)) for u in s.pile(s.him,EXTRA)}
    missing = sorted({s.first(mid) for mid in choices}-existing)
    slots = [u for u in available(s,EXTRA,LARGE) if not s.way(u) and u&1==s.him
             and u not in s.seat.stays and u not in s.seat.visible and u not in s.told]
    return dict(zip(slots,missing)) if len(slots)>=len(missing) else {}


def negated_rank_target(s, at, end):
    """An addressed pile target can require a next-Rank class even
    when a higher link negates and destroys the activating spell."""
    p = s.him
    if (at<2 or at+3>end or not getattr(s,"arrivals",None)
            or not (active:=s.public.activating) or s.public.resolving or s.public.chain
            or getattr(s.public,"locked",None)!=[] or not (proof:=targets.current_interval(s))):
        return {}
    flip,action,mark,link = s.want[at-2:at+2]
    mid,z = action[4],link[2]
    if (not 7<=z<12 or not mid or not action[3]>>16 or action[3]&65535
            or flip!=["CardFlipTurn",1<<14|z<<1|p,1,0,mid]
            or action!=["CardHappen",flip[1],mid,action[3],mid]
            or link!=["ChainSet",257*p,z,1,mid] or proof[0]["log_at"]>at-2):
        return {}
    # A higher link can belong to either player. Its own source and
    # timing are checked by the chain parser, not inferred from a name.
    close = next((j for j in range(at+2,end) if s.want[j]==["ChainEnd",*link[1:]]),None)
    if not close or s.want[close-1]!=["ChainRun",*link[1:]]:
        return {}
    rows = s.want[at+1:close+1]
    disabled = ["CardDisable",0,0,1,mid]
    if (rows.count(disabled)!=1 or not later_links(rows,[]) or rows.index(disabled)<2
            or rows[rows.index(disabled)-1][0]!="ChainStep"
            or not any(r[0]=="ChainSet" and r[3]==2 for r in rows[:rows.index(disabled)])):
        return {}
    destroy = rows[rows.index(disabled)+1]
    if (destroy[:3]!=["CardMove",6<<16,flip[1]] or destroy[4]!=mid or place(destroy[3])[:2]!=(p,GRAVE)
            or destroy[3]>>14!=1):
        return {}
    zone = mark[2]&255
    if zone not in (GRAVE,OUT) or mark!=["CardLockon",p,(len(s.pile(p,zone))-1)<<8|zone,0,0]:
        return {}
    target = piles.current(s,at)
    uid = s.uid(p,z,0)
    packet = s.asked[s.next]["said"][0]
    board = packet["frame"]["board"]
    grave = [(s.seat.stays.get(u),s.card(u)) for u in s.pile(p,GRAVE)]
    entries = {j-1:serial for serial,j in getattr(s.arrivals,"entered",{}).items() if at<j<=end}
    for j,(event,addr,old,new,name) in enumerate(s.want[at:end],at):
        if (event=="CardHappen" and place(addr)[:2]==(p,GRAVE)
                or event=="CardLockon" and (addr&1,old&255)==(p,GRAVE)):
            pos = place(addr)[2] if event=="CardHappen" else old>>8
            key = s.arrivals.by_row.get(j)
            if not key or pos!=len(grave)-1 or (key,key[3]) not in grave:
                return {}
            grave.remove((key,key[3]))
            grave.append((key,key[3]))
        if event!="CardMove":
            continue
        if place(old)[:2]==(p,GRAVE):
            key = s.arrivals.by_row.get(j)
            if (not key or (key,name) not in grave or place(old)[2] not in
                    (grave.index((key,name)),len(grave)-1)):
                return {}
            grave.remove((key,name))
        if place(new)[:2]==(p,GRAVE):
            if not name or new>>14!=1 or place(new)[2]!=len(grave):
                return {}
            grave.append(((entries.get(j),p,GRAVE,name),name))
    if (not visible_extra(s,board,proof[0],s.pile(p,EXTRA)) or board["counts"][p][GRAVE]!=len(grave)
            or sorted((x["index"],x["card_id"],x["face_up"]) for x in board["cards"] if x["player"]==p
                      and x["locate"]==GRAVE)!=[(i,name,True) for i,(_,name) in enumerate(grave)]):
        return {}
    if (not target or target&1!=p or not uid or s.card(uid)!=mid or s.uids[at-1]!=uid
            or active!=dict(player=p,zone=z,card=mid,uid=uid,effect=action[3]>>16)
            or proof[1]!=end
            or [r for r in proof[0].get("pile_refs",()) if r[0]==at]!=[[at,s.arrivals.by_row[at][0]]]):
        return {}
    return anonymous_products(s,xyz_options(s,mid,s.card(target),z))


def prior_hand_summon(s, active, at):
    """Only a resolved higher use of this instance can establish that
    a card actually left the hand before this selection."""
    p = s.him
    for n in range(at-2,-1,-1):
        row = s.want[n]
        if row[0] in ("TurnChange","PhaseChange","ChainSet") or row[0]=="ChainEnd" and row[3]==1:
            break
        if row[0]!="ChainRun" or not active["number"]<row[3]<=len(s.public.chain) or n+6>at-1:
            continue
        x = s.public.chain[row[3]-1]
        if (any(x.get(k)!=active.get(k) for k in ("uid","card","effect","player","zone"))
                or x.get("state")!=2 or s.uids[n]!=active["uid"]
                or row!=["ChainRun",p*257,x["zone"],x["number"],x["card"]]):
            continue
        step,move,summon,success,close = s.want[n+1:n+6]
        src,dst,mid = move[2:]
        if (step==["ChainStep",p*257,x["zone"],0,x["card"]]
                and move[:2]==["CardMove",3<<16] and place(src)[:2]==(p,HAND) and not src>>14
                and mid and place(dst)[0]==p and place(dst)[1]<7 and not place(dst)[2] and dst>>14 in (1,3)
                and summon==["RunSpSummon",dst,0,0,mid] and success==["CutinSuccess",p,0,132,mid]
                and close==["ChainEnd",*row[1:]] and s.uids[n+5]==active["uid"]
                and s.uids[n+2] and s.uids[n+2:n+5]==[s.uids[n+2]]*3):
            return True
    return False


def closed_selection(s, at, end):
    """An opponent's spell/trap finished without a selection. Look at
    the private query that would be emitted by the simulator, not a
    guessed recipe. Keep the ledger, real names and displayed cards
    intact; only eligibility for this single engine step can change."""
    # The engine may post the selection notice in a separate batch
    # immediately after ChainStep. Use exactly that batch's evidence.
    delayed = s.want[at][0]=="ChainEnd"
    if delayed:
        if not s.public.resolving or s.public.resolving<=1:
            return {}
        at -= 1
    if (at<1 or at+2>end or s.want[at][0]!="ChainStep" or not s.public.resolving
            or getattr(s.public,"locked",None)!=[] or s.public.activating or not (link:=piles.resolving_link(s.public,s.him))
            or not 7<=link[1]<HAND or s.public.chain[link[2]-1].get("targets")!=[]
            or s.want[at-1:at+2]!=[["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]],["ChainEnd",*link]]
            or not (interval:=targets.current_interval(s)) or interval[1]!=end
            or interval[0]["log_at"]>at-1):
        return {}
    p,z,mid = s.him,link[1],link[3]
    active = s.public.chain[link[2]-1]
    uid = active.get("uid")
    if (not uid or uid&1!=p or not active.get("effect") or s.uid(p,z,0)!=uid or s.uids[at-1]!=uid or s.card(uid)!=mid
            or not s.e("DuelGetCardFace",p,z,0)&255 or s.e.waiting is not None):
        return {}
    # Only a confirmed declaration, or intervening links which changed
    # the pool between activation and resolution, justify this check.
    declared = (link[2]==1 and at>=4 and s.want[at-2]==["ChainSet",*link]
                and s.want[at-3][:4]==["RunDialog",p,5,0] and s.want[at-3][4]
                and s.want[at-4]==["CardHappen",1<<14|z<<1|p,mid,active["effect"]<<16,mid])
    if not declared:
        if len(s.public.chain)<=link[2] or at<2:
            return {}
        higher = s.public.chain[link[2]]
        if (s.want[at-2]!=["ChainEnd",257*higher["player"],higher["zone"],link[2]+1,higher["card"]]
                or interval[0]["log_at"]>at-2):
            return {}
    try:
        with d.aside(s.e):
            e = s.e
            e.events = []
            if e.step() or not e.waiting:
                return {}
            # A notice alone is not a conflict. Require a forced menu
            # with no other public event before the decision.
            ask = e.waiting
            expected = [] if delayed else [tuple(s.want[at][:3]+[mid])]
            if (ask[:2]!=("RunDialog",0) or ask[-1]!=p or ask[2] not in (51,285,286)
                    or [(d.VIEWS[v],a,b,c) for v,a,b,c,*_ in e.events]!=expected+[ask[:4]]):
                return {}
            seen = []
            menu = d.after(e,d.acknowledge(*ask[:3]),seen)
            if not menu or e.waiting!=(*menu,p) or seen!=[menu]:
                return {}
            if menu==("RunList",p,6,0) and link[2]==1 and ask[2] in (51,285):
                choice = e.list()
                if choice["min"]!=1 or choice["max"]!=1 or choice["multi"]:
                    return {}
                zone = DECK
                offered = [(m,u) for m,u,loc,*_ in choice["items"] if loc==zone]
                if (len(offered)!=len(choice["items"]) or not offered
                        or declared and any(m!=s.want[at-3][4] for m,_ in offered)):
                    return {}
            elif not declared and (
                    link[2]==1 and ask[2]==285 and menu==("WaitInput",8,48,0) and PRINTED.get(mid,(0,))[0]&0x82==0x82
                    or link[2]>1 and ask[2] in (285,286) and menu==("WaitInput",8,mid,0)
                    and prior_hand_summon(s,active,at)):
                slots = [(who,loc,i) for who,loc,i,mask in e.commands() if mask&d.TARGET]
                zone = HAND
                if (not slots or any((who,loc)!=(p,zone) or not 0<=i<len(s.pile(p,HAND))
                                     or e("DuelGetHandCardOpen",p,i)&255 for who,loc,i in slots)):
                    return {}
                offered = [(s.card(u),u) for u in (s.uid(*slot) for slot in slots)]
            else:
                return {}
        pile = s.pile(p,zone)
        protected = {u for n,(u,_) in s.seat.known_hand_entries.items()
                     if s.cutoff(u,at)<=n<at}
        if (not all(pile) or len(set(pile))!=len(pile) or len(pile)!=s.e("DuelGetCardNum",p,zone)
                or len({u for _,u in offered})!=len(offered)
                or any(u not in pile or u&1!=p or s.card(u)!=m or CARD_TYPES.get(m)!=1
                       or u in protected or u in s.shown or u in s.seat.met or u in s.seat.visible
                       or u in s.public.shown.get(zone,[{},{}])[p] or u in s.seat.order_pins
                       for m,u in offered)):
            return {}
        return {u:TRAP for _,u in offered}
    except (ValueError,OSError):
        return {}


def constraints(s):
    """Return local witness classes only for the current public event."""
    if s.next >= len(s.asked):
        return {}
    at, end = s.cursor, s.asked[s.next]["end"]
    if 0<=at<s.asked[-1]["end"]<=len(s.want) and s.want[at][0] in ("CardHappen","ChainSet") and getattr(s,"arrivals",None):
        if role:=trigger_products(s,at):
            return role
    if at == end:
        return empty_phase_transfer(s,at)
    if not 0 <= at < end <= len(s.want):
        return {}
    p = s.him

    def anonymous(zone, default):
        return available(s, zone, default)

    if role := other_hand_roles(s,at,end):
        return role
    if s.want[at][0]=="CardLockon" and (role:=negated_rank_target(s,at,end)):
        return role
    if role := final_replacement(s,at,end):
        return role
    if role := targets.eligibility(s,available):
        return role
    if role := copied_target(s,at,end):
        return role
    if role := copied_xyz(s,at,end):
        return role

    if s.want[at][0] == "CardLockon" and s.want[at][3] == 1:
        if (classes := piles.material_classes(s,at)):
            return classes

    if s.public.resolving:
        if role := completed_exclusions(s,at,end):
            return role
        if s.want[at][:2] == ["CardMove",3<<16] and (role := unresolved_hand_candidate(s,at,end)):
            return role
        # The hand mask and the following deck list apply the same
        # predicate, on opposite sides of the hand selection.
        if (s.want[at][:4] == ["CardLockon",p,DECK,2] and getattr(s,"waiting",None)
                and (role := comparison_payment(s))):
            return role
        if comparison_over(s, at, end):
            # A default monster cannot start another mandatory comparison.
            return dict.fromkeys(unobserved_monsters(s),TRAP)
        if s.want[at][0] in ("ChainStep","ChainEnd"):
            return empty_grave_resolution(s,at,end) or empty_deck_check(s,at,end) or closed_selection(s,at,end)
        return {}
    if s.want[at][0] == "ManaSet" and (amount := s.counter_quantity(offered=False)):
        # The number can be limited by the Level of an eligible
        # search result. An exposed counter holder supplies the public
        # series and race for a transient class at this activation.
        zones = {s.want[n][1] >> 8 for n in range(at, end-1)}
        kinds = [COUNTER_TYPES.get(s.card(s.uid(p,z,0)),frozenset()) for z in zones]
        common = set.intersection(*(set(v) for v in kinds)) if kinds else set()
        if len(common) == 1:
            # A spell or several different holders can pay the cost.
            # Match their printed permission, not their race or series.
            counter, = common
            if not (sample := COUNTER_SAMPLE.get((counter,amount))):
                return {}
            if any(counter in COUNTER_TYPES.get(card,()) and MONSTER_TRAITS.get(card,(0,0,0))[2] == amount
                   for card in map(s.card,s.pile(p,DECK))):
                return {}
            slots = anonymous(DECK,MONSTER)
            return {slots[0]:sample} if slots else {}
        if len(zones) == 1 and (slots := anonymous(DECK, MONSTER)):
            payer = s.card(s.uid(p, next(iter(zones)), 0))
            groups = SERIES.get(payer)
            if payer in PRINTED and PRINTED[payer][0] & 1 and PRINTED[payer][2]:
                # A holder with no series only establishes its own race.
                # Use a non-effect representative for that class.
                options = {mid for mid, (kind, _, race, level) in PRINTED.items()
                           if race == PRINTED[payer][2] and level & 255 == amount
                           and mid not in EXTRA_MONSTERS and kind & 1
                           and (groups & SERIES.get(mid, set()) if groups else kind == 0x11)}
                if options and not any(s.card(u) in options for u in s.pile(p, DECK)):
                    return {slots[0]: min(options)}
    if (roles := disabled_classes(s,at,end)) is not None:
        return roles
    if role := repeat_payment(s,at,end):
        return role
    if branches := grave_branches(s,at,end):
        return branches
    if roles := fusion_on_flip(s,at,end):
        return roles
    if s.want[at][0] in ("CardHappen","CardLockon") and (roles := destroyed_target(s,at,end)):
        return roles
    if roles := original_level_payment(s,at,end):
        return roles
    if roles := public_costs.classes(s,at,end,available):
        return roles
    if proof := recovered_field_cost(s,at,end):
        # A candidate must be summonable without a Tribute. Restrict
        # the temporary role to the observed Attribute and race.
        samples = {m for m,v in NORMAL_TRAITS.items() if v[:2]==proof[2] and 1<=v[2]<=4}
        if samples and not any(s.real(u) in samples for u in s.pile(p,HAND)):
            if MONSTER not in samples and (slots:=anonymous(HAND,MONSTER)):
                return {slots[0]:min(samples)}
    if roles := detached_search(s,at,end):
        return roles
    if tribute := tribute_level(s,at,end):
        sample = next((m for m,values in NORMAL_TRAITS.items() if values[1:3] == tribute),None)
        if sample and sample != MONSTER and (slots := anonymous(DECK, MONSTER)):
            return {slots[0]:sample}
    if (product := prior_fusion(s, at, end)) and (slots := anonymous(EXTRA, LARGE)):
        return {slots[0]: product}
    if (product := xyz_target(s, at, end)) and (slots := anonymous(EXTRA, LARGE)):
        return {slots[0]: product}
    if role := referenced_target(s,at,end):
        return role
    if (product := grave_tuner(s, at, end)) and (slots := anonymous(EXTRA, LARGE)):
        return {slots[0]: product}
    if proof := summoned_payment(s, at, end):
        # The engine checks for a recruit while it builds the cost
        # mask. Use a normal monster of the shared public class for
        # that check only, without assigning a name in the ledger.
        traits = proof[1]
        sample = next((m for m, values in NORMAL_TRAITS.items() if values[:3] == traits), None)
        if sample and sample != MONSTER and (slots := anonymous(DECK, MONSTER)):
            return {slots[0]: sample}
    paid = payment(s, at, end)
    if paid is None:
        return {}
    source, move, active = paid
    slot = place(move[2])
    reason = move[1] >> 16 & 255
    if slot[1] == HAND and reason == 10 and DISTINCT_MONSTER:
        # One placeholder repeated through the deck would incorrectly
        # rule out a pair of different names or different Levels.
        deck = anonymous(DECK, MONSTER)
        if len(deck) >= 2:
            return {deck[-1]: DISTINCT_MONSTER}
    if 7 <= source < HAND and reason == 8 and slot[1] < 7 and not slot[2]:
        # A face-down Tribute is identified by the public grave move.
        # Its private board data was not available before that event.
        up = bool(move[2] >> 14 & 1)
        if up != bool(s.e("DuelGetCardFace", *slot) & 255):
            return {}
        kind, attribute, _, printed = PRINTED.get(move[4], (0, 0, 0, 0))
        if up:
            level = s.e.basic(*slot)[9]
        elif active and kind & 1 and not kind & (0x800000 | 0x4000000) and move[3] >> 14 & 1:
            level = printed & 255
        else:
            return {}
        if up and active and kind & 0x41 == 0x41 and attribute:
            if role:=previous_fusion_class(s,at,end,source,active,move,attribute):
                return role
            groups = SERIES.get(active, frozenset()) & SERIES.get(move[4], frozenset())
            other = {mid for group in groups for mid in FUSION_GROUPS.get(group, ())
                     if PRINTED[mid][1] and PRINTED[mid][1] != attribute}
            if other:
                if any(s.first(s.card(u)) in other for u in s.pile(p, EXTRA)):
                    return {}
                extra = anonymous(EXTRA, LARGE)
                return {extra[0]: min(other)} if extra else {}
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
