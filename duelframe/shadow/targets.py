"""A target declaration is a public transaction. Its slot after promotion
and the instance selected before promotion are different coordinates.

Use only the part of the observation already received by one seat. No
hidden deck identity or simulator result is evidence for this transaction.
"""
from dataclasses import dataclass

from .base import (DECK, EXTRA, GRAVE, HAND, LARGE, OUT, PRINTED, SERIES, SYNCHROS, TUNERS,
                   XYZ_LISTED, XYZ_PRODUCTS, XYZ_RANKS)
from .engine import INS_CARD, NOWHERE
from .ledger import place
from .piles import current, resolving_link, top_arrival, visible_order


@dataclass(frozen=True)
class Target:
    uid: int
    name: int
    slot: tuple
    published: tuple


@dataclass(frozen=True)
class Declaration:
    start: int
    close: int
    source: Target
    group: tuple

    def next_target(self,at):
        return self.group[at-self.start-1] if self.start < at < self.close else None


def member(s,at,spot,refs,*,flip=False):
    """Find the live instance without relying on the new top index."""
    side,z,i = spot
    if side != s.him:
        return None
    if z == GRAVE:
        u = current(s,at)
        pile = s.pile(side,z)
        if (not u or u not in pile or u&1 != side or not all(pile) or len(set(pile)) != len(pile)
                or len(pile)!=s.e("DuelGetCardNum",side,z)
                or not 0 <= i < len(pile) or i != len(pile)-1 and pile[i]!=u
                or s.arrivals.by_row[at][1:] != (side,z,s.card(u))):
            return None
        refs.append([at,s.arrivals.by_row[at][0]])
        index = pile.index(u)
        if s.uid(side,z,index) != u:
            return None
    elif 0 <= z < HAND and not i and s.e("DuelGetCardNum",side,z):
        u,index = s.uid(side,z,i),i
        if not u or bool(s.e("DuelGetCardFace",side,z,i)&255) == flip:
            return None
    else:
        return None
    return Target(u,s.card(u),(side,z,index),spot)


def snapshot(rows,initial=()):
    """Replay one public chain. A resolved link remains registered until
    link one ends. A snapshot cannot span a second chain."""
    live = [[c["player"],c["zone"],c["number"],c["card"],c["state"]] for c in initial]
    level = len(live)
    # Higher links remain visible after resolving. Only the unresolved
    # prefix participates in the remaining ChainRun / ChainEnd callbacks.
    while level and live[level-1][-1] == 2:
        level -= 1
    if live and (not level or live[level-1][-1] not in (0,1)
                 or any(row[-1] for row in live[:level-1])
                 or any(row[2] != i for i,row in enumerate(live,1))):
        return None
    for k,(view,p,z,n,card) in enumerate(rows):
        if view=="ChainSet":
            if n!=len(live)+1 or not card or live and live[-1][-1]:
                return None
            live.append([p&1,z,n,card,0])
            level = n
        elif view in ("ChainRun","ChainEnd"):
            if (not level or n!=level or live[n-1]!=[p&1,z,n,card,int(view=="ChainEnd")]):
                return None
            live[n-1][-1] += 1
            if view=="ChainEnd":
                level -= 1
                if n==1:
                    return [] if k+1==len(rows) else None
        elif live and view in ("PhaseChange","TurnChange"):
            return None
    return live


def receipt(chain):
    return [[c.get(k) for k in ("player","zone","number","card","state")] for c in chain]


def after_resolution(rows,chain):
    """The old chain no longer exists. Check only the chain that must
    still be present at the next prompt, independently of later costs."""
    if not isinstance(chain,(tuple,list)):
        return False
    start = next((i+1 for i in range(len(rows)-1,-1,-1)
                  if rows[i][0]=="ChainEnd" and rows[i][3]==1),0)
    return snapshot(rows[start:])==receipt(chain)


def registered(s,close,end,facts,source,targets,effect):
    return registered_slots(s,close,end,facts,source.slot,[t.published for t in targets],effect)


def registered_slots(s,close,end,facts,source,targets,effect):
    """Verify this link's own lifetime and any surviving public receipt."""
    _,_,z,number,_ = s.want[close]
    chain = facts.get("chain",())
    stop = next((n+1 for n in range(close+1,end)
                 if s.want[n][0]=="ChainEnd" and s.want[n][3]==1),end)
    live = snapshot(s.want[close:stop],s.public.chain)
    if live is None:
        return False
    if not live:
        return after_resolution(s.want[stop:end],chain)
    if live!=receipt(chain):
        return False
    link = chain[number-1]
    addresses = [list(v) for v in dict.fromkeys(targets)]
    return (link.get("effect")==effect and link.get("targets")==addresses
            and ((link.get("now") or [])[:2]==[s.him,GRAVE] if z==GRAVE else link.get("now")==list(source)))


def promoted(s,start,at,source,targets):
    """Top addresses are post-selection coordinates. Every promotion
    already executed in this declaration must still be in order. A
    non-top reference has to match its actual slot in member()."""
    pile = s.pile(s.him,GRAVE)
    done = [t.uid for n,t in enumerate((source,*targets),start)
            if n<at and t.published[1:]==(GRAVE,len(pile)-1)]
    return not done or pile[-len(done):]==done


def current_interval(s):
    """Only use the log already delivered with this seat's current prompt."""
    if s.next >= len(s.asked):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if not q.get("said") or not 0 <= s.cursor < end <= len(s.want):
        return None
    packet = q["said"][0]
    facts = packet["facts"]
    start = facts.get("log_at")
    if (type(start) is int and 0 <= start <= s.cursor and facts.get("log") == s.want[start:end]
            and facts.get("ask") == q["ask"] and packet["frame"]["board"].get("my_player") == s.me):
        return facts, end


def grave_activation(s, item):
    """The offered trigger matches the published effect, arrival and link."""
    at,p = s.cursor,s.him
    if s.waiting == ("RunList",p,39,0,p):
        if s.public.said != dict(text=403,mix=[]):
            return False
    elif s.waiting not in (("WaitInput",4,0,2,p),("WaitInput",5,0,2,p)):
        return False
    if (s.e.waiting != s.waiting or s.public.chain or s.public.resolving
            or s.public.activating or s.public.locked or item[2]!=GRAVE
            or not (proof := current_interval(s))):
        return False
    facts,end = proof
    action = s.want[at]
    slot = place(action[1])
    mid,effect = item[0],(item[3]>>16)+1
    if (not mid or item[3]&65535!=mid or effect<2 or slot[:2]!=(p,GRAVE) or action[1]>>14!=1
            or action != ["CardHappen",action[1],mid,effect<<16,mid]):
        return False
    refs = []
    source = member(s,at,slot,refs)
    if (not source or source.uid!=item[1] or source.name!=mid
            or [r for r in facts.get("pile_refs",()) if r[0]==at]!=refs):
        return False
    close,targets = at+1,[]
    while close<end and s.want[close][0]=="CardLockon":
        _,owner,z,kind,name = s.want[close]
        if owner not in (0,1) or not 0<=z<HAND or kind or name:
            return False
        targets.append((owner,z,0))
        close += 1
    if (close>=end or s.want[close]!=["ChainSet",257*p,GRAVE,1,mid]
            or not registered_slots(s,close,end,facts,slot,targets,effect)):
        return False
    # A completed link has its own public execution record. A live
    # receipt must refer to the exact slot after activation. A later
    # move or promotion requires more evidence than this prompt supplies.
    if any(r[0]=="ChainEnd" and r[3]==1 for r in s.want[close+1:end]):
        return True
    return end==close+1 and facts["chain"][0].get("now")==list(slot)


def phase_departure(s, at, end, facts, uid):
    """The same visible grave stay activated, then left for the field.
    Later actions can move that monster again before the next prompt."""
    if at+7>end or s.e("DuelGetCurrentPhase")!=5:
        return False
    p = s.him
    action,_,_,step,move = s.want[at:at+5]
    mid,spot = action[4],move[3]
    owner,z,i = place(spot)
    proof = s.arrivals.by_row[at]
    setting = 7<=z<12
    stop = at+(7 if setting else 8)
    refs = [r for r in facts.get("pile_refs",()) if at<=r[0]<stop]
    if (stop>end or step!=["ChainStep",257*p,GRAVE,0,mid] or owner!=p or not 0<=z<12 or i
            or s.e("DuelGetCardNum",p,z) or s.want[stop-1]!=["ChainEnd",257*p,GRAVE,1,mid]
            or s.arrivals.by_row.get(at+4)!=proof or current(s,at+4)!=uid
            or refs!=[[at,proof[0]],[at+4,proof[0]]]):
        return False
    packet = s.asked[s.next]["said"][0]
    board = packet["frame"]["board"]
    pile = [u for u in s.pile(p,GRAVE) if u!=uid]
    cells = [(x["index"],x["card_id"],x["face_up"]) for x in board["cards"]
             if (x["player"],x["locate"])==(p,z)]
    if setting:
        # A disclosed grave departure can end in an anonymous set slot.
        # The destination remains unnamed in the public view.
        suffix = s.want[stop:end]
        if suffix:
            if (suffix!=[["TurnChange",s.me,0,0,0],["PhaseChange",s.me,0,0,0]]
                    or facts.get("ask")!=["WaitInput",1,0,-1] or board.get("turn_player")!=s.me
                    or board.get("phase")!=0 or board.get("turn")!=s.e("DuelGetTurnNum")+1
                    or s.e("DuelWhichTurnNow")!=p):
                return False
        elif (board.get("turn")!=s.e("DuelGetTurnNum") or board.get("phase")!=5
              or board.get("turn_player")!=s.e("DuelWhichTurnNow")
              or facts.get("ask",[])[:2]==["WaitInput",1]):
            return False
        return (spot==z<<1|p and move==["CardMove",11<<16,action[1],spot,mid]
                and s.want[at+5]==["CardSet",p,z,0,0] and board["counts"][p][z]==1
                and cells==[(0,0,False)] and visible_order(s,packet,p,GRAVE,pile))
    summon,success = s.want[at+5:at+7]
    if (spot>>14 not in (1,3) or move!=["CardMove",3<<16,action[1],spot,mid]
            or summon!=["RunSpSummon",spot,0,0,mid]
            or success[:3]!=["CutinSuccess",p,0] or success[3]&~0x4880 not in (4,5)
            or success[4]!=mid):
        return False
    # A later effect can pay with the revived monster. That creates a
    # new stay, never a second use of the activation's arrival number.
    returned = None
    for n in range(at+8,end):
        view,a,b,c,name = s.want[n]
        if view=="CardMove":
            if (p,z) in (place(b)[:2],place(c)[:2]) or (p,GRAVE) in (place(b)[:2],place(c)[:2]):
                if (returned is not None or b!=spot or name!=mid
                        or c!=1<<14 | len(pile)<<6 | GRAVE<<1 | p):
                    return False
                returned = n
        elif (view in ("CardSwap","MonstShuffle") or view=="CardFlipTurn" and place(a)[:2]==(p,z)
              or view=="CardHappen" and place(a)[:2]==(p,GRAVE)
              or view=="CardLockon" and a==p and b&255==GRAVE):
            return False
    if returned is None:
        return (board["counts"][p][z]==1 and cells==[(0,mid,True)]
                and visible_order(s,packet,p,GRAVE,pile))
    # The new arrival cannot borrow a label from the original stay.
    # Continue validating independent labels of every surviving copy.
    if (cells or board["counts"][p][z] or any(len(r)==6 and tuple(r[:3])==(p,GRAVE,len(pile))
                                              for r in facts.get("pile_names",()))):
        return False
    return visible_order(s,packet,p,GRAVE,[*pile,uid])


def phase_grave(s):
    """A phase action can resolve before our next prompt. Two copies
    can offer the same effect, but only one owns the recorded stay."""
    at = s.cursor
    if (not getattr(s,"arrivals",None) or at not in s.arrivals.by_row
            or at >= len(s.want) or s.want[at][0] != "CardHappen"
            or place(s.want[at][1])[1] != GRAVE or not (uid := current(s,at))):
        return None
    # Open links and pickups have separate receipts. Require a closed
    # link and proof of either the source's revival or its continued stay.
    p = s.him
    if (not (proof := current_interval(s)) or at in getattr(s,"battle_steps",{})):
        return None
    facts,end = proof
    _,z,i = place(s.want[at][1])
    mid = s.want[at][4]
    if (end <= at+3 or facts.get("chain") != [] or i+1 != len(s.pile(p,z))
            or s.want[at+1:at+3] != [["ChainSet",257*p,z,1,mid],["ChainRun",257*p,z,1,mid]]
            or ["ChainEnd",257*p,z,1,mid] not in s.want[at+3:end]):
        return None
    if not phase_departure(s,at,end,facts,uid):
        if not top_arrival(s,s.asked[s.next]["said"][0],at,p,z,i,uid,mid):
            return None
        for n in range(at+3,end):
            view,owner,src,dst,name = s.want[n]
            if view=="CardHappen":
                # A draw modifier can appear between the turn boundary
                # and the first draws. No card instance activated here.
                board = s.asked[s.next]["said"][0]["frame"]["board"]
                if (owner != NOWHERE<<1 | p or not src or dst or name or n+1>=end
                        or s.want[n-3:n] != [["ChainEnd",257*p,z,1,mid],["TurnChange",p,0,0,0],
                                             ["PhaseChange",p,0,0,0]]
                        or board.get("turn_player")!=p or board.get("phase")!=0
                        or any(r[:3]!=["CardMove",9<<16,DECK<<1 | p] or place(r[3])[:2]!=(p,HAND)
                               for r in s.want[n+1:end])):
                    return None
            if (view in ("ChainSet","ChainRun")
                    or view=="CardLockon" and owner==p and src&255==z
                    or view=="CardMove" and (p,z) in (place(src)[:2],place(dst)[:2])):
                return None
    hits = [(i,x) for i,x in enumerate(s.items()) if x[1]==uid]
    if len(hits)!=1:
        return None
    i,item = hits[0]
    if item[4]>>16 & 7 == 1 and not item[5] and grave_activation(s,item):
        return i


def highlighted_exit(s, offered):
    """A single highlighted field card immediately destroyed during this
    resolution identifies the choice before any later link is evaluated."""
    at,p = s.cursor,s.him
    if (s.public.activating or s.public.locked or not (link := resolving_link(s.public,p))
            or s.waiting != ("WaitInput",9,link[3],-1,p) or s.e.waiting!=s.waiting
            or s.public.said!=dict(text=1,mix=[[1,113],[8,1]])
            or not (proof := current_interval(s)) or at+2>proof[1]):
        return None
    lock,move = s.want[at:at+2]
    _,side,z,_,_ = lock
    if (lock!=["CardLockon",side,z,1,0] or side not in (0,1) or not 0<=z<7
            or move[:3]!=["CardMove",6<<16,1<<14 | side | z<<1]
            or place(move[3])[:2]!=(side,GRAVE) or move[3]>>14!=1 or not move[4]):
        return None
    # The next ChainEnd must still belong to the resolving layer.
    _,end = proof
    close = next((r for r in s.want[at+2:end]
                  if r[0] in ("ChainRun","ChainSet","ChainEnd","PhaseChange","TurnChange")),None)
    if close != ["ChainEnd",*link]:
        return None
    slot = side,z,0
    if (offered.get(slot)!=slot or not (uid:=s.uid(*slot)) or s.card(uid)!=move[4]
            or not s.e("DuelGetCardFace",*slot)&255):
        return None
    # A controlled monster is sent to its owner's grave. A destination
    # other than the next open slot cannot certify this instance.
    owner = uid & 1
    size = s.e("DuelGetCardNum",owner,GRAVE)
    if owner!=side or not 0<=size<255 or place(move[3])!=(owner,GRAVE,size):
        return None
    return slot


def optional_activation(s, uid, mix):
    """The card was activated from hand or flipped. Its own effect is optional.
    Public targets declared before this same link prove it was used.
    No identity is inferred for the targets from their published slots.
    """
    p, at = s.him, s.cursor
    if (not mix or mix[0] != [1,226] or not 0 < uid < 65536
            or s.waiting != ("RunDialog",3,1,uid,p) or getattr(s.e,"waiting",None) != s.waiting
            or s.next >= len(s.asked) or not s.public.activating or s.public.locked
            or s.public.resolving or s.public.chain):
        return False
    q = s.asked[s.next]
    start = s.asked[s.next-1]["end"] if s.next else 0
    end = q["end"]
    if not (0 <= start <= at-2 and at+2 <= end <= len(s.want) and q.get("said")):
        return False
    move, action = s.want[at-2:at]
    mid, effect = action[4], action[3] >> 16
    slot = place(action[1])
    zone = slot[1]
    from_hand = (move == ["CardMove",4<<16,move[2],action[1],mid]
                 and place(move[2])[:2] == (p,HAND) and not move[2] >> 14)
    if (not from_hand and move != ["CardFlipTurn",action[1],1,0,mid]
            or not mid or mix != [[1,226],[INS_CARD,mid]] or not 7 <= zone < HAND
            or action != ["CardHappen",p | zone<<1 | 1<<14,mid,effect<<16,mid]
            or s.uids[at-2:at] != [uid if from_hand else 0,uid]
            or s.uid(*slot) != uid or s.card(uid) != mid
            or not s.e("DuelGetCardFace",*slot) & 255
            or s.public.activating != dict(player=p,zone=zone,uid=uid,card=mid,effect=effect)):
        return False
    close, targets = at, []
    while close < end and s.want[close][0] == "CardLockon":
        _, side, pos, kind, card = s.want[close]
        z, i = pos & 255, pos >> 8
        if (side not in (0,1) or kind or card or z not in (*range(7),GRAVE)
                or i < 0 or z != GRAVE and i or i >= s.e("DuelGetCardNum",side,z)):
            return False
        targets.append((side,z,i))
        close += 1
    if not targets or close == end or s.want[close] != ["ChainSet",257*p,zone,1,mid]:
        return False
    packet = q["said"][0]
    facts = packet["facts"]
    base = facts.get("log_at")
    return (type(base) is int and 0 <= base <= at-2 and facts.get("log") == s.want[base:end]
            and packet["frame"]["board"].get("my_player") == s.me and facts.get("ask") == q["ask"]
            and registered_slots(s,close,end,facts,slot,targets,effect))


def observed(s):
    """Match the complete lock sequence, including any prefix already
    submitted. A link can have resolved before the next seat prompt."""
    at,p = s.cursor,s.him
    if (s.next>=len(s.asked) or not getattr(s,"arrivals",None) or s.public.resolving):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if (not 0 <= at < end <= len(s.want) or not q.get("said")
            or s.want[at][0] not in ("CardHappen","CardFlipTurn","CardLockon","ChainSet")):
        return None
    lower = s.asked[s.next-1]["end"] if s.next else 0
    prior = getattr(s.public,"locked",None)
    if prior is None:
        return None
    flip = s.want[at][0] == "CardFlipTurn"
    start = at+1 if flip else at-1-len(prior) if s.want[at][0] in ("CardLockon","ChainSet") else at
    if not lower <= start < end-2:
        return None
    row = s.want[start]
    who,z,index = spot = place(row[1])
    mid,effect = row[4],row[3]>>16
    if (not mid or not effect or who != p or row[1]>>14 != 1
            or row != ["CardHappen",row[1],mid,effect<<16,mid]
            or flip and (not 7 <= z <= 11 or s.want[at] != ["CardFlipTurn",row[1],1,0,mid])):
        return None
    close = start+1
    while close<end and s.want[close][0]=="CardLockon":
        close+=1
    number = len(s.public.chain)+1
    if (not start+1 < close < end or s.want[close]!=["ChainSet",257*p,z,number,mid]
            or not start-int(flip)<=at<=close
            or any(c.get("number")!=i or c.get("state")!=0 for i,c in enumerate(s.public.chain,1))):
        return None
    packet = q["said"][0]
    facts = packet["facts"]
    base = facts.get("log_at")
    if (type(base) is not int or not 0 <= base <= min(at,start) or facts.get("ask") != q["ask"]
            or facts.get("log") != s.want[base:end] or packet["frame"]["board"].get("my_player")!=s.me):
        return None
    refs = []
    source = member(s,start,spot,refs,flip=flip)
    if (not source or source.name != mid or at>start and (at>len(s.uids) or s.uids[start]!=source.uid)
            or s.public.activating != (dict(player=p,zone=z,uid=source.uid,card=mid,effect=effect) if at>start else None)):
        return None
    targets,seen = [],{source.uid}
    for n in range(start+1,close):
        lock = s.want[n]
        position = p,lock[2]&255,lock[2]>>8
        if (lock != ["CardLockon",p,lock[2],0,0] or position[1] not in (*range(7),GRAVE)
                or not (entry := member(s,n,position,refs)) or entry.uid in seen or not entry.name
                or n<at and s.uids[n]!=entry.uid):
            return None
        seen.add(entry.uid)
        targets.append(entry)
    if (not refs or [x for x in facts.get("pile_refs",()) if start <= x[0] < close] != refs
            or prior != [dict(slot=t.published,uid=t.uid) for t in targets[:max(0,at-start-1)]]):
        return None
    if (not promoted(s,start,at,source,targets)
            or not registered(s,close,end,facts,source,targets,effect)):
        return None
    return Declaration(start,close,source,tuple(targets))


def choice(s, *, command=False):
    """Bind a single target before any ranking or private eligibility
    inference. No product category is required for this decision."""
    p = s.him
    if (not getattr(s,"arrivals",None) or s.public.said != dict(text=94,mix=[])
            or not s.public.activating or s.e.waiting != s.waiting):
        return None
    if command:
        if s.waiting not in (("WaitInput",8,s.public.activating["card"],c,p) for c in (0,2)):
            return None
    elif s.waiting not in (("RunList",p,b,0,p) for b in (6,39)):
        return None
    proof = observed(s)
    if proof:
        return proof.next_target(s.cursor)


def command(s,offered):
    chosen = choice(s,command=True)
    if chosen is None:
        return None
    if chosen.slot in offered:
        return chosen.slot
    p,z,_ = chosen.slot
    # A pile header is an intermediate question. The list still has
    # to contain precisely this instance before anything can be paid.
    header = p,z,-1
    return header if z == GRAVE and header in offered else False


def selection(s,cards):
    """None means no binding. An empty list is a contradicted binding."""
    chosen = choice(s)
    if chosen is None:
        return None
    rows = [i for i,(_,u,_) in enumerate(cards) if u==chosen.uid]
    if len(rows)!=1:
        return []
    mid,_,zone = cards[rows[0]]
    return rows if mid and zone==chosen.slot[1] and s.first(mid)==s.first(chosen.name) else []


def equip_host(s,offered):
    """The selection of a host precedes placement of the equip. The
    following two public events identify both independently."""
    p,at = s.him,s.cursor
    if (s.waiting!=("WaitInput",9,59,0,p) or s.e.waiting!=s.waiting
            or not getattr(s,"arrivals",None) or s.next>=len(s.asked)
            or not (link:=resolving_link(s.public,p)) or s.public.locked):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if not q.get("said") or at<0 or not at+3 <= end <= len(s.want):
        return None
    move,equip,close = s.want[at:at+3]
    _,_,old,new,mid = move
    packed = equip[2]
    host = packed&255,packed>>8,0
    owner,z,i = place(new)
    pile = s.pile(p,GRAVE)
    if (not mid or not pile or owner!=p or i or not 7<=z<=11
            or move!=["CardMove",0,p | GRAVE<<1 | (len(pile)-1)<<6 | 1<<14,p | z<<1 | 1<<14,mid]
            or equip!=["CardEquip",p | z<<8,packed,0,mid] or close!=["ChainEnd",*link]
            or host[0] not in (0,1) or not 0<=host[1]<7
            or s.public.said!=dict(text=1,mix=[[1,69],[INS_CARD,mid]])):
        return None
    packet = q["said"][0]
    facts = packet["facts"]
    base = facts.get("log_at")
    if (packet["frame"]["board"].get("my_player")!=s.me or facts.get("ask")!=q["ask"]
            or type(base) is not int or not 0<=base<=at or facts.get("log")!=s.want[base:end]
            or not (uid:=current(s,at)) or uid!=pile[-1] or s.card(uid)!=mid
            or [r for r in facts.get("pile_refs",()) if r[0]==at]!=[[at,s.arrivals.by_row[at][0]]]
            or s.public.chain[link[2]-1].get("targets")!=[dict(slot=place(old),uid=uid)]):
        return None
    if (s.uid(*place(old))!=uid or s.e("DuelGetCardNum",p,z)
            or not s.uid(*host) or not s.e("DuelGetCardFace",*host)&255):
        return False
    tail = s.want[at+3:end]
    if link[2]==1 and not after_resolution(tail,facts.get("chain")):
        return False
    # Only a continuous stay supports checking the endpoint. A later
    # equip action can transfer this same card to another monster.
    source = p,z,0
    if s.same_monster(tail,source[:2]):
        board = packet["frame"]["board"]
        last,linked = host,0
        transferred = None
        for n,row in enumerate(tail,1):
            if row[:2]==equip[:2]:
                if row[3:]!=[0,mid] or row[2]&255 not in (0,1) or not 0<=row[2]>>8<7:
                    return False
                last = row[2]&255,row[2]>>8,0
                linked = n
                transferred = None
            elif row[:2]==["CardMove",1<<16] and place(row[2])==last:
                # The selected monster can change controller as a result
                # of becoming equipped. The command is still addressed
                # to its old cell. The later attachment follows the card.
                dest = place(row[3])
                if (linked or last!=host or dest[1]>=7 or dest[2] or dest==host
                        or row[2]>>14 not in (1,3) or row[3]>>14!=row[2]>>14
                        or bool(s.e("DuelGetCardTurn",*host)&255)!=bool(row[2]>>15)
                        or not row[4] or s.card(s.uid(*host))!=row[4]
                        or s.e("DuelGetCardNum",*dest[:2]) or s.uid(*dest)
                        or not all(s.same_monster(tail[:n-1],slot[:2]) for slot in (host,dest))):
                    return False
                transferred,last,linked = (row[4],bool(row[3]>>15)),dest,n
        if transferred:
            name,turned = transferred
            if (not s.same_monster(tail[linked:],last[:2]) or not open_copy(board,last,name)
                    or not s.same_monster(tail[linked:],host[:2]) or board["counts"][host[0]][host[1]]
                    or any((c["player"],c["locate"])==host[:2] for c in board["cards"])):
                return False
            card, = [c for c in board["cards"] if (c["player"],c["locate"],c["index"])==last]
            if card.get("turned") is not turned or board["counts"][last[0]][last[1]]!=1+card.get("overlay",0):
                return False
        # The closing observation includes the final board and log,
        # but no separate equipment table. An explicitly empty table
        # is still a contradiction, even at the end of a duel.
        terminal = (packet["frame"].get("window")=="DuelEnd" and end==len(s.want)
                    and s.next+1==len(s.asked) and tail and tail[-1][0]=="DuelEnd"
                    and q["ask"]==tail[-1][:4])
        if "equips" in facts:
            attached = [b for a,b in facts["equips"] if a==list(source)]
            if attached!=[list(last)]:
                return False
        elif not terminal or not s.same_monster(tail[linked:],last[:2]):
            return False
        elif not s.same_monster(tail[:linked],last[:2]):
            # A later transfer can attach to a different instance now
            # occupying the same slot. Its public entrance is required.
            arrivals = [j for j,r in enumerate(tail[:linked])
                        if r[0]=="CardMove" and place(r[3])==last]
            if not arrivals:
                return False
            j = arrivals[-1]
            move = tail[j]
            cells = [c for c in board["cards"] if (c["player"],c["locate"])==last[:2]]
            if (not move[4] or not move[3]>>14&1 or not s.same_monster(tail[j+1:],last[:2])
                    or len(cells)!=1 or cells[0]["index"]!=0 or cells[0]["card_id"]!=move[4]
                    or cells[0]["face_up"] is not True
                    or board["counts"][last[0]][last[1]]!=1+cells[0].get("overlay",0)):
                return False
        for spot in {source,host,last}:
            if spot!=source and not s.same_monster(tail,spot[:2]):
                continue
            name = mid if spot==source else s.card(s.uid(*spot))
            cards = [c for c in board["cards"] if (c["player"],c["locate"])==spot[:2]]
            if (not name or len(cards)!=1 or cards[0]["index"]!=0 or cards[0]["face_up"] is not True
                    or cards[0]["card_id"]!=name
                    or board["counts"][spot[0]][spot[1]]!=1+cards[0].get("overlay",0)):
                return False
    return host if host in offered else False


def own_grave_visit(s,n,before,after,*,leaves=False):
    """A selection or activation promotes one numbered visit. Verify
    the complete permutation, including nonselected copies. A source
    banished as cost instead disappears from this ordered pile."""
    p = s.me
    pile = s.pile(p,GRAVE)
    uid = current(s,n)
    if (not uid or uid not in pile or uid&1!=p or not all(pile)
            or len(set(pile))!=len(pile) or s.e("DuelGetCardNum",p,GRAVE)!=len(pile)
            or s.arrivals.by_row[n][1:]!=(p,GRAVE,s.card(uid))):
        return None
    prior = pile.index(uid)
    if s.uid(p,GRAVE,prior)!=uid:
        return None
    final = [x for x in pile if x!=uid]
    if not leaves:
        final.append(uid)
    for view in (*before,after):
        order = final if view is after else pile
        if not visible_order(s,view,p,GRAVE,order):
            return None
    return Target(uid,s.card(uid),(p,GRAVE,prior),(p,GRAVE,len(pile)-1))


def grave_payment(s,n,source,before,after):
    """Only an explicit self-banish can move this source before ChainSet."""
    p = s.me
    k = s.e("DuelGetCardNum",p,OUT)
    old = 1<<14 | source.published[2]<<6 | GRAVE<<1 | p
    new = 1<<14 | k<<6 | OUT<<1 | p
    board = after["frame"]["board"]
    if (s.want[n]!=["CardMove",1<<24,old,new,source.name] or current(s,n)!=source.uid
            or s.arrivals.by_row[n]!=s.arrivals.by_row[n-1]
            or any(v["frame"]["board"]["counts"][p][OUT]!=k for v in before)
            or board["counts"][p][OUT]!=k+1 or not open_copy(board,(p,OUT,k),source.name)):
        return None
    entry = s.seat.stay_count+1
    pile = s.pile(p,OUT)
    if len(pile)!=k or not all(pile) or len(set(pile))!=k or source.uid in pile:
        return None
    closed = {i for i in range(k) if not s.e("DuelGetCardFace",p,OUT,i)&255}
    for view in (*before,after):
        shown = s.arrival_board(view,p,OUT,k+int(view is after),require_marks=False,closed=closed)
        if not shown:
            return None
        names,marks = shown
        for i,u in enumerate(pile):
            if (s.uid(p,OUT,i)!=u or names[i]!=s.card(u) and (i not in closed or names[i])):
                return None
            if i in marks:
                stay = s.seat.stays.get(u)
                if (not stay or stay[1:]!=(p,OUT,names[i]) or s.arrivals.movement.get(stay[0])!=marks[i]
                        or getattr(s.seat,"pile_entry",{}).get(u)!=marks[i]):
                    return None
    if (s.arrivals.entered.get(entry)!=n+1
            or s.arrivals.movement.get(entry)!=s.seat.pile_serial+1
            or shown[1].get(k,s.seat.pile_serial+1)!=s.seat.pile_serial+1):
        return None
    return p,OUT,k


def grave_lock(s,n,before,after):
    """A numbered public lock follows our list. Its published address
    is the new top, not the slot that was offered for selection."""
    view = before[-1]
    frame = view["frame"]
    options = frame["choices"]
    picked = own_grave_visit(s,n,before,after)
    if (not picked or s.want[n]!=["CardLockon",s.me,GRAVE | picked.published[2]<<8,0,0]
            or view["facts"].get("said")!=dict(text=94,mix=[])
            or frame.get("selection")!=dict(min=1,max=1,count=len(options),multi=False,picked=[])
            or not any(x.get("api")=="list" and x.get("args")==[j] and x.get("card_id")==picked.name
                       and x.get("candidate_slot")==list(picked.slot) for j,x in enumerate(options))):
        return None
    return picked


def grave_trigger(s,at,prior,packet,chain):
    """A trigger already on top can register before the list reopens.
    It cannot move another visit, pay a cost or select a target here."""
    row,close = s.want[at:at+2]
    p = s.me
    slot = place(row[1])
    mid,effect = row[4],row[3]>>16
    pile = s.pile(p,GRAVE)
    if (not mid or not effect or row[1]>>14!=1 or slot!=(p,GRAVE,len(pile)-1)
            or row!=["CardHappen",row[1],mid,effect<<16,mid]
            or close!=["ChainSet",257*p,GRAVE,len(chain)+1,mid]
            or not (uid:=current(s,at)) or not pile or uid!=pile[-1] or s.card(uid)!=mid
            or s.uid(*slot)!=uid or s.arrivals.by_row[at][1:]!=(p,GRAVE,mid)
            or not all(visible_order(s,v,p,GRAVE,pile) for v in (prior,packet))
            or not any(x.get("api")=="list" and x.get("card_id")==mid and x.get("candidate_slot")==list(slot)
                       and x.get("text_id")==((effect-1)<<16|mid) for x in prior["frame"]["choices"])):
        return None
    f,r = packet["facts"],packet["frame"]
    link = dict(player=p,zone=GRAVE,card=mid,effect=effect,state=0,number=len(chain)+1,now=list(slot),targets=[])
    if (f.get("log_at")!=at or f.get("log")!=[row,close] or f.get("ask")!=["RunList",p,39,0]
            or f.get("chain")!=[*chain,link] or f.get("pile_refs")!=[[at,s.arrivals.by_row[at][0]]]
            or f.get("resolving") is not None or f.get("locked")!=[] or f.get("activating") is not None
            or f.get("said")!=dict(text=403,mix=[]) or r.get("window")!="RunList" or r.get("subtype")!=39
            or r["board"].get("my_player")!=p or not any(x.get("api")=="pass" for x in r["choices"])):
        return None
    return link


def disabled_response(s,before,after,prior,end):
    """There may be no response prompt. A disabled last link already
    ended and the seat is choosing where to place the preceding target."""
    f,frame = after["facts"],after["frame"]
    chain = f["chain"]
    n = len(chain)
    if n!=prior+2 or f.get("resolving")!=n-1 or not s.return_zones(frame,f["ask"]):
        return False
    lower,top = chain[-2:]
    p,z,mid = top["player"],top["zone"],top["card"]
    if (p!=s.him or not 0<=z<7 or lower["player"]!=s.me or not 0<=lower["zone"]<7
            or [x.get("negated") for x in f.get("field",[]) if x.get("at")==[p,z]]!=[True]):
        return False
    zones = {r["args"][1] for r in frame["choices"]}
    for view in (*before,after):
        board = view["frame"]["board"]
        if (any(board["counts"][s.me][i] for i in zones)
                or any(x["player"]==s.me and x["locate"] in zones for x in board["cards"])):
            return False
    return s.want[end-5:end]==[
        ["ChainRun",257*p,z,n,mid],["CardDisable",0,0,n,mid],["ChainEnd",257*p,z,n,mid],
        ["ChainRun",257*s.me,lower["zone"],n-1,lower["card"]],
        ["ChainStep",257*s.me,lower["zone"],0,lower["card"]]]


def trigger_boundary(s,packet,base,at):
    """Spells and traps may finish moving to their owners' graveyards
    after the last link, before the engine builds its trigger menu."""
    end = at
    while at>base and s.want[at-1][:2]==["CardMove",12<<16]:
        at-=1
    if at<=base or s.want[at-1][0]!="ChainEnd" or s.want[at-1][3]!=1:
        return False
    if at==end:
        return True
    board = packet["frame"]["board"]
    seen = set()
    for n in reversed(range(at,end)):
        _,_,old,new,mid = s.want[n]
        p,z,i = place(old)
        q,zone,index = place(new)
        count = board["counts"][q][GRAVE]
        if (not mid or i or not 7<=z<HAND or old>>14!=1 or new>>14!=1 or zone!=GRAVE
                or (p,z) in seen or board["counts"][p][z] or s.e("DuelGetCardNum",p,z)
                or any((x["player"],x["locate"])==(p,z) for x in board["cards"])
                or index!=count-1-sum(place(r[3])[0]==q for r in s.want[n+1:end])
                or count!=s.e("DuelGetCardNum",q,GRAVE) or not open_copy(board,place(new),mid)
                or not (uid:=s.uids[n]) or uid&1!=q or uid!=s.uid(*place(new)) or s.card(uid)!=mid
                or not (stay:=s.seat.stays.get(uid)) or stay[1:]!=(q,GRAVE,mid)
                or s.arrivals.entered.get(stay[0])!=n+1
                or not (mark:=s.arrivals.movement.get(stay[0]))
                or getattr(s.seat,"pile_entry",{}).get(uid)!=mark
                or not visible_order(s,packet,q,GRAVE,s.pile(q,GRAVE))):
            return False
        seen.add((p,z))
    return True


def deck_payment(s,n,before,after):
    """The pick and confirmation describe one payment. Only the owner
    can see that Deck menu. Bind it to a public move and a shuffle,
    never to the submitter's private reply or the original Deck index."""
    p = s.me
    pile,deck = s.pile(p,GRAVE),s.pile(p,DECK)
    size = len(pile)
    mid = s.want[n][4]
    dest = 1<<14 | size<<6 | GRAVE<<1 | p
    if (not mid or s.want[n:n+2]!=[["CardMove",1<<24,p|DECK<<1,dest,mid],["DeckShuffle",p,0,0,0]]
            or not deck or len(deck)!=s.e("DuelGetCardNum",p,DECK) or size!=s.e("DuelGetCardNum",p,GRAVE)
            or not all(deck) or len(set(deck))!=len(deck) or set(deck).intersection(pile)
            or not any(s.card(u)==mid for u in deck)):
        return False
    pick,confirm = before[-2:]
    initial,final = pick["frame"],confirm["frame"]
    fc,fp = confirm["facts"],pick["facts"]
    if (initial.get("selection")!=dict(min=1,max=1,count=1,multi=True,picked=[])
            or final.get("selection")!=dict(min=1,max=1,count=1,multi=True,picked=[0])
            or len(initial["choices"])!=1 or len(final["choices"])!=1
            or fc.get("log_at")!=n or fc.get("log")!=[] or fc.get("resolving") is not None
            or fc.get("locked")!=[] or fc.get("chain")!=[] or fc.get("activating")!=fp["activating"]
            or fc.get("ask")!=fp["ask"] or fc.get("said")!=fp.get("said")
            or final.get("window")!="RunList" or final.get("subtype")!=7):
        return False
    option,done = initial["choices"][0],final["choices"][0]
    if (option.get("api")!="pick" or option.get("args")!=[0] or type(option["args"][0]) is not int
            or type(option.get("card_id")) is not int or option.get("card_id")!=mid
            or option.get("own_deck_candidate") is not True or option.get("candidate_slot") is not None
            or option.get("candidate_pile") not in (None,[p,DECK]) or option.get("origin") is not None
            or option.get("text_id") or done.get("api")!="multi" or done.get("args")!=[0]
            or type(done["args"][0]) is not int or done.get("card_id") or done.get("text_id")
            or done.get("own_deck_candidate") or any(done.get(k) is not None
                for k in ("candidate_slot","candidate_pile","origin"))):
        return False
    for prev in before:
        if (prev["frame"]["board"]["counts"][p][DECK]!=len(deck)
                or not visible_order(s,prev,p,GRAVE,pile)):
            return False
    board = after["frame"]["board"]
    added = s.seat.stay_count+1
    mark = s.seat.pile_serial+1
    shown = s.arrival_board(after,p,GRAVE,size+1,require_marks=False)
    if (board["counts"][p][DECK]!=len(deck)-1 or board["counts"][p][GRAVE]!=size+1
            or not shown or not open_copy(board,place(dest),mid)
            or s.arrivals.entered.get(added)!=n+1 or s.arrivals.movement.get(added)!=mark
            or shown[1].get(size,mark)!=mark):
        return False
    for i,u in enumerate(pile):
        if not open_copy(board,(p,GRAVE,i),s.card(u)):
            return False
        if i in shown[1]:
            stay = s.seat.stays.get(u)
            if (not stay or stay[1:]!=(p,GRAVE,shown[0][i])
                    or s.arrivals.movement.get(stay[0])!=shown[1][i]
                    or getattr(s.seat,"pile_entry",{}).get(u)!=shown[1][i]):
                return False
    return True


def pending_sources(s):
    """Replaying a simultaneous trigger group may start at our optional
    list. Its opponent links become evidence only once this same seat
    has actually received their declarations and the open chain.
    Never use the chosen row or infer a declaration from its result.
    """
    at,p = s.cursor,s.him
    if (not getattr(s,"pushed",None) or not at or s.next+1>=len(s.asked) or at>=len(s.want)
            or s.public.chain or s.public.resolving or s.public.activating or s.public.locked):
        return ()
    current_question = s.asked[s.next]
    if (current_question["end"]!=at or current_question.get("ask")!=["RunList",s.me,39,0]
            or not current_question.get("said")):
        return ()
    packet = current_question["said"][0]
    facts,frame = packet["facts"],packet["frame"]
    base = facts.get("log_at")
    if (type(base) is not int or not 0<=base<at or facts.get("log")!=s.want[base:at]
            or s.next and s.asked[s.next-1]["end"]!=base
            or facts.get("ask")!=current_question["ask"] or facts.get("chain")!=[]
            or facts.get("activating") is not None or facts.get("resolving") is not None or facts.get("locked")!=[]
            or facts.get("said")!=dict(text=403,mix=[]) or frame.get("window")!="RunList"
            or frame.get("subtype")!=39 or frame["board"].get("my_player")!=s.me
            or not any(row.get("api")=="pass" for row in frame["choices"])
            or not trigger_boundary(s,packet,base,at)):
        return ()
    choices = frame["choices"]
    before = [packet]
    j = s.next+1
    previous = []
    while s.asked[j].get("ask")==current_question["ask"]:
        step = s.asked[j]
        if (j+1>=len(s.asked) or at+2>len(s.want) or step["end"]!=at+2 or not step.get("said")
                or not (old:=grave_trigger(s,at,before[-1],step["said"][0],previous))):
            return ()
        previous.append(old)
        before.append(step["said"][0])
        choices = before[-1]["frame"]["choices"]
        at,j = at+2,j+1
    first = len(previous)+1
    start = at
    # A target prompt can split the declaration of our own link.
    target = s.asked[j]
    listed = target.get("ask")==["RunList",s.me,6,0]
    cost_list = target.get("ask")==["RunList",s.me,7,0]
    if listed or cost_list or target.get("ask",[])[:2]==["WaitInput",9]:
        if (not target.get("said") or target["end"]!=at+1 or j+1>=len(s.asked)):
            return ()
        part = target["said"][0]
        f = part["facts"]
        if (f.get("log_at")!=at or f.get("log")!=s.want[at:at+1]
                or f.get("ask")!=target["ask"] or f.get("chain")!=previous
                or f.get("resolving") is not None or f.get("locked")!=[]
                or (part["frame"].get("window"),part["frame"].get("subtype"))!=
                   (("RunList",target["ask"][2]) if listed or cost_list else ("WaitInput",9))
                or part["frame"]["board"].get("my_player")!=s.me):
            return ()
        before.append(part)
        if cost_list:
            if len(target["said"])!=2:
                return ()
            before.append(target["said"][1])
        start,j = at+1,j+1
    q = s.asked[j]
    end = q["end"]
    placing = listed and q.get("ask",[])[:2]==["WaitInput",7]
    if (not at<end<=len(s.want) or not q.get("said") or previous and not placing
            or not placing and q.get("ask")!=["RunDialog",4,1,3]):
        return ()
    after = q["said"][0]
    log,board = after["facts"],after["frame"]["board"]
    if (log.get("log_at")!=start or log.get("log")!=s.want[start:end] or log.get("ask")!=q["ask"]
            or board.get("my_player")!=s.me or after["frame"].get("window")!=q["ask"][0]
            or after["frame"].get("subtype")!=q["ask"][1] or not placing and log.get("resolving") is not None
            or log.get("activating") is not None or log.get("locked")!=[] or not log.get("chain")):
        return ()
    if placing:
        if end-start<5 or not disabled_response(s,before,after,len(previous),end):
            return ()
        end -= 5
    for key in ("turn","turn_player","phase"):
        if key not in board or any(board[key]!=prior["frame"]["board"].get(key) for prior in before):
            return ()
    history = [dict(player=x["player"],zone=x["zone"],card=x["card"],effect=x["effect"],turn=board["turn"])
               for x in log["chain"]]
    if log.get("happened",[])[-len(history):]!=history:
        return ()
    n,allow,refs,seen = at,[],[],set()
    paid = False
    for number,link in enumerate(log["chain"][first-1:],first):
        if n+2>end:
            return ()
        announce = s.want[n]
        owner,z,i = slot = place(announce[1])
        mid,effect = announce[4],announce[3]>>16
        if (not mid or not effect or announce[1]>>14!=1
                or announce!=["CardHappen",announce[1],mid,effect<<16,mid]
                or owner==s.me and number!=first or z not in (*range(HAND),GRAVE)):
            return ()
        payment = None
        if owner==s.me and z==GRAVE:
            leaves = s.want[n+1][0]=="CardMove"
            source = own_grave_visit(s,n,before,after,leaves=leaves)
            if (start!=at or not source or source.name!=mid or source.published!=slot
                    or leaves and not (payment:=grave_payment(s,n+1,source,before,after))):
                return ()
            prior_slot,uid = source.slot,source.uid
            refs.append([n,s.arrivals.by_row[n][0]])
            if leaves:
                refs.append([n+1,s.arrivals.by_row[n+1][0]])
        elif z==GRAVE:
            uid = current(s,n)
            pile = s.pile(owner,z)
            if (not uid or i!=len(pile)-1 or len(set(pile))!=len(pile)
                    or s.arrivals.by_row[n][1:]!=(owner,z,mid)):
                return ()
            prior_slot = owner,z,pile.index(uid)
            entry = s.arrivals.by_row[n][0]
            stamp = s.arrivals.movement.get(entry)
            for view in (*before,after):
                size = view["frame"]["board"]["counts"][owner][z]
                shown = s.arrival_board(view,owner,z,size,require_marks=False)
                pos = i if view is after else prior_slot[2]
                if not shown or shown[1].get(pos,stamp)!=stamp:
                    return ()
            refs.append([n,entry])
        else:
            prior_slot = slot
            uid = s.uid(*slot)
            if i or not uid or not s.e("DuelGetCardFace",*slot)&255:
                return ()
        if owner==s.me:
            if not any(r.get("api")=="list" and r.get("card_id")==mid
                       and r.get("text_id")==((effect-1)<<16|mid) and r.get("candidate_slot")==list(prior_slot) for r in choices):
                return ()
            if start!=at:
                f = target["said"][0]["facts"]
                if (not listed and not cost_list and target["ask"]!=["WaitInput",9,mid,0]
                        or f.get("activating")!=dict(player=owner,zone=z,card=mid,effect=effect,now=list(slot))):
                    return ()
        elif start!=at and number==first:
            return ()
        if (uid in seen or s.card(uid)!=mid or not open_copy(board,payment or slot,mid)
                or any(not open_copy(prev["frame"]["board"],prior_slot,mid)
                       or prev["frame"]["board"]["counts"][owner][z]!=s.e("DuelGetCardNum",owner,z)
                       for prev in before)):
            return ()
        seen.add(uid)
        if owner==p and n in s.pushed:
            allow.append(uid)
        n+=1
        locks = []
        if payment:
            paid = True
            n+=1
        elif cost_list and owner==s.me:
            if n+2>=end or not deck_payment(s,n,before,after):
                return ()
            paid = True
            n+=2
        elif listed and owner==s.me:
            picked = grave_lock(s,n,before,after)
            if not picked:
                return ()
            if placing and log.get("placing")!=dict(card=picked.name,at=list(picked.published),seen=True):
                return ()
            for old,record in zip(previous,log["chain"]):
                pos = old["now"].copy()
                if pos[2]>picked.slot[2]:
                    pos[2]-=1
                if record!=dict(old,now=pos):
                    return ()
            locks.append(list(picked.published))
            refs.append([n,s.arrivals.by_row[n][0]])
            n+=1
        elif n<end and s.want[n][0]=="CardLockon":
            lock = s.want[n]
            if (owner!=s.me or start==at or lock[1]!=p or not 0<=lock[2]<HAND or lock[3:]!=[0,0]
                    or not any(r["api"]=="target" and r["args"]==[p,lock[2],0,12]
                               for r in target["said"][0]["frame"]["choices"])):
                return ()
            locks.append([p,lock[2],0])
            n+=1
        if owner==s.me and start!=at and not cost_list and not locks:
            return ()
        if n<end and s.want[n][0]=="CardMove":
            _,cost,old,new,price = s.want[n]
            dest = place(new)[1]
            if (cost,dest) not in ((1<<24 | 10<<16,GRAVE),(1<<24,OUT)):
                return ()
            size = s.e("DuelGetCardNum",p,dest)
            hand = s.e("DuelGetCardNum",p,HAND)
            if (paid or owner!=p or not price or place(old)[:2]!=(p,HAND)
                    or old>>14 or place(old)[2]>=hand or board["counts"][p][HAND]!=hand-1
                    or new!=p | dest<<1 | size<<6 | 1<<14 or board["counts"][p][dest]!=size+1
                    or not open_copy(board,place(new),price)
                    or not confirmed_hand_cost(s,before,after,n,hand,dest,size,place(old)[2],price)):
                return ()
            paid = True
            n+=1
        state = number-first+1 if placing else 0
        if (n>=end or s.want[n]!=["ChainSet",257*owner,z,number,mid]
                or link!=dict(player=owner,zone=z,number=number,card=mid,effect=effect,state=state,
                              now=list(payment or slot),targets=locks)):
            return ()
        n+=1
    if n!=end or [r for r in log.get("pile_refs",()) if at<=r[0]<end]!=refs:
        return ()
    return tuple(allow)


def confirmed_hand_cost(s,before,after,n,hand,zone,size,index,price):
    p = s.him
    for packet in before:
        board = packet["frame"]["board"]
        counts = board["counts"][p]
        if (counts[HAND]!=hand or counts[zone]!=size
                or any(i==index and name and name!=price for i,name in packet["facts"].get("hand",()))
                or any(c["card_id"] and c["card_id"]!=price for c in board["cards"]
                       if (c["player"],c["locate"],c["index"])==(p,HAND,index))):
            return False
    closed = set()
    if zone==OUT:
        # The identities of backs are not part of this evidence.
        pile = s.pile(p,OUT)
        if len(pile)!=size or not all(pile) or len(set(pile))!=size:
            return False
        closed = {i for i in range(size) if not s.e("DuelGetCardFace",p,OUT,i)&255}
        backs = {pile[i] for i in closed}
        if not all(visible_order(s,v,p,OUT,pile,backs=backs) for v in before):
            return False
    shown = s.arrival_board(after,p,zone,size+1,require_marks=False,closed=closed)
    if not shown:
        return False
    if zone==OUT:
        for i,u in enumerate(pile):
            if i in closed:
                continue
            if shown[0][i]!=s.card(u):
                return False
            if i in shown[1]:
                stay = s.seat.stays.get(u)
                if (not stay or stay[1:]!=(p,OUT,shown[0][i])
                        or s.arrivals.movement.get(stay[0])!=shown[1][i]
                        or getattr(s.seat,"pile_entry",{}).get(u)!=shown[1][i]):
                    return False
    mark = shown[1].get(size)
    if mark is None and zone==GRAVE:
        return True
    entry = s.seat.stay_count+1
    return (mark in (None,s.seat.pile_serial+1) and s.arrivals.entered.get(entry)==n+1
            and s.arrivals.movement.get(entry)==s.seat.pile_serial+1)


def open_copy(board,slot,mid):
    p,z,i = slot
    return (0<=i<board["counts"][p][z] and [(x["card_id"],x["face_up"]) for x in board["cards"]
            if (x["player"],x["locate"],x["index"])==slot]==[(mid,True)])


def products(s,link):
    """Derive possible classes from public levels, types, ranks and
    printed references. Never treat a representative as a revealed name."""
    mid = link.source.name
    names = [t.name for t in link.group]
    if len(names)==1 and link.group[0].slot[1]==GRAVE:
        target, = names
        if mid in TUNERS and mid in PRINTED and target not in TUNERS and target in PRINTED:
            kind,_,race,lv = PRINTED[target]
            if (not race or not kind&1 or kind & (0x800000 | 0x4000000) or not lv&255
                    or PRINTED[mid][2]!=race or link.source.slot[1] not in (*range(7),GRAVE)):
                return ()
            level = (PRINTED[mid][3]&255 if link.source.slot[1]==GRAVE else s.e.basic(*link.source.slot)[9])
            if level<=0:
                return ()
            group = SERIES.get(mid,frozenset())
            total = level+(lv&255)
            return sorted((m for m in SYNCHROS if PRINTED[m][2]==race and PRINTED[m][3]&255==total),
                          key=lambda m:(not group.intersection(SERIES.get(m,())),m))
        groups = SERIES.get(mid,frozenset()).intersection(SERIES.get(target,()))
        if groups and link.source.slot[1]<7 and PRINTED.get(target,(0,))[0]&2:
            return sorted(m for m in XYZ_LISTED.get(target,()) if groups.intersection(SERIES.get(m,())))
    if (not 7 <= link.source.slot[1] <= 11 or len(names)<2 or not any(t.slot[1]<7 for t in link.group)
            or not all(m in XYZ_RANKS for m in names)):
        return ()
    groups = set(SERIES.get(mid,()))
    total = 0
    for t in link.group:
        groups.intersection_update(SERIES.get(t.name,()))
        rank = XYZ_RANKS[t.name] if t.slot[1]==GRAVE else s.e.basic(*t.slot)[10]
        if rank<=0:
            return ()
        total += rank
    return sorted({m for g in groups for m in XYZ_PRODUCTS.get((g,total),())})


def eligibility(s,available):
    proof = observed(s)
    if not proof or not (options := products(s,proof)):
        return {}
    slots = available(s,EXTRA,LARGE)
    if not slots:
        return {}
    existing = {s.first(s.card(u)) for u in s.pile(s.him,EXTRA)}
    return {} if any(s.first(m) in existing for m in options) else {slots[0]:options[0]}
