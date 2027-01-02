"""Track public displays and departures from a face-down Extra Deck."""
from __future__ import annotations

from collections import Counter
from . import engine, pending, piles, targets
from .base import EXTRA, EXTRA_MONSTERS, LARGE, Lost, OUT
from .ledger import place


def anonymous_cost(s, cards):
    """An unobserved Extra Deck position carries no identity. Bind
    one local representative only when every alternative is a fresh,
    indistinguishable slot. The banished instance remains distinct."""
    p,at = s.him,s.cursor
    if (len(cards)<2 or s.waiting!=("RunList",p,6,0,p) or s.e.waiting!=s.waiting
            or not at or s.next>=len(s.asked) or not at+2<=s.asked[s.next]["end"]<=len(s.want)
            or s.public.resolving or s.public.locked or not s.public.activating):
        return False
    action,move,link = s.want[at-1:at+2]
    known,way = s.book.card(at)
    source = s.public.activating
    z,uid,mid,number = (source.get(k) for k in ("zone","uid","card","effect"))
    size = s.e("DuelGetCardNum",p,OUT)
    if (source.get("player")!=p or not uid or not mid or not number or type(z) is not int or not 0<=z<7
            or action!=["CardHappen",p|z<<1|1<<14,mid,number<<16,mid]
            or s.uids[at-1]!=uid or s.uid(p,z,0)!=uid or s.card(uid)!=mid
            or not s.e("DuelGetCardFace",p,z,0)&255 or not 0<=size<255
            or move!=["CardMove",1<<24,p|EXTRA<<1,p|OUT<<1|size<<6,0]
            or link!=["ChainSet",257*p,z,len(s.public.chain)+1,mid]
            or s.whose(at) or known or s.book.must(way)):
        return False
    pile = s.pile(p,EXTRA)
    if any(len(x)!=6 or x[0]!=LARGE or x[2:]!=[EXTRA,0,cards[0][4],0] for x in cards):
        return False
    ids = {item[1] for item in cards}
    if (len(ids)!=len(cards) or uid in ids or not all(pile) or len(set(pile))!=len(pile)
            or len(pile)!=s.e("DuelGetCardNum",p,EXTRA) or not ids.issubset(pile)
            or not ids.isdisjoint(s.uids[:at]) or not ids.isdisjoint(s.public.shown[EXTRA][p])):
        return False
    return all(u&1==p and s.card(u)==LARGE and s.loose(u) and not s.way(u)
               and u not in s.seat.stays and u not in s.seat.visible and u not in s.seat.met and u not in s.told
               and (at,u) not in s.excluded and not s.e("DuelGetCardFace",p,EXTRA,pile.index(u))&255
               for u in ids)


def displays(s, at):
    """Match a complete Extra Deck display inside the current observation."""
    if at != s.cursor or not 0 <= at < len(s.want):
        return False
    start = s.asked[s.next-1]["end"] if s.next else 0
    end = s.asked[s.next]["end"] if s.next < len(s.asked) else len(s.want)
    if not start <= at < end <= len(s.want):
        return False
    if at <= start or not s.public.resolving:
        return False
    active = [r for r in s.public.chain if r["state"] == 1 or r["number"] == s.public.resolving]
    if len(active) != 1:
        return False
    link = active[0]
    if (link["state"] != 1 or link["number"] != s.public.resolving or not link["card"]
            or link["player"] not in (0,1)
            or s.want[at-1] != ["ChainStep",link["player"]*257,link["zone"],0,link["card"]]):
        return False
    e, player = s.e, s.want[at][1] & 1
    count, member = pending.reveal_count(e.work), None
    if not count:
        count = pending.member_count(e.work,player,link)
        member = player
    if not count and player==getattr(s,"me",None) and link["player"]==s.him:
        if old:=pending.single_reveal(e.work,player,link):
            return single_summon(s,at,end,link,old)
    if not count or at+count > end:
        return False
    group = []
    for view,a,b,c,card in s.want[at:at+count]:
        if view != "CardLockon" or a != player or b & 255 != EXTRA or c != 2:
            return False
        group.append((b>>8,card))
    if at+count < end:
        v,a,b,c,_ = s.want[at+count]
        if v == "CardLockon" and c == 2 and b & 255 == EXTRA and a & 1 == player:
            return False
    pile = s.pile(player, EXTRA)
    if len(set(pile)) != len(pile) or any(not u or u & 1 != player for u in pile):
        return False
    slots = {u:s.card(u) for i,u in enumerate(pile) if not e("DuelGetCardFace",player,EXTRA,i) & 255}
    if member is None and not pending.queued_reveal(e,player,count):
        return False
    return pending.displayed(e.work,group,slots,s.public.shown[EXTRA][player],
                             player=member,protected=s.seat.stays,link=link)


def single_summon(s,at,end,link,old):
    """A card from our Extra Deck was publicly shown and summoned
    to the opponent's field. The disclosure ordinal is not its slot."""
    p,e = s.me,s.e
    if (at<2 or at+5>end or s.next>=len(s.asked) or not s.asked[s.next].get("said")
            or pending.word(e.work,pending.LINKED)!=len(s.public.chain)
            or piles.resolving_link(s.public,s.him) is None
            or e.events or e.waiting or s.public.activating or s.public.locked):
        return False
    packet = s.asked[s.next]["said"][0]
    board,f = packet["frame"]["board"],packet["facts"]
    start = f.get("log_at")
    src = [257*s.him,link["zone"],link["number"],link["card"]]
    if (board.get("my_player")!=p or f.get("ask")!=s.asked[s.next]["ask"]
            or type(start) is not int or not 0<=start<=at-2 or f.get("log")!=s.want[start:end]
            or start!=(s.asked[s.next-1]["end"] if s.next else 0)
            or s.want[at-2]!=["ChainRun",*src] or s.uids[at-2]!=link["uid"]
            or not isinstance(f.get("chain"),list)
            or targets.snapshot(s.want[at+4:end],s.public.chain)!=targets.receipt(f["chain"])
            or [x["number"] for x in f["chain"] if x["state"]==1]!=
               ([f["resolving"]] if f.get("resolving") is not None else [])):
        return False
    mark,move,summon,success,close = s.want[at:at+5]
    mid,index = mark[4],mark[2]>>8
    pile = s.pile(p,EXTRA)
    owner,z,i = place(move[3])
    if (mid not in EXTRA_MONSTERS or mark!=["CardLockon",p,EXTRA | index<<8,2,mid]
            or not pile or len(pile)!=e("DuelGetCardNum",p,EXTRA) or len(set(pile))!=len(pile)
            or any(not u or u&1!=p for u in pile) or board["counts"][p][EXTRA]!=len(pile)-1
            or owner!=s.him or z>=7 or i or move[3]>>14 not in (1,3) or e("DuelGetCardNum",owner,z)
            or move!=["CardMove",3<<16,p | EXTRA<<1 | (len(pile)-1)<<6 | 1<<14,move[3],mid]
            or summon!=["RunSpSummon",move[3],0,0,mid] or not piles.revival_success(success,owner,mid)
            or close!=["ChainEnd",*src] or not s.same_monster(s.want[at+5:end],(owner,z))
            or any(r[0]=="CardMove" and (p,EXTRA) in (place(r[2])[:2],place(r[3])[:2])
                   for r in s.want[at+5:end])):
        return False
    if z>=5:
        other = 11-z
        if (e("DuelGetCardNum",p,other) or board["counts"][p][other]
                or any(x["player"]==p and x["locate"]==other for x in board["cards"])
                or not s.same_monster(s.want[at+5:end],(p,other))):
            return False
    cells = [x for x in board["cards"] if (x["player"],x["locate"])==(owner,z)]
    if (len(cells)!=1 or cells[0]["index"] or cells[0]["card_id"]!=mid or not cells[0]["face_up"]
            or cells[0].get("turned") is not bool(move[3]>>15)
            or board["counts"][owner][z]!=1+cells[0].get("overlay",0)):
        return False
    shown = s.public.shown[EXTRA][p]
    before = [(s.card(u),bool(e("DuelGetCardFace",p,EXTRA,j)&255)) for j,u in enumerate(pile)]
    after = sorted((x["index"],x["card_id"],x["face_up"]) for x in board["cards"]
                   if (x["player"],x["locate"])==(p,EXTRA))
    if (old not in pile or before[pile.index(old)][1] or not 0<=index<=len(shown)
            or not shown.keys()<=set(pile) or set(shown.values())!=set(range(len(shown)))
            or [x[0] for x in after]!=list(range(len(pile)-1))):
        return False
    copies = [u for j,u in enumerate(pile) if before[j]==(mid,False)
              and shown.get(u,len(shown))==index and before[:j]+before[j+1:]==[x[1:] for x in after]]
    if (not copies or old in copies or len(copies)>1 and any(
            u in s.seat.stays or u in s.uids[:at] for u in copies)):
        return False
    # Adjacent unmarked prints leave exactly the same visible pile.
    target = copies[0]
    with engine.aside(e):
        e.events = []
        if (not pending.replace_single(e.work,p,link,old,target) or e.step() or e.waiting
                or [(engine.VIEWS[k],a,b,c) for k,a,b,c,*_ in e.events]!=[("DeckReset",p,EXTRA,0)]
                or not pending.reset_revealed(e.work,p,target)
                or s.pile(p,EXTRA)!=[u for u in pile if u!=target]+[target]):
            return False
    return pending.replace_single(e.work,p,link,old,target)


def register(s, inspections, start, end):
    """Only a public multiset can be recorded. Order and UIDs are private."""
    updates = {}
    for at, owner, link, names in inspections:
        if (any(type(v) is not int for v in (at, owner, link)) or not start <= at <= end
                or owner != s.him or not 1 <= link <= 255 or not isinstance(names, list)
                or not 1 <= len(names) <= 255 or any(type(v) is not int or v <= 0 for v in names)
                or names != sorted(names)):
            raise ValueError("invalid public Extra Deck inspection")
        key, value = (len(s.asked), at, link), tuple(names)
        if key in updates and updates[key] != value or key in s.inspections and s.inspections[key] != value:
            raise ValueError("conflicting public Extra Deck inspection")
        updates[key] = value
    s.inspections.update(updates)


def verify(s, question):
    """The accepted path must have consumed each disclosure at its
    original callback. A restored seat carries its own receipt set."""
    for r in question["said"]:
        for at, owner, link, names in r["facts"].get("inspections", ()):
            key = (s.next, at, link)
            if (owner != s.him or key not in s.seat.verified_inspections
                    or s.inspections.get(key) != tuple(names)):
                raise Lost("the public Extra Deck inspection was not confirmed")


def inspected(s):
    """Bind already disclosed names before the next effect option is built.
    Do not change the order of the pile or any previously known name."""
    link = s.public.resolving
    key = (s.next, s.cursor, link)
    names = s.inspections.get(key)
    if not names:
        return
    active = [x for x in s.public.chain if x["number"] == link and x["state"] == 1]
    if (s.waiting[:3] != ("RunList", s.him, engine.FUSION_DISPLAY) or s.waiting[-1] != s.him
            or len(active) != 1 or active[0]["player"] != s.me or not active[0]["card"]):
        raise Lost("wrong link for the visible Extra Deck")
    data = s.e.list()
    pile = s.pile(s.him, EXTRA)
    items = data["items"]
    if (data["min"] or data["max"] or data["multi"] or not len(pile) == len(items) == len(names)
            or len(set(pile)) != len(pile) or {x[1] for x in items} != set(pile)
            or any(x[0] <= 0 or x[1] <= 0 or x[1] & 1 != s.him
                   or x[2] != EXTRA or x[4] & 0x803f != 0x8010 for x in items)):
        raise Lost("incomplete public Extra Deck inspection")
    remaining, unknown = Counter(names), []
    for i, uid in enumerate(pile):
        if (s.e("DuelGetCardFace", s.him, EXTRA, i) & 255 or uid in s.public.shown[EXTRA][s.him]
                or uid in s.shown or uid in s.held or s.real(uid)):
            mid = s.card(uid)
            if (remaining[mid] <= 0 or s.shown.get(uid, mid) != mid or s.real(uid) not in (0,mid)):
                raise Lost("visible Extra Deck contradicts an earlier disclosure")
            remaining[mid] -= 1
        else:
            if s.stay.get(uid, -1) >= s.cursor or (s.cursor, uid) in s.excluded:
                raise Lost("Extra Deck inspection conflicts with a reserved instance")
            unknown.append(uid)
    if any(mid not in EXTRA_MONSTERS for mid in remaining.elements()):
        raise Lost("invalid face-down Extra Deck member")
    # This is a multiset assignment to local anonymous objects only.
    # No row of the inspection identifies a physical deck position.
    for uid, mid in zip(unknown, remaining.elements()):
        s.name(uid, mid)
    for uid in pile:
        s.shown[uid] = s.card(uid)
    s.seat.verified_inspections.add(key)
    s.stats["public Extra Deck inspections"] += 1


def paired_exits(s, n):
    """One link banishes a hidden group and shows this seat the same
    number of its own Extra Deck cards. A partial log proves no group."""
    at = s.cursor
    stop = at + 2*n
    if (n < 1 or at < 2 or s.next >= len(s.asked) or not s.public.resolving
            or not stop < s.asked[s.next]["end"] <= len(s.want)):
        return None
    links = [r for r in s.public.chain if r["state"] == 1]
    if len(links) != 1 or sum(r["number"] == s.public.resolving for r in s.public.chain) != 1:
        return None
    source = links[0]
    player, zone, link, name = s.him*257, source["zone"], source["number"], source["card"]
    if (not name or source["player"] != s.him or link != s.public.resolving
            or s.want[at-2:at] != [["ChainRun", player, zone, link, name], ["ChainStep", player, zone, 0, name]]
            or s.want[stop] != ["ChainEnd", player, zone, link, name]):
        return None
    counts = {p: s.e("DuelGetCardNum", p, OUT) for p in (s.me, s.him)}
    size = s.e("DuelGetCardNum", s.me, EXTRA)
    if size < n or any(s.e("DuelGetCardFace",s.me,EXTRA,i) & 255 for i in range(size)):
        return None
    result = []
    for i in range(n):
        hidden = [0, s.him | EXTRA << 1, s.him | OUT << 1 | (counts[s.him]+i) << 6, 0]
        if s.want[at+i] != ["CardMove", *hidden]:
            return None
        own = s.want[at+n+i]
        b = s.me | EXTRA << 1 | (size-i-1) << 6
        c = s.me | OUT << 1 | (counts[s.me]+i) << 6 | 1 << 14
        if own[:4] != ["CardMove",0,b,c] or own[4] not in EXTRA_MONSTERS:
            return None
        result.append(own[4])
    return result


def paired_order(s, calls, pile, selected):
    """Resolve the committed selection once in the saved local engine.
    Read the permutation of this seat's own pile, never the server's."""
    e, moved, seen, n = s.e, [], set(), len(selected)
    if e.waiting != s.waiting or e.events:
        return None
    ending = s.want[s.cursor+2*n]
    source = next(r for r in s.public.chain if r["number"] == s.public.resolving)
    uid = source.get("uid")
    if not uid or s.card(uid) != ending[4]:
        return None
    with engine.aside(e):
        e.events = []
        e.respond(e.waiting, calls)
        while True:
            state = len(moved), engine.question_state(e)
            if state in seen:
                return None
            seen.add(state)
            over = e.step()
            for k, a, b, c, *_ in e.events:
                view = engine.VIEWS[k]
                if view == "ChainEnd":
                    if (len(moved) != 2*n or set(moved[:n]) != selected
                            or [a,b,c & 0xffff] != ending[1:4] or (c >> 16 & 0xffff) != uid):
                        return None
                    return [pile.index(u) for u in moved[n:]]
                if view == "CardMove":
                    i = len(moved)
                    if i >= n*2 or a >> 16 or a in moved or c != s.want[s.cursor+i][3]:
                        return None
                    if i < n:
                        if (b & ~(255 << 6)) != 2*EXTRA+s.him or a not in selected:
                            return None
                    elif a not in pile or b != s.want[s.cursor+i][2]:
                        return None
                    moved.append(a)
                elif view in engine.LOGGED:
                    return None
            if over or e.waiting:
                return None
            e.events = []


def paired_selection(s, calls):
    """Map each observed name to a distinct local copy before resolving
    the batch. No reroll, and no change to the opponent's selection."""
    if (not calls or calls[-1][0] != "DuelListSetIndex" or (s.public.said or {}).get("text") != 70
            or not (names := paired_exits(s, calls[-1][1]))):
        return
    data = s.e.list()
    n = len(names)
    indices = [args[1] for args in calls if args[0] == "DuelListSetCardExData"]
    if (not data["multi"] or not data["min"] <= n <= data["max"]
            or len(indices) != len(set(indices)) or len(indices) != n
            or not all(0 <= i < len(data["items"]) for i in indices)
            or calls != engine.submit(s.e,"RunList",s.waiting[2],dict(api="multi",args=indices))
            or any(z != EXTRA or not uid or uid & 1 != s.him for _,uid,z,*_ in data["items"])):
        return
    offered = s.pile(s.him,EXTRA)
    if len(data["items"]) != len(offered) or {r[1] for r in data["items"]} != set(offered):
        return
    cards = []
    for displayed,uid,zone,*_ in data["items"]:
        printed = s.card(uid)
        if displayed and displayed != printed and displayed != s.first(printed):
            return
        cards.append((printed,uid,zone))
    if indices != s.hidden_extra_group(cards,s.want[s.cursor:s.asked[s.next]["end"]],data["min"],data["max"]):
        return
    selected = {cards[i][1] for i in indices}
    if len(selected) != n or any((s.cursor+i,u) in s.excluded for i in range(n) for u in selected):
        return
    pile = s.pile(s.me, EXTRA)
    if (not all(pile) or len(set(pile)) != len(pile) or any(u & 1 != s.me for u in pile)
            or len(pile) != s.e("DuelGetCardNum",s.me,EXTRA)
            or s.public.shown[EXTRA][s.me]):
        return
    sources = paired_order(s, calls, pile, selected)
    if sources is None:
        return
    targets = [pile[i] if s.card(pile[i]) == name else None for i,name in zip(sources,names)]
    for i,name in enumerate(names):
        if targets[i] is None:
            possible = [u for u in pile if u not in targets and s.card(u) == name]
            if len(possible) != 1:
                return
            targets[i] = possible[0]
    for i,uid in zip(sources,targets):
        j = pile.index(uid)
        if i != j:
            s.exchange(s.me, EXTRA, i, j)
            pile[i], pile[j] = pile[j], pile[i]
    s.stats["own extra group bound to observed exits"] += 1


def disclosed(s, at):
    """The same link removes one group face-down from our Extra Deck
    and publicly removes a matching group from the other pile. All exits must be in
    this seat's current interval before any identity may be bound."""
    if not s.public.resolving or s.next >= len(s.asked):
        return None
    end = s.asked[s.next]["end"]
    if at >= end or end > len(s.want) or s.want[at][:3] != ["CardMove", 0, 2*EXTRA+s.him]:
        return None
    pile = s.pile(s.him, EXTRA)
    n = 1
    while at+n < end and s.want[at+n][:3] == ["CardMove",0,2*EXTRA+s.him]:
        n += 1
    if (len(pile) < 2 or n>len(pile) or at <= n or at+n >= end
            or not all(pile) or len(set(pile)) != len(pile)
            or s.public.shown[EXTRA][s.him] or any(u & 1 != s.him for u in pile)):
        return None
    start, stop = s.want[at-n-1], s.want[at+n]
    link = [x for x in s.public.chain if x["number"] == s.public.resolving]
    if (len(link) != 1 or link[0]["state"] != 1 or link[0]["player"] != s.me or not link[0]["card"]
            or stop[0] != "ChainEnd" or stop[1] & 1 != s.me
            or stop[2:] != [link[0]["zone"], s.public.resolving, link[0]["card"]]
            or start != ["ChainStep", stop[1], stop[2], 0, stop[4]]):
        return None
    paid = s.e("DuelGetCardNum", s.me, OUT) - n
    first = s.e("DuelGetCardNum", s.him, OUT)
    if paid < 0 or any(s.e("DuelGetCardFace", s.him, EXTRA, i) & 255 for i in range(len(pile))):
        return None
    available = s.e("DuelGetCardNum", s.me, EXTRA)
    for i, (v, reason, src, dest, mid) in enumerate(s.want[at-n:at]):
        if (v != "CardMove" or reason or place(src) != (s.me, EXTRA, available+n-1-i)
                or place(dest) != (s.me, OUT, paid+i) or src >> 14 & 1 or dest >> 14 & 1
                or not mid or s.up(s.me, paid+i) or s.card(s.uid(s.me, OUT, paid+i)) != mid):
            return None
    names = []
    for i, (v, reason, src, dest, mid) in enumerate(s.want[at:at+n]):
        if (v != "CardMove" or reason or src != 2*EXTRA+s.him
                or place(dest) != (s.him, OUT, first+i) or not dest >> 14 & 1 or mid not in EXTRA_MONSTERS):
            return None
        names.append(mid)
    return pile, names


def order(e, pile, owner, rows):
    """Read this private permutation once, with no additional inputs.
    Do not vary its random state or try candidate permutations."""
    moved, seen = [], set()
    if e.waiting or e.events:
        return None
    with engine.aside(e):
        e.events = []
        while len(moved) < len(rows):
            state = len(moved), engine.question_state(e)
            if state in seen:
                return None
            seen.add(state)
            if e.step() or e.waiting:
                return None
            for k, a, b, c, *_ in e.events:
                view = engine.VIEWS[k]
                if view == "CardMove":
                    if (len(moved) >= len(rows) or a >> 16 or place(b)[:2] != (owner, EXTRA)
                            or c != rows[len(moved)][3] or a not in pile or a in moved):
                        return None
                    moved.append(a)
                elif view in engine.LOGGED:
                    return None
            e.events = []
    return [pile.index(u) for u in moved]


def align(s, at):
    proof = disclosed(s, at)
    if proof is None:
        return
    pile, names = proof
    if len(names)<len(pile):
        # Keep the remaining anonymous slots and future reservations intact.
        # The simulator chooses positions; the disclosed names fix only the
        # departing objects. A missing or conflicting reservation is not proof.
        planned = getattr(s,"held_by_row",{})
        leaving = [planned.get(i) for i in range(at,at+len(names))]
        if (len(set(leaving))!=len(names) or any(u not in pile or u not in s.held
                or s.card(u)!=name for u,name in zip(leaving,names))
                or any(not s.free(u) or s.stay.get(u,-1)>=at or u in s.shown
                       or any((j,u) in s.excluded for j in range(at,at+len(names))) for u in pile)
                or any(u in leaving and not at<=j<at+len(names) for j,u in planned.items())):
            return
        source = order(s.e,pile,s.him,s.want[at:at+len(names)])
        if source is None:
            return
        for i,uid in zip(source,leaving):
            j = pile.index(uid)
            if i != j:
                s.exchange(s.him,EXTRA,i,j)
                pile[i],pile[j] = pile[j],pile[i]
        s.stats["extra exits bound to reserved instances"] += 1
        return
    source = order(s.e, pile, s.him, s.want[at:at+len(pile)])
    if source is None:
        return
    # Known returned copies retain their exact identifiers. Only
    # previously unbound cards can acquire names from these exits.
    targets = [None] * len(pile)
    anonymous = []
    reserved = {}
    for uid in pile:
        if s.free(uid):
            if (s.stay.get(uid, -1) >= at
                    or any((n, uid) in s.excluded for n in range(at, at+len(names)))):
                return
            if uid not in s.held:
                anonymous.append(uid)
                continue
        card = s.card(uid)
        if not card or s.real(uid) not in (0, card) or s.shown.get(uid, card) != card:
            return
        reserved.setdefault(card,[]).append(uid)
    for card,group in reserved.items():
        slots = [i for name, i in zip(names, source) if name == card]
        if len(group) != len(slots):
            return
        if len(group)>1:
            # Two public names may already have been reserved on
            # anonymous backs. These are separate objects. Only the
            # complete group of equally unbound copies is anonymous.
            if any(not s.free(u) or u not in s.held or u in s.shown or s.real(u) for u in group):
                return
            # Preserve existing placements, then pair the remainder in
            # local pile order without renaming or releasing a copy.
            same = {i for i in slots if pile[i] in group}
            for i in same:
                targets[i] = pile[i]
            slots = [i for i in slots if i not in same]
            group = [u for u in group if u not in targets]
        for i,u in zip(slots,group):
            targets[i] = u
    # Keep as many earlier tentative matches as possible before
    # allocating the remaining anonymous positions.
    for name, i in zip(names, source):
        if targets[i] is None and (same := next((u for u in anonymous if s.card(u) == name), None)):
            targets[i] = same
            anonymous.remove(same)
    for name, i in zip(names, source):
        if targets[i] is None:
            uid = targets[i] = anonymous.pop(0)
            s.name(uid, name)
    for i, uid in enumerate(targets):
        j = pile.index(uid)
        if i != j:
            s.exchange(s.him, EXTRA, i, j)
            pile[i], pile[j] = pile[j], pile[i]
    s.stats["whole extra pile bound to public exits"] += 1
