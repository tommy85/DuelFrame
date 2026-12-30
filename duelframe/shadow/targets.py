"""A target declaration is a public transaction. Its slot after promotion
and the instance selected before promotion are different coordinates.

Use only the part of the observation already received by one seat. No
hidden deck identity or simulator result is evidence for this transaction.
"""
from dataclasses import dataclass

from .base import (EXTRA, GRAVE, HAND, LARGE, PRINTED, SERIES, SYNCHROS, TUNERS,
                   XYZ_LISTED, XYZ_PRODUCTS, XYZ_RANKS)
from .ledger import place
from .piles import current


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


def registered(s,close,end,facts,source,targets,effect):
    """Mirror Public.event: resolving changes the state of a link.
    Only the end of link one clears the chain and releases its numbers."""
    _,owner,z,number,mid = s.want[close]
    links = [(c["player"],c["zone"],c["card"]) for c in s.public.chain]+[(owner&1,z,mid)]
    states = [0]*number
    chain = facts.get("chain",())
    level = number
    for n in range(close+1,end):
        view,p,zone,i,card = s.want[n]
        if view in ("PhaseChange","TurnChange"):
            return False
        if view not in ("ChainSet","ChainRun","ChainEnd"):
            continue
        if view=="ChainSet":
            if i!=len(links)+1 or states[-1]:
                return False
            links.append((p&1,zone,card))
            states.append(0)
            level = i
            continue
        if (i!=level or links[i-1]!=(p&1,zone,card)
                or states[i-1] != int(view=="ChainEnd")):
            return False
        states[i-1] += 1
        if view=="ChainEnd":
            if i==1:
                return not chain or any(r[0]=="ChainSet" and r[3]==1 for r in s.want[n+1:end])
            level -= 1
    if len(chain)!=len(links):
        return False
    for i,c in enumerate(chain):
        if (c.get("number")!=i+1 or c.get("state")!=states[i]
                or (c.get("player"),c.get("zone"),c.get("card"))!=links[i]):
            return False
    live = chain[number-1]
    addresses = [list(v) for v in dict.fromkeys(t.published for t in targets)]
    return (live.get("effect")==effect and live.get("targets")==addresses
            and ((live.get("now") or [])[:2]==[s.him,GRAVE] if z==GRAVE else live.get("now")==list(source.slot)))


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
