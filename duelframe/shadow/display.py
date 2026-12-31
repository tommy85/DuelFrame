"""Prove an unordered confirmation from the accepted path of this seat.
The wire carries only a range of public log rows and its resolving link.
"""
from __future__ import annotations

from collections import Counter

from ..cards import matches_listing
from ..md_prompts import CHOOSE_ONE
from .engine import DECK, GRAVE, HAND


def revealed_menu(s, request):
    """A visible single choice from an opponent's disclosed deck group.
    The menu and the reveal have opposite orders. Neither is a physical
    deck index. Inspect the question only, before reading any answer.
    """
    p = s.him
    if (request["ask"] != ["RunList",s.me,6,0] or len(request["said"]) != 1
            or not s.public.resolving):
        return None
    packet = request["said"][0]
    f,frame = packet["facts"],packet["frame"]
    choices = frame["choices"]
    n = len(choices)
    end = request["end"]
    first = end-n
    if (n < 2 or first < 2 or end > len(s.want) or f.get("said") != dict(text=CHOOSE_ONE,mix=[])
            or f.get("ask") != request["ask"] or f.get("resolving") != s.public.resolving
            or f.get("locked") != [] or f.get("activating") is not None
            or (frame["window"],frame["subtype"]) != ("RunList",6)
            or frame.get("selection") != dict(min=1,max=1,count=n,multi=False,picked=[])
            or frame["board"]["my_player"] != s.me or n > frame["board"]["counts"][p][DECK]):
        return None
    chain = f.get("chain",[])
    k = s.public.resolving
    if (not 1 <= k <= len(chain) or len(chain) != len(s.public.chain)
            or any(a.get(key) != b.get(key) for a,b in zip(chain,s.public.chain)
                   for key in ("number","player","zone","effect","card","state"))):
        return None
    link = chain[k-1]
    zone,mid = link["zone"],link["card"]
    offset = f.get("log_at")
    if (not mid or link["number"] != k or link["player"] != p or link["state"] != 1 or link.get("targets") != []
            or type(offset) is not int or not 0 <= offset <= first-2 or f.get("log") != s.want[offset:end]
            or s.want[first-2:first] != [["ChainRun",257*p,zone,k,mid],["ChainStep",257*p,zone,0,mid]]
            or not s.uids[first-2] or s.uids[first-2] != s.public.chain[k-1].get("uid")):
        return None
    shown = s.want[first:end]
    if (not public_group(shown,p) or len({r[4] for r in shown}) != n
            or len({a.get("card_id") for a in choices}) != n
            or any(a.get("api") != "list" or a.get("args") != [i] or a.get("text_id")
                   or a.get("own_deck_candidate") is not False
                   or any(a.get(key) is not None for key in ("candidate_slot","candidate_pile","origin"))
                   or r[2] != DECK | (n-i-1)<<8 or not matches_listing(r[4],a.get("card_id"))
                   for i,(a,r) in enumerate(zip(choices,reversed(shown))))):
        return None
    return shown


def selected_entry(s,calls):
    """This seat selected a disclosed card for the other hand. Prove the
    request, submitted row, revealed UID, then require its movement too."""
    if (s.waiting != ("RunList",s.me,6,0,s.me) or s.e.waiting != s.waiting or not s.next
            or s.public.said != dict(text=CHOOSE_ONE,mix=[]) or s.cursor >= len(s.want)):
        return None
    request = s.asked[s.next-1]
    if request["end"] != s.cursor or not (shown := revealed_menu(s,request)):
        return None
    packet = request["said"][0]
    i = packet.get("row")
    n,p = len(shown),s.him
    if (type(i) is not int or not 0 <= i < n
            or calls != [("DuelListSetCardExData",i,1),("DuelListSetIndex",i)]):
        return None
    counts = packet["frame"]["board"]["counts"][p]
    hand = len(s.pile(p,HAND))
    deck = s.pile(p,DECK)
    if (counts[HAND] != hand or not 0 <= hand < 255 or len(deck) != counts[DECK]
            or s.want[s.cursor] != ["CardMove",11<<16,p | DECK<<1,p | HAND<<1 | hand<<6,0]):
        return None
    ids = s.uids[s.cursor-n:s.cursor]
    menu = s.e.list()
    items = menu["items"]
    if (len(items) != n or (menu["multi"],menu["min"],menu["max"]) != (0,1,1)
            or len(set(ids)) != n or len(set(deck)) != len(deck) or not set(ids) <= set(deck)
            or s.public.shown[DECK][p] != {uid:k for k,uid in enumerate(ids)}
            or any(not u or u&1 != p or r[4] != s.card(u) or len(item) != 6
                   or item[1:3] != [u,DECK] or item[4]&0x803f != 0x8004
                   or not matches_listing(r[4],item[0])
                   for u,r,item in zip(ids,shown,reversed(items)))):
        return None
    return s.cursor,ids[-i-1],shown[-i-1][4]


def remaining_choice(s, shown, types):
    """Identify a blind removal from a mandatory menu of the survivors.

    The owner first chose one card from one class, then a group from a
    different class, without replacement. The next public menu to that
    owner can contain all of the second class or all but one. Neither a
    reply to that menu nor a subsequent move is part of this proof.
    """
    n = len(shown)
    p,start = s.me,s.cursor-n
    if (n<3 or start<2 or not n<=s.next<len(s.asked)
            or s.waiting!=("RunList",1-p,138,0,1-p) or s.e.waiting!=s.waiting
            or s.public.said!=dict(text=246,mix=[]) or not s.public.resolving
            or s.public.activating or s.public.locked):
        return None
    link = s.public.resolving
    active = [x for x in s.public.chain if x["number"]==link or x["state"]==1]
    if len(active)!=1:
        return None
    source, = active
    zone,mid = source["zone"],source["card"]
    if (not mid or not source.get("uid") or source["player"]!=p or source["number"]!=link
            or s.uids[start-2]!=source["uid"]
            or source["state"]!=1 or source.get("targets")!=[]
            or s.want[start-2:start]!=[["ChainRun",257*p,zone,link,mid],["ChainStep",257*p,zone,0,mid]]):
        return None
    revealed = s.want[start:s.cursor]
    ids = s.uids[start:s.cursor]
    if (len(revealed)!=n or len(ids)!=n or len(set(ids))!=n
            or any(not uid or uid&1!=p or shown.get(uid)!=i
                   or row!=["CardLockon",p,DECK|i<<8,2,s.card(uid)] or not row[4]
                   for i,(row,uid) in enumerate(zip(revealed,ids)))):
        return None
    deck = s.pile(p,DECK)
    if (len(deck)!=len(set(deck)) or not set(ids)<=set(deck)
            or len(deck)!=s.e("DuelGetCardNum",p,DECK)):
        return None
    prior = []
    witness = None
    class_id = None
    expected = None
    for i,question in enumerate(s.asked[s.next-n:s.next+1]):
        if (question["ask"]!=["RunList",p,6,0] or question["end"]!=(s.cursor if i==n else start)
                or len(question["said"])!=1):
            return None
        q = question["said"][0]
        f,v = q["facts"],q["frame"]
        b = v["board"]
        choices = v["choices"]
        if (not choices or f.get("ask")!=question["ask"] or v.get("window")!="RunList"
                or v.get("subtype")!=6 or b.get("my_player")!=p or b["counts"][p][DECK]!=len(deck)
                or b.get("turn")!=s.e("DuelGetTurnNum") or b.get("turn_player")!=s.e("DuelWhichTurnNow")
                or b.get("phase")!=s.e("DuelGetCurrentPhase")
                or f.get("resolving")!=link or f.get("activating") is not None or f.get("locked")!=[]
                or f.get("said")!=dict(text=293 if i==n else 59,mix=[])
                or v.get("selection")!=dict(min=1,max=1,count=len(choices),multi=False,picked=[])
                or any(a.get("api")!="list" or a.get("args")!=[k] or not a.get("card_id")
                       or a.get("candidate_slot") is not None or a.get("own_deck_candidate") is not True
                       or a.get("candidate_pile") not in (None,[p,DECK]) or a.get("text_id")
                       for k,a in enumerate(choices))):
            return None
        state = (f.get("chain"),b.get("turn"),b.get("turn_player"),b.get("phase"))
        if i==0:
            witness = state
            if (not state[0] or not 0<link<=len(state[0]) or f["log"][-2:]!=s.want[start-2:start]
                    or [r.get("number") for r in state[0] if r.get("state")==1]!=[link]
                    or f["log_at"]+len(f["log"])!=start or any(state[0][link-1].get(k)!=source.get(k)
                        for k in ("player","card","number","zone","effect","targets","state"))):
                return None
        elif (state!=witness or f["log_at"]!=start or f["log"]!=(revealed if i==n else [])):
            return None
        names = [a["card_id"] for a in choices]
        kinds = {types.get(code) for code in names}
        if len(kinds)!=1 or not kinds<={1,2,4}:
            return None
        kind = next(iter(kinds))
        if i==1:
            class_id = kind
            if types.get(prior[0])==kind:
                return None
        if i and kind!=class_id:
            return None
        offered = Counter(map(s.first,names))
        if i==n:
            group = Counter(map(s.first,prior[1:]))
            if offered-group:
                return None
            missing = group-offered
            if not missing:
                return prior[0]
            # The menu may use an original illustration for both
            # printings. A missing name cannot disambiguate them.
            matches = {c for c in prior[1:] if s.first(c) in missing}
            return next(iter(matches)) if sum(missing.values())==1 and len(matches)==1 else None
        if expected is not None and offered!=expected:
            return None
        # All earlier choices were already acknowledged by this seat.
        response = q.get("row")
        if (type(response) is not int or not 0<=response<len(names)
                or types.get(revealed[i][4])!=kind or s.first(names[response])!=s.first(revealed[i][4])):
            return None
        prior.append(revealed[i][4])
        if i:
            expected = offered-Counter([s.first(names[response])])


def transferred_name(previous, q, player, original):
    """An exact group chosen by this seat has been displayed. One
    anonymous card entered the other hand, and a mandatory choice from
    the entire remaining group follows. Use only this incoming prompt
    and earlier accepted picks. Never expose a hidden hand position."""
    f, frame = q["facts"],q["frame"]
    rows, viewer = f["log"],frame["board"]
    n,other = len(rows)-1,1-player
    if (n < 2 or f.get("ask") != ["RunList",player,6,0]
            or f.get("said") != dict(text=51,mix=[]) or f.get("locked") != []
            or f.get("activating") is not None or not f.get("resolving")
            or (frame.get("window"),frame.get("subtype")) != ("RunList",6)
            or viewer.get("my_player") != player
            or frame.get("selection") != dict(min=1,max=1,count=n-1,multi=False,picked=[])
            or len(frame["choices"]) != n-1 or not public_group(rows[:-1],player)
            or any(r[2]&255 != DECK for r in rows[:-1])
            or previous["end"] != f["log_at"] or previous["ask"] != ["RunList",player,9,0]
            or len(previous["said"]) != n+1):
        return None
    chosen = previous["said"]
    before = chosen[0]["frame"]["board"]
    hand = before["counts"][other][HAND]
    counts = [list(v) for v in before["counts"]]
    counts[player][DECK] -= 1
    counts[other][HAND] += 1
    if (counts != viewer["counts"] or not 0 <= hand < 255
            or any(i == hand for i,_ in f.get("hand",()))
            or any((c["player"],c["locate"],c["index"]) == (other,HAND,hand) and c.get("card_id")
                   for c in viewer.get("cards",()))
            or rows[-1] != ["CardMove",11<<16,player | DECK<<1,other | HAND<<1 | hand<<6,0]):
        return None
    resolving = f["resolving"]
    active = [x for x in f.get("chain",[]) if x["state"] == 1 or x["number"] == resolving]
    if len(active) != 1:
        return None
    source, = active
    mid,zone = source["card"],source["zone"]
    if (not mid or source["player"] != player or source["number"] != resolving or source["state"] != 1
            or source.get("targets") != [] or chosen[0]["facts"]["log"][-2:] != [
                ["ChainRun",257*player,zone,resolving,mid],["ChainStep",257*player,zone,0,mid]]):
        return None
    def plain(a):
        return (a.get("own_deck_candidate") is True and type(a.get("card_id")) is int
                and 0 < a["card_id"] <= 65535 and a.get("candidate_slot") is None
                and a.get("candidate_pile") in (None,[player,DECK]) and a.get("origin") is None
                and not a.get("text_id"))

    picked,names = [],[]
    first = chosen[0]["frame"]
    total = (first.get("selection") or {}).get("count")
    if (type(total) is not int or not n <= total <= before["counts"][player][DECK]
            or len(first["choices"]) != total):
        return None
    original_rows = [a.get("card_id") for a in first["choices"]]
    for i,packet in enumerate(chosen):
        g,v = packet["facts"],packet["frame"]
        b = v["board"]
        index = packet.get("row")
        if (type(index) is not int or not 0 <= index < len(v["choices"])
                or g["ask"] != previous["ask"] or g["log_at"]+len(g["log"]) != previous["end"]
                or i and g["log"] or g.get("said") != dict(text=59,mix=[]) or g.get("locked") != []
                or g.get("activating") is not None or g.get("resolving") != resolving
                or g.get("chain") != f["chain"] or b["counts"] != before["counts"]
                or any(b.get(k) != viewer.get(k) for k in ("turn","turn_player","phase","my_player"))
                or (v.get("window"),v.get("subtype")) != ("RunList",9)
                or v.get("selection") != dict(min=n,max=n,count=total,multi=True,picked=picked)):
            return None
        choice = v["choices"][index]
        if i == n:
            if (len(v["choices"]) != 1 or choice.get("api") != "multi" or choice.get("args") != picked
                    or choice.get("card_id") or choice.get("origin") is not None or choice.get("text_id")):
                return None
            break
        remaining = [j for j in range(total) if j not in picked]
        if len(v["choices"]) != len(remaining) or any(
                a.get("api") != "pick" or not plain(a) or a.get("args") != [j]
                or type(a["args"][0]) is not int or a["card_id"] != original_rows[j]
                for j,a in zip(remaining,v["choices"])):
            return None
        picked.append(remaining[index])
        names.append(choice["card_id"])
    if sorted(names) != sorted(r[4] for r in rows[:-1]) or len(set(map(original,names))) != n:
        return None
    left = set(names)
    for i,a in enumerate(frame["choices"]):
        name = a.get("card_id")
        if (a.get("api") != "list" or a.get("args") != [i] or type(a["args"][0]) is not int
                or not plain(a) or name not in left):
            return None
        left.remove(name)
    return left.pop()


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
        if row[0]!="CardLockon" or row[2]&255 not in (GRAVE,DECK):
            continue
        owner = row[1]
        run,step = history[at-2:at]
        if (owner not in (0,1) or run[0]!="ChainRun" or run[1]!=257*owner or not run[4]
                or not 0<run[3]<256 or tuple(step)!=("ChainStep",run[1],run[2],0,run[4])):
            continue
        j,grave,deck,top = at,0,0,None
        while j<len(history) and history[j][0]=="CardLockon":
            v,p,pos,kind,mid = history[j]
            if p!=owner:
                break
            if kind==1 and pos&255==GRAVE and not mid and top in (None,pos):
                top = pos
                grave += 1
            elif kind==2 and pos==DECK|(deck<<8) and type(mid) is int and 0<mid<=65535:
                deck += 1
            else:
                break
            j += 1
        if (grave and deck and grave<=1+(top>>8) and j-at<=255
                and (j==len(history) or history[j][0]!="CardLockon")):
            yield at,owner,run[3],j-at,grave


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
        if kind==11 and any(s.cursor == at+n and s.waiting and s.waiting[:3] == ("RunList",1-p,138) for s in stack):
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


def independent_blind(history,marker,events):
    """Only an independently witnessed contiguous deck display supersedes
    a mixed disclosure. An adjacent blind question is not evidence."""
    at,p,link,n,k = marker
    if n-k<2:
        return False
    slots = [j for j in range(at,at+n) if history[j][2]&255==DECK]
    if len(slots)!=n-k or slots!=list(range(slots[0],slots[0]+n-k)):
        return False
    return dict(name="BlindDisplay",player=p,link=link,log_at=slots[0],count=n-k) in events


def blind_markers(q):
    """Only public ranges from the current interval may cross into
    the follower. Reconstruct the viewer's marker from the blind menu.
    The owner needs no access to that menu or to the selected index."""
    from .engine import blind_observation
    frame,facts = q["frame"],q["facts"]
    me = frame["board"].get("my_player")
    if type(me) is not int or me not in (0,1):
        return []
    result = []
    if facts.get("ask")==["RunList",me,138,0]:
        result.extend(blind_observation(dict(frame=frame,facts=facts,events=[]))["events"])
    start,rows = facts.get("log_at"),facts.get("log",[])
    for raw in q.get("events",()):
        if not isinstance(raw,dict) or raw.get("name")!="BlindDisplay":
            continue
        at,p,link,n = (raw.get(k) for k in ("log_at","player","link","count"))
        if (not all(type(x) is int for x in (start,at,p,link,n)) or p!=me
                or not 0<=start<=at or not 1<=link<=255 or not 2<=n<=255
                or at+n>start+len(rows)
                or any(r[:4]!=["CardLockon",p,DECK|i<<8,2] or not r[4]
                       for i,r in enumerate(rows[at-start:at+n-start]))):
            continue
        result.append(dict(name="BlindDisplay",player=p,link=link,log_at=at,count=n))
    return result


def confirmed(s,groups,out,events=()):
    """Emit public arrival numbers, never a local engine handle or an
    unchosen option. Check the actual accepted selection and its rows."""
    ordinary = selected(s.stack,s.cursor,(g for g in groups if len(g)==4))
    if ordinary:
        out["selected_displays"] = ordinary
    for marker in groups:
        if (len(marker)!=5 or independent_blind(s.want,marker,events)
                or not selected(s.stack,s.cursor,[marker[:4]],kind=9)):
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
                or any(offer[i]!=(u,s.want[at+j][2]&255)
                       for j,(i,u) in enumerate(zip(picks,ids)))):
            continue
        entries = []
        for j in range(at,at+n):
            if s.want[j][2]&255!=GRAVE:
                continue
            stamp = s.arrivals.raised.get(j)
            if not stamp and not entries:
                stamp = deposited_top(s,j,p)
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
    bottom = result.get("deck_bottom")
    extra = [dict(name="PublicDeckBottom", log_at=at, player=p, link=link, count=n, size=size)
             for at,p,link,n,size in result.get("public_bottoms", ())]
    if bottom:
        at, p, link, n, size = bottom
        extra.append(dict(name="DeckBottom", log_at=at, player=p, link=link, count=n, size=size))
    return (extra + [dict(name="SelectedDisplay",log_at=at,player=p,link=link,count=n)
             for at,p,link,n in result.get("selected_displays",())]
            + [dict(name="SelectedDisplay",log_at=at,player=p,link=link,count=n,grave_entries=list(entries))
               for at,p,link,n,entries in result.get("mixed_displays",())])
