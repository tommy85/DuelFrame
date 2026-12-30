"""Prove an unordered confirmation from the accepted path of this seat.
The wire carries only a range of public log rows and its resolving link.
"""
from __future__ import annotations

from .engine import DECK, GRAVE, HAND


def public_group(rows, owner):
    """Only named deck or hand cards of one player. Main Deck ordinals
    identify copies within the disclosure, never the draw order."""
    if owner not in (0,1) or not 2 <= len(rows) <= 255:
        return False
    seen = set()
    for view,p,slot,kind,card in rows:
        if (view != "CardLockon" or p != owner or kind != 2 or slot & 255 not in (DECK,HAND)
                or any(type(x) is not int for x in (p,slot,kind,card))
                or slot in seen or not 0 <= slot >> 8 < 255 or not 0 < card <= 0xffff):
            return False
        seen.add(slot)
    return any(slot & 255 == DECK for slot in seen)


def candidates(history, first):
    """A group shown at the start of a public chain resolution.
    A previously published interval cannot be relabelled."""
    for at in range(max(2, first), len(history)):
        if history[at][0] != "CardLockon" or history[at][3] != 2:
            continue
        run, step = history[at-2:at]
        owner = history[at][1]
        if (run[0] != "ChainRun" or run[1] != 257*owner or not run[4] or not 0 < run[3] < 256
                or tuple(step) != ("ChainStep",run[1],run[2],0,run[4])):
            continue
        end = at+1
        while end < len(history) and history[end][0] == "CardLockon" and history[end][3] == 2:
            end += 1
        if public_group(history[at:end],owner):
            yield at,owner,run[3],end-at


def mixed_candidates(history, first):
    """A single group showing public grave cards and selected deck cards.
    The ordinary deck-only confirmation and an excavation are separate.
    """
    for at in range(max(first,2),len(history)):
        row = history[at]
        if row[0]!="CardLockon" or row[3]!=1 or row[2]&255!=GRAVE:
            continue
        owner = row[1]
        run,step = history[at-2:at]
        if (owner not in (0,1) or run[0]!="ChainRun" or run[1]!=257*owner or not run[4]
                or not 0<run[3]<256 or tuple(step)!=("ChainStep",run[1],run[2],0,run[4])):
            continue
        i = at
        while i<len(history) and tuple(history[i])==("CardLockon",owner,row[2],1,0):
            i += 1
        j = i
        while j<len(history) and history[j][0]=="CardLockon":
            v,p,pos,kind,mid = history[j]
            if (p!=owner or kind!=2 or pos!=DECK|((j-i)<<8)
                    or type(mid) is not int or not 0<mid<=65535):
                break
            j += 1
        if (at<i<j and i-at<=1+(row[2]>>8) and j-at<=255
                and (j==len(history) or history[j][0]!="CardLockon")):
            yield at,owner,run[3],j-at,i-at


def selected(stack, cursor, groups, *, kind=11):
    """Only an accepted multi-selection for disclosure at this exact
    offset can distinguish a chosen group from a real top reveal.
    No private menu, response indices or unpublished names are exported.
    """
    result = []
    for at,p,link,n in groups:
        if at+n > cursor:
            continue
        points = [s for s in stack if s.cursor == at and s.n and s.waiting
                  and s.waiting[0] == "RunList"]
        if len(points) != 1 or points[0].waiting != ("RunList",p,kind,0,p):
            continue
        point, = points
        if not 0 < point.n <= len(point.ways):
            continue
        calls = point.ways[point.n-1]
        if (not calls or len(calls) != n+1 or tuple(calls[-1]) != ("DuelListSetIndex",n)
                or any(len(call) != 3 or call[0] != "DuelListSetCardExData" or call[2] != i
                       or type(call[1]) is not int or call[1]<0
                       for i,call in enumerate(calls[:-1],1))
                or len({call[1] for call in calls[:-1]}) != n):
            continue
        # A blind selection has its own explicitly routed notification.
        if any(s.cursor == at+n and s.waiting and s.waiting[:3] == ("RunList",1-p,138) for s in stack):
            continue
        result.append([at,p,link,n])
    return result


def deposited_top(s, at, p):
    """The first highlighted card need not have been promoted. Only
    accept the most recent public deposit, still on top and without
    an intervening change to that pile. Never infer it by name alone.
    """
    slot = s.want[at][2]
    for i in range(at-1,-1,-1):
        v,a,b,c,mid = s.want[i]
        if v=="CardMove" and (p|GRAVE<<1) in (b&63,c&63):
            if c&63!=p|GRAVE<<1 or c>>14!=1 or (c>>6)&255!=slot>>8 or not mid:
                return None
            serial = next((k for k,j in s.arrivals.entered.items() if j==i+1),None)
            if serial:
                return serial,p,GRAVE,mid
            return None
        if (v=="CardLockon" and a&1==p and b&255==GRAVE
                or v in ("CardHappen","CardFlipTurn") and a&63==p|GRAVE<<1):
            return None


def confirmed(s,groups,out):
    """Emit public arrival numbers, never a local engine handle or an
    unchosen option. Check the actual accepted selection and its rows."""
    ordinary = selected(s.stack,s.cursor,(g for g in groups if len(g)==4))
    if ordinary:
        out["selected_displays"] = ordinary
    for marker in groups:
        if len(marker)!=5 or not selected(s.stack,s.cursor,[marker[:4]],kind=9):
            continue
        at,p,link,n,k = marker
        point = next(t for t in s.stack if t.cursor==at and t.n and t.waiting
                     and t.waiting[0]=="RunList")
        if not getattr(point,"disclosure",None):
            continue
        active,low,high,offer = point.disclosure
        ids = s.uids[at:at+n]
        picks = [c[1] for c in point.ways[point.n-1][:-1]]
        if (active!=link or not low<=n<=high or len(ids)!=n or not all(ids)
                or len(set(ids))!=n or any(u&1!=p for u in ids)
                or any(i>=len(offer)for i in picks)
                or any(offer[i]!=(u,GRAVE if j<k else DECK)
                       for j,(i,u) in enumerate(zip(picks,ids)))):
            continue
        entries = []
        for j in range(at,at+k):
            stamp = s.arrivals.raised.get(j)
            if not stamp and j==at:
                stamp = deposited_top(s,at,p)
            if not stamp or stamp[1:3]!=(p,GRAVE) or not stamp[3] or stamp[0] in entries:
                break
            entry = s.arrivals.entered.get(stamp[0],0)
            if (not 0<entry<=at or not s.uids[j] or s.uids[entry-1]!=s.uids[j]
                    or s.want[entry-1][0]!="CardMove" or s.want[entry-1][4]!=stamp[3]):
                break
            entries.append(stamp[0])
        if len(entries)==k:
            out.setdefault("mixed_displays",[]).append([at,p,link,n,entries])


def at_end(terminal):
    """A deck disclosure may occur after the last decision of this seat."""
    return any(row[0] == "CardLockon" and row[2] & 255 == DECK and row[3] == 2
               for row in terminal["log"])


def events(result):
    """Export only public offsets, player, link and count."""
    from .client import FAILURES
    if (not isinstance(result,dict) or any(key in result for key in FAILURES)
            or result.get("through_end") is False):
        return []
    return ([dict(name="SelectedDisplay",log_at=at,player=p,link=link,count=n)
             for at,p,link,n in result.get("selected_displays",())]
            + [dict(name="SelectedDisplay",log_at=at,player=p,link=link,count=n,grave_entries=list(entries))
               for at,p,link,n,entries in result.get("mixed_displays",())])
