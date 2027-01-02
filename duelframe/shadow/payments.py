"""Follow payments from public moves and changes in counter balances."""
from . import engine as d
from .base import CARD_TYPES, DECK, EXTRA, EXTRA_MONSTERS, GRAVE, HAND, OUT, PRINTED, RITUAL_MONSTERS, XYZ_RANKS
from .eligibility import later_links, visible_source
from .engine import COUNTERS, NOWHERE
from .ledger import place
from .piles import current, promoted_transfers, resolving_link, revival_evidence
from .targets import current_interval


def lp_units(s):
    """The LP quantity prompt uses hundreds. Verify just the reported
    amount in the local engine before committing to that interpretation."""
    p,at = s.him,s.cursor
    if (not at or s.next>=len(s.asked) or s.waiting!=s.e.waiting
            or s.waiting[:3]!=("RunDialog",13,301) or s.waiting[-1]!=p
            or s.public.resolving or not s.public.activating):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if (not q.get("said") or not at+2<=end<=len(s.want) or s.next and s.asked[s.next-1]["end"]>at-1):
        return None
    packet = q["said"][0]
    base = packet["facts"].get("log_at")
    if (type(base) is not int or not 0<=base<at or packet["facts"].get("log")!=s.want[base:end]
            or not q.get("ask") or packet["facts"].get("ask")!=q["ask"]
            or packet["frame"]["board"].get("my_player")!=s.me):
        return None
    active = s.public.activating
    uid,z,mid,effect = (active.get(k) for k in ("uid","zone","card","effect"))
    source,pay,applied = s.want[at-1:at+2]
    delta = pay[2]
    if (active.get("player")!=p or not uid or not mid or type(z) is not int or not 0<=z<HAND
            or type(effect) is not int or s.uids[at-1]!=uid or s.uid(p,z,0)!=uid
            or not s.e("DuelGetCardFace",p,z,0)&255 or s.card(uid)!=mid
            or source!=["CardHappen",p|z<<1|1<<14,mid,effect<<16,mid]
            or type(delta) is not int or type(applied[2]) is not int
            or pay!=["LifeDamage",p,delta,513,0] or applied!=["LifeDamage",p,delta,512,0]
            or not -s.e("DuelGetLP",p)<delta<0):
        return None
    spec = s.waiting[3]
    low,step,high = spec>>16&15,spec>>20&15 or 1,spec>>24&255
    amount,rem = divmod(-delta,100)
    if spec&65535!=303 or rem or not low<=amount<=high or (amount-low)%step:
        return None
    expected = [s.e("DuelGetLP",who) for who in (0,1)]
    expected[p] += delta
    life = ("LifeDamage","LifeSet","LifeReset")
    if (any(row[0] in life for row in s.want[at+2:end])
            or packet["frame"]["board"].get("lp")!=expected):
        return None
    with d.aside(s.e):
        seen = []
        d.after(s.e,[("DuelDlgSetResult",amount)],seen)
        events = [ev for ev in seen if ev[0]!="CardUpdate" and ev!=("CutinDamage",p,delta,2)]
        if (events[:2]!=[tuple(pay[:4]),tuple(applied[:4])] or any(ev[0] in life for ev in events[2:])
                or expected!=[s.e("DuelGetLP",who) for who in (0,1)]):
            return None
    return amount


def counter_balance(s, packet, rows, zone, kind, units):
    """Require every remaining unit to exist on the same exposed
    holder. If it leaves before the snapshot, stop at its public exit."""
    p = s.him
    slot = (p,zone,0)
    uid = s.uid(*slot)
    if not uid or not s.e("DuelGetCardFace",*slot)&255:
        return False
    remaining = s.e("DuelGetThisCardCounter",p,zone,kind)-units
    if remaining<0:
        return False
    board = packet["frame"]["board"]
    for i,(view,a,b,c,mid) in enumerate(rows):
        if view=="ManaSet" and a==p|zone<<8 and c&65535==kind:
            remaining += b
            if remaining<0:
                return False
        elif view=="CardFlipTurn" and place(a)==slot:
            # A public switch between attack and defense keeps the
            # counters. A face-down card no longer proves a balance.
            if a>>14 not in (1,3) or not mid or mid!=s.card(uid):
                return False
        elif view=="CardMove" and place(b)==slot:
            return (b>>14 in (1,3) and mid==s.card(uid) and bool(mid)
                    and place(c)[1] in (HAND,EXTRA,DECK,GRAVE,OUT)
                    and s.same_monster(rows[i+1:],slot[:2])
                    and board["counts"][p][zone]==0
                    and not any((v["player"],v["locate"])==slot[:2] for v in board["cards"])
                    and not any(v.get("at")==[p,zone] for v in packet["facts"].get("field",[])))
        elif not s.same_monster([(view,a,b,c,mid)],slot[:2]):
            return False
    if not visible_source(s,board,slot,uid,s.card(uid)):
        return False
    fields = [x for x in packet["facts"].get("field",[]) if x.get("at")==[p,zone]]
    if len(fields)!=1 or fields[0].get("current_id")!=s.e.basic(*slot)[0]:
        return False
    counters = fields[0].get("counters")
    if not isinstance(counters,dict) or kind in counters and str(kind) in counters:
        return False
    final = counters.get(str(kind),counters.get(kind,0))
    return type(final) is int and final==remaining


def active_counters(s, offered=None):
    """An activation can finish long before the next prompt. Match
    every public debit through ChainSet, keeping the client's precise
    order when the engine confirms each removal separately."""
    p,at = s.him,s.cursor
    if (not at or s.e.waiting!=s.waiting or s.next>=len(s.asked) or s.public.resolving or s.public.chain
            or s.public.locked or not s.public.activating):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if not q.get("said") or not at<end<=len(s.want) or s.want[at][0]!="ManaSet":
        return None
    packet = q["said"][0]
    f = packet["facts"]
    base = f.get("log_at")
    if (type(base) is not int or not 0<=base<at or f.get("log")!=s.want[base:end]
            or not f.get("ask") or f["ask"]!=q.get("ask") or packet["frame"]["board"].get("my_player")!=s.me):
        return None
    start,stop = at,at
    while start>base and s.want[start-1][0]=="ManaSet":
        start -= 1
    while stop<end and s.want[stop][0]=="ManaSet":
        stop += 1
    if start<=base or stop>=end or s.next and s.asked[s.next-1]["end"]>start-1:
        return None
    active = s.public.activating
    z,mid,uid,effect = (active.get(k) for k in ("zone","card","uid","effect"))
    if (active.get("player")!=p or type(z) is not int or not 0<=z<HAND or not uid or not mid or not effect
            or s.want[start-1]!=["CardHappen",p|z<<1|1<<14,mid,effect<<16,mid]
            or s.uids[start-1]!=uid or s.uid(p,z,0)!=uid or s.card(uid)!=mid
            or not s.e("DuelGetCardFace",p,z,0)&255
            or s.want[stop]!=["ChainSet",257*p,z,1,mid]
            or f.get("resolving") is not None or not isinstance(f.get("chain"),list)
            or any(r[1] not in (0,257) for r in s.want[stop:end] if r[0] in
                   ("ChainSet","ChainRun","ChainStep","ChainEnd"))
            or not later_links(s.want[stop:end],f["chain"])):
        return None
    amount = stop-start
    tail = s.want[stop+1:end]
    if not tail:
        if f["chain"]!=[dict(player=p,zone=z,card=mid,effect=effect,number=1,
                             now=[p,z,0],state=0,targets=[])]:
            return None
    elif ["ChainEnd",257*p,z,1,mid] not in tail:
        return None
    if (s.same_monster(tail,(p,z))
            and not visible_source(s,packet["frame"]["board"],(p,z,0),uid,mid)):
        return None
    if offered is None:
        # The immediate snapshot path checks the final balances itself.
        if (start!=at or stop+1==end or s.waiting[:3]!=("RunDialog",13,317)
                or s.waiting[-1]!=p or s.waiting[3]&65535!=318):
            return None
        spec = s.waiting[3]
        low,step,high = spec>>16&15,spec>>20&15 or 1,spec>>24&255
        if not low<=amount<=high or (amount-low)%step:
            return None
    elif (s.waiting!=("WaitInput",9,mid,-1,p)
          or s.public.said!=dict(text=1,mix=[[1,284],[8,amount]])):
        return None
    code = s.want[at][3]
    kind = code&65535
    if code>>16!=1 or kind>=COUNTERS:
        return None
    owed = {}
    for i in range(start,stop):
        _,slot,delta,c,card = s.want[i]
        zone = slot>>8
        if slot&255!=p or not 0<=zone<HAND or delta!=-1 or c!=code or card:
            return None
        owed[zone] = owed.get(zone,0)+int(i>=at)
    for zone,units in owed.items():
        if not counter_balance(s,packet,tail,zone,kind,units):
            return None
    if offered is None:
        return amount
    target = p,s.want[at][1]>>8,0
    return target if offered.get(target)==target else None


def hand_summon(s):
    """An LP payment can be the first event of a Special Summon.

    The player's hand slot is still the original one at the command.
    Require both halves of the payment and this instance's completed
    summon before using the publicly observed move as the command.
    """
    at,p = s.cursor,s.him
    if (s.waiting != ("WaitInput",2,0,2,p) or s.e.waiting != s.waiting
            or s.public.chain or s.public.resolving or s.public.activating or s.public.locked
            or s.next >= len(s.asked) or not at+5 <= s.asked[s.next]["end"] <= len(s.want)):
        return None
    start,end,move,summon,success = s.want[at:at+5]
    amount = start[2]
    if (start != ["LifeDamage",p,amount,0x501,0] or end != ["LifeDamage",p,amount,0x500,0]
            or not -s.e("DuelGetLP",p) < amount < 0 or move[:2] != ["CardMove",3<<16]):
        return None
    src,dst,mid = move[2:]
    before,after = place(src),place(dst)
    if (not mid or before[:2] != (p,HAND) or src>>14 or after[0] != p or after[1] >= 7
            or after[2] or dst>>14 not in (1,3) or not s.uid(*before) or s.uid(*after)
            or summon != ["RunSpSummon",dst,0,0,mid] or success[:3] != ["CutinSuccess",p,0]
            or success[4] != mid or success[3] not in (5,0x4005)):
        return None
    return before,(2,),mid,2


def hand_exit_prompt(s):
    """Separate an unrelated selection from an inconsistent receipt.
    Only a numeric hand split or its consecutive picks consume it."""
    at = s.cursor
    if not getattr(s,"asked",None) or s.next >= len(s.asked) or not 0 <= at < s.asked[s.next]["end"] <= len(s.want):
        return False
    def exit_at(n):
        view,_,old,new,_ = s.want[n]
        return view == "CardMove" and place(old)[1] == HAND and place(new)[1] == OUT
    if not exit_at(at):
        return False
    if s.waiting[:3] == ("RunDialog",13,753):
        return True
    if s.waiting[:2] != ("WaitInput",8):
        return False
    start = s.asked[s.next-1]["end"] if s.next else 0
    for point in reversed(s.stack):
        if point.next != s.next or not point.waiting:
            return False
        if point.waiting[:2] != ("WaitInput",8):
            return point.cursor == at and point.waiting[:3] == ("RunDialog",13,753)
        if at <= start or point.cursor != at-1 or not exit_at(at-1):
            return False
        at -= 1
    return False


def completed_placement(s, start, number):
    """An upper link can place a face-up card from the deck. Its
    unnumbered notice does not start a new chain. Verify the closing
    link and the placed instance before using the lower link."""
    pending = s.public.activating
    if not pending:
        return True
    if not 0 < number < len(s.public.chain) or start < 8:
        return False
    upper = s.public.chain[number]
    side,z,uid,card = (pending.get(k) for k in ("player","zone","uid","card"))
    if (side not in (0,1) or not uid or uid&1 != side or not card
            or type(z) is not int or not 7 <= z < HAND or pending.get("effect") != 0
            or s.uid(side,z,0) != uid or not s.e("DuelGetCardFace",side,z,0)&255 or s.card(uid) != card):
        return False
    address = side | z<<1 | 1<<14
    p,zone,src = upper["player"],upper["zone"],upper["card"]
    link = p*257,zone,number+1,src
    return (side == p and upper.get("uid") and uid != upper["uid"]
            and s.uids[start-8] == s.uids[start-3] == upper["uid"]
            and s.uids[start-6] == s.uids[start-5] == uid
            and s.want[start-8:start-2] == [
                ["ChainRun",*link],["ChainStep",p*257,zone,0,src],
                ["CardMove",0,p | DECK<<1,address,card],["CardHappen",address,card,0,card],
                ["DeckShuffle",p,0,0,0],["ChainEnd",*link]])


def resolving_source(s, start, link, active):
    """A later link may have paid the resolving spell itself as a cost.
    Bind that particular copy to its continuous public grave stay."""
    owner,z,number,name = link
    p = s.him
    if not active or s.uids[start-2] != active or not 0 <= z < HAND or s.card(active) != name:
        return False
    occupant = s.uid(p,z,0)
    if occupant:
        return occupant == active and bool(s.e("DuelGetCardFace",p,z,0)&255)
    if (not 7 <= z < HAND or number >= len(s.public.chain)
            or not (stay := s.seat.stays.get(active)) or stay[1:] != (p,GRAVE,name)):
        return False
    paid = s.arrivals.entered.get(stay[0],0)-1
    if not 0 < paid < start-3 or s.uids[paid] != active:
        return False
    cost = s.want[paid]
    upper = s.public.chain[number]
    higher = upper["player"]*257,upper["zone"],number+1,upper["card"]
    if (cost != ["CardMove",1<<24,p | z<<1 | 1<<14,cost[3],name]
            or place(cost[3])[:2] != (p,GRAVE) or cost[3]>>14 != 1
            or s.uid(*place(cost[3])) != active or not upper.get("uid") or upper["uid"] == active
            or s.uids[paid+1] != upper["uid"] or s.uids[start-3] != upper["uid"]
            or s.want[paid+1] != ["ChainSet",*higher] or s.want[start-3] != ["ChainEnd",*higher]):
        return False
    declaration = next((i for i in range(paid-1,-1,-1)
                        if s.want[i][0] in ("ChainSet","ChainRun","ChainEnd","TurnChange","PhaseChange")),None)
    if (declaration is None or s.want[declaration] != ["ChainSet",owner,z,number,name]
            or s.uids[declaration] != active or not s.same_monster(s.want[declaration+1:paid],(p,z))):
        return False
    # A second, identically named source can run above this one.
    # Tie its declaration, costs and resolution to the same handle.
    side,zone,card = upper["player"],upper["zone"],upper["card"]
    acts = [i for i in range(declaration+1,paid) if s.want[i][0] == "CardHappen"]
    runs = [i for i in range(paid+2,start-3) if s.want[i] == ["ChainRun",*higher]]
    if (len(acts) != 1 or len(runs) != 1 or not upper.get("effect")
            or not 7 <= zone < HAND or s.uids[acts[0]] != upper["uid"] or s.uids[runs[0]] != upper["uid"]
            or s.want[acts[0]] != ["CardHappen",side | zone<<1 | 1<<14,card,upper["effect"]<<16,card]
            or any(r[:2] != ["CardMove",1<<24] or place(r[2])[0] != side
                   for r in s.want[acts[0]+1:paid])):
        return False
    root = next((i for i in range(declaration,-1,-1) if s.want[i][0]=="ChainSet" and s.want[i][3]==1),None)
    before = [dict(x,state=0) for x in s.public.chain[:number]]
    return root is not None and later_links(s.want[root:start-2],before)


def banished_hand(s, *, choosing=False):
    """A private amount followed by immediate hand exits uses the count
    of those exits, not the total number of moves in the link. Extra
    Deck cards, when present, start a separate selection.

    Each hand index is relative to the shrinking hand. Accept exactly
    the sequence already observed, including the previous responses.
    """
    p,at = s.him,s.cursor
    if (not at or s.next >= len(s.asked) or s.public.locked or s.e.waiting != s.waiting
            or not (link := resolving_link(s.public,p))):
        return None
    end = s.asked[s.next]["end"]
    if not at < end <= len(s.want):
        return None
    start,previous = at,[]
    command = ("WaitInput",8,link[3],0,p)
    if choosing:
        if s.waiting != command:
            return None
        for point in reversed(s.stack):
            if point.next != s.next or not 1 <= point.n <= len(point.ways):
                return None
            reply = point.ways[point.n-1]
            if point.cursor == start and point.waiting and point.waiting[:2] == ("RunDialog",13):
                prompt = point.waiting
                break
            if point.cursor != start-1 or point.waiting != command:
                return None
            previous.append(reply)
            start -= 1
        else:
            return None
    else:
        # The last hint can predate an intervening response window.
        # The active number prompt and the resolving link are current.
        prompt = s.waiting
    if (not prompt or prompt[:3] != ("RunDialog",13,753) or prompt[4] != p
            or prompt[3] & 65535 != 331 or start < 2
            or s.next and s.asked[s.next-1]["end"] > start-2
            or s.want[start-2] != ["ChainRun",*link]
            or s.want[start-1] != ["ChainStep",link[0],link[1],0,link[3]]):
        return None
    target = s.public.chain[link[2]-1]
    active = target.get("uid")
    if not completed_placement(s,start,link[2]) or not resolving_source(s,start,link,active):
        return None
    hand,out = list(s.pile(p,HAND)),s.pile(p,OUT)
    placed = (s.public.activating or {}).get("uid")
    if (not all(hand+out) or active in hand+out or placed in hand+out or placed == active
            or len(set(hand+out)) != len(hand)+len(out)
            or len(out) < len(previous) or s.e("DuelGetCardNum",p,HAND) != len(hand)
            or s.e("DuelGetCardNum",p,OUT) != len(out)):
        return None
    hand_positions = {uid:i for i,uid in enumerate(hand)}
    i = start
    while i < end:
        view,reason,old,new,name = s.want[i]
        if view != "CardMove" or place(old)[:2] != (p,HAND):
            break
        index = place(old)[2]
        if (reason or name or old >> 14 not in (0,1) or new != p | OUT<<1 | (len(out)+i-at)<<6
                or index >= (len(hand)+at-i if i < at else len(hand))):
            return None
        if i < at:
            if (previous[at-i-1] != [("DuelComDoCommand",p,HAND,index,12)]
                    or s.uids[i] != out[i-at] or s.whose(i) != out[i-at]
                    or s.up(p,len(out)+i-at)):
                return None
        elif (old >> 14 and not s.e("DuelGetHandCardOpen",p,hand_positions[hand[index]])&255
              or s.whose(i) != hand.pop(index)):
            return None
        i += 1
    # A later disclosure, unrelated move or new question cannot be
    # used to infer the split. The same link must close this group.
    count = i-start
    low,step,high = prompt[3]>>16&15,prompt[3]>>20&15,prompt[3]>>24
    if (i <= at or not step or not low <= count <= high or (count-low)%step
            or choosing and reply != [("DuelDlgSetResult",count)]):
        return None
    for event in s.want[i:end]:
        if event == ["ChainEnd",*link]:
            return place(s.want[at][2]) if choosing else count
        if event[0] != "CardMove" or place(event[2])[:2] == (p,HAND):
            return None
    return None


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
    group = promoted_transfers(s,start,stop,origin,target,initial,final)
    if not group or len(group) < 2 or any(s.card(u) not in CARD_TYPES for u in group):
        return None
    at = start+len(group)
    if at+3 > stop:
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
    p, at = s.him, s.cursor
    if s.next >= len(s.asked) or not 0 <= at < s.asked[s.next]["end"] <= len(s.want):
        return None
    if at and s.want[at-1][0] == "CardLockon" and s.want[at][:2] == ["CardMove",0]:
        if (not (link := resolving_link(s.public,p)) or s.waiting != ("WaitInput",8,link[3],2,p)
                or s.public.said is not None or not getattr(s,"arrivals",None)
                or not (proof := revival_evidence(s,at-1,s.asked[s.next]["end"]))):
            return None
        uid, _, group = proof
        if s.uids[at-1] != uid or s.pile(p,GRAVE)[-1] != uid:
            return None
    else:
        group = transfer(s,GRAVE,OUT)
    if not group or len(taken) >= len(group):
        return None
    for (player,z,i),u in zip(reversed(taken),group):
        if (player,z) != (p,GRAVE) or i <= 0 or s.uid(p,z,i-1) != u:
            return None
    uid = group[len(taken)]
    hits = [slot for slot in there if slot[:2] == (p,GRAVE) and slot[2] >= 0 and s.uid(*slot) == uid]
    if len(hits) == 1 and there[hits[0]] == (p,GRAVE,hits[0][2]+1) and there[hits[0]] not in taken:
        return there[hits[0]]


def fusion_receipts(s, products, taken):
    """Verify the product and all earlier material confirmations from
    this exact question. A list index alone is not a card identity."""
    history = []
    for point in reversed(s.stack):
        if point.cursor != s.cursor or point.next != s.next:
            break
        history.append(point)
    if len(history) != len(taken)+1:
        return False
    for k, point in enumerate(reversed(history)):
        kind = 39 if k else 6
        if (point.waiting != ("RunList",s.him,kind,0,s.him) or point.why != f"RunList {s.him} {kind}"
                or not 1 <= point.n <= len(point.ways) or not point.offer):
            return False
        calls = point.ways[point.n-1]
        if not calls or len(calls[-1]) != 2:
            return False
        i = calls[-1][1]
        prefix = [("DuelDlgSetResult",1)] if k else []
        if (type(i) is not int or not 0 <= i < len(point.offer)
                or calls != prefix+[("DuelListSetCardExData",i,1),("DuelListSetIndex",i)]
                or not point.offer[i] or point.offer.count(point.offer[i]) != 1
                or point.offer[i] not in (products if not k else (taken[k-1],))):
            return False
    return True


def fusion_exits(s, offered, taken):
    """Resolve field and hand materials from a whole public transfer.
    A hand address is compacted after each departure. Recover the
    original menu addresses and verify one ordered sequence in isolation."""
    p,at,e = s.him,s.cursor,s.e
    if (s.next>=len(s.asked) or s.public.said!=dict(text=92,mix=[])
            or s.public.activating or s.public.locked or not (link:=resolving_link(s.public,p))
            or s.waiting!=e.waiting or s.waiting[:3]!=("WaitInput",8,link[3]) or s.waiting[4]!=p):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if not q.get("said") or not 0<=at<end<=len(s.want) or s.next and s.asked[s.next-1]["end"]>at:
        return None
    packet = q["said"][0]
    facts = packet["facts"]
    base = facts.get("log_at")
    if (type(base) is not int or not 0<=base<=at or facts.get("log")!=s.want[base:end]
            or not q.get("ask") or facts.get("ask")!=q["ask"] or packet["frame"]["board"].get("my_player")!=s.me):
        return None
    actor = s.public.chain[link[2]-1].get("uid")
    step = next((i for i in range(at-1,base-1,-1) if s.want[i][0] in
                 ("ChainRun","ChainStep","ChainSet","ChainEnd","PhaseChange","TurnChange")),base)
    if (not actor or s.card(actor)!=link[3] or step<=base or s.uids[step-1]!=actor
            or s.want[step-1:step+1]!=[["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]):
        return None
    hand = s.pile(p,HAND)
    if len(hand)!=len(set(hand)) or not all(hand) or len(hand)!=e("DuelGetCardNum",p,HAND):
        return None
    left = list(range(len(hand)))
    grave = e("DuelGetCardNum",p,GRAVE)
    moves,slots,members = [],[],set()
    k = at
    while k<end and s.want[k][:2]==["CardMove",0]:
        _,_,src,dst,mid = s.want[k]
        player,z,i = place(src)
        if (not mid or player!=p or grave+len(moves)>=255
                or dst!=p|GRAVE<<1|(grave+len(moves))<<6|1<<14):
            return None
        if z==HAND:
            if src>>14 or i>=len(left):
                return None
            i = left.pop(i)
            if s.uid(p,z,i)!=hand[i]:
                return None
        elif z>=7 or i or src>>14 not in (1,3) or not e("DuelGetCardFace",p,z,0)&255:
            return None
        slot = p,z,i
        uid = s.uid(*slot)
        if not uid or uid in members or s.whose(k)!=uid or s.card(uid)!=mid:
            return None
        members.add(uid)
        moves.append(("CardMove",uid,src,dst))
        slots.append(slot)
        k += 1
    count = len(moves)
    if (not 0<len(hand)-len(left)<count or k+4>end or len(taken)>count
            or slots[:len(taken)]!=list(reversed(taken))):
        return None
    move,summon,success,close = s.want[k:k+4]
    cell,mid = move[3:]
    if (move[:3]!=["CardMove",3<<16,p|EXTRA<<1] or PRINTED.get(mid,(0,))[0]&0x41!=0x41
            or place(cell)[0]!=p or place(cell)[1]>=7 or place(cell)[2] or cell>>14 not in (1,3)
            or summon!=["RunSpSummon",cell,0,0,mid] or success!=["CutinSuccess",p,0,0x805,mid]
            or close!=["ChainEnd",*link]):
        return None
    destination = place(cell)
    if (destination not in slots and e("DuelGetCardNum",p,destination[1])
            or destination[1]>=5 and e("DuelGetCardNum",1-p,11-destination[1])):
        return None
    # The selected product must be a real entry of this pre-payment
    # Extra Deck. A namesake still in the list cannot stand for it.
    if len(s.stack)<=len(taken):
        return None
    for slot,prior in zip(taken,reversed(s.stack)):
        if (prior.cursor!=at or prior.next!=s.next or prior.waiting[:3]!=s.waiting[:3]
                or prior.waiting[-1]!=p or not 1<=prior.n<=len(prior.ways)
                or prior.ways[prior.n-1]!=[("DuelComDoCommand",*slot,12)]
                or not prior.applied or tuple(prior.ways[prior.n-1]) not in prior.applied):
            return None
    point = s.stack[-len(taken)-1]
    if ((point.cursor,point.next,point.waiting)!=(at,s.next,("RunList",p,6,0,p))
            or not 1<=point.n<=len(point.ways) or not point.applied):
        return None
    calls = point.ways[point.n-1]
    if not calls or len(calls[-1])!=2 or tuple(calls) not in point.applied:
        return None
    index = calls[-1][1]
    extra = s.pile(p,EXTRA)
    if (type(index) is not int or not 0<=index<len(point.offer)
            or calls!=[("DuelListSetCardExData",index,1),("DuelListSetIndex",index)]
            or not (product:=point.offer[index]) or product in members or product&1!=p
            or point.offer.count(product)!=1 or extra.count(product)!=1 or s.card(product)!=mid
            or len(extra)!=e("DuelGetCardNum",p,EXTRA) or set(extra).intersection(hand)
            or not all(extra) or len(set(extra))!=len(extra)
            or e("DuelGetCardFace",p,EXTRA,extra.index(product))&255):
        return None
    pending = slots[len(taken):]
    if pending and offered.get(pending[0])!=pending[0]:
        return None
    with d.aside(e):
        for j,slot in enumerate(pending,len(taken)):
            if not e("DuelComGetCommandMask",*slot)&d.TARGET:
                return None
            seen = []
            ask = d.after(e,[("DuelComDoCommand",*slot,12)],seen)
            if (not ask or ask[:3]!=s.waiting[:3] or e.waiting!=(*ask,p)
                    or [v for v in seen if v[0]!="CardUpdate"]!=[("MaterialSet",p,slot[1],j<<16|moves[j][1]),ask]):
                return None
        if e.waiting[3]<=0 or not e.waiting[3]&5:
            return None
        seen = []
        d.after(e,[("DuelComCancelCommand2",1)],seen,stop_at="RunFusion")
        public = [r for r in seen if r[0] in d.LOGGED or r[0] in ("RunFusion","CardDisable","ChainStep","LifeReset")]
        if public!=[*moves,("RunFusion",p,product,count)]:
            return None
    return [("DuelComDoCommand",*pending[0],12)] if pending else [("DuelComCancelCommand2",1)]


def returned_fusion(s, cards, taken):
    """An exposed hand material and promoted graveyard materials return
    to the Deck in selection order. Follow the public arrival serials,
    even when the private list has another copy with the same name.
    """
    p, at = s.him,s.cursor
    if (s.waiting!=("RunList",p,39,0,p) or s.waiting!=s.e.waiting or s.next>=len(s.asked)
            or at<2 or not (link:=resolving_link(s.public,p))
            or s.public.activating or s.public.locked):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if (not q.get("said") or not at+8<=end<=len(s.want)
            or s.want[at-2:at]!=[["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]):
        return None
    chain = s.public.chain[link[2]-1]
    packet = q["said"][0]
    facts = packet["facts"]
    start = s.asked[s.next-1]["end"] if s.next else 0
    if (not chain.get("uid") or chain["uid"]!=s.uids[at-2] or s.card(chain["uid"])!=link[3]
            or chain.get("targets")!=[] or start>at-2 or facts.get("log_at")!=start
            or facts.get("log")!=s.want[start:end] or not q.get("ask") or facts.get("ask")!=q["ask"]
            or packet["frame"]["board"]["my_player"]!=s.me):
        return None
    mark, move = s.want[at:at+2]
    index = mark[2]>>8
    hand = s.pile(p,HAND)
    if (mark!=["CardLockon",p,HAND | index<<8,2,mark[4]] or not mark[4]
            or not 0<=index<len(hand) or not hand[index] or s.card(hand[index])!=mark[4]
            or move!=["CardMove",0,p | HAND<<1 | index<<6 | 1<<14,p | DECK<<1,0]
            or s.whose(at)!=hand[index] or s.whose(at+1)!=hand[index]):
        return None
    group = [(hand[index],HAND)]
    grave = s.pile(p,GRAVE)
    if not all(hand+grave) or len(set(hand+grave))!=len(hand)+len(grave):
        return None
    i = at+2
    while i<end and s.want[i][:2]==["CardMove",0]:
        row = s.want[i]
        slot = len(grave)-len(group)
        uid = current(s,i)
        if (slot<0 or not uid or uid not in grave or s.arrivals.by_row[i][1:]!=(p,GRAVE,row[4])
                or row!=["CardMove",0,p | GRAVE<<1 | slot<<6 | 1<<14,p | DECK<<1,row[4]]):
            return None
        group.append((uid,GRAVE))
        i += 1
    count = len(group)
    if (count<2 or i+5>end or len(taken)>=count or list(taken)!=[u for u,_ in group[:len(taken)]]
            or len({u for u,_ in group})!=count or any(u&1!=p for u,_ in group)
            or s.public.said!=dict(text=1,mix=[[1,12],[8,count]])):
        return None
    departure,summon,success,shuffle,close = s.want[i:i+5]
    dst,mid = departure[3:]
    if (departure[:3]!=["CardMove",3<<16,p|EXTRA<<1] or PRINTED.get(mid,(0,))[0]&0x41!=0x41
            or place(dst)[0]!=p or place(dst)[1]>=7 or place(dst)[2] or dst>>14 not in (1,3)
            or summon!=["RunSpSummon",dst,0,0,mid] or success!=["CutinSuccess",p,0,0x805,mid]
            or shuffle!=["DeckShuffle",p,0,0,0] or close!=["ChainEnd",*link]):
        return None
    products = [u for j,u in enumerate(s.pile(p,EXTRA)) if u and u&1==p and s.card(u)==mid
                and not s.e("DuelGetCardFace",p,EXTRA,j)&255]
    if not fusion_receipts(s,products,taken) or any(row[1] in taken for row in cards):
        return None
    uid,zone = group[len(taken)]
    offered = [j for j,row in enumerate(cards) if row[1]==uid]
    if len(offered)==1 and tuple(cards[offered[0]][:3])==(s.card(uid),uid,zone):
        return offered[0]


def mixed_fusion(s, cards, taken):
    """A field monster vacates the Fusion Monster's zone, followed
    by a series of graveyard materials. Each material is banished in
    public order. Repeated lists omit the previously selected cards."""
    p, start = s.him, s.cursor
    product = s.waiting == ("RunList",p,6,0,p)
    if (s.next >= len(s.asked) or start < 2 or s.next and s.asked[s.next-1]["end"] > start-2
            or (not product and s.waiting != ("RunList",p,39,0,p)) or not s.public.resolving
            or s.public.activating or s.public.locked):
        return None
    stop = s.asked[s.next]["end"]
    if (not start+6 <= stop <= len(s.want) or s.want[start][:2] != ["CardMove",0]
            or place(s.want[start][2])[1] >= 7 or not (link := resolving_link(s.public,p))
            or s.want[start-2:start] != [["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]):
        return None
    chain = s.public.chain[link[2]-1]
    if (not chain.get("uid") or chain.get("targets") != [] or chain["uid"] != s.uids[start-2]
            or s.card(chain["uid"]) != link[3]):
        return None
    grave, out, extra = (s.pile(p,z) for z in (GRAVE,OUT,EXTRA))
    piles = grave+out+extra
    if not all(piles) or len(set(piles)) != len(piles):
        return None
    group = []
    at = start
    while at < stop and s.want[at][:2] == ["CardMove",0]:
        _,_,src,dst,card = s.want[at]
        owner,zone,index = place(src)
        if (owner != p or not src >> 14 & 1 or CARD_TYPES.get(card) != 1
                or dst != (p | OUT<<1 | (len(out)+len(group))<<6 | 1<<14)):
            return None
        if not group:
            uid = s.uid(p,zone,0)
            if (index or not uid or uid in piles or s.e("DuelGetCardNum",p,zone) != 1
                    or not s.e("DuelGetCardFace",p,zone,0) & 255):
                return None
        else:
            uid = current(s,at)
            if (zone != GRAVE or index != len(grave)-len(group) or uid not in grave
                    or s.arrivals.by_row[at][1:] != (p,GRAVE,card)):
                return None
        if uid & 1 != p or uid == chain["uid"] or s.card(uid) != card or (uid,zone) in group:
            return None
        group.append((uid,zone))
        at += 1
    hint = dict(text=91,mix=[]) if product else dict(text=1,mix=[[1,12],[8,len(group)]])
    if (len(group) < 2 or at+4 > stop or len(taken) >= len(group) or product and taken
            or s.public.said != hint
            or list(taken) != [u for u,z in group[:len(taken)]] or any(x[1] in taken for x in cards)):
        return None
    move, summon, success, end = s.want[at:at+4]
    dst, card = move[3:]
    if (move[:3] != ["CardMove",3<<16,p | EXTRA<<1] or not dst >> 14 & 1
            or place(dst) != (p,group[0][1],0) or PRINTED.get(card,(0,))[0] & 0x41 != 0x41
            or summon != ["RunSpSummon",dst,0,0,card] or success != ["CutinSuccess",p,0,0x805,card]
            or end != ["ChainEnd",*link]):
        return None
    matches = [u for i,u in enumerate(extra) if u & 1 == p and s.card(u) == card
               and not s.e("DuelGetCardFace",p,EXTRA,i) & 255]
    if not matches:
        return None
    if product:
        if (len(matches) != 1 or s.stack and s.stack[-1].cursor == s.cursor and s.stack[-1].next == s.next):
            return None
        uid,zone = matches[0],EXTRA
    else:
        if not fusion_receipts(s,matches,taken):
            return None
        uid,zone = group[len(taken)]
    hits = [k for k,item in enumerate(cards) if item[1] == uid]
    if len(hits) == 1 and tuple(cards[hits[0]][:3]) == (s.card(uid),uid,zone):
        return hits


def menu(s, cards, taken, low, high, multi):
    if low != high or not low or not getattr(s,"arrivals",None):
        return None
    if multi and not taken and low >= 2 and s.waiting[2] == 42:
        z = GRAVE
        selected = transfer(s,z,OUT)
        if not selected or len(selected) != low:
            return None
    elif not multi and low == 1 and s.waiting[2] in (6,39):
        if s.public.resolving and (mixed := mixed_fusion(s,cards,taken)) is not None:
            return mixed
        if s.waiting[2] == 6:
            return None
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


def resolved_grave(s, packet, stop, deck, grave):
    """Check the inventory after a link already resolved between prompts.

    An arrival serial stays with the same public copy. A grave departure
    can be promoted to the end before it leaves, so its index alone is
    insufficient. Compare the complete surviving order and any name tags.
    """
    p,history = s.him,s.arrivals
    entries = [s.seat.stays.get(u) for u in grave]
    if any(not e or e[1:] != (p,GRAVE,s.card(u)) for u,e in zip(grave,entries)):
        return False
    pile = {e[0]:e[3] for e in entries}
    if len(pile) != len(grave):
        return False
    incoming = {at-1:k for k,at in history.entered.items() if s.cursor < at <= stop}
    size = len(deck)
    extra = None
    for n in range(s.cursor,stop):
        event,addr,old,new,mid = s.want[n]
        if event in ("CardHappen","CardLockon"):
            loc = place(addr) if event == "CardHappen" else (addr & 1,old & 255,old >> 8)
            if loc[:2] != (p,GRAVE):
                continue
            ref = history.by_row.get(n) or history.raised.get(n)
            if (not ref or ref[1:3] != (p,GRAVE) or pile.get(ref[0]) != ref[3]
                    or mid and mid != ref[3] or event == "CardHappen" and (old != mid or not mid)
                    or not 0 <= loc[2] < len(pile)):
                return False
            # Only a reference at the last slot promotes this copy.
            if loc[2] == len(pile)-1:
                pile[ref[0]] = pile.pop(ref[0])
            elif list(pile)[loc[2]] != ref[0]:
                return False
            continue
        if event != "CardMove":
            continue
        src,dst = place(old),place(new)
        size += (dst[:2] == (p,DECK)) - (src[:2] == (p,DECK))
        if (p,EXTRA) in (src[:2],dst[:2]):
            if extra is None:
                extra = s.e("DuelGetCardNum",p,EXTRA)
            extra += (dst[:2] == (p,EXTRA)) - (src[:2] == (p,EXTRA))
            if extra < 0:
                return False
        if size < 0:
            return False
        if src[:2] == (p,GRAVE):
            ref = history.by_row.get(n)
            if (not ref or ref[1:] != (p,GRAVE,mid) or not old>>14 & 1
                    or src[2] >= len(pile) or src[2] != len(pile)-1 and list(pile)[src[2]] != ref[0]
                    or pile.pop(ref[0],None) != mid):
                return False
        if dst[:2] == (p,GRAVE):
            serial = incoming.get(n)
            if (not serial or serial in pile or not mid or dst[2] != len(pile) or new>>14 != 1):
                return False
            pile[serial] = mid
    board = packet["frame"]["board"]
    counts = board["counts"][p]
    if (counts[DECK] != size or counts[GRAVE] != len(pile)
            or extra is not None and counts[EXTRA] != extra
            or any(not c["face_up"] for c in board["cards"] if (c["player"],c["locate"]) == (p,GRAVE))):
        return False
    shown = s.arrival_board(packet,p,GRAVE,len(pile),require_marks=False)
    if not shown:
        return False
    names, marks = shown
    return all(names[i] == mid and (i not in marks or marks[i] == history.movement.get(serial))
               for i,(serial,mid) in enumerate(pile.items()))


def resolved_banishments(s, packet, stop):
    """Replay a public banished pile in order. An exit is identified by
    its stay and current index. Face-down cards contribute only a place
    and never supply a name or evidence for a face-up departure.
    """
    p,history = s.him,s.arrivals
    original = s.pile(p,OUT)
    if (len(original) != s.e("DuelGetCardNum",p,OUT) or not all(original)
            or len(set(original)) != len(original)):
        return False
    pile,seen = [],set()
    for i,uid in enumerate(original):
        if not s.up(p,i):
            pile.append(None)
            continue
        stay = s.seat.stays.get(uid)
        if (not stay or not stay[0] or stay[0] in seen or not stay[3]
                or stay[1:] != (p,OUT,s.card(uid))):
            return False
        seen.add(stay[0])
        pile.append(stay)
    incoming = {row-1:k for k,row in history.entered.items() if s.cursor < row <= stop}
    for n in range(s.cursor,stop):
        view,flags,old,new,mid = s.want[n]
        if view == "CardFlipTurn" and place(flags)[:2] == (p,OUT) and new != 4:
            return False
        if (view == "CardLockon" and flags&1 == p and old&255 == OUT and new == 0
                or view == "CardHappen" and place(flags)[:2] == (p,OUT)):
            i = old>>8 if view == "CardLockon" else place(flags)[2]
            if (not 0 <= i < len(pile) or not pile[i] or history.by_row.get(n) != pile[i]
                    or mid and mid != pile[i][3]
                    or view == "CardHappen" and (not mid or old != mid or flags>>14 != 1)):
                return False
        if view != "CardMove":
            continue
        if place(old)[:2] == (p,OUT):
            i = place(old)[2]
            if (old>>14 != 1 or i >= len(pile) or not pile[i] or history.by_row.get(n) != pile[i]
                    or not mid or mid != pile[i][3]):
                return False
            pile.pop(i)
        if place(new)[:2] == (p,OUT):
            if place(new)[2] != len(pile):
                return False
            if not new>>14:
                if n in incoming:
                    return False
                pile.append(None)
                continue
            serial = incoming.get(n)
            if new>>14 != 1 or not serial or serial in seen or not mid:
                return False
            seen.add(serial)
            pile.append((serial,p,OUT,mid))
    board = packet["frame"]["board"]
    closed = {i for i,x in enumerate(pile) if x is None}
    if (board["my_player"] != s.me or board["counts"][p][OUT] != len(pile)
            or any(c.get("face_up") is not (c["index"] not in closed)
                   for c in board["cards"] if (c["player"],c["locate"]) == (p,OUT))):
        return False
    shown = s.arrival_board(packet,p,OUT,len(pile),require_marks=False,closed=closed)
    if not shown:
        return False
    names, marks = shown
    return all(not entry or names[i] == entry[3] and
               (i not in marks or marks[i] == history.movement.get(entry[0]))
               for i,entry in enumerate(pile))


def hand_capacity(supply, claims):
    """One earlier card per public observation or anonymous exit.

    Each claim records how many cards had already entered the shuffled
    group. An augmenting path can change which earlier card covers an
    anonymous exit, but cannot spend a card from a later shuffle. No
    assignment is retained as a statement about the actual hidden hand.
    """
    assigned = {}
    for demand in range(len(claims)):
        todo,prior = [demand],{demand:None}
        for i in todo:
            name,limit = claims[i]
            for k in range(limit):
                if name and supply[k] and name != supply[k]:
                    continue
                if k not in assigned:
                    assigned[k] = i
                    while prior[i] is not None:
                        i,k = prior[i]
                        assigned[k] = i
                    break
                child = assigned[k]
                if child not in prior:
                    prior[child] = i,k
                    todo.append(child)
            else:
                continue
            break
        else:
            return False
    return True


def hand_origin(s, packet, at, stop, *, revealed=0):
    """Replay the public hand positions, retaining every disclosed name.
    A shuffle removes position information but cannot create a new name.
    Track the remaining possibilities as counts, without choosing a hidden
    position for any earlier card.
    """
    p = s.him
    hand = s.pile(p,HAND)
    if len(hand) != s.e("DuelGetCardNum",p,HAND) or not all(hand) or len(set(hand)) != len(hand):
        return False
    slots = [s.card(u) if s.e("DuelGetHandCardOpen",p,i)&255 else 0 for i,u in enumerate(hand)]
    supply,claims = [],[]

    def disclose(index,name):
        if not 0 <= index < len(slots):
            return False
        previous = slots[index]
        if previous is None:
            claims.append((name,len(supply)))
        elif previous and name and previous != name:
            return False
        slots[index] = name
        return True

    for n in range(s.cursor,stop):
        event,side,src,dst,name = s.want[n]
        if event == "HandShuffle" and side == p:
            supply.extend(mid for mid in slots if mid is not None)
            slots = [None]*len(slots)
        if event == "CardLockon" and side == p and src&255 == HAND and dst == 2:
            if not name or not disclose(src>>8,name):
                return False
        if event != "CardMove":
            continue
        old,new = place(src),place(dst)
        if old[:2] == (p,HAND):
            if n == at and revealed:
                if name and name != revealed:
                    return False
                name = revealed
            if not disclose(old[2],name):
                return False
            slots.pop(old[2])
        if new[:2] == (p,HAND):
            if new[2] != len(slots):
                return False
            slots.append(name)
    return (place(s.want[at][2])[:2] == (p,HAND)
            and len(slots) == packet["frame"]["board"]["counts"][p][HAND]
            and hand_capacity(supply,claims))


def vacant(s,side,zone,before):
    occupied = bool(s.uid(side,zone,0))
    for event in s.want[s.cursor:before]:
        if event[0] == "CardMove":
            if place(event[2]) == (side,zone,0):
                if not occupied:
                    return False
                occupied = False
            if place(event[3]) == (side,zone,0):
                if occupied:
                    return False
                occupied = True
        elif event[0] == "CardSwap" and (side,zone) in (place(event[2])[:2],place(event[3])[:2]):
            return False
    return not occupied


def trap_link(s,packet,at,stop,*,returning=False):
    """A public trap can change zones under its own effect. Follow the
    actual activation and movement; the printed type does not change."""
    p = s.him
    if at < s.cursor+4 or at >= stop:
        return False
    view,flags,old,new,mid = s.want[at]
    _,src,_ = place(old)
    _,dst,_ = place(new)
    spell,monster = (dst,src) if returning else (src,dst)
    link = [p*257,src,1,mid]
    if (view != "CardMove" or flags != (13 if returning else 3)<<16
            or not 7 <= spell <= 11 or not 0 <= monster < 5
            or place(old) != (p,src,0) or place(new) != (p,dst,0)
            or old>>14 not in (1,3) or new>>14 not in (1,3)
            or PRINTED.get(mid,(0,))[0]&0x20004 != 0x20004
            or s.want[at-3:at] != [["ChainSet",*link],["ChainRun",*link],["ChainStep",p*257,src,0,mid]]
            or not vacant(s,p,dst,at)):
        return False
    action = at-4
    cost = s.want[action]
    if cost[0] == "CardMove":
        if (action <= s.cursor or cost[1] != (1<<24 | 10<<16) or cost[2]>>14 not in (0,1)
                or place(cost[2])[:2] != (p,HAND)
                or place(cost[3])[:2] != (p,GRAVE) or cost[3]>>14 != 1 or not cost[4]
                or not hand_origin(s,packet,action,stop)):
            return False
        action -= 1
    announced = s.want[action]
    if (announced[:3] != ["CardHappen",p | src<<1 | 1<<14,mid] or announced[4] != mid
            or not 0 < announced[3]>>16 < 65536 or announced[3]&65535):
        return False
    close = next((i for i in range(at+1,stop) if s.want[i][0] == "ChainEnd"),None)
    if (close is None or s.want[close] != ["ChainEnd",*link]
            or not later_links(s.want[at-3:close+1],())):
        return False
    if returning:
        return new>>14 == 1
    if old>>14 != 1 or at+2 >= close or s.want[at+1:at+3] != [
            ["RunSpSummon",new,0,0,mid],["CutinSuccess",p,0,5,mid]]:
        return False
    for i in range(action-1,s.cursor-1,-1):
        row = s.want[i]
        if not s.same_monster([row],(p,src)):
            return (row == ["CardMove",13<<16,p | DECK<<1,old,mid] and vacant(s,p,src,i))
    uid = s.uid(p,src,0)
    return bool(uid and s.e("DuelGetCardFace",p,src,0)&255 and s.card(uid) == mid)


def trap_move(s,packet,at,stop,*,returning=False):
    """Check the same monster stay and the vacated Spell & Trap Zone.
    A second departure from an empty slot cannot describe this copy."""
    p,board = s.him,packet["frame"]["board"]
    start = at
    if returning:
        old = place(s.want[at][2])[:2]
        start = next((i for i in range(at-1,s.cursor-1,-1)
                      if not s.same_monster([s.want[i]],old)),None)
    if start is None or not trap_link(s,packet,start,stop):
        return False
    _,_,spell,monster,name = s.want[start]
    src,zone = place(spell)[:2],place(monster)[:2]
    occupants = [c for c in board["cards"] if (c["player"],c["locate"]) == src]
    count = board["counts"][p][src[1]]
    entered = next((i for i in range(start+1,stop)
                    if not s.same_monster([s.want[i]],src)),None)
    if entered is None:
        return not returning and not count and not occupants
    # A return needs its own activation. Both addresses must refer to
    # the original card, with no intervening change on either side.
    return ((not returning or entered == at)
            and s.want[entered][2:] == [monster,spell,name]
            and s.same_monster(s.want[start+1:entered],zone)
            and trap_link(s,packet,entered,stop,returning=True)
            and s.same_monster(s.want[entered+1:stop],src)
            and count == len(occupants) == 1 and occupants[0]["face_up"] is True
            and occupants[0]["card_id"] == name and occupants[0]["index"] == 0)


def material_origins(s, start, end, zone):
    """Only track the slots in this stack. The stamp identifies a
    continuous stay, even if a monster is replaced by another copy."""
    p = s.him
    group = s.want[start:end]
    slots = {place(row[2]) for row in group}
    if len(slots) != len(group):
        return False
    slots.add((p,zone,0))
    if zone >= 5:
        # An Extra Monster Zone is shared with its reflected slot.
        other = (1-p,11-zone,0)
        if s.e("DuelGetCardNum",*other[:2]) or not s.same_monster(s.want[s.cursor:start],other[:2]):
            return False
    # Include equipped cards even if their departure is missing from
    # the material sequence. A later equip must name its current host.
    attached = set(s.public.equips)
    for side in (p,1-p):
        for z in range(7,12):
            if s.e("DuelGetCardNum",side,z) and s.uid(side,z,0) in attached:
                slots.add((side,z,0))
    for view,a,b,_,_ in s.want[s.cursor:start]:
        if view == "CardEquip" and (b&255,b>>8,0) in slots:
            slots.add((a&255,a>>8,0))
    for view,a,b,_,_ in s.want[s.cursor:start]:
        if view == "CardEquip" and (a&255,a>>8,0) in slots:
            if b&255 not in (0,1) or not 0 <= b>>8 < 7:
                return False
            slots.add((b&255,b>>8,0))
    field, equips = {}, {}
    for slot in slots:
        uid = s.uid(*slot)
        if uid and s.e("DuelGetCardNum",*slot[:2]):
            # A hidden occupant blocks the slot but supplies no name.
            field[slot] = (s.card(uid) if s.e("DuelGetCardFace",*slot)&255 else 0, -uid)
    for slot,(name,stamp) in field.items():
        target = s.public.equips.get(-stamp)
        if target:
            equips[stamp] = -target

    for i in range(s.cursor,start):
        view,a,b,c,name = row = s.want[i]
        if view == "CardMove":
            src,dst = place(b),place(c)
            if src in slots:
                if src not in field or field[src][0] and field[src][0] != name:
                    return False
                del field[src]
            if dst in slots:
                if dst in field:
                    return False
                field[dst] = (name if c>>14 & 1 else 0, i+1)
        elif view == "CardEquip":
            src,dst = (a&255,a>>8,0),(b&255,b>>8,0)
            if src in slots:
                if src not in field or field[src][0] != name or dst not in field or not field[dst][0]:
                    return False
                equips[field[src][1]] = field[dst][1]
        elif any(not s.same_monster([row],slot[:2]) for slot in slots):
            return False

    moved = set()
    for _,flags,old,_,name in group:
        src = place(old)
        if src not in field or field[src][0] != name:
            return False
        _,stamp = field.pop(src)
        if flags:
            if equips.get(stamp) not in moved:
                return False
        else:
            moved.add(stamp)
    return ((p,zone,0) not in field and not any(equips.get(stamp) in moved for _,stamp in field.values()))


def xyz_group(s, packet, at, stop):
    """Identify a complete public stack and the matching successful summon."""
    p = s.him
    _,_,_,address,_ = s.want[at]
    player,z,index = place(address)
    if player != p or z >= 7 or not index:
        return False

    def part(row):
        event,flags,old,new,name = row
        if event != "CardMove" or not name:
            return False
        side,zone,i = place(old)
        if side != p or i or old >> 14 not in (1,3):
            return False
        if (not flags and zone < 7 and place(new)[:2] == (p,z) and place(new)[2]
                and new >> 14 == 1 and CARD_TYPES.get(name) in (1,4)):
            return True
        # An equip falls off its monster between two material moves.
        if (flags == 6 << 16 and 7 <= zone < 12 and place(new)[:2] == (p,GRAVE)
                and new >> 14 == 1 and PRINTED.get(name,(0,))[0] & 0x40002 == 0x40002):
            return None
        return False

    if part(s.want[at]) is not True:
        return False
    start = at
    while start > s.cursor and part(s.want[start-1]) is not False:
        start -= 1
    sources, materials = set(), []
    end = start
    while end < stop and (member := part(s.want[end])) is not False:
        _,_,old,new,name = s.want[end]
        if member:
            if place(old) in sources or place(new)[2] != len(materials)+1:
                return False
            if CARD_TYPES.get(name) == 4:
                slot = place(old)[:2]
                origin = next((i for i in range(start-1,s.cursor-1,-1)
                               if not s.same_monster([s.want[i]],slot)),None)
                if (origin is None or s.want[origin][3:] != [old,name]
                        or not trap_move(s,packet,origin,stop)):
                    return False
            sources.add(place(old))
            materials.append(name)
        end += 1
    if end+3 > stop or not material_origins(s,start,end,z):
        return False
    move, summon, success = s.want[end:end+3]
    addr, host = move[3:]
    if (host not in XYZ_RANKS or place(addr) != (p,z,0) or addr >> 14 not in (1,3)
            or move != ["CardMove",3<<16,p | EXTRA<<1,addr,host]
            or summon != ["RunSpSummon",addr,0,0,host] or success != ["CutinSuccess",p,0,0x805,host]):
        return False

    return start,end,z,host,materials


def xyz_material(s, packet, at, stop):
    """Check the stack's subsequent detachments up to the next
    observed board. resolved_grave checks each arrival."""
    group = xyz_group(s,packet,at,stop)
    if not group:
        return False
    _,end,z,host,materials = group
    p = s.him
    gone = False
    under = [x.get("under") for x in packet["facts"].get("field",()) if x["at"] == [p,z]]
    for n in range(end+3,stop):
        event,_,old,new,name = row = s.want[n]
        if event == "CardMove" and place(old)[:2] == (p,z):
            i = place(old)[2]
            if (not old >> 14 & 1 or new >> 14 != 1 or not (place(new)[:2] == (p,GRAVE)
                    or not i and place(new)[:2] == (p,OUT) and resolved_banishments(s,packet,stop))):
                return False
            if not i:
                if gone or name != host:
                    return False
                gone = True
            elif i > len(materials) or materials.pop(i-1) != name:
                return False
            if gone and not materials:
                # Every old material has gone. No further detachments
                # are possible. A new monster here needs its own summon.
                if any(r[0] == "CardMove" and any(place(v)[:2] == (p,z) and place(v)[2] for v in r[2:4])
                       for r in s.want[n+1:stop]):
                    return False
                count = packet["frame"]["board"]["counts"][p][z]
                return (count in (0,1) and under == ([[]] if count else [])
                        and field_history(s,packet,n+1,stop,(p,z,0),None))
        elif (gone or event == "CardMove" and place(new)[:2] == (p,z)
              or not s.same_monster([row],(p,z))):
            return False
    board = packet["frame"]["board"]
    cards = [c for c in board["cards"] if (c["player"],c["locate"]) == (p,z)]
    return (not gone and len(cards) == 1 and cards[0]["index"] == 0 and cards[0]["face_up"] is True
            and cards[0]["card_id"] == host and cards[0].get("overlay") == len(materials)
            and board["counts"][p][z] == len(materials)+1 and under == [materials])


def observed_phases(s, rows, board, *, allow_turn=False):
    """Check every reported transition, including the owner of the
    End Phase and the next turn's first visible phase."""
    player,phase,turn = s.e("DuelWhichTurnNow"),s.e("DuelGetCurrentPhase"),s.e("DuelGetTurnNum")
    for event in rows:
        if event[0] == "DuelEnd":
            return False
        if event[0] == "TurnChange":
            if not allow_turn or phase != 5 or event[1:] != [1-player,0,0,0]:
                return False
            player,phase,turn,allow_turn = 1-player,-1,turn+1,False
        if event[0] == "PhaseChange":
            dest = event[2]
            if (event[1:] != [player,dest,0,0]
                    or dest not in {-1:(0,),2:(3,5),3:(4,5),4:(5,)}.get(phase,())):
                return False
            phase = dest
    return (phase >= 0 and board.get("turn") == turn and board.get("turn_player") == player
            and board.get("phase") == phase)


def revealed_hand_link(s, packet, start, at, stop):
    """The summoned card is the public hand source of this link.
    No intervening cost can shift, shuffle or replace its hand slot."""
    p = s.him
    _,_,source,_,name = s.want[at]
    link = [p*257,HAND,1,name]
    if (at < start+4 or at+3 >= stop or place(source)[:2] != (p,HAND) or source>>14 != 1
            or s.want[at-3:at] != [["ChainSet",*link],["ChainRun",*link],["ChainStep",p*257,HAND,0,name]]
            or s.want[at+3] != ["ChainEnd",*link]):
        return False
    for i in range(at-4,start-1,-1):
        view,flags,old,new,mid = s.want[i]
        if view == "CardHappen":
            return (flags == source and old == mid == name and 0 < new>>16 < 65536 and not new&65535)
        if (view == "CardMove" and flags == 1<<24 and mid and old>>14 == new>>14 == 1
                and place(old)[:2] == (p,GRAVE) and place(new)[:2] == (p,OUT)):
            # resolved_grave binds the departure and this verifies its
            # new stay, including later compaction in the banished pile.
            if not resolved_banishments(s,packet,stop):
                return False
            continue
        if (view != "CardMove" or flags != 1<<24 or place(old)[:2] not in ((p,EXTRA),(p,DECK))
                or place(new)[:2] != (p,GRAVE) or new>>14 != 1 or not mid):
            return False
    return False


def field_history(s, packet, start, stop, spot, mid):
    """Match a face-up monster to the next public board, including a
    later departure. A new occupant never proves the old one's identity.
    The calling payment also checks the entire grave sequence.
    """
    p,z,_ = spot
    current,departed = mid,False
    for n in range(start,stop):
        event,_,old,new,name = row = s.want[n]
        if event != "CardMove":
            if not s.same_monster([row],spot[:2]):
                return False
            continue
        if place(old) == spot:
            if (not current or name != current or not old>>14 & 1
                    or not (place(new)[:2] == (p,GRAVE) and new>>14 == 1
                            or place(new)[:2] == (p,OUT) and new>>14 == 1 and resolved_banishments(s,packet,stop)
                            or 7 <= place(new)[1] <= 11 and trap_move(s,packet,n,stop,returning=True)
                            or xyz_material(s,packet,n,stop))):
                return False
            current,departed = None,True
        if place(new) == spot:
            source = place(old)[:2]
            if source == (p,EXTRA):
                # A fresh Extra Deck summon can reuse the material's
                # slot. Its cut-in carries the Extra Deck origin bit.
                if name not in EXTRA_MONSTERS or old != (p | EXTRA<<1):
                    return False
                flags = (0x804,0x805,0x4804,0x4805)
            elif source == (p,DECK):
                if old != (p | DECK<<1) or name in EXTRA_MONSTERS or PRINTED.get(name,(0,))[0] & 0x4001 != 1:
                    return False
                flags = (4,0x4004)
            elif source == (p,GRAVE):
                flags = (4,0x84,0x4004)
            elif source == (p,OUT):
                # A temporarily banished monster returns without a
                # second summon. The end-phase notice names its return.
                if (current or not name or row[1] or new>>14 not in (1,3)
                        or n < start+2 or s.want[n-2] != ["PhaseChange",p,5,0,0]
                        or s.want[n-1] != ["CardHappen",p | NOWHERE<<1,name,0,name]
                        or not observed_phases(s,s.want[s.cursor:stop],packet["frame"]["board"],allow_turn=True)
                        or not resolved_banishments(s,packet,stop)):
                    return False
                current = name
                continue
            elif source == (p,HAND):
                if (old>>14 not in (0,1) or name in EXTRA_MONSTERS or PRINTED.get(name,(0,))[0]&0x4001 != 1
                        or not hand_origin(s,packet,n,stop)):
                    return False
                flags = (0x84,0x4005)
                if old>>14 == 1 and revealed_hand_link(s,packet,start,n,stop):
                    flags += (4,)
            elif 7 <= source[1] <= 11 and trap_move(s,packet,n,stop):
                flags = (5,)
            else:
                return False
            if (current or not name or new>>14 not in (1,3)
                    or row[1] != 3<<16 or n+2 >= stop or s.want[n+1] != ["RunSpSummon",new,0,0,name]
                    or s.want[n+2][:3] != ["CutinSuccess",p,0] or s.want[n+2][4] != name
                    or s.want[n+2][3] not in flags):
                return False
            current = name
    board = packet["frame"]["board"]
    cards = [c for c in board["cards"] if (c["player"],c["locate"]) == (p,z)]
    if current is None:
        return not cards and board["counts"][p][z] == 0
    if not departed and start == s.cursor and board["counts"][p][z] != s.e("DuelGetCardNum",p,z):
        return False
    return (len(cards) == 1 and cards[0]["index"] == 0 and cards[0]["face_up"] is True
            and cards[0]["card_id"] == current and board["counts"][p][z] == 1 + cards[0].get("overlay",0))


def intervening_draws(s,packet,start,end):
    """Counter updates and automatic draws may precede a triggered
    grave link. Only our explicitly observed draws qualify. Verify each
    hand index and the full hand without assigning any opposing name."""
    facts,board,p = packet["facts"],packet["frame"]["board"],s.me
    if (start >= end or not observed_phases(s,(),board)
            or facts.get("locked") != [] or facts.get("resolving") is not None
            or facts.get("activating") is not None):
        return False
    original = s.pile(p,HAND)
    hand = [s.card(uid) for uid in original]
    if (len(hand) != s.e("DuelGetCardNum",p,HAND) or not all(hand) or not all(original)
            or len(set(original)) != len(original)):
        return False
    records,updates = [],set()
    n = start
    while n < end:
        view,addr,count,kind,name = s.want[n]
        if view == "ManaSet":
            slot = [addr&255,addr>>8]
            fields = [r for r in facts.get("field",()) if r["at"] == slot]
            cards = [c for c in board["cards"] if [c["player"],c["locate"]] == slot]
            if (slot[0] not in (0,1) or not 0 <= slot[1] < HAND or name or not kind or count <= 0
                    or (addr,kind) in updates or len(fields) != 1
                    or not s.same_monster(s.want[s.cursor:end],tuple(slot)) or len(cards) != 1
                    or board["counts"][slot[0]][slot[1]] != 1+cards[0].get("overlay",0)
                    or not visible_source(s,board,(*slot,0),s.uid(*slot,0),cards[0]["card_id"])
                    or fields[0].get("counters",{}).get(str(kind)) != count):
                return False
            updates.add((addr,kind))
            n += 1
            continue
        if (not name or [view,addr,count,kind] != ["CardHappen",p | NOWHERE<<1,name,0]
                or n+1 >= end or s.want[n+1][:4] != [
                    "CardMove",9<<16,p | DECK<<1,p | HAND<<1 | len(hand)<<6] or not s.want[n+1][4]):
            return False
        records.append(dict(player=p,zone=NOWHERE,card=name,effect=0,turn=board["turn"]))
        hand.append(s.want[n+1][4])
        n += 2
    if (not records or facts.get("happened",[])[:-1][-len(records):] != records
            or board["counts"][p][DECK] != s.e("DuelGetCardNum",p,DECK)-len(records)
            or board["counts"][p][DECK] < 0 or board["counts"][p][HAND] != len(hand)):
        return False
    actual = [(c["index"],c["card_id"]) for c in board["cards"] if (c["player"],c["locate"]) == (p,HAND)]
    return sorted(actual) == list(enumerate(hand))


def later_grave_link(s,packet,end,stop):
    """One of the payments can start a new chain before we have priority.
    Its public grave arrival identifies which copy started the new link.
    """
    p = s.him
    if stop < end+11 or stop > end+11 and not intervening_draws(s,packet,end+9,stop-2):
        return False
    action,row = s.want[stop-2:stop]
    ref = s.arrivals.by_row.get(stop-2)
    if not ref or ref[1:3] != (p,GRAVE) or not ref[3]:
        return False
    entry,_,_,name = ref
    paid = s.arrivals.entered.get(entry,0)-1
    if (not s.cursor <= paid < end or s.want[paid][4] != name
            or row != ["ChainSet",257*p,GRAVE,1,name] or not (link := s.arrival_link(packet,row))
            or not link.get("effect") or link.get("targets") != []):
        return False
    if stop > end+11 and packet["facts"]["happened"][-1] != dict(
            player=p,zone=GRAVE,turn=packet["frame"]["board"]["turn"],card=name,effect=link["effect"]):
        return False
    index = packet["frame"]["board"]["counts"][p][GRAVE]-1
    return (index >= 0 and action == ["CardHappen",p | GRAVE<<1 | index<<6 | 1<<14,name,link["effect"]<<16,name]
            and link.get("now") == [p,GRAVE,index])


def replacement_trigger(s,packet,middle,zone,first,current):
    """A monster paid itself to summon a new occupant of the same slot.
    Check the intervening activation and cost as well as the two field
    stays and the full grave order verified by the caller.
    """
    p = s.him
    changes = packet["facts"]["happened"]
    if len(middle) < 10 or len(changes) < 2 or not s.same_monster(middle[:-10],(p,zone)):
        return False
    act,pay,opened,run,step,move,_,_,shuffle,close = middle[-10:]
    effect = act[3] >> 16
    link = [257*p,zone,1,first]
    return (bool(effect) and changes[-2] == dict(player=p,zone=zone,card=first,
                turn=packet["frame"]["board"]["turn"],effect=effect)
            and act == ["CardHappen",p | zone<<1 | 1<<14,first,effect<<16,first]
            and pay == ["CardMove",1<<24 | 8<<16,pay[2],pay[3],first]
            and place(pay[2]) == (p,zone,0) and pay[2]>>14 in (1,3)
            and place(pay[3])[:2] == (p,GRAVE) and pay[3]>>14 == 1
            and opened == ["ChainSet",*link] and run == ["ChainRun",*link]
            and step == ["ChainStep",257*p,zone,0,first]
            and move == ["CardMove",3<<16,p | DECK<<1,move[3],current]
            and place(move[3]) == (p,zone,0)
            and shuffle == ["DeckShuffle",p,0,0,0] and close == ["ChainEnd",*link])


def later_field_link(s,packet,closed,stop,z,mid,landed,monster):
    """The first response after a paid summon may belong to a different
    activation. Check its source and target against an uninterrupted
    field stay. Never use a later link to set the size of the cost."""
    if closed+2 > stop:
        return False
    p,board,facts = s.him,packet["frame"]["board"],packet["facts"]
    start = stop-2 if s.want[stop-2][0] == "CardHappen" else stop-3
    if start < closed:
        return False
    act,row = s.want[start],s.want[stop-1]
    detail = s.want[stop-2] if start == stop-3 else None
    where,card = row[2],row[4]
    if (row != ["ChainSet",p*257,where,1,card] or not 0 <= where < HAND or not card
            or not (link := s.arrival_link(packet,row)) or not (effect := link.get("effect"))
            or link.get("now") != [p,where,0] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or not facts.get("happened") or facts["happened"][-1] !=
               dict(player=p,zone=where,card=card,turn=board["turn"],effect=effect)
            or act != ["CardHappen",p | where<<1 | 1<<14,card,effect<<16,card]):
        return False
    # The intervening chains must all have closed. A phase transition
    # is possible while this seat has nothing to activate.
    middle = s.want[closed:start]
    if not observed_phases(s,middle,board) or not later_links(middle,()):
        return False

    def visible(side,zone):
        cells = [c for c in board["cards"] if (c["player"],c["locate"]) == (side,zone)]
        if (len(cells) != 1 or cells[0]["index"] or cells[0]["face_up"] is not True
                or not cells[0]["card_id"] or board["counts"][side][zone] != 1+cells[0].get("overlay",0)):
            return 0
        name = cells[0]["card_id"]
        if (side,zone) == (p,landed):
            if s.same_monster(middle,(p,landed)):
                return name if name == monster else 0
            return name if replacement_trigger(s,packet,middle,landed,monster,name) else 0
        if (side,zone) == (p,z):
            return name
        address = side | zone<<1 | 1<<14
        for i in range(start-1,s.cursor-1,-1):
            event = s.want[i]
            if s.same_monster([event],(side,zone)):
                continue
            if (7 <= zone < HAND and event == ["CardFlipTurn",address,1,0,name]
                    and i >= s.cursor+2 and s.want[i-1] == ["CardSet",side,zone,0,0]
                    and s.want[i-2][:2] == ["CardMove",5<<16]
                    and place(s.want[i-2][2])[:2] == (side,HAND) and not s.want[i-2][2]>>14
                    and s.want[i-2][3:] == [side | zone<<1,0] and side == p
                    and vacant(s,side,zone,i-2) and hand_origin(s,packet,i-2,stop,revealed=name)
                    and i+6 <= start and s.want[i+1:i+6] == [
                        ["CardHappen",address,name,0,name],["ChainSet",257*side,zone,1,name],
                        ["ChainRun",257*side,zone,1,name],["ChainStep",257*side,zone,0,name],
                        ["ChainEnd",257*side,zone,1,name]]):
                return name
            return 0
        uid = s.uid(side,zone,0)
        if (uid and s.e("DuelGetCardFace",side,zone,0)&255 and s.card(uid) == name
                and s.e("DuelGetCardNum",side,zone) == board["counts"][side][zone]):
            return name
        return 0

    if visible(p,where) != card:
        return False
    if detail is None:
        return (where == landed and link.get("targets") == []
                and (not middle or middle[-1][0] == "ChainEnd"))
    if detail[0] == "CardLockon":
        side,zone = detail[1:3]
        if side == p and zone & 255 == GRAVE and where == landed:
            # The activated monster and its target need not be the
            # same cards as the preceding summon and its payment.
            # resolved_grave also checks the promoted copy, order and
            # all intermediate movements against the public pile.
            index = zone >> 8
            ref = s.arrivals.by_row.get(stop-2)
            return (detail[3:] == [0,0] and link.get("targets") == [[p,GRAVE,index]]
                    and 0 <= index < board["counts"][p][GRAVE] and bool(ref)
                    and ref[1:3] == (p,GRAVE) and bool(ref[3]))
        return (side in (0,1) and 0 <= zone < 7 and detail[3:] == [0,0]
                and link.get("targets") == [[side,zone,0]] and bool(visible(side,zone)))
    # The original monster itself was paid into the grave by this
    # second effect. Its departure and grave order are checked separately.
    return (link.get("targets") == [] and s.same_monster(s.want[s.cursor:stop-2],(p,z))
            and detail == ["CardMove",1<<24,p | z<<1 | 1<<14,detail[3],mid]
            and place(detail[3])[:2] == (p,GRAVE) and detail[3]>>14 == 1)


def recorded_cost(s,packet,start,end):
    """The seat's log and the independent pile ledger agree on the
    entire group. Its cards need not still be in the grave at the next
    question. Subsequent events go through normal per-event validation."""
    facts = packet["facts"]
    base = facts.get("log_at")
    q = s.asked[s.next]
    if (type(base) is not int or not 0 <= base <= start < s.cursor < end <= q["end"]
            or not q.get("ask") or facts.get("ask") != q["ask"]
            or facts.get("log") != s.want[base:q["end"]] or s.waiting is not s.e.waiting):
        return False
    p = s.him
    if any(len(s.pile(p,z))!=s.e("DuelGetCardNum",p,z) for z in (DECK,GRAVE)):
        return False
    stay = getattr(s.seat,"stay_count",None)
    serial = getattr(s.seat,"pile_serial",None)
    if type(stay) is not int or type(serial) is not int or not 0 <= serial <= stay:
        return False
    # Public entries are one-based log offsets. The movement number is
    # separate because a face-up flip can also create a new stay.
    return all(s.arrivals.entered.get(stay+i)==s.cursor+i and s.arrivals.movement.get(stay+i)==serial+i
               for i in range(1,end-s.cursor+1))


def recorded_stay(s,packet,start,stop,spot,mid):
    """A stay ends at its first departure. An unchanged monster must
    still match the next board. A later occupant or an Xyz stack is
    checked when those events execute, independently of this payment."""
    for row in s.want[start:stop]:
        if row[0]=="CardMove" and place(row[2])==spot:
            return bool(row[2]>>14 & 1 and row[4]==mid and place(row[3])!=spot)
        if not s.same_monster([row],spot[:2]):
            return False
    return field_history(s,packet,start,stop,spot,mid)


def after_payment(s,packet,closed,stop):
    from .targets import after_resolution
    return after_resolution(s.want[closed:stop],packet["facts"].get("chain"))


def completed_equipment(s, packet, stop, z, mid, *, recorded=False):
    """The next seat question can be after the entire activation.
    Bound its cost by the first shuffle and matching single link, then
    require an observed negation or the matching Level actually summoned."""
    p,at = s.him,s.cursor
    if z >= 7:
        return None
    end = at
    while end < stop and s.want[end][:2] == ["CardMove",1<<24]:
        end += 1
    count = end-at
    link = [257*p,z,1,mid]
    stay = recorded_stay if recorded else field_history
    if (not 0 < count < 16 or end+5 > stop or s.want[end:end+3] != [
            ["DeckShuffle",p,0,0,0],["ChainSet",*link],["ChainRun",*link]]
            or not stay(s,packet,at,stop,(p,z,0),mid)):
        return None
    if s.want[end+3:end+5] == [["CardDisable",0,0,1,mid],["ChainEnd",*link]]:
        if recorded:
            return end if after_payment(s,packet,end+5,stop) else None
        return end if packet["facts"].get("chain") == [] and s.want[stop-1][0] != "ChainSet" else None
    if end+9 > stop or s.want[end+3] != ["ChainStep",257*p,z,0,mid]:
        return None
    move,summon,success,shuffle,close = s.want[end+4:end+9]
    dst,monster = move[3:]
    if (move != ["CardMove",3<<16,p | DECK<<1,dst,monster]
            or not monster or monster in EXTRA_MONSTERS or len(PRINTED.get(monster,())) < 4
            or PRINTED[monster][0] & 0x4001 != 1 or PRINTED[monster][3] & 255 != count
            or place(dst)[0] != p or place(dst)[1] >= 5 or place(dst)[2] or dst>>14 not in (1,3)
            or s.uid(*place(dst))
            or summon != ["RunSpSummon",dst,0,0,monster]
            or success[:3] != ["CutinSuccess",p,0] or success[3] not in (4,0x4004) or success[4] != monster
            or shuffle != ["DeckShuffle",p,0,0,0] or close != ["ChainEnd",*link]):
        return None
    if not stay(s,packet,end+9,stop,place(dst),monster):
        return None
    if recorded:
        return end if after_payment(s,packet,end+9,stop) else None
    if ((packet["facts"].get("chain") != [] or s.want[stop-1][0] == "ChainSet")
            and not later_grave_link(s,packet,end,stop)
            and not later_field_link(s,packet,end+9,stop,z,mid,place(dst)[1],monster)):
        return None
    return end


def amount(s):
    """The opposing field activation has already paid and set its link.
    Require the entire payment and its link inside the public interval,
    either still on the chain or already resolved at the next prompt."""
    p,at = s.him,s.cursor
    if (not s.waiting or s.waiting[:2] != ("RunDialog",13) or s.waiting[2] not in (97,330)
            or s.waiting[4] != p or s.waiting[3]&0xffff != 331 or s.e.waiting != s.waiting
            or s.waiting[2] == 97 and s.waiting[3] != 1<<20 | 331
            or not at or s.next >= len(s.asked) or s.public.locked or s.public.resolving
            or (s.public.chain and s.waiting[2] == 330) or not (active := s.public.activating)):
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
            or s.waiting[2] == 330 and (start >= len(s.uids) or s.uids[start] != uid)
            or not s.e("DuelGetCardFace",p,z,0) & 255 or s.card(uid) != mid
            or s.want[start] != ["CardHappen",p | z<<1 | 1<<14,mid,effect<<16,mid]):
        return None
    packet = q["said"][0]
    board = packet["frame"]["board"]
    def visible(zone, name):
        entries = [x for x in board["cards"] if (x["player"],x["locate"]) == (p,zone)]
        return (len(entries)==1 and entries[0]["index"] == 0 and entries[0]["face_up"] is True
                and name and entries[0]["card_id"] == name
                and board["counts"][p][zone] == s.e("DuelGetCardNum",p,zone)
                == 1 + (entries[0].get("overlay",0) if zone < 7 else 0))
    equip = s.waiting[2] == 330
    # A quick effect can pay its grave cost in response to earlier links.
    # Only accept the next link of this same, still open chain.
    depth = len(s.public.chain)
    if depth:
        chain = packet["facts"].get("chain") or []
        if (len(chain) != depth+1 or not q.get("ask") or not current_interval(s)
                or packet["facts"]["log_at"] > start):
            return None
        for number,(old,new) in enumerate(zip(s.public.chain,chain),1):
            if (old.get("number") != number or old.get("state") != 0
                    or any(k not in old or new.get(k) != old[k]
                           for k in ("number","player","zone","card","effect","state"))):
                return None
    resolved = s.want[stop-1] != ["ChainSet",p*257,z,depth+1,mid]
    # On a live packet, require the exact local receipt, even if the
    # final board happens to match. Older imports lack the interval log
    # and must still substantiate the payment against the final board.
    recorded = equip and ("log" in packet["facts"] or "log_at" in packet["facts"])
    if board["my_player"] != 1-p or not resolved and not visible(z,mid):
        return None
    if resolved:
        if not equip or not (end := completed_equipment(s,packet,stop,z,mid,recorded=recorded)):
            return None
    else:
        end = stop-1
        link = s.arrival_link(packet,s.want[end])
        if not link or link.get("effect") != effect or link.get("now") != [p,z,0]:
            return None
    target = None
    if equip and not resolved:
        if z >= 7 or link.get("targets") or s.want[end-1] != ["DeckShuffle",p,0,0,0]:
            return None
        end -= 1
    elif not equip and s.want[end-1][0] == "CardLockon":
        zone = s.want[end-1][2]
        if (not 0 <= zone < 7 or s.want[end-1] != ["CardLockon",p,zone,0,0]
                or link.get("targets") != [[p,zone,0]] or not (target := s.uid(p,zone,0))
                or target == uid or not s.e("DuelGetCardFace",p,zone,0) & 255
                or not visible(zone,s.card(target))):
            return None
        end -= 1
    elif not equip and link.get("targets"):
        return None
    count = end-at
    if not 1 <= count < 16 or recorded and not recorded_cost(s,packet,start,end):
        return None
    source,dest = (DECK,GRAVE) if equip else (GRAVE,OUT)
    origin,pile = s.pile(p,source),s.pile(p,dest)
    if (len(origin) < count or not all(origin+pile) or uid in origin+pile or target in origin+pile
            or len(set(origin+pile)) != len(origin)+len(pile)):
        return None
    if resolved:
        if not resolved_grave(s,packet,stop,origin,pile):
            return None
    else:
        received = [x for x in board["cards"] if x["player"]==p and x["locate"]==dest
                    and x["index"]>=len(pile)]
        if (board["counts"][p][source] != len(origin)-count
                or board["counts"][p][dest] != len(pile)+count
                or len(received) != count or not all(x["face_up"] is True for x in received)):
            return None
    names = set()
    for i,(view,flags,old,new,name) in enumerate(s.want[at:end]):
        if (view != "CardMove" or flags != 1<<24 or not name or new != p | dest<<1 | (len(pile)+i)<<6 | 1<<14
                or not resolved and [(x["index"],x["card_id"]) for x in received if x["index"]==len(pile)+i] != [(len(pile)+i,name)]):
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
