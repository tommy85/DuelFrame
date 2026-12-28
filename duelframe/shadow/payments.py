"""Bind a whole public group paid for a summon between two exposed piles."""
from .base import CARD_TYPES, EXTRA, EXTRA_MONSTERS, GRAVE, HAND, OUT, PRINTED, RITUAL_MONSTERS
from .ledger import place
from .piles import current, resolving_link


def transfer(s, origin, target):
    """Every exit is from the top *after* promotion. Input references
    use the separate public arrival number of the actual copy."""
    p = s.him
    if ((origin,target) not in ((GRAVE,OUT),(OUT,GRAVE))
            or not getattr(s,"arrivals",None) or s.next >= len(s.asked)):
        return None
    start, stop = s.cursor,s.asked[s.next]["end"]
    if (not 0 <= start < stop <= len(s.want) or start+5 > stop
            or s.want[start][:2] != ["CardMove",0] or place(s.want[start][2])[:2] != (p,origin)
            or place(s.want[start][3])[:2] != (p,target)):
        return None
    initial, final = s.pile(p,origin), s.pile(p,target)
    if not all(initial+final) or len(set(initial+final)) != len(initial)+len(final):
        return None
    at,group = start,[]
    while at < stop and s.want[at][:2] == ["CardMove",0]:
        _,_,old,new,mid = s.want[at]
        if (mid not in CARD_TYPES or not old & new & (1<<14)
                or place(old) != (p,origin,len(initial)-1-len(group))
                or place(new) != (p,target,len(final)+len(group))
                or not (uid := current(s,at)) or uid in group or uid & 1 != p
                or s.arrivals.by_row[at][1:] != (p,origin,mid)):
            return None
        group.append(uid)
        at += 1
    if len(group) < 2 or at+3 > stop:
        return None
    move,summon,success = s.want[at:at+3]
    _,_,src,dst,card = move
    player,z,idx = place(dst)
    if (move[:2] != ["CardMove",3<<16] or CARD_TYPES.get(card) != 1 or player != p or z >= 7 or idx or not dst >> 14 & 1
            or s.e("DuelGetCardNum",p,z)
            or summon != ["RunSpSummon",dst,0,0,card]
            or success != ["CutinSuccess",p,0,0x805 if origin==OUT else 5,card]):
        return None
    if s.public.resolving:
        if (s.public.activating or s.public.locked or start < 2 or s.next and s.asked[s.next-1]["end"] > start-2
                or not (link := resolving_link(s.public,p))
                or s.want[start-2:start] != [["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]
                or at+3 >= stop or s.want[at+3] != ["ChainEnd",*link]):
            return None
        if origin == OUT:
            extra = s.pile(p,EXTRA)
            if (s.waiting != ("RunList",p,39,0,p) or src != p | EXTRA<<1 or card not in EXTRA_MONSTERS
                    or PRINTED.get(card,(0,))[0] & 0x41 != 0x41
                    or s.public.said != dict(text=1,mix=[[1,12],[8,len(group)]])
                    or not all(extra) or len(extra) != len(set(extra)) or set(extra).intersection(initial+final)
                    or not any(u & 1 == p and s.card(u) == card and not s.e("DuelGetCardFace",p,EXTRA,i) & 255
                               for i,u in enumerate(extra))):
                return None
        else:
            hand = s.pile(p,HAND)
            i = place(src)[2]
            if (s.waiting != ("WaitInput",8,link[3],2,p) or card not in RITUAL_MONSTERS
                    or src != p | HAND<<1 | i<<6 or i >= len(hand) or not all(hand)
                    or len(hand) != len(set(hand)) or set(hand).intersection(initial+final)
                    or hand[i] & 1 != p or s.card(hand[i]) != card or s.uid(p,HAND,i) != hand[i]):
                return None
    elif (s.public.chain or s.public.activating or s.public.locked
          or origin != GRAVE or s.waiting != ("RunList",p,42,0,p)
          or s.e("DuelWhichTurnNow") != p or s.e("DuelGetCurrentPhase") not in (2,4)
          or s.public.said != dict(text=70,mix=[]) or place(src)[:2] != (p,GRAVE)
          or not src >> 14 & 1 or place(src)[2] >= len(initial)-len(group)
          or not (subject := current(s,at)) or subject in group or subject & 1 != p
          or s.arrivals.by_row[at][1:] != (p,GRAVE,card) or card in EXTRA_MONSTERS):
        return None
    return group


def ritual(s, there, taken):
    """The target mask uses the current grave position plus one."""
    group = transfer(s,GRAVE,OUT)
    if not group or len(taken) >= len(group):
        return None
    p = s.him
    for (player,z,i),u in zip(reversed(taken),group):
        if (player,z) != (p,GRAVE) or i <= 0 or s.uid(p,z,i-1) != u:
            return None
    uid = group[len(taken)]
    hits = [slot for slot in there if slot[:2] == (p,GRAVE) and slot[2] >= 0 and s.uid(*slot) == uid]
    if len(hits) == 1 and there[hits[0]] == (p,GRAVE,hits[0][2]+1) and there[hits[0]] not in taken:
        return there[hits[0]]


def menu(s, cards, taken, low, high, multi):
    if low != high or not low or not getattr(s,"arrivals",None):
        return None
    if multi and not taken and low >= 2 and s.waiting[2] == 42:
        z = GRAVE
        selected = transfer(s,z,OUT)
        if not selected or len(selected) != low:
            return None
    elif not multi and low == 1 and s.waiting[2] == 39:
        z = OUT
        group = transfer(s,z,GRAVE)
        if not group or len(taken) >= len(group) or list(taken) != group[:len(taken)]:
            return None
        selected = [group[len(taken)]]
    else:
        return None
    output = []
    for u in selected:
        hits = [i for i,item in enumerate(cards) if item[1] == u]
        if len(hits) != 1 or tuple(cards[hits[0]][:3]) != (s.card(u),u,z):
            return None
        output.append(hits[0])
    return output
