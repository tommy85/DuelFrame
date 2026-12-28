"""Bind a whole public group paid for a summon between two exposed piles."""
from .base import CARD_TYPES, DECK, EXTRA, EXTRA_MONSTERS, GRAVE, HAND, OUT, PRINTED, RITUAL_MONSTERS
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
          or origin != GRAVE or s.waiting not in (("RunList",p,42,0,p),("RunList",p,39,0,p))
          or s.e("DuelWhichTurnNow") != p or s.e("DuelGetCurrentPhase") not in (2,4)
          or s.public.said != dict(text=70 if s.waiting[2] == 42 else 86,mix=[]) or place(src)[:2] != (p,GRAVE)
          or not src >> 14 & 1 or place(src)[2] >= len(initial)-len(group)
          or not (subject := current(s,at)) or subject in group or subject & 1 != p
          or s.arrivals.by_row[at][1:] != (p,GRAVE,card) or card in EXTRA_MONSTERS
          or [u for u in initial if u not in group][place(src)[2]] != subject):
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
        z = OUT if s.public.resolving else GRAVE
        group = transfer(s,z,GRAVE if z==OUT else OUT)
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


def source_amount(s, count):
    """Verify the observation for a grave activation that paid itself."""
    p,at = s.him,s.cursor
    q,active = s.asked[s.next],s.public.activating
    if not q.get("said") or not active or not s.inclusive_payment(count):
        return None
    packet = q["said"][0]
    board = packet["frame"]["board"]
    link = s.arrival_link(packet,s.want[at+count])
    grave,out = s.pile(p,GRAVE),s.pile(p,OUT)
    if (board["my_player"] != 1-p or not link or link.get("effect") != active.get("effect")
            or link.get("now") != [p,OUT,len(out)] or link.get("targets") != []
            or board["counts"][p][GRAVE] != len(grave)-count or board["counts"][p][OUT] != len(out)+count
            or not all(grave+out) or len(set(grave+out)) != len(grave)+len(out)):
        return None
    shown = [x for x in board["cards"] if (x["player"],x["locate"]) == (p,OUT)
             and x["index"] >= len(out)]
    if (len(shown) != count or not all(x["face_up"] is True for x in shown)
            or sorted((x["index"],x["card_id"]) for x in shown) !=
               [(len(out)+i,s.want[at+i][4]) for i in range(count)]):
        return None
    # Earlier journals may provide no arrival labels at all. Never
    # accept partial or contradictory evidence when labels are present.
    history = getattr(s,"arrivals",None)
    if history and any(n in history.by_row for n in range(at-1,at+count)):
        members = [current(s,n) for n in range(at,at+count)]
        if (not all(members) or len(set(members)) != count or members[0] != active["uid"]
                or current(s,at-1) != members[0]
                or any(u & 1 != p or history.by_row[at+i][1:] != (p,GRAVE,s.want[at+i][4])
                       for i,u in enumerate(members))):
            return None
    return count


def amount(s):
    """The opposing field activation has already paid and set its link.
    Require the entire published payment, its source, target and terminal
    link snapshot inside the same interval as this numeric question."""
    p,at = s.him,s.cursor
    if (not s.waiting or s.waiting[:2] != ("RunDialog",13) or s.waiting[2] not in (97,330)
            or s.waiting[3:] != (1<<20 | 331,p) or s.e.waiting != s.waiting
            or not at or s.next >= len(s.asked) or s.public.locked or s.public.resolving
            or s.public.chain or not (active := s.public.activating)):
        return None
    q = s.asked[s.next]
    stop = q["end"]
    if not at + 2 <= stop <= len(s.want) or not q.get("said"):
        return None
    z,uid,mid,effect = (active[k] for k in ("zone","uid","card","effect"))
    start = at-1
    if s.want[start] == ["RunDialog",p,4,(effect-1)<<16 | mid,0]:
        start -= 1
    if (start < 0 or s.next and s.asked[s.next-1]["end"] > start or not uid or not mid
            or not 0 <= z < HAND or active["player"] != p or not effect or s.uid(p,z,0) != uid
            or not s.e("DuelGetCardFace",p,z,0) & 255 or s.card(uid) != mid
            or s.want[start] != ["CardHappen",p | z<<1 | 1<<14,mid,effect<<16,mid]
            or s.want[stop-1] != ["ChainSet",p*257,z,1,mid]):
        return None
    packet = q["said"][0]
    link = s.arrival_link(packet,s.want[stop-1])
    board = packet["frame"]["board"]
    def visible(zone, name):
        entries = [x for x in board["cards"] if (x["player"],x["locate"]) == (p,zone)]
        return (len(entries)==1 and entries[0]["index"] == 0 and entries[0]["face_up"] is True
                and name and entries[0]["card_id"] == name
                and board["counts"][p][zone] == s.e("DuelGetCardNum",p,zone)
                == 1 + (entries[0].get("overlay",0) if zone < 7 else 0))
    if (board["my_player"] != 1-p or not link or link.get("effect") != effect
            or link.get("now") != [p,z,0] or not visible(z,mid)):
        return None
    equip = s.waiting[2] == 330
    target = None
    end = stop-1
    if equip:
        if z >= 7 or link.get("targets") or s.want[end-1] != ["DeckShuffle",p,0,0,0]:
            return None
        end -= 1
    elif s.want[end-1][0] == "CardLockon":
        zone = s.want[end-1][2]
        if (not 0 <= zone < 7 or s.want[end-1] != ["CardLockon",p,zone,0,0]
                or link.get("targets") != [[p,zone,0]] or not (target := s.uid(p,zone,0))
                or target == uid or not s.e("DuelGetCardFace",p,zone,0) & 255
                or not visible(zone,s.card(target))):
            return None
        end -= 1
    elif link.get("targets"):
        return None
    count = end-at
    if not 1 <= count < 16:
        return None
    source,dest = (DECK,GRAVE) if equip else (GRAVE,OUT)
    origin,pile = s.pile(p,source),s.pile(p,dest)
    if (len(origin) < count or not all(origin+pile) or uid in origin+pile or target in origin+pile
            or len(set(origin+pile)) != len(origin)+len(pile)
            or board["counts"][p][source] != len(origin)-count
            or board["counts"][p][dest] != len(pile)+count):
        return None
    received = [x for x in board["cards"] if x["player"]==p and x["locate"]==dest
                and x["index"]>=len(pile)]
    if len(received) != count or not all(x["face_up"] is True for x in received):
        return None
    names = set()
    for i,(view,flags,old,new,name) in enumerate(s.want[at:end]):
        if (view != "CardMove" or flags != 1<<24 or not name or new != p | dest<<1 | (len(pile)+i)<<6 | 1<<14
                or [(x["index"],x["card_id"]) for x in received if x["index"]==len(pile)+i] != [(len(pile)+i,name)]):
            return None
        if equip:
            if (old != p | DECK<<1 or PRINTED.get(name,(0,))[0] & 0x40002 != 0x40002
                    or s.first(name) in names or not any(u & 1 == p and s.card(u) == name for u in origin)):
                return None
            names.add(s.first(name))
        else:
            unit = current(s,at+i)
            if (not unit or unit in names or unit & 1 != p or old != p | GRAVE<<1 | (len(origin)-1-i)<<6 | 1<<14
                    or s.arrivals.by_row[at+i][1:] != (p,GRAVE,name)):
                return None
            names.add(unit)
    return count
