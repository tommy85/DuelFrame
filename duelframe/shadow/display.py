"""Prove an unordered confirmation from the accepted path of this seat.
The wire carries only a range of public log rows and its resolving link.
"""
from __future__ import annotations

from .engine import DECK, HAND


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


def selected(stack, cursor, groups):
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
        if len(points) != 1 or points[0].waiting != ("RunList",p,11,0,p):
            continue
        point, = points
        calls = point.ways[point.n-1]
        if (not calls or len(calls) != n+1 or tuple(calls[-1]) != ("DuelListSetIndex",n)
                or any(len(call) != 3 or call[0] != "DuelListSetCardExData" or call[2] != i
                       for i,call in enumerate(calls[:-1],1))
                or len({call[1] for call in calls[:-1]}) != n):
            continue
        # A blind selection has its own explicitly routed notification.
        if any(s.cursor == at+n and s.waiting and s.waiting[:3] == ("RunList",1-p,138) for s in stack):
            continue
        result.append([at,p,link,n])
    return result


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
    return [dict(name="SelectedDisplay",log_at=at,player=p,link=link,count=n)
            for at,p,link,n in result.get("selected_displays",())]
