"""A target declaration is a public transaction. Its slot after promotion
and the instance selected before promotion are different coordinates.

Use only the part of the observation already received by one seat. No
hidden deck identity or simulator result is evidence for this transaction.
"""
from dataclasses import dataclass

from .base import (EXTRA, GRAVE, HAND, LARGE, PRINTED, SERIES, SYNCHROS, TUNERS,
                   XYZ_LISTED, XYZ_PRODUCTS, XYZ_RANKS)
from .engine import INS_CARD
from .ledger import place
from .piles import current, resolving_link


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
    addresses = [list(v) for v in dict.fromkeys(t.published for t in targets)]
    return (link.get("effect")==effect and link.get("targets")==addresses
            and ((link.get("now") or [])[:2]==[s.him,GRAVE] if z==GRAVE else link.get("now")==list(source.slot)))


def promoted(s,start,at,source,targets):
    """Top addresses are post-selection coordinates. Every promotion
    already executed in this declaration must still be in order. A
    non-top reference has to match its actual slot in member()."""
    pile = s.pile(s.him,GRAVE)
    done = [t.uid for n,t in enumerate((source,*targets),start)
            if n<at and t.published[1:]==(GRAVE,len(pile)-1)]
    return not done or pile[-len(done):]==done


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
        for n,row in enumerate(tail,1):
            if row[:2]==equip[:2]:
                if row[3:]!=[0,mid] or row[2]&255 not in (0,1) or not 0<=row[2]>>8<7:
                    return False
                last = row[2]&255,row[2]>>8,0
                linked = n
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
