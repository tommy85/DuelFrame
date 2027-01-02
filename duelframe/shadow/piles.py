"""Public arrival numbers for the lifetime of an exposed pile card."""

from collections import Counter
import pickle

from . import engine as d
from .base import CARD_TYPES, DECK, EXTRA, EXTRA_MONSTERS, GRAVE, HAND, LEVEL_CLASSES, MONSTER, OUT, PRINTED, RITUAL_MONSTERS, SERIES, SLOTS
from .ledger import place


def exposed(slot):
    zone = slot >> 1 & 31
    return zone == GRAVE or zone == OUT and slot >> 14 & 1


def back_entrance(row):
    """The only public description of a new banished back is its owner."""
    view, a, _, c, _ = row
    if view == "CardMove" or view == "CardFlipTurn" and c != 4:
        at = c if view == "CardMove" else a
        if place(at)[1] == OUT and not exposed(at):
            return at & 1


def references(start, count, pairs):
    refs, previous = {}, start-1
    if not isinstance(pairs, (list, tuple)):
        raise ValueError("invalid public pile references")
    for item in pairs:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("expected an event and an arrival")
        n, entry = item
        if (type(n) is not int or type(entry) is not int or entry <= 0
                or not previous < n < start+count):
            raise ValueError("inconsistent public pile reference")
        refs[n], previous = entry, n
    return refs


class Arrivals:
    def __init__(self):
        self.count = 0
        self.moves = 0
        self.movement = {}
        self.visible = {}
        self.entered = {}  # exposed serial -> one-based row of the public arrival
        self.faceup_extra = {}
        self.by_row = {}
        self.raised = {}  # observed grave promotions, not targeting events
        self.grave_size = [0, 0]
        self.backs, self.back_by_row = {}, {}

    def copy(self):
        """Recorded values are immutable. Stage the next interval
        without mutating the last successfully received history."""
        result = Arrivals()
        result.count, result.moves = self.count, self.moves
        result.movement, result.visible = self.movement.copy(), self.visible.copy()
        result.entered = self.entered.copy()
        result.faceup_extra = self.faceup_extra.copy()
        result.by_row = self.by_row.copy()
        result.raised = self.raised.copy()
        result.grave_size = self.grave_size.copy()
        result.backs, result.back_by_row = self.backs.copy(), self.back_by_row.copy()
        return result

    def __deepcopy__(self, memo):
        return self.copy()

    def origin(self, at):
        """Use the public log position for both open stays and anonymous backs."""
        if at in self.back_by_row:
            row, player = self.back_by_row[at]
            return row, player, OUT
        proof = self.raised.get(at) or self.by_row.get(at)
        if proof:
            number, player, zone, _ = proof
            if zone in (GRAVE, OUT):
                return self.entered[number], player, zone

    def read(self, start, rows, pairs, back_pairs=(), *, grave_marks=()):
        """Validate absolute offsets against this interval and its history.
        Older recordings contain no references. Count their arrivals too."""
        refs = references(start,len(rows),pairs)
        backs = references(start,len(rows),back_pairs)
        reveals = references(start,len(rows),grave_marks)
        if reveals.keys() & (refs.keys() | backs.keys()):
            raise ValueError("conflicting grave promotion")
        if refs.keys() & backs.keys():
            raise ValueError("both an open and a concealed origin")
        incoming, concealed = {}, {}
        for n, row in enumerate(rows, start):
            view, a, b, c, name = row
            if n in reveals:
                stamp = reveals[n]
                known = self.visible.get(stamp)
                if (view != "CardLockon" or any(type(v) is not int for v in row[1:])
                        or a not in (0,1) or b & 255 != GRAVE or c != 1 or name
                        or not known or known[:2] != (a,GRAVE)
                        or b < 0 or b >> 8 != self.grave_size[a]-1):
                    raise ValueError("invalid grave promotion")
                self.raised[n] = stamp, *known
            if view == "CardMove":
                # Size follows moves, even if the print is temporarily
                # unavailable or a legacy exit lacks an arrival number.
                if place(b)[1] == GRAVE:
                    self.grave_size[b & 1] -= 1
                if place(c)[1] == GRAVE:
                    self.grave_size[c & 1] += 1
            # An address survives a promotion, not an exit or reveal.
            # A temporary display is not a change of position.
            if view == "CardFlipTurn" and c == 4 and place(a)[1] == OUT:
                if n in refs or n in backs:
                    raise ValueError("a temporary display cannot change a banished stay")
                continue
            leaving = (view == "CardMove" and place(b)[1] == OUT and not exposed(b)
                       or view == "CardFlipTurn" and place(a)[1] == OUT and exposed(a))
            if n in backs:
                stamp = backs[n]
                if leaving:
                    p = (b if view == "CardMove" else a) & 1
                elif view == "CardLockon" and b & 255 == OUT and c == 0 and not name:
                    p = a & 1
                else:
                    raise ValueError("not a banished back action")
                if stamp > n or self.backs.get(stamp) != p:
                    raise ValueError("invalid banished back origin")
                self.back_by_row[n] = stamp, p
                if leaving:
                    del self.backs[stamp]
            elif leaving:
                # An older source may omit the reference. No later
                # assertion can then prove which of its backs survived.
                p = (b if view == "CardMove" else a) & 1
                self.backs = {i:q for i,q in self.backs.items() if q != p}
            if (owner := back_entrance(row)) is not None:
                self.backs[n+1] = owner
            if n in refs:
                entry = refs[n]
                if view == "CardLockon" and c == 0:
                    zone = a & 1, b & 255
                elif (view == "CardLockon" and c == 2 and a in (0,1) and b & 255 == EXTRA
                      and 0 <= b >> 8 < 255 and name > 0 and all(type(v) is int for v in row[1:])):
                    zone = a, EXTRA
                elif view == "CardFlipTurn" and place(a)[1] == OUT and not exposed(a):
                    zone = place(a)[:2]
                elif (view in ("CardHappen", "CardMove") and name
                      and (exposed(slot := a if view == "CardHappen" else b)
                           or place(slot)[1] == EXTRA and slot >> 14 & 1)):
                    zone = place(slot)[:2]
                else:
                    raise ValueError("not a public pile action")
                active = self.faceup_extra if zone[1] == EXTRA else self.visible
                origin = active.get(entry)
                if not origin or origin[:2] != zone or name and origin[2] != name:
                    raise ValueError("invalid public pile origin")
                if view == "CardFlipTurn":
                    concealed[n] = origin[2]
                self.by_row[n] = (entry, *zone, 0 if view == "CardFlipTurn" else origin[2])
                if view in ("CardMove", "CardFlipTurn"):
                    del active[entry]
            elif view == "CardMove" and place(b)[1] == EXTRA and b >> 14 & 1:
                self.faceup_extra = {i:v for i,v in self.faceup_extra.items()
                                     if v[0] != b & 1 or name and v[2] != name}
            elif view == "CardMove" and exposed(b) or view == "CardFlipTurn" and place(a)[1] == OUT and not exposed(a):
                # With legacy data we can no longer certify the duration
                # of an indistinguishable stay across an unlabelled exit.
                zone = place(b if view == "CardMove" else a)[:2]
                self.visible = {i: v for i, v in self.visible.items()
                                if v[:2] != zone or name and v[2] != name}
            if view == "CardMove" and exposed(c) or view == "CardFlipTurn" and place(a)[1] == OUT and exposed(a):
                self.count += 1
                self.entered[self.count] = n + 1
                if view == "CardMove":
                    self.moves += 1
                    self.movement[self.count] = self.moves
                    incoming[n] = self.moves
                else:
                    # The movement counter used by pile_names never
                    # counts a flip. Give those stays a disjoint local
                    # key while leaving both serials on the wire intact.
                    incoming[n] = -self.count
                if name:
                    self.visible[self.count] = (*place(c if view == "CardMove" else a)[:2], name)
            if view == "CardMove" and place(c)[1] == EXTRA and c >> 14 & 1 and name:
                self.faceup_extra[n+1] = (c & 1, EXTRA, name)
        return incoming, concealed


def current(shadow, n):
    """Resolve a public number against the shadow's own visible stays."""
    history = getattr(shadow, "arrivals", None)
    # A highlight identifies the promoted stay for the ledger only.
    # It does not imply a selectable target, activation or departure.
    proof = history and history.by_row.get(n)
    if not proof or not proof[-1]:
        return None
    entry, p, z, name = proof
    possible = [u for i, u in enumerate(shadow.pile(p, z)) if shadow.seat.stays.get(u) == proof
                and (z == GRAVE or z == OUT and shadow.up(p, i)
                     or z == EXTRA and shadow.e("DuelGetCardFace",p,EXTRA,i) & 255)
                and shadow.card(u) == name]
    if len(possible) == 1:
        return possible[0]


def pending_grave_summon(s,packet,question,move):
    """A response to the summon attempt precedes success or negation.
    Do not infer the result or consume the next seat observation."""
    facts,frame = packet["facts"],packet["frame"]
    board = frame["board"]
    p,z,i = place(move[3])
    if (question["ask"]!=["RunDialog",4,1,3] or frame.get("window")!="RunDialog" or frame.get("subtype")!=4
            or (facts.get("asking") or {}).get("text")!=1 or facts.get("chain")!=[] or facts.get("locked")!=[]
            or facts.get("resolving") is not None or facts.get("activating") is not None
            or i or p!=s.him or board["counts"][p][z]!=1):
        return False
    cells = [c for c in board["cards"] if (c["player"],c["locate"])==(p,z)]
    return (len(cells)==1 and cells[0]["index"]==0 and cells[0]["card_id"]==move[4]
            and cells[0]["face_up"] is True)


def paid_grave_action(s,at,question):
    """A public grave summon paid by releasing a field card. Match
    the original stay, even if a new grave card has since arrived."""
    p = s.him
    if (not at or not at<question["end"]<=len(s.want) or s.want[at-1][:2]!=["CardMove",8<<16]
            or s.want[at][:2]!=["CardMove",3<<16] or place(s.want[at][2])[:2]!=(p,GRAVE)):
        return None
    move = s.want[at]
    src,dst,mid = place(move[2]),place(move[3]),move[4]
    receipt = getattr(getattr(s,"arrivals",None),"by_row",{}).get(at)
    if not receipt:
        return None
    if (not mid or move[2]>>14!=1 or dst[0]!=p or dst[1]>=7 or dst[2] or move[3]>>14 not in (1,3)
            or at+2>question["end"] or not question.get("said")
            or s.want[at+1]!=["RunSpSummon",move[3],0,0,mid]):
        return False
    packet = question["said"][0]
    facts = packet["facts"]
    start = facts.get("log_at")
    if (type(start) is not int or not 0<=start<at or facts.get("log")!=s.want[start:question["end"]]
            or facts.get("ask")!=question["ask"] or packet["frame"]["board"].get("my_player")!=s.me
            or receipt[1:]!=(p,GRAVE,mid)
            or [x for x in facts.get("pile_refs",()) if x[0]==at]!=[[at,receipt[0]]]):
        return False
    if question["end"]==at+2:
        if not pending_grave_summon(s,packet,question,move):
            return False
    elif s.want[at+2]!=["CutinSuccess",p,0,5,mid]:
        return False
    origin = s.arrivals.entered.get(receipt[0])
    if (not origin or not 0<origin<at or origin>len(s.uids)
            or not (uid:=s.uids[origin-1]) or uid&1!=p):
        return False
    return src,dst,uid


def revival_success(row,p,name):
    """An effect's Special Summon has a separate kind and modifiers.
    The preceding move and RunSpSummon establish origin and destination.
    Preserve the full flags for engine comparison at the callback."""
    return (row[:3] == ["CutinSuccess",p,0] and row[4] == name
            and type(row[3]) is int and 0 <= row[3] <= 0xffff and row[3] & 15 == 4)


def revival_members(s, cards, rows):
    """One multi-pick can produce a move, a summon and a success
    notification per member. Resolve all public arrivals against the
    original pile and replay each removal in the shrinking pile. None
    indicates an unrelated or unnumbered group. An empty result rejects
    a contradiction so a same-name heuristic cannot override a receipt."""
    history = getattr(s,"arrivals",None)
    if (not history or not 0 <= s.next < len(s.asked) or len(rows) < 7 or len(rows)%3 != 1
            or s.cursor+len(rows) > s.asked[s.next]["end"]
            or rows != s.want[s.cursor:s.cursor+len(rows)]):
        return None
    p,z,_ = place(rows[0][2])
    link = resolving_link(s.public,p)
    if (p != s.him or z not in (GRAVE,OUT) or not link or rows[-1] != ["ChainEnd",*link]
            or s.cursor < 2 or s.want[s.cursor-2:s.cursor] != [
                ["ChainRun",*link],["ChainStep",257*p,link[1],0,link[3]]]):
        return None
    if not any(s.cursor+i in history.by_row for i in range(0,len(rows)-1,3)):
        return None
    pile = s.pile(p,z)
    if len(pile) != s.e("DuelGetCardNum",p,z) or not all(pile) or len(set(pile)) != len(pile):
        return []
    remaining, picked, zones = list(pile), [], set()
    for n in range(0,len(rows)-1,3):
        move,summon,success = rows[n:n+3]
        _,_,src,dst,name = move
        spot = place(dst)
        i = place(src)[2]
        if (not name or move[:2] != ["CardMove",3<<16] or place(src)[:2] != (p,z)
                or src>>14 != 1 or i >= len(remaining) or spot[0] != p or spot[1] >= 5
                or spot[2] or spot in zones or dst>>14 not in (1,3)
                or s.e("DuelGetCardNum",*spot[:2]) or s.uid(*spot)
                or summon != ["RunSpSummon",dst,0,0,name]
                or not revival_success(success,p,name)
                or not (u := current(s,s.cursor+n)) or u & 1 != p or u not in remaining
                or history.by_row[s.cursor+n][1:] != (p,z,name)
                or remaining[i] != u or s.uid(p,z,pile.index(u)) != u):
            return []
        choices = [k for k,(mid,uid,zone) in enumerate(cards) if uid == u and zone == z
                   and mid and s.first(mid) == s.first(name)]
        if len(choices) != 1 or sum(x[1] == u for x in cards) != 1:
            return []
        picked.append(choices[0])
        zones.add(spot)
        remaining.pop(i)
    return picked


def moving_instances(shadow):
    """Resolve the current batch of departures before interpreting menu slots.

    A movement index is the index *after* promotions and earlier exits.
    A public arrival identifies the original object in the pre-selection
    pile. Only use moves already reported to this seat before its prompt.
    """
    history = getattr(shadow, "arrivals", None)
    if not history or shadow.next >= len(shadow.asked):
        return {}
    start, stop = shadow.cursor, shadow.asked[shadow.next]["end"]
    result = {}
    grave_sizes = {}
    for at in range(start, stop):
        view, _, src, dst, name = shadow.want[at]
        if view != "CardMove":
            break
        player, zone, slot = place(src)
        owner, target, index = place(dst)
        if (player,zone) == (owner,target):
            continue
        # A tribute can enter the grave before a previously selected
        # material leaves it. Only the reported top index changes. The
        # menu and the numbered stay still refer to the initial pile.
        if zone == GRAVE:
            if player not in grave_sizes:
                grave_sizes[player] = len(shadow.pile(player,GRAVE))
            size = grave_sizes[player]
            grave_sizes[player] = size-1 if slot < size else -1
        if target == GRAVE:
            if owner not in grave_sizes:
                grave_sizes[owner] = len(shadow.pile(owner,GRAVE))
            grave_sizes[owner] = index+1 if index == grave_sizes[owner] and name and dst>>14 == 1 else -1
        proof = history.by_row.get(at)
        if not proof or not name or not exposed(src):
            continue
        if proof[1:] != (player, zone, name):
            continue
        uid = current(shadow, at)
        pile = shadow.pile(player, zone)
        if (uid and uid & 1 == player and slot < (size if zone == GRAVE else len(pile))
                and len(pile) == len(set(pile)) and all(pile)
                and len(pile) == shadow.e("DuelGetCardNum", player, zone)
                and shadow.uid(player, zone, pile.index(uid)) == uid):
            result[at-start] = uid
    return result


def menu_instance(options, candidates, name, uid, p, zone, pile):
    """A menu option must refer to one physical slot, never a pile header."""
    hits = [i for i in candidates if tuple(options[i][:3]) == (name, uid, zone)]
    if len(hits) != 1 or sum(row[1] == uid for row in options) != 1:
        return None
    chosen = options[hits[0]]
    if len(chosen) > 3 and chosen[3] != (p, zone, pile.index(uid)):
        return None
    return hits[0]


def extra_receipt(s, n):
    history = getattr(s,"arrivals",None)
    receipt = history and history.by_row.get(n)
    return receipt if receipt and receipt[2] == EXTRA else None


def before_returns(s, n, p, index):
    """A summon command uses the index before its materials enter the
    face-down Extra Deck. Each such return shifts every face-up slot.
    Materials detached from a departing host enter the grave instead."""
    start, stop = s.cursor, s.asked[s.next]["end"]
    if (not 0 <= start < n or n+3 > stop or p != s.him
            or s.want[n][:2] != ["CardMove",3<<16]):
        return None
    _,_,_,dest,mid = s.want[n]
    owner,z,i = place(dest)
    if (owner != p or z >= 7 or i or not dest >> 14 & 1 or not mid
            or s.want[n+1:n+3] != [["RunSpSummon",dest,0,0,mid],["CutinSuccess",p,0,5,mid]]):
        return None
    grave, extra = s.pile(p,GRAVE),s.pile(p,EXTRA)
    if (not all(grave) or len(set(grave)) != len(grave) or set(extra).intersection(grave)
            or s.e("DuelGetCardNum",p,GRAVE) != len(grave)
            or s.e("DuelGetCardNum",p,EXTRA) != len(extra)):
        return None
    top, at, marked = len(grave)-1, start, []
    while at < n and s.want[at][0] == "CardLockon":
        _,player,slot,kind,code = s.want[at]
        if (player != p or kind != 1 or code or not (0 <= slot < 7 or slot == top<<8 | GRAVE)):
            return None
        marked.append(slot)
        at += 1
    shift, seen, detached = 0,set(),{}
    hosts, destroyed = set(), set()
    other_grave = None
    for k in range(at,n):
        view,how,old,new,name = s.want[k]
        side,zone,where = place(old)
        if (view != "CardMove" or not old >> 14 & 1 or not name):
            return None
        # An Equip Card destroyed when its host is paid goes to its
        # owner's graveyard. Its current controller can be either player.
        # Only the actual materials shift the open Extra Deck.
        if how == 6 << 16:
            owner = new & 1
            if (not 7 <= zone <= 11 or where or old>>14!=1 or s.e("DuelGetCardNum",side,zone) != 1
                    or not s.e("DuelGetCardFace",side,zone,0) & 255 or not (uid := s.uid(side,zone,0))
                    or uid in seen or uid in grave or uid in extra or uid & 1 != owner
                    or s.public.equips.get(uid) not in hosts or s.card(uid) != name):
                return None
            if owner == p:
                top += 1
                index_here = top
            else:
                if other_grave is None:
                    other_grave = s.e("DuelGetCardNum",owner,GRAVE)
                index_here = other_grave
                other_grave += 1
            if new != (owner | GRAVE<<1 | index_here<<6 | 1<<14):
                return None
            seen.add(uid)
            destroyed.add(uid)
            continue
        if how or side!=p:
            return None
        if zone < 7 and where:
            if (zone not in detached or where != 1 or new != (p | GRAVE<<1 | (top+1)<<6 | 1<<14)):
                return None
            detached[zone] += 1
            if (detached[zone] >= s.e("DuelGetCardNum",p,zone)
                    or not s.e("DuelGetCardFace",p,zone,detached[zone]) & 255):
                return None
            uid = s.uid(p,zone,detached[zone])
            top += 1
        else:
            if new != p | EXTRA<<1 or name not in EXTRA_MONSTERS:
                return None
            if zone == GRAVE and where == top:
                uid = current(s,k)
                label = (len(grave)-1)<<8 | GRAVE
                if not uid or uid not in grave or s.arrivals.by_row[k][1:] != (p,GRAVE,name):
                    return None
                top -= 1
            elif zone < 7 and not where and zone not in detached:
                if not s.e("DuelGetCardNum",p,zone) or not s.e("DuelGetCardFace",p,zone,0) & 255:
                    return None
                uid,label = s.uid(p,zone,0),zone
                detached[zone] = 0
                hosts.add(uid)
            else:
                return None
            if label not in marked:
                return None
            marked.remove(label)
            shift += 1
        if (not uid or uid & 1 != p or uid in seen or uid in extra or s.card(uid) != name
                or zone != GRAVE and uid in grave):
            return None
        seen.add(uid)
    if (hosts and getattr(s,"public",None)
            and {u for u,v in getattr(s.public,"equips",{}).items() if v in hosts} != destroyed):
        return None
    if (not marked and shift > 0 and index >= shift
            and (z in detached or not s.e("DuelGetCardNum",p,z))
            and all(s.e("DuelGetCardNum",p,zone) == count+1 for zone,count in detached.items())):
        return index-shift


def extra_source(s, n):
    """Only an already observed entrance can override a displayed
    Extra Deck index. Never use a temporary inspection as proof."""
    receipt = extra_receipt(s,n)
    if not receipt or not s.cursor <= n < len(s.want):
        return None
    if s.next >= len(s.asked) or n >= s.asked[s.next]["end"]:
        return None
    view,a,b,c,mid = s.want[n]
    if view == "CardLockon" and not c:
        p,z,index = a & 1,b & 255,b >> 8
        if mid and mid != receipt[-1]:
            return None
    elif view in ("CardMove","CardHappen"):
        src = a if view == "CardHappen" else b
        p,z,index = place(src)
        if not src >> 14 & 1 or not mid or mid != receipt[-1]:
            return None
    else:
        return None
    if z != EXTRA or p != receipt[1] or not 0 < receipt[0] <= n:
        return None
    if (n > s.cursor and view == "CardMove" and a == 3<<16
            and any(row[0] == "CardMove" and place(row[3])[:2] == (p,EXTRA)
                    for row in s.want[s.cursor:n])):
        index = before_returns(s,n,p,index)
        if index is None:
            return None
    pile = s.pile(p,EXTRA)
    if (not 0 <= index < len(pile) or not all(pile) or len(set(pile)) != len(pile)
            or not s.e("DuelGetCardFace",p,EXTRA,index) & 255):
        return None
    uid = current(s,n)
    if uid and (index == len(pile)-1 or pile[index] == uid):
        return uid


def pending_summon(s, moves):
    """A response to the summon itself precedes any success callback.
    Its public board already contains the attempted group, even if the
    summon will subsequently be negated."""
    q,p = s.asked[s.next],s.him
    if (not q.get("said") or q.get("ask") != ["RunDialog",4,1,3]
            or not moves or q["end"] != moves[-1]+2
            or s.next and s.asked[s.next-1]["end"] > moves[0]):
        return False
    packet = q["said"][0]
    facts,frame = packet["facts"],packet["frame"]
    board = frame["board"]
    if (facts.get("ask") != q["ask"] or (facts.get("asking") or {}).get("text") != 1
            or facts["asking"].get("mix") != [[1,174],[2,0],[1,269]]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or board.get("my_player") != s.me or board.get("turn_player") != p or p != s.e("DuelWhichTurnNow")
            or board.get("turn") != s.e("DuelGetTurnNum") or board.get("phase") not in (2,4)
            or board["phase"] != s.e("DuelGetCurrentPhase")
            or facts.get("chain") != [] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None):
        return False
    for z in (HAND,EXTRA):
        count = sum(place(s.want[k][2])[:2] == (p,z) for k in moves)
        if board["counts"][p][z] != s.e("DuelGetCardNum",p,z)-count:
            return False
    for k in moves:
        _,_,_,new,mid = s.want[k]
        _,zone,_ = place(new)
        if (zone >= 7 or board["counts"][p][zone] != 1
                or [(c["index"],c["card_id"],c["face_up"] is True) for c in board["cards"]
                    if (c["player"],c["locate"]) == (p,zone)] != [(0,mid,True)]):
            return False
    return True


def pendulum_selection(s,items,low,high):
    """Match only the simultaneous summon closed by its success rows.
    Indices in both piles shrink as the earlier monsters leave. A new
    summon after the success rows belongs to a different choice."""
    p,start = s.him,s.cursor
    if (not items or not getattr(s,"asked",None) or s.next >= len(s.asked)
            or s.public.chain or s.public.activating or s.public.resolving):
        return None
    end = s.asked[s.next]["end"]
    if not 0 <= start < end <= len(s.want):
        return None
    if (s.e.waiting != s.waiting or s.waiting[:2] != ("RunList",p)
            or s.waiting[2] not in (106,107,108) or s.waiting[3:] != (0,p)):
        return False
    n = start
    while n+1 < end and s.want[n][:2] == ["CardMove",3<<16] and s.want[n+1][0] == "RunSpSummon":
        n += 2
    count = (n-start)//2
    moves = range(start,n,2)
    # A numbered exit can be the last row received so far. It cannot
    # take its missing summon receipt from the following interval.
    recorded = (any(extra_receipt(s,k) for k in moves)
                or n < end and s.want[n][:2] == ["CardMove",3<<16] and extra_receipt(s,n))
    pending = n == end and recorded and pending_summon(s,moves)
    if not pending and (not count or n+count > end or s.want[n][0] != "CutinSuccess" or not s.want[n][3] & 0x40):
        return False if recorded else None
    if any(place(s.want[k][2])[1] not in (HAND,EXTRA) for k in moves):
        return False if recorded else None
    # Early recordings did not publish face-up Extra Deck stay numbers.
    # Leave those to the legacy slot reader unless some are supplied.
    if not recorded and any(place(s.want[k][2])[1] == EXTRA for k in moves):
        return None
    zones = {x[2] for x in items}
    if not zones <= {HAND,EXTRA}:
        return False
    order = {z:list(s.pile(p,z)) for z in (HAND,EXTRA)}
    all_uids = order[HAND]+order[EXTRA]
    offered = {x[1]:i for i,x in enumerate(items)}
    if (not all(all_uids) or len(set(all_uids)) != len(all_uids) or len(offered) != len(items)
            or any(not mid or uid & 1 != p or uid not in order[z] or mid != s.card(uid)
                   for mid,uid,z,*_ in items)):
        return False
    positions = {u:i for source in order.values() for i,u in enumerate(source)}
    taken,targets = [],set()
    for j,k in enumerate(moves):
        _,_,old,new,mid = s.want[k]
        owner,z,i = place(old)
        player,slot,sub = place(new)
        if (not mid or owner != p or i >= len(order[z]) or player != p or slot >= 7 or sub or slot in targets
                or s.e("DuelGetCardNum",p,slot)
                or new>>14 not in (1,3) or s.want[k+1] != ["RunSpSummon",new,0,0,mid]):
            return False
        if not pending:
            success = s.want[n+j]
            if success[:3] != ["CutinSuccess",p,0] or not success[3]&0x40 or success[4] != mid:
                return False
        uid = order[z].pop(i)
        if uid & 1 != p or s.card(uid) != mid:
            return False
        if z == EXTRA:
            if (old>>14 != 1 or not s.e("DuelGetCardFace",p,z,positions[uid]) & 255
                    or not (receipt := extra_receipt(s,k)) or not 0 < receipt[0] <= k
                    or current(s,k) != uid):
                return False
        elif (old>>14 not in (0,1) or extra_receipt(s,k) or s.whose(k) != uid
              or old>>14 and (s.real(uid)!=mid
                              or not s.e("DuelGetHandCardOpen",p,positions[uid]) & 255
                              or not s.e("DuelGetCardFace",p,HAND,positions[uid]) & 255)):
            return False
        targets.add(slot)
        if z in zones:
            if uid not in offered:
                return False
            taken.append(offered[uid])
    if pending:
        # Only the remaining cards explicitly exposed to this seat can
        # supply names. A hidden hand or Extra Deck offers no evidence.
        facts = s.asked[s.next]["said"][0]["facts"]
        for z,shown in ((HAND,facts.get("hand",())),
                        (EXTRA,[(i,mid) for owner,i,mid in facts.get("extra",()) if owner==p])):
            seen = set()
            for i,mid in shown:
                if (type(i) is not int or i in seen or not 0 <= i < len(order[z])
                        or not mid or s.card(order[z][i]) != mid):
                    return False
                seen.add(i)
    return taken if low <= len(taken) <= high else False


def extra_trigger(s,n,items):
    """A confirmed simultaneous trigger needs the same object and
    effect. Other effects of the same card can be in the list too."""
    uid = extra_source(s,n)
    if not uid:
        return None
    view,_,label,number,mid = s.want[n]
    if view != "CardHappen" or not label or not number >> 16:
        return None
    hits = [i for i,x in enumerate(items) if x[1] == uid and x[2] == EXTRA
            and x[0] == mid and x[3] & 0xffff == label and (x[3] >> 16)+1 == number >> 16]
    if len(hits) == 1 and all(x[2] == EXTRA and x[0] == mid for x in items if x[1] == uid):
        return hits[0]


def back_index(shadow, cards, n):
    """A promoted back is selectable by its entrance alone. Never
    consult a hidden name, even if the local simulator has assigned one."""
    proof = getattr(shadow.arrivals, "back_by_row", {}).get(n)
    if not proof or not 0 <= n < len(shadow.want):
        return None
    _, p = proof
    view,a,b,c,mid = shadow.want[n]
    if view == "CardLockon" and a & 1 == p and b & 255 == OUT and c == mid == 0:
        index = b >> 8
    elif view == "CardMove" and place(b)[:2] == (p,OUT) and not exposed(b):
        index = place(b)[2]
    else:
        return None
    pile = shadow.pile(p,OUT)
    if not 0 <= index < len(pile) or not all(pile) or len(set(pile)) != len(pile):
        return None
    choices = [u for i,u in enumerate(pile)
               if shadow.seat.backs.get(u) == proof and not shadow.up(p,i)]
    if len(choices) == 1:
        if index != len(pile)-1 and pile[index] != choices[0]:
            return None
        matches = [i for i,x in enumerate(cards) if x[1] == choices[0]]
        if len(matches) == 1 and cards[matches[0]][2] == OUT:
            return matches[0]


def observed_grave_top(s, pile, deposit):
    """A previous seat prompt can confirm the current top even after
    intervening departures since its deposit. Only the two resolving
    chain rows may separate that prompt and this first highlight."""
    p = s.him
    top = s.seat.stays.get(pile[-1])
    if (not top or deposit and deposit != top
            or not (mark := s.arrivals.movement.get(top[0]))
            or s.seat.pile_entry.get(pile[-1]) != mark):
        return None
    if not s.next:
        return deposit
    previous = s.asked[s.next-1]
    if previous["end"] != s.cursor-2:
        return deposit
    if not previous.get("said"):
        return None
    packet = previous["said"][-1]
    shown = s.arrival_board(packet,p,GRAVE,len(pile),require_marks=False)
    if not shown or not visible_order(s,packet,p,GRAVE,pile):
        return None
    return top if deposit or shown[1].get(len(pile)-1) == mark else None


def empty_monster_slot(s, dst):
    p,z,depth = dst
    if p != s.him or not 0 <= z < 5 or depth or s.e("DuelGetCardNum",p,z) or s.uid(*dst):
        return False
    if not s.next or s.asked[s.next-1]["end"] != s.cursor-2:
        return True
    board = s.asked[s.next-1]["said"][-1]["frame"]["board"]
    return board["counts"][p][z] == 0 and not any(
        (x["player"],x["locate"]) == (p,z) for x in board["cards"])


def verified_reveal_order(s, pile, order, after, stop):
    """A missing first promotion is never proof on its own. Verify the
    original pile, including the numbered stay at the first disclosed
    position. Later public deposits can only append to that order."""
    p = s.him
    q = s.asked[s.next]
    if not q.get("said") or not order:
        return False
    packet = q["said"][0]
    board = packet["frame"]["board"]
    if (board.get("my_player")!=s.me or not board.get("counts")
            or any(x.get("face_up") is not True for x in board["cards"]
                   if (x["player"],x["locate"])==(p,GRAVE))):
        return False
    expected = [u for u in pile if u not in order]+order
    names = [s.card(u) for u in expected]
    appended = {}
    left = False
    for at,(v,a,b,c,mid) in enumerate(s.want[after:stop],after):
        if v=="CardMove":
            if place(b)[:2]==(p,GRAVE):
                # The original top was revealed first and then summoned.
                # Its named departure and the ordered surviving stays
                # must independently corroborate the missing promotion.
                ref = s.arrivals.by_row.get(at)
                i = len(pile)-len(order)
                dst = place(c)
                if (at != after or len(order) < 2 or not ref or ref != s.seat.stays.get(order[0])
                        or ref[1:] != (p,GRAVE,mid) or s.card(order[0]) != mid
                        or b != p | GRAVE<<1 | i<<6 | 1<<14 or a != 3<<16
                        or not empty_monster_slot(s,dst) or c>>14 not in (1,3)
                        or at+2 >= stop or s.want[at+1] != ["RunSpSummon",c,0,0,mid]
                        or not revival_success(s.want[at+2],p,mid)
                        or not s.same_monster(s.want[at+3:stop],dst[:2])
                        or board["counts"][p][dst[1]] != 1
                        or [(x["index"],x["card_id"],x["face_up"]) for x in board["cards"]
                            if (x["player"],x["locate"]) == dst[:2]] != [(0,mid,True)]):
                    return False
                del expected[i],names[i]
                left = True
            if place(c)[:2]==(p,GRAVE):
                if place(c)[2]!=len(names) or not mid or c>>14!=1:
                    return False
                appended[len(names)] = at+1
                names.append(mid)
        elif (v=="CardLockon" and a&1==p and b&255==GRAVE
              or v in ("CardFlipTurn","CardHappen") and place(a)[:2]==(p,GRAVE)):
            return False
    if board["counts"][p][GRAVE]!=len(names):
        return False
    # End packets carry promotion and exit receipts, but no pile_names.
    # The preceding prompt must have numbered every selected copy. The
    # top's exact departure was checked above, and _revealed_stays has
    # matched each other promotion to its own numbered stay.
    if (left and not appended and stop == len(s.want) and s.want[-1][0] == "DuelEnd"
            and q.get("ask") == s.want[-1][:4] and "pile_names" not in packet["facts"]):
        if not s.next or s.asked[s.next-1]["end"] != s.cursor-2:
            return False
        before = s.asked[s.next-1]["said"][-1]
        numbered = s.arrival_board(before,p,GRAVE,len(pile))
        return bool(numbered and all(i in numbered[1] for i,u in enumerate(pile) if u in order)
                    and visible_order(s,packet,p,GRAVE,expected))
    shown = s.arrival_board(packet,p,GRAVE,len(names))
    if not shown:
        return False
    visible,marks = shown
    if (len(pile)-len(order) not in marks or visible!=dict(enumerate(names))):
        return False
    if left and any(i not in marks for i in range(len(pile)-len(order),len(expected))):
        return False
    if appended:
        old = {s.seat.pile_entry.get(u) for u in pile}
        movements = {at:s.arrivals.movement.get(serial) for serial,at in s.arrivals.entered.items()}
        if any(i in marks and (marks[i] in old or marks[i]!=movements.get(at))
               for i,at in appended.items()):
            return False
    for i,u in enumerate(expected):
        if i not in marks:
            continue
        stay = s.seat.stays.get(u)
        if (not stay or stay[1:]!=(p,GRAVE,names[i])
                or s.arrivals.movement.get(stay[0])!=marks[i] or s.seat.pile_entry.get(u)!=marks[i]):
            return False
    return True


def _revealed_stays(s, *, together=False):
    """Read a complete reveal group at the start of the current resolution.
    A hand lock names its visible slot. A grave lock identifies the stay
    moved to the top, independently of its old position and printing.
    """
    p = s.him
    if (not (history := getattr(s,"arrivals",None)) or not getattr(history,"raised",{})
            or not together and s.cursor not in history.raised and s.cursor+1 not in history.raised
            or not s.public.resolving or (s.public.said or {}).get("text") != 754
            or s.next >= len(s.asked)):
        return None
    at, stop = s.cursor, s.asked[s.next]["end"]
    if not 2 <= at < stop <= len(s.want):
        return None
    active = [x for x in s.public.chain if x["state"] == 1 or x["number"] == s.public.resolving]
    if len(active) != 1:
        return None
    source, = active
    link, zone, name = s.public.resolving, source["zone"], source["card"]
    if (source["state"] != 1 or source["number"] != link or source["player"] != p or not name
            or s.want[at-2:at] != [["ChainRun",257*p,zone,link,name],["ChainStep",257*p,zone,0,name]]):
        return None
    pile = s.pile(p,GRAVE)
    includes_hand = together
    for i in range(at,stop):
        row = s.want[i]
        if row[0] != "CardLockon" or row[1] != p:
            break
        if row[2]&255 == HAND:
            includes_hand = True
            break
    hand = s.pile(p,HAND) if includes_hand else ()
    if (not pile or any(type(u) is not int or u <= 0 for u in (*pile,*hand))
            or len(set(pile) | set(hand)) != len(pile)+len(hand)):
        return None
    order, graves = [], 0
    while at < stop:
        row = s.want[at]
        if row[0] != "CardLockon" or row[1] != p:
            break
        if includes_hand and row[2] & 255 == HAND:
            i = row[2] >> 8
            if (row[3] != 2 or not row[4] or not 0 <= i < len(hand) or at in history.raised
                    or (uid := hand[i]) in order
                    or s.card(uid) != row[4]):
                return None
            order.append(uid)
            at += 1
            continue
        stamp = history.raised.get(at)
        if (at==s.cursor and at not in history.raised and at+1<stop
                and at+1 in history.raised and s.want[at+1]==row
                and getattr(history,"entered",None)):
            # Highlighting the existing top emits no GraveTop. The
            # preceding public deposit must still be that exact object.
            from .display import deposited_top
            stamp = observed_grave_top(s,pile,deposited_top(s,at,p))
            if (not stamp or s.seat.stays.get(pile[-1])!=stamp
                    or not 0 < history.entered.get(stamp[0],0) <= at
                    or s.uids[history.entered[stamp[0]]-1]!=pile[-1]):
                return None
        if (row != ["CardLockon",p,(len(pile)-1)<<8 | GRAVE,1,0]
                or not stamp or stamp[1:3] != (p,GRAVE) or not stamp[3]):
            return None
        matches = [u for u in pile if s.seat.stays.get(u) == stamp and s.card(u) == stamp[3]]
        if len(matches) != 1 or matches[0] in order or matches[0] & 1 != p:
            return None
        order.append(matches[0])
        graves += 1
        at += 1
    if not graves or len(order) < 2 or at == stop:
        return None
    # A separate run of indications on the opposite field can follow.
    # Observe this link through its end to exclude interleaved reveals.
    end = next((i for i in range(at,stop) if s.want[i][0] in ("ChainRun","ChainStep","ChainEnd",
                                                               "ChainSet","PhaseChange","TurnChange")),stop)
    if (end == stop or s.want[end] != ["ChainEnd",257*p,zone,link,name]
            or any(r[0] == "CardLockon" and r[1] & 1 == p for r in s.want[at:end])):
        return None
    if (s.cursor not in history.raised and s.want[s.cursor][2]&255 == GRAVE
            and not verified_reveal_order(s,pile,[u for u in order if u in pile],at,stop)):
        return None
    return pile, order


def reveal_indices(s, cards, count):
    """One compulsory group, ordered by the actual public indications."""
    if (getattr(s,"waiting",None) != ("RunList",s.him,9,0,s.him)
            or count < 2 or count > len(cards)
            or s.stack and s.stack[-1].cursor >= s.cursor
            or not (proof := _revealed_stays(s,together=True))):
        return None
    pile, order = proof
    if len(order) != count or len({u for _,u,_ in cards}) != len(cards):
        return None
    offered = {u:i for i,(name,u,z) in enumerate(cards) if u in order
               and z == (GRAVE if u in pile else HAND) and name and s.first(name) == s.first(s.card(u))}
    if len(offered) == count:
        return [offered[u] for u in order]


def revealed_graves(s, cards=None):
    """Between sequential picks the engine asks whether to show another
    and removes the previous choice from the next list. A promotion
    alone is never sufficient to infer a target or selection.
    """
    p = s.him
    asking = cards is None
    listing, dialog = ("RunList",p,6,0,p), ("RunDialog",3,93,0,p)
    if (getattr(s,"waiting",None) != (dialog if asking else listing)
            or not (proof := _revealed_stays(s))):
        return None
    pile, order = proof
    # Check the complete prefix at the same log cursor. "Another?"
    # separates the lists so the ordinary consecutive-list count resets.
    previous = []
    for step in reversed(s.stack):
        if step.cursor != s.cursor:
            break
        previous.append(step)
    previous.reverse()
    if (asking and not previous) or len(previous) % 2 != int(asking):
        return None
    hand = s.pile(p,HAND) if any(u not in pile for u in order) else ()
    available = None
    chosen = []
    for i,step in enumerate(previous):
        if (step.next != s.next or step.waiting != (dialog if i % 2 else listing)
                or not 0 < step.n <= len(step.ways)):
            return None
        calls = step.ways[step.n-1]
        if i % 2:
            if step.why != "RunDialog 3 93" or calls != [("DuelDlgSetResult",1)]:
                return None
            continue
        if (step.why != f"RunList {p} 6" or not step.offer
                or len(set(step.offer)) != len(step.offer) or not set(step.offer) <= set(pile).union(hand)
                or available is not None and set(step.offer) != available):
            return None
        indices = [call[1] for call in calls if call[0]=="DuelListSetIndex"]
        if (len(indices) != 1 or not 0 <= indices[0] < len(step.offer)
                or calls != d.submit(None,"RunList",6,dict(api="list",args=indices))):
            return None
        uid = step.offer[indices[0]]
        chosen.append(uid)
        available = set(step.offer)-{uid}
    n = len(chosen)
    if n > len(order) or order[:n] != chosen:
        return None
    if asking:
        return int(n < len(order)) if set(order[n:]) <= available else None
    if n == len(order):
        return None
    offered = [u for name,u,z in cards if (z == GRAVE and u in pile or z == HAND and u in hand)
               and name and s.card(u) and s.first(name) == s.first(s.card(u))]
    if (len(cards) != len(offered) or len(set(offered)) != len(offered)
            or available is not None and set(offered) != available
            or not set(order[n:]) <= set(offered)):
        return None
    return offered.index(order[n])


def recovered_group(s,cards):
    """Several lists can choose before any recovered card actually
    moves. Count confirmed list replies across the mandatory/optional
    boundary, and bind each by its public arrival rather than its name."""
    p,at = s.him,s.cursor
    if (s.next>=len(s.asked) or at<2 or not cards or not getattr(s,"arrivals",None)
            or s.waiting not in (("RunList",p,6,0,p),("RunList",p,39,0,p))
            or s.public.said!=dict(text=88,mix=[]) or s.public.activating or s.public.locked
            or not (link:=resolving_link(s.public,p)) or link[2]!=1
            or s.want[at-2:at]!=[["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]
            or not s.uids[at-2] or s.public.chain[0].get("uid")!=s.uids[at-2]):
        return None
    q = s.asked[s.next]
    stop = q["end"]
    if not at<stop<=len(s.want) or not q.get("said"):
        return None
    packet = q["said"][0]
    board,facts = packet["frame"]["board"],packet["facts"]
    grave,hand = s.pile(p,GRAVE),s.pile(p,HAND)
    if (len(grave)!=s.e("DuelGetCardNum",p,GRAVE) or len(hand)!=s.e("DuelGetCardNum",p,HAND)
            or len(set(grave+hand))!=len(grave)+len(hand) or not all(grave+hand)
            or facts.get("chain")!=[] or facts.get("locked")!=[] or facts.get("resolving") is not None):
        return None
    sequence,refs = [],[]
    i = at
    while i<stop and s.want[i][:2]==["CardMove",0]:
        _,_,src,dest,mid = s.want[i]
        count = len(sequence)
        j = len(hand)+count
        u = current(s,i)
        if (not mid or count>=len(grave) or not u or u&1!=p or u not in grave or u in sequence
                or s.arrivals.by_row[i][1:]!=(p,GRAVE,mid)
                or src!=1<<14 | (len(grave)-1-count)<<6 | GRAVE<<1 | p
                or dest!=j<<6 | HAND<<1 | p or i+1>=stop
                or s.want[i+1]!=["CardLockon",p,j<<8 | HAND,2,mid]):
            return None
        sequence.append(u)
        refs.append([i,s.arrivals.by_row[i][0]])
        i += 2
    if i<stop and s.want[i]==["DeckShuffle",p,0,0,0]:
        i += 1
    if (len(sequence)<2 or i+2>stop or s.want[i:i+2]!=[["ChainEnd",*link],["HandShuffle",p,0,0,0]]
            or any(r[0] not in ("BattleAttack","PhaseChange") for r in s.want[i+2:stop])
            or [r for r in facts.get("pile_refs",()) if at<=r[0]<stop]!=refs
            or board["counts"][p][HAND]!=len(hand)+len(sequence)
            or not visible_order(s,packet,p,GRAVE,[u for u in grave if u not in sequence])):
        return None
    steps = []
    for point in reversed(s.stack):
        if point.cursor!=at:
            break
        steps.append(point)
    # The public group is complete. A contradictory local path is
    # not permission to choose a different same-name instance.
    if (s.next and s.asked[s.next-1]["end"]>at-2
            or len(steps)>len(sequence) or s.waiting[2]!=(39 if steps else 6)):
        return []
    # An unchosen row may belong to the deck. Only its local
    # membership matters. No private name can satisfy a grave move.
    allowed = set(grave)
    deck = set()
    if (any(z==DECK for _,_,z in cards)
            or any(point.offer and not set(point.offer)<=allowed for point in steps)):
        deck = set(s.pile(p,DECK))
        if (not deck or len(deck)!=s.e("DuelGetCardNum",p,DECK) or board["counts"][p][DECK]!=len(deck)
                or any(not u or u&1!=p for u in deck) or deck.intersection(grave+hand)):
            return []
        allowed.update(deck)
    for j,point in enumerate(reversed(steps)):
        kind = 39 if j else 6
        if (point.waiting!=("RunList",p,kind,0,p) or point.next!=s.next or point.why!=f"RunList {p} {kind}"
                or not 0<point.n<=len(point.ways) or not point.offer
                or len(set(point.offer))!=len(point.offer) or not set(point.offer)<=allowed
                or not set(sequence[j:])<=set(point.offer) or set(point.offer).intersection(sequence[:j])):
            return []
        reply = dict(api="list",args=[point.offer.index(sequence[j])])
        if point.ways[point.n-1]!=d.submit(None,"RunList",kind,reply):
            return []
    used = set(sequence[:len(steps)])
    if (len({u for _,u,_ in cards})!=len(cards) or any(
            u in used or (u not in deck if z==DECK else
                          z!=GRAVE or u not in grave or not mid or mid not in (s.card(u),s.first(s.card(u))))
            for mid,u,z in cards)):
        return []
    if len(steps)==len(sequence):
        return [d.submit(None,"RunList",39,dict(api="pass",args=[]))]
    offered = {u:i for i,(_,u,_) in enumerate(cards)}
    if not set(sequence[len(steps):])<=offered.keys():
        return []
    index = offered[sequence[len(steps)]]
    return [d.submit(None,"RunList",s.waiting[2],dict(api="list",args=[index]))]


def selection(shadow, cards, low, high, multi, taken):
    """Bind a selection only within the currently observed interval.
    Adjacent lists can share the same promoted slot. Stop at the first
    target outside this menu, and never change the legal count."""
    if shadow.next >= len(shadow.asked) or not cards:
        return None
    start = shadow.cursor
    stop = shadow.asked[shadow.next]["end"]
    if not 0 <= start < stop <= len(shadow.want):
        return None
    if (shadow.want[start][0] == "CardLockon" and shadow.want[start][3] == 1
            and getattr(shadow,"waiting",None) and shadow.waiting[0] == "RunList"
            and (members := collected_returns(shadow,cards,start,stop,low,high,multi,taken))):
        return members
    if (not multi and low == high == 1 and shadow.want[start][0] == "CardLockon" and shadow.want[start][3] == 1
            and getattr(shadow,"waiting",None) and shadow.waiting == ("RunList",shadow.him,6,0,shadow.him)
            and (choice := returns_before_draw(shadow,cards,start,stop,taken)) is not None):
        return [choice]
    if taken:
        return None
    if multi and shadow.want[start][:2] == ["CardMove",1 << 24] and high > 1:
        return grave_costs(shadow,cards,start,stop,low,high)
    if shadow.want[start][0] == "CardMove" and low == high == 1:
        if (index := back_index(shadow, cards, start)) is not None:
            return [index]
        if (place(shadow.want[start][2])[1] == EXTRA and shadow.want[start][2] >> 14 & 1
                and (uid := extra_source(shadow,start))):
            matches = [i for i,row in enumerate(cards) if row[1] == uid]
            if (len(matches) == 1 and tuple(cards[matches[0]][:3]) == (shadow.want[start][4],uid,EXTRA)):
                return matches
        return selected_departure(shadow, cards, start, stop, multi)
    if shadow.want[start][0] != "CardLockon":
        return None
    waiting = getattr(shadow,"waiting",None)
    if (shadow.want[start][3] == 2 and low == high == 1 and (proof := extra_receipt(shadow,start))
            and waiting in (("RunList",shadow.him,6,0,shadow.him),("RunList",shadow.him,7,0,shadow.him),
                            ("RunList",shadow.him,11,0,shadow.him))):
        # For c=2 the high bits are the observation ordinal. They
        # cannot identify a slot, even if the index happens to fit.
        _,p,slot,_,mid = shadow.want[start]
        if (start+1 < stop and shadow.want[start+1][0] == "CardLockon"
                and shadow.want[start+1][3] == 2):
            return None
        if (slot & 255 != EXTRA or (p,EXTRA,mid) != proof[1:]
                or not 0 < proof[0] <= start or not (uid := current(shadow,start))):
            return None
        if waiting[2] == 7:
            # The opponent chooses from this seat's Extra Deck. A
            # face-up card keeps its public arrival across both the
            # disclosure and the exit, regardless of the display order.
            if (not multi or p != shadow.me or uid & 1 != p or start+1 >= stop
                    or shadow.want[start+1][0] != "CardMove" or place(shadow.want[start+1][3])[:2] == (p,EXTRA)
                    or extra_receipt(shadow,start+1) != proof
                    or extra_source(shadow,start+1) != uid):
                return None
        elif p != shadow.him:
            return None
        pile = shadow.pile(p,EXTRA)
        if (not 0 <= slot >> 8 < len(pile) or len(pile) != len(set(pile)) or not all(pile)
                or shadow.uid(p,EXTRA,pile.index(uid)) != uid):
            return None
        if (p != shadow.him and (len({u for _,u,z in cards}) != len(cards)
                or any(z != EXTRA or u not in pile or u & 1 != p or not name or shadow.card(u) != name
                       for name,u,z in cards))):
            return None
        shown = shadow.public.shown[EXTRA][p]
        if (not shown.keys() <= set(pile) or set(shown.values()) != set(range(len(shown)))
                or shown.get(uid,len(shown)) != slot >> 8):
            return None
        matches = [i for i,row in enumerate(cards) if row[1] == uid]
        if len(matches) == 1 and tuple(cards[matches[0]][:3]) == (mid,uid,EXTRA):
            return matches
        return None
    if shadow.want[start][3] == 1:
        if multi:
            return highlighted_returns(shadow, cards, low, high)
        if low == high == 1:
            return released_revival(shadow,cards,start,stop)
        return None
    if shadow.want[start][3]:
        return None
    result = []
    for n in range(start, stop):
        if shadow.want[n][0] != "CardLockon" or shadow.want[n][3]:
            break
        if (index := back_index(shadow, cards, n)) is not None:
            if index in result:
                return None
            result.append(index)
            if not multi or len(result) == high:
                break
            continue
        uid = extra_source(shadow,n) if extra_receipt(shadow,n) else current(shadow,n)
        if not uid:
            return None
        _, _, zone, name = shadow.arrivals.by_row[n]
        matches = [i for i, row in enumerate(cards) if row[1] == uid]
        if not matches:
            break
        if len(matches) != 1 or matches[0] in result or tuple(cards[matches[0]][:3]) != (name, uid, zone):
            return None
        result.append(matches[0])
        if not multi or len(result) == high:
            break
    if result and low <= len(result) <= high and (multi or low == high == 1):
        return result


def after_return_draw(s, packet, end, stop, hand, deck, survivors):
    """Follow later public transfers up to the snapshot. Reject a second
    grave rearrangement that would make survivor order uncertain."""
    p = s.him
    sizes = {HAND:hand,DECK:deck,GRAVE:len(survivors)}
    remaining = [(s.card(u),s.seat.pile_entry.get(u),u) for u in survivors]
    entries = {n-1:s.arrivals.movement.get(serial) for serial,n in s.arrivals.entered.items()
               if end < n <= stop}
    for at in range(end,stop):
        view,a,b,c,mid = s.want[at]
        if view == "CardMove":
            src,dst = place(b),place(c)
            if src[0] == p and src[1] in sizes:
                sizes[src[1]] -= 1
                if sizes[src[1]] < 0:
                    return False
                if src[1] == GRAVE:
                    uid = current(s,at)
                    if not uid or not exposed(b) or src[2] >= len(remaining):
                        return False
                    # A departure can promote its exact stay to the top
                    # first. All other indices remain literal.
                    item = (mid,s.seat.pile_entry.get(uid),uid)
                    if item not in remaining or src[2] not in (remaining.index(item),len(remaining)-1):
                        return False
                    remaining.remove(item)
            if dst[0] == p and dst[1] in sizes:
                if dst[1] == GRAVE:
                    if not mid or not entries.get(at) or not exposed(c) or dst[2] != len(remaining):
                        return False
                    remaining.append((mid,entries[at],None))
                sizes[dst[1]] += 1
        elif (view == "CardLockon" and a&1 == p and b&255 == GRAVE
              or view in ("CardHappen","CardFlipTurn") and place(a)[:2] == (p,GRAVE)):
            return False
    board = packet["frame"]["board"]
    if (any(board["counts"][p][z] != size for z,size in sizes.items())
            or any(x.get("face_up") is not True for x in board["cards"]
                   if (x["player"],x["locate"]) == (p,GRAVE))):
        return False
    shown = s.arrival_board(packet,p,GRAVE,len(remaining),require_marks=False)
    if not shown or shown[0] != {i:item[0] for i,item in enumerate(remaining)}:
        return False
    for i,mark in shown[1].items():
        mid,entry,uid = remaining[i]
        if mark != entry:
            return False
        if uid:
            stay = s.seat.stays.get(uid)
            if not stay or stay[1:] != (p,GRAVE,mid) or s.arrivals.movement.get(stay[0]) != mark:
                return False
    return True


def returns_before_draw(s, cards, start, stop, taken):
    """The engine requests one card per list, then highlights and
    returns each chosen instance in sequence before shuffling to draw."""
    p = s.him
    if (start < 2 or start+7 > stop or s.next and s.asked[s.next-1]["end"] > start-2
            or s.public.said != dict(text=78,mix=[]) or s.public.activating or s.public.locked
            or not (link := resolving_link(s.public,p)) or link[2] != 1
            or s.want[start-2:start] != [["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]
            or not s.asked[s.next].get("said")):
        return None
    # More actions can resolve before this seat receives another prompt.
    # Bound this group by its own shuffle, draw, and end of link.
    at = start
    while at < stop and s.want[at][0] == "CardLockon":
        at += 2
    end = at+3
    count = (at-start)//2
    hand, deck = (s.e("DuelGetCardNum",p,z) for z in (HAND,DECK))
    if (count < 2 or end > stop or len(taken) >= count
            or s.want[at:end] != [["DeckShuffle",p,0,0,0],
               ["CardMove",9<<16,p | DECK<<1,p | HAND<<1 | hand<<6,0],["ChainEnd",*link]]):
        return None
    grave = s.pile(p,GRAVE)
    packet = s.asked[s.next]["said"][0]
    board,facts = packet["frame"]["board"],packet["facts"]
    if len(grave) < count or not all(grave) or len(set(grave)) != len(grave):
        return None
    members, refs = [], []
    for k in range(start,at,2):
        if (s.want[k] != ["CardLockon",p,(len(grave)-len(members)-1)<<8 | GRAVE,1,0]
                or s.want[k+1][:2] != ["CardMove",0] or s.want[k+1][3] != p | DECK<<1
                or not (u := current(s,k+1)) or u not in grave or u & 1 != p or u in members):
            return None
        members.append(u)
        refs.append([k+1,s.arrivals.by_row[k+1][0]])
    if (list(taken) != members[:len(taken)] or any(item[1] in taken for item in cards)
            or [r for r in facts.get("pile_refs",()) if start <= r[0] < end] != refs):
        return None
    if end < stop:
        # A later board no longer establishes this link's pile counts.
        # Require independent public promotion and exit for every copy.
        offset = facts.get("log_at")
        if (board.get("my_player") != s.me or type(offset) is not int or not 0 <= offset <= start-2
                or facts.get("log",[])[start-2-offset:stop-offset] != s.want[start-2:stop]
                or [r for r in facts.get("grave_marks",()) if start <= r[0] < end]
                   != [[k-1,serial] for k,serial in refs]
                or any(s.arrivals.raised.get(k-1) != s.arrivals.by_row[k] for k,_ in refs)
                or not after_return_draw(s,packet,end,stop,hand+1,deck+count-1,
                                         [u for u in grave if u not in members])):
            return None
    elif (board["counts"][p][HAND] != hand+1 or board["counts"][p][DECK] != deck+count-1
          or facts.get("chain") != [] or facts.get("resolving") is not None
          or facts.get("locked") != [] or facts.get("activating") is not None
          or not visible_order(s,packet,p,GRAVE,[u for u in grave if u not in members])):
        return None
    # Reuse the grouped check for names, source slots, destinations and
    # the exact menu indices. Earlier choices are absent from this list.
    full = [(s.card(u),u,GRAVE) for u in taken] + list(cards)
    positions = highlighted_returns(s,full,count,count)
    if positions and positions[:len(taken)] == list(range(len(taken))):
        return positions[len(taken)] - len(taken)


def collected_returns(s, cards, start, stop, low, high, multi, taken):
    """A single pile is highlighted first and then paid, in order.
    The repeated highlight identifies only the top slot. The departure
    identifies the exact instance, even for equal printed names."""
    _,p,slot,_,_ = s.want[start]
    z,top = slot & 255,slot >> 8
    if p not in (0,1) or z not in (GRAVE,OUT) or low != high or not low:
        return None
    who, kind = s.him,s.waiting[2]
    if s.waiting != ("RunList",who,kind,0,who) or kind not in (7,39,44):
        return None
    hint = s.public.said
    if hint != dict(text=76 if kind == 44 else 78,mix=[]):
        return None
    pile = s.pile(p,z)
    if not pile or top+1 != len(pile) or not all(pile) or len(set(pile)) != len(pile):
        return None
    at = start
    while at < stop and s.want[at] == ["CardLockon",p,slot,1,0]:
        at += 1
    count = at-start
    end = at+count
    if not count or count > len(pile) or end >= stop:
        return None
    if multi:
        if taken or kind == 39 or count != low:
            return None
    elif kind != 39 or low != 1 or len(taken) >= count:
        return None
    group = []
    for i in range(count):
        view,flags,src,dst,mid = s.want[at+i]
        if (view != "CardMove" or flags != (0 if kind == 44 else 1 << 26)
                or place(src) != (p,z,top-i) or not src >> 14 & 1 or dst != p | DECK << 1
                or not mid or mid not in CARD_TYPES or mid in EXTRA_MONSTERS
                or not (uid := current(s,at+i)) or uid in group or uid & 1 != p
                or s.arrivals.by_row[at+i][1:] != (p,z,mid)):
            return None
        group.append(uid)
    if kind == 7:
        # A resolving effect can return an opposing grave card directly.
        if (p == who or count != 1 or z != GRAVE or start < 2
                or s.next and s.asked[s.next-1]["end"] > start-2
                or not (link := resolving_link(s.public,who))
                or s.want[start-2:start] != [["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]
                or s.want[end] != ["ChainEnd",*link]):
            return None
    else:
        if (p != who or s.public.resolving or s.public.chain or s.public.activating or s.public.locked
                or s.e("DuelWhichTurnNow") != p or s.e("DuelGetCurrentPhase") not in (2,4)):
            return None
        if kind == 44:
            if z != OUT or s.want[end] != ["DeckShuffle",p,0,0,0]:
                return None
            end += 1
        if end+3 > stop:
            return None
        move, summon, success = s.want[end:end+3]
        player,zone,index = place(move[2])
        target = place(move[3])
        if (move[:2] != ["CardMove",3<<16] or not move[4] or move[4] in EXTRA_MONSTERS or player != p
                or target[0] != p or target[1] >= 7 or target[2] or not move[3] >> 14 & 1
                or s.e("DuelGetCardNum",p,target[1])
                or summon != ["RunSpSummon",move[3],0,0,move[4]]
                or success[:3] != ["CutinSuccess",p,0] or success[4] != move[4]):
            return None
        if zone == HAND:
            hand = s.pile(p,HAND)
            if (index >= len(hand) or len(set(hand)) != len(hand) or not all(hand)
                    or set(hand).intersection(pile) or hand[index] & 1 != p or s.card(hand[index]) != move[4]):
                return None
        elif zone == z == GRAVE and kind == 39:
            rest = [u for u in pile if u not in group]
            if (CARD_TYPES.get(move[4]) != 1 or not move[2] >> 14 & 1 or index >= len(rest) or rest[index] & 1 != p
                    or rest[index] != current(s,end)
                    or s.arrivals.by_row[end][1:] != (p,GRAVE,move[4])
                    or success[3] != 5):
                return None
        else:
            return None
    if list(taken) != group[:len(taken)]:
        return None
    picks = []
    for uid in (group if multi else group[len(taken):len(taken)+1]):
        hits = [i for i,x in enumerate(cards) if x[1] == uid]
        if len(hits) != 1 or tuple(cards[hits[0]][:3]) != (s.card(uid),uid,z):
            return None
        picks.append(hits[0])
    return picks


def grave_costs(s, cards, start, stop, low, high):
    """All listed costs leave before the announced link. A source
    which pays itself is dealt with separately from the offered list."""
    if (not start or not getattr(s,"arrivals",None) or s.public.resolving
            or s.next and s.asked[s.next-1]["end"] > start-1):
        return None
    effect = s.want[start-1]
    p,z,index = place(effect[1])
    active = s.public.activating or {}
    uid = active.get("uid")
    fixed = z == GRAVE and getattr(s.public,"said",None) == dict(text=70,mix=[])
    if fixed and (not 2 <= low == high or 6+low >= 39 or s.waiting != ("RunList",p,6+low,0,p)
                  or not uid or uid & 1 != p):
        return None
    if (not uid or effect[0] != "CardHappen" or not effect[1] >> 14 & 1
            or p != s.him or z >= HAND and z != GRAVE or z < HAND and index
            or not fixed and s.waiting not in (("RunList",p,8,0,p),("RunList",p,9,0,p),("RunList",p,76,0,p))
            or not effect[4] or effect[4] != effect[2] or not effect[3] >> 16
            or (active.get("player"),active.get("zone"),active.get("card"),active.get("effect")) !=
               (p,z,effect[4],effect[3] >> 16)
            or (current(s,start-1) if z == GRAVE else s.uid(p,z,0)) != uid
            or s.card(uid) != effect[4]):
        return None
    grave, base = s.pile(p,GRAVE), len(s.pile(p,OUT))
    if (not grave or len(grave) != len(set(grave)) or z == GRAVE and index != len(grave)-1
            or z < HAND and not s.e("DuelGetCardFace",p,z,0) & 255):
        return None
    picks = []
    for n in range(start,stop):
        row = s.want[n]
        if row == ["ChainSet",p*257,z,len(s.public.chain)+1,effect[4]]:
            if 2 <= len(picks) and low <= len(picks) <= high:
                return picks
            return None
        i = n-start
        member = current(s,n)
        if (i >= high or row[:2] != ["CardMove",1 << 24] or not row[4]
                or fixed and (member is None or member & 1 != p)
                or not member or member == uid or not row[2] & row[3] & (1 << 14)
                or place(row[2]) != (p,GRAVE,len(grave)-1-i) or place(row[3]) != (p,OUT,base+i)
                or s.arrivals.by_row[n][1:] != (p,GRAVE,row[4])):
            return None
        hits = [k for k,item in enumerate(cards) if item[1] == member]
        if len(hits) != 1 or hits[0] in picks or tuple(cards[hits[0]][:3]) != (row[4],member,GRAVE):
            return None
        picks.append(hits[0])


def resolving_link(public, player):
    number = public.resolving
    if (type(number) is not int or not 1 <= number <= len(public.chain)
            or any(x.get("number") != i or x.get("state") != (0 if i < number else 1 if i == number else 2)
                   for i,x in enumerate(public.chain,1))):
        return None
    link = public.chain[number-1]
    if link.get("player") == player and link.get("card") and "zone" in link:
        return [player*257,link["zone"],number,link["card"]]


def promoted_transfers(s, start, stop, origin, target, initial, final):
    """Public moves remove the promoted top, not the pre-selection
    occupant of that slot. Bind the whole group by arrival in exit order."""
    p = s.him
    if not all(initial+final) or len(set(initial+final)) != len(initial)+len(final):
        return None
    at, group = start, []
    while at < stop and s.want[at][:2] == ["CardMove",0]:
        _,_,old,new,mid = s.want[at]
        if (not mid or not old & new & (1<<14)
                or place(old) != (p,origin,len(initial)-1-len(group))
                or place(new) != (p,target,len(final)+len(group))
                or not (uid := current(s,at)) or uid in group or uid & 1 != p
                or s.arrivals.by_row[at][1:] != (p,origin,mid)):
            return None
        group.append(uid)
        at += 1
    return group


def revival_evidence(s, start, stop):
    """Bind the highlighted grave copy before Tributes enter either
    public pile. A replacement may banish a Tribute instead."""
    p = s.him
    if (start < 2 or start+6 > stop or stop > len(s.want) or not s.public.resolving
            or getattr(s.public,"activating",None) or getattr(s.public,"locked",())
            or s.next and s.asked[s.next-1]["end"] > start-2):
        return None
    run, step, lock = s.want[start-2:start+1]
    link = resolving_link(s.public,p)
    if not link:
        return None
    grave = s.pile(p,GRAVE)
    if (not grave or not all(grave) or len(set(grave)) != len(grave) or run != ["ChainRun",*link]
            or step != ["ChainStep",link[0],link[1],0,link[3]]
            or lock != ["CardLockon",p,(len(grave)-1) << 8 | GRAVE,1,0]):
        return None
    paid, vacated, hand = set(),set(),None
    destinations = {GRAVE:len(grave)}
    removed = []
    at = start+1
    while at < stop and s.want[at][:2] == ["CardMove",8 << 16]:
        _,_,src,dst,name = s.want[at]
        owner,z,i = place(src)
        target = place(dst)[1]
        if target == OUT and OUT not in destinations:
            removed = s.pile(p,OUT)
            if (not all(removed) or len(set(removed)) != len(removed)
                    or set(removed).intersection(grave) or set(removed).intersection(paid)):
                return None
            destinations[OUT] = len(removed)
        if (owner != p or not name or not dst >> 14 & 1
                or target not in destinations or place(dst) != (p,target,destinations[target])):
            return None
        destinations[target] += 1
        if z == HAND:
            if hand is None:
                hand = list(s.pile(p,HAND))
                if (not all(hand) or len(set(hand)) != len(hand)
                        or any(s.uid(p,HAND,j) != u for j,u in enumerate(hand))):
                    return None
            if i >= len(hand) or src >> 14 & 1:
                return None
            uid = hand.pop(i)
        elif z < 7 and not i and z not in vacated and src >> 14 & 1 and s.e("DuelGetCardFace",p,z,0) & 255:
            uid = s.uid(p,z,0)
            vacated.add(z)
        else:
            return None
        if not uid or uid & 1 != p or uid in grave or uid in removed or uid in paid or s.card(uid) != name:
            return None
        paid.add(uid)
        at += 1
    # Some Ritual Summons choose the monster in the same pile as
    # the material. The highlight precedes the first banishment.
    banished = 0
    if not paid and s.want[at][:2] == ["CardMove",0]:
        chain = s.public.chain[link[2]-1]
        caller = chain.get("uid")
        if (not caller or caller != s.uids[start-2] or s.card(caller) != link[3]
                or chain.get("targets") != [] or caller in grave):
            return None
        paid = promoted_transfers(s,at,stop,GRAVE,OUT,grave,s.pile(p,OUT))
        if not paid or any(CARD_TYPES.get(s.card(u)) != 1 for u in paid):
            return None
        banished = len(paid)
        at += banished
    if not paid or at+4 > stop:
        return None
    move, summon, success, end = s.want[at:at+4]
    after = place(move[3])
    target = current(s,at)
    raised = getattr(s.arrivals, "raised", {}).get(start)
    if (not target or target not in grave or target & 1 != p or target in paid
            or raised and raised != s.arrivals.by_row.get(at)
            or banished and move[4] not in RITUAL_MONSTERS
            or end != ["ChainEnd",*link] or move[:2] != ["CardMove",3 << 16]
            or place(move[2]) != (p,GRAVE,len(grave)-1-banished) or not move[2] & move[3] & (1 << 14)
            or after[0] != p or after[1] >= 7 or after[2]
            or after[1] not in vacated and s.e("DuelGetCardNum",p,after[1])
            or s.arrivals.by_row[at][1:] != (p,GRAVE,move[4])
            or summon != ["RunSpSummon",move[3],0,0,move[4]]
            or success != ["CutinSuccess",p,0,5,move[4]]):
        return None
    return target, move[4], paid


def released_revival(s, cards, start, stop):
    if (s.waiting != ("RunList",s.him,39,0,s.him)
            or s.public.said not in (dict(text=285),dict(text=285,mix=[]))):
        return None
    proof = revival_evidence(s,start,stop)
    if not proof:
        return None
    target, name, _ = proof
    hits = [k for k,item in enumerate(cards) if item[1] == target]
    if len(hits) == 1 and tuple(cards[hits[0]][:3]) == (name,target,GRAVE):
        return hits


def revival_command(s, offered):
    """The same proof identifies the first command and a sole Tribute.
    Return a real card slot only when the command mask offers it."""
    p, at = s.him, s.cursor
    if (not getattr(s,"arrivals",None) or s.next >= len(s.asked)
            or not 0 <= at < s.asked[s.next]["end"] <= len(s.want)):
        return None
    release = s.want[at][:2] == ["CardMove",8<<16]
    if release:
        if (not at or s.want[at-1][0] != "CardLockon" or not (link := resolving_link(s.public,p))
                or s.waiting != ("WaitInput",8,link[3],2,p) or s.public.said is not None):
            return None
    elif (s.waiting != ("WaitInput",8,48,0,p)
          or s.public.said not in (dict(text=285),dict(text=285,mix=[]))):
        return None
    proof = revival_evidence(s,at-int(release),s.asked[s.next]["end"])
    if not proof:
        return None
    uid, _, paid = proof
    if release:
        if len(paid) != 1 or s.uids[at-1] != uid or s.pile(p,GRAVE)[-1] != uid:
            return None
        loc = place(s.want[at][2])
        if s.uid(*loc) not in paid:
            return None
    else:
        loc = p,GRAVE,s.pile(p,GRAVE).index(uid)
        if s.uid(*loc) != uid:
            return None
    if loc in offered:
        return loc


def field_hand_group(s,start,at,summon,stop):
    """Bind each exit to its own mark. A field and hand payment can
    move the hand cards first. With explicit grave receipts the group
    is paid in the observed order and the caller leaves the remaining
    hand. Neither procedure discloses the private payment's name."""
    p = s.him
    q = s.asked[s.next]
    if (summon+3!=stop or not q.get("said") or not start<at or s.public.activating or s.public.locked
            or s.next and s.asked[s.next-1]["end"]>start
            or s.want[summon-1]!=["DeckShuffle",p,0,0,0]):
        return None
    facts,board = q["said"][0]["facts"],q["said"][0]["frame"]["board"]
    base = facts.get("log_at")
    if (type(base) is not int or not 0<=base<=start or facts.get("log")!=s.want[base:stop]
            or board.get("my_player")!=s.me or facts.get("ask")!=q["ask"] or facts.get("hand")!=[]
            or facts.get("chain")!=[] or facts.get("locked")!=[] or facts.get("activating") is not None
            or facts.get("resolving") is not None):
        return None
    hand,grave = s.pile(p,HAND),s.pile(p,GRAVE)
    combined = hand+grave
    if (not all(combined) or len(set(combined))!=len(combined) or any(u&1!=p for u in hand)
            or len(hand)!=s.e("DuelGetCardNum",p,HAND) or len(grave)!=s.e("DuelGetCardNum",p,GRAVE)):
        return None
    group,slots,field,paid = [],{},{},[]
    for offset,(view,owner,packed,kind,mid) in enumerate(s.want[start:at]):
        z,i = packed&255,packed>>8
        if (view,owner,kind,mid)!=("CardLockon",p,1,0):
            return None
        if z==GRAVE:
            # The displayed top index may repeat. Both the promotion
            # and the departure must identify this visit to the grave.
            row = at+offset
            u = current(s,row)
            if (not u or i!=len(grave)-1 or u not in grave or u&1!=p
                    or s.arrivals.by_row[row][1:]!=(p,GRAVE,s.card(u))
                    or getattr(s.arrivals,"raised",{}).get(start+offset)!=s.arrivals.by_row[row]):
                return None
            paid.append(u)
        elif z==HAND:
            if (not 0<=i<len(hand) or s.e("DuelGetHandCardOpen",p,i)&255
                    or s.e("DuelGetCardFace",p,HAND,i)&255 or s.uid(p,HAND,i)!=hand[i]):
                return None
            u = hand[i]
            slots[u] = i
        else:
            if (not 0<=z<HAND or i or z in field or not (u:=s.uid(p,z,0)) or u&1!=p or u in combined
                    or s.e("DuelGetCardNum",p,z)!=1 or not s.e("DuelGetCardFace",p,z,0)&255):
                return None
            field[z] = u
        if u in group:
            return None
        group.append(u)
    if not field or not slots:
        return None
    left,remaining = hand.copy(),grave.copy()
    order = group if paid else [u for u in group if u in slots]+[u for u in group if u not in slots]
    refs = []
    for j,u in enumerate(order,at):
        if u in slots:
            old,mid = p | HAND<<1 | left.index(u)<<6 | 1<<14,0
            left.remove(u)
        elif u in paid:
            old,mid = p | GRAVE<<1 | (len(remaining)-1)<<6 | 1<<14,s.card(u)
            if not mid or mid in EXTRA_MONSTERS:
                return None
            refs.append([j,s.arrivals.by_row[j][0]])
            remaining.remove(u)
        else:
            old = s.want[j][2]
            mid = s.card(u)
            side,z,i = place(old)
            if (not mid or mid in EXTRA_MONSTERS or old>>14 not in (1,3) or side!=p or i or field.get(z)!=u):
                return None
        if s.want[j]!=["CardMove",0,old,p | DECK<<1,mid]:
            return None
    move,placed,success = s.want[summon:stop]
    old,new,mid = move[2:]
    owner,z,index = place(new)
    counts = board["counts"][p]
    if paid:
        # The summon names a separate hand card, after compaction.
        position = place(old)[2]
        if (position>=len(left) or old!=p | HAND<<1 | position<<6
                or s.whose(summon)!=left[position]):
            return None
        caller = left.pop(position)
        if s.uid(p,HAND,hand.index(caller))!=caller:
            return None
    else:
        caller = current(s,summon)
        if not caller or caller not in remaining or old!=p | GRAVE<<1 | remaining.index(caller)<<6 | 1<<14:
            return None
        refs.append([summon,s.arrivals.by_row[summon][0]])
        remaining.remove(caller)
    if (caller&1!=p or not mid or mid!=s.card(caller) or owner!=p or z>=5 or index
            or [r for r in facts.get("pile_refs",()) if start<=r[0]<stop]!=refs
            or move!=["CardMove",3<<16,old,new,mid]
            or new>>14 not in (1,3) or placed!=["RunSpSummon",new,0,0,mid]
            or success!=["CutinSuccess",p,0,5,mid] or z not in field and s.e("DuelGetCardNum",p,z)
            or counts[z]!=1 or counts[GRAVE]!=len(remaining) or not concealed_hand(s,q,len(left))
            or counts[DECK]!=s.e("DuelGetCardNum",p,DECK)+len(group)
            or any(counts[k] for k in field if k!=z)):
        return None
    hosts = [c for c in board["cards"] if c["player"]==p and (c["locate"] in field or c["locate"]==z)]
    if (len(hosts)!=1 or hosts[0]["locate"]!=z or hosts[0]["index"] or hosts[0]["card_id"]!=mid
            or hosts[0]["face_up"] is not True or not visible_order(s,q["said"][0],p,GRAVE,remaining)):
        return None
    return group,slots


def saved_grave_entry(point,receipt,arrival,p,index):
    """A local identifier can change after a hand reassignment. Compare
    the public stay in the command's own snapshot and grave slot."""
    if not 0<=arrival<len(point.came) or index<0:
        return False
    saved = point.came[arrival]
    offset = SLOTS[GRAVE][p]+4*index
    cell = point.low[offset:offset+4]
    return (bool(saved) and saved&1==p and len(cell)==4 and any(cell[:2])
            and cell[3]*2+(cell[2]&1)==saved
            and pickle.loads(point.mind)[1]["stays"].get(saved)==receipt)


def grave_summon_command(s, start, summon, stop):
    """At command submission the previous hint may still be visible.
    Match the exact grave entry being summoned before permitting the
    indicated material, even if the next question comes much later."""
    p = s.him
    if (not getattr(s,"stack",None) or s.public.activating or s.public.locked
            or s.next and s.asked[s.next-1]["end"]>start
            or s.e("DuelWhichTurnNow")!=p or s.e("DuelGetCurrentPhase") not in (2,4)):
        return False
    point = s.stack[-1]
    if ((point.cursor,point.next,point.waiting)!=(start,s.next,("WaitInput",2,0,2,p))
            or not 1<=point.n<=len(point.ways)):
        return False
    caller = current(s,summon)
    grave = s.pile(p,GRAVE)
    if (not caller or caller&1!=p or grave.count(caller)!=1 or not all(grave)
            or len(grave)!=len(set(grave)) or len(grave)!=s.e("DuelGetCardNum",p,GRAVE)):
        return False
    index = grave.index(caller)
    receipt = s.arrivals.by_row[summon]
    calls = point.ways[point.n-1]
    if (s.uid(p,GRAVE,index)!=caller or calls!=[("DuelComDoCommand",p,GRAVE,index+1,2)]
            or not point.applied or tuple(calls) not in point.applied
            or not saved_grave_entry(point,receipt,s.arrivals.entered.get(receipt[0],0)-1,p,index)
            or s.want[summon+2][3] not in (5,0x4005)):
        return False
    q = s.asked[s.next]
    if not q.get("said"):
        return False
    packet = q["said"][0]
    facts = packet["facts"]
    base = facts.get("log_at")
    return (type(base) is int and 0<=base<=start and facts.get("log")==s.want[base:stop]
            and facts.get("ask")==q["ask"] and packet["frame"]["board"].get("my_player")==s.me
            and [summon,s.arrivals.by_row[summon][0]] in facts.get("pile_refs",()))


def material_group(shadow, *, opening=False):
    """The same question can collect materials one at a time.
    Use only exits from this interval, in the order actually paid."""
    if shadow.next >= len(shadow.asked):
        return None
    start, stop = shadow.cursor, shadow.asked[shadow.next]["end"]
    if not 0 <= start < stop <= len(shadow.want):
        return None
    p = shadow.him
    hint = shadow.public.said or {}
    at = start
    highlighted = shadow.want[at][0] == "CardLockon"
    if highlighted:
        if shadow.public.resolving or shadow.public.chain or hint.get("mix"):
            return None
        while at < stop and shadow.want[at][0] == "CardLockon":
            at += 1
        count = at - start
    else:
        mix = hint.get("mix", ())
        link = shadow.public.resolving
        if (opening or type(link) is not int or not 1 <= link <= len(shadow.public.chain)
                or [x["number"] for x in shadow.public.chain if x.get("state")==1] != [link]
                or shadow.public.chain[link-1].get("number") != link or shadow.public.chain[link-1].get("player") != p
                or hint.get("text") != 1 or len(mix) != 2 or mix[0] != [1,12]
                or len(mix[1]) != 2 or mix[1][0] != 8 or type(mix[1][1]) is not int):
            return None
        count = mix[1][1]
    summon = at + count + int(highlighted)
    if count < 2 or summon+3 > stop:
        return None
    if highlighted and hint.get("text")!=78:
        before_list = (opening and hint.get("text")==275 and shadow.e("DuelWhichTurnNow")==p
                       and shadow.e("DuelGetCurrentPhase") in (2,4))
        if not opening or hint and not before_list and not grave_summon_command(shadow,start,summon,stop):
            return None
    if highlighted and any(r[2]&255<HAND for r in shadow.want[start:at]):
        return field_hand_group(shadow,start,at,summon,stop)
    all_hand = (highlighted and count>=3 and place(shadow.want[summon][2])[:2]==(p,HAND)
                and shadow.want[summon+2][3] in (5,0x4005)
                and all(r[2]&255==HAND for r in shadow.want[start:at]))
    grave = shadow.pile(p,GRAVE)
    if not grave and not all_hand or not all(grave) or len(grave) != len(set(grave)):
        return None
    top = len(grave)-1
    banish = place(shadow.want[at][3])[1] == OUT
    if highlighted and (banish or shadow.want[summon-1] != ["DeckShuffle",p,0,0,0]):
        return None
    base = len(shadow.pile(p,OUT)) if banish else 0
    group, hand_slots = [], {}
    for j in range(count):
        view, how, old, new, name = shadow.want[at+j]
        owner, zone, index = place(old)
        if view != "CardMove" or how or owner != p:
            return None
        if zone == GRAVE:
            if (index != top-j+len(hand_slots) or not exposed(old) or name not in CARD_TYPES
                    or not (uid := current(shadow,at+j))
                    or shadow.arrivals.by_row[at+j][1:] != (p,GRAVE,name)):
                return None
            if highlighted and shadow.want[start+j] != ["CardLockon",p,top << 8 | GRAVE,1,0]:
                return None
            if (highlighted and (mark := getattr(shadow.arrivals,"raised",{}).get(start+j))
                    and mark != shadow.arrivals.by_row[at+j]):
                return None
            if banish:
                if place(new) != (p,OUT,base+j) or not exposed(new):
                    return None
            elif new != p | (EXTRA if name in EXTRA_MONSTERS else DECK) << 1:
                return None
        elif highlighted and zone == HAND and not name and new == p | DECK << 1:
            # Highlights refer to the original hand. Exits use the
            # compacted hand after all earlier payments.
            hand = shadow.pile(p,HAND)
            marked = shadow.want[start+j][2] >> 8
            if (not 0 <= marked < len(hand) or len(hand) != len(set(hand)) or not all(hand)
                    or not old >> 14 & 1 or marked in hand_slots.values()
                    or shadow.want[start+j] != ["CardLockon",p,marked << 8 | HAND,1,0]
                    or index != marked - sum(i < marked for i in hand_slots.values())
                    or hand[marked] in grave):
                return None
            if all_hand:
                # With no grave receipt, require known instances on
                # both sides of the shuffle. Never assign a new name.
                if (shadow.real(hand[marked])!=shadow.card(hand[marked]) or not shadow.real(hand[marked])
                        or shadow.e("DuelGetHandCardOpen",p,marked)&255):
                    return None
            elif count - len(hand_slots) < 3:
                # The last hand payment leaves only one grave receipt.
                # It must be the second of two cards, after that receipt,
                # with the caller still present in the compacted hand.
                if (count != 2 or j != 1 or hand_slots or group[0] not in grave
                        or getattr(shadow.arrivals,"raised",{}).get(start) != shadow.arrivals.by_row[at]
                        or place(shadow.want[summon][2])[:2] != (p,HAND)
                        or shadow.want[summon+2][3] not in (5,0x4005)):
                    return None
            uid = hand[marked]
            hand_slots[uid] = marked
        else:
            return None
        if uid in group:
            return None
        group.append(uid)
    move, announce, success = shadow.want[summon:summon+3]
    _, _, src, dst, name = move
    if (move[:2] != ["CardMove",3 << 16] or not name or place(dst)[0] != p
            or place(dst)[1] >= 7 or place(dst)[2] or not dst >> 14 & 1
            or announce != ["RunSpSummon",dst,0,0,name]
            or success[:3] != ["CutinSuccess",p,0] or success[4] != name):
        return None
    if highlighted and place(src)[:2] == (p,HAND):
        hand, index = shadow.pile(p,HAND), place(src)[2]
        # The summon address also follows all payments. Its original
        # slot can be different even when every remaining name is equal.
        left = [u for u in hand if u not in hand_slots]
        if (index >= len(left) or len(hand) != len(set(hand)) or not all(hand)
                or set(hand).intersection(grave) or shadow.card(left[index]) != name):
            return None
        if hand_slots and (src != p | HAND<<1 | index<<6 or shadow.whose(summon) != left[index]
                           or any(u & 1 != p for u in hand)):
            return None
        if all_hand and (shadow.real(left[index])!=name or len(hand)!=shadow.e("DuelGetCardNum",p,HAND)):
            return None
    elif highlighted:
        active = current(shadow,summon)
        remaining = [u for u in grave if u not in group]
        if (not active or active in group or not exposed(src)
                or place(src)[:2] != (p,GRAVE) or shadow.arrivals.by_row[summon][1:] != (p,GRAVE,name)
                or active not in remaining or src!=(p | GRAVE<<1 | remaining.index(active)<<6 | 1<<14)):
            return None
    elif src != p | EXTRA << 1 or name not in EXTRA_MONSTERS:
        return None
    return group, hand_slots


def material_conflict(s, menu, group, old, new):
    """Read the exact observed prefix in order. No alternative pick
    or permutation is simulated. The hand slot must be incompatible
    at the point where it was selected, not at an earlier menu."""
    e, expected = s.e, ("RunList",s.him,39,0)
    if e.waiting != (*expected,s.him):
        return False
    def advance(uid, items):
        idx = next((i for i,x in enumerate(items) if x[1] == uid),None)
        if idx is None:
            return None
        calls = d.submit(e,"RunList",39,dict(api="list",args=[idx]))
        seen = []
        if (d.after(e,calls,seen) != expected or seen != [expected] or e.waiting != (*expected,s.him)):
            return None
        result = e.list()
        if result != dict(menu,items=result["items"]):
            return None
        return result["items"]

    cut = group.index(old)
    with d.aside(e):
        items = menu["items"]
        for uid in group[:cut]:
            remaining = advance(uid,items)
            if remaining is None:
                return False
            if remaining != [x for x in items if x[1] != uid]:
                # The public material may also remove the other copy.
                if (s.first(s.card(uid)) != s.first(s.card(old))
                        or remaining != [x for x in items if x[1] not in (uid,old)]):
                    return False
            items = remaining
        available = {x[1] for x in items}
        if new not in available or not set(group[cut+1:]) <= available:
            return False
        if old not in available:
            return True
        # If the hand slot is still offered, its selection has to
        # exclude the very next public material, in that order.
        if cut+1 >= len(group):
            return False
        following = group[cut+1]
        return (s.first(s.card(old)) == s.first(s.card(following))
                and advance(old,items) == [x for x in items if x[1] not in (old,following)])


def paid_prefix(s, group, *, waiting=None):
    """Count confirmed consecutive selections. None means a conflict,
    zero means this menu has no receipt yet."""
    p, picks = s.him, []
    if waiting is None:
        waiting = s.waiting
    for point in reversed(s.stack):
        if (point.cursor,point.next,point.waiting) != (s.cursor,s.next,waiting):
            break
        if (point.why != f"RunList {p} 39" or not 1 <= point.n <= len(point.ways) or not point.offer
                or not all(point.offer) or len(set(point.offer)) != len(point.offer)):
            return None
        calls = point.ways[point.n-1]
        if not calls or len(calls[-1]) != 2:
            return None
        index = calls[-1][1]
        if (type(index) is not int or not 0 <= index < len(point.offer)
                or calls != [("DuelDlgSetResult",1),("DuelListSetCardExData",index,1),("DuelListSetIndex",index)]
                or point.offer.count(point.offer[index]) != 1):
            return None
        picks.append(point.offer[index])
    if picks[::-1] == group[:len(picks)]:
        return len(picks)
    return None


def previous_hand_reveal(s, uid, way, before):
    """A reservation for a known deck exit can survive its delivery.
    The item must actually have arrived and been exposed in this hand."""
    for i in range(before-1,0,-1):
        if s.uids[i] != uid:
            continue
        row = s.want[i]
        move = s.want[i-1]
        # A reserved deck card must have completed that deck exit. A
        # separately known card can have returned from either exposed pile.
        if move[2] == s.him | DECK<<1:
            if move[1] != 11<<16 or move[4] not in (0,s.card(uid)):
                return False
        elif (uid in s.held or place(move[2])[0] != s.him or not move[2] >> 14 & 1
              or place(move[2])[1] not in (GRAVE,OUT)
              or move[1] or move[4] != s.card(uid)
              or s.arrivals.by_row.get(i-1,(0,))[1:] != (*place(move[2])[:2],move[4])):
            return False
        return (row[0] == "CardLockon" and row[1] == s.him and row[2] & 255 == HAND
                and row[3:] == [2,s.card(uid)] and s.uids[i-1] == uid and move[0] == "CardMove"
                and move[3] == s.him | HAND<<1 | (row[2]>>8)<<6
                and s.book.of[s.book.about[i]] == way and s.book.of[s.book.about[i-1]] == way)
    return False


def concealed_hand(s, question, size):
    """Every packet of the observed window must agree that the opponent
    has this many cards and has disclosed no hand slots."""
    if not question.get("said"):
        return False
    for packet in question["said"]:
        board = packet["frame"]["board"]
        if (board["my_player"] != s.me or board["counts"][s.him][HAND] != size
                or packet["facts"].get("hand") != []
                or any(c["player"] == s.him and c["locate"] == HAND and (c["card_id"] or c.get("face_up"))
                       for c in board["cards"])):
            return False
    return True


def pending_material(s, at):
    """Grant eligibility to one anonymous back, without moving it.
    Only a subsequent material menu can confirm the slot it pays from."""
    p = s.him
    if (not at or at != s.cursor or not 0 < s.next < len(s.asked)
            or s.asked[s.next-1]["end"] != at or not at < len(s.want)
            or s.want[at][0] != "CardLockon"
            or s.want[at][3] != 1 or s.public.activating or s.public.locked or s.e("DuelWhichTurnNow") != p
            or s.public.said not in (dict(text=275,mix=[]),dict(text=78,mix=[]))
            or not (proof := material_group(s,opening=True))):
        return False
    group,slots = proof
    q = s.asked[s.next]
    n = len(group)
    summon = at+2*n+1
    if not slots or summon+3 != q["end"] or not q.get("said"):
        return False
    move = s.want[summon]
    source, dest = move[4],place(move[3])
    pile,hand = s.pile(p,GRAVE),s.pile(p,HAND)
    left = [u for u in pile if u not in group]
    from_hand = place(move[2])[:2] == (p,HAND)
    if not from_hand and s.want[at-1]!=["HandShuffle",p,0,0,0]:
        return False
    if from_hand:
        # The hand receipt is anonymous even when a previous disclosure
        # was assigned to this slot. The other material and the caller
        # have independent public identities, including the compacted
        # position of the caller after the hand payment.
        caller = s.whose(summon)
        if (n != 2 or len(slots) != 1 or group[1] not in slots or group[0] not in pile
                or not caller or caller in slots or caller not in hand or s.real(caller) != source
                or source in EXTRA_MONSTERS or s.card(group[0]) in EXTRA_MONSTERS
                or s.want[summon+2][3] not in (5,0x4005)):
            return False
        if any(s.e("DuelGetCardFace",p,HAND,i) & 255 for i in range(len(hand))):
            return False
        for index in range(s.next-1,-1,-1):
            earlier = s.asked[index]
            if earlier["end"] != at:
                break
            if not concealed_hand(s,earlier,len(hand)):
                return False
        if not concealed_hand(s,q,len(hand)-len(slots)-1):
            return False
    else:
        caller = current(s,summon)
        if (len(slots) < 2 or n-len(slots) < 2
                or not caller or caller not in left or place(move[2]) != (p,GRAVE,left.index(caller))
                or PRINTED.get(source,(0,))[0] & 0x2000001 != 0x2000001
                or s.want[summon+2] != ["CutinSuccess",p,0,5,source]):
            return False
    if (dest[1] >= 5 or s.e("DuelGetCardNum",p,dest[1])
            or set(pile).intersection(hand) or any(not u or u & 1 != p for u in hand+pile)):
        return False
    packet = q["said"][0]
    frame,facts = packet["frame"],packet["facts"]
    board = frame["board"]
    counts = board["counts"][p]
    # material_group verified each named grave exit and its actual
    # destination. A concealed hand exit always goes to the main Deck.
    returned_extra = sum(place(row[3])[1]==EXTRA for row in s.want[at+n:at+2*n])
    if (q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or facts.get("hand") != [] or facts.get("chain") != [] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or board["turn_player"] != p or board["turn"] != s.e("DuelGetTurnNum")
            or board["phase"] != s.e("DuelGetCurrentPhase") or counts[dest[1]] != 1
            or [(x["index"],x["card_id"],x["face_up"] is True) for x in board["cards"]
                if (x["player"],x["locate"]) == dest[:2]] != [(0,source,True)]
            or s.e("DuelGetCardNum",p,HAND) != len(hand) or s.e("DuelGetCardNum",p,GRAVE) != len(pile)
            or counts[HAND] != len(hand)-len(slots)-int(from_hand)
            or counts[DECK] != s.e("DuelGetCardNum",p,DECK)+n-returned_extra
            or counts[EXTRA] != s.e("DuelGetCardNum",p,EXTRA)+returned_extra
            or any(s.e("DuelGetHandCardOpen",p,i) & 255 for i in range(len(hand)))
            or not visible_order(s,packet,p,GRAVE,[u for u in left if u != caller])):
        return False
    refs = [[k,s.arrivals.by_row[k][0]] for k in range(at+n,summon+1) if k in s.arrivals.by_row]
    if (len(refs) != n-len(slots)+int(not from_hand)
            or [r for r in facts.get("pile_refs",()) if at <= r[0] < q["end"]] != refs):
        return False
    if from_hand:
        return shuffled_payment(s,at,caller,group,slots,hand,group[1])
    # All other materials are distinct monsters of the summoner's
    # series. This proposes a candidate only. The material menu below
    # must exclude the spell or trap and include the anonymous back.
    wrong = [u for u in slots if CARD_TYPES.get(s.card(u)) in (2,4)]
    free = [u for u in hand if s.loose(u)]
    if len(wrong) != 1 or len(free) != 1:
        return False
    old = wrong[0]
    names,groups = set(),SERIES.get(source,frozenset())
    for u in group:
        if u == old:
            continue
        name = s.card(u)
        if (CARD_TYPES.get(name) != 1 or s.first(name) in names
                or u in slots and (s.real(u) != name or name in EXTRA_MONSTERS)):
            return False
        groups = groups.intersection(SERIES.get(name,()))
        names.add(s.first(name))
    if len(names) != n-1 or len(groups) != 1:
        return False
    return shuffled_payment(s,at,caller,group,slots,hand,old)


def ambiguous_last_hand(s,at):
    """One concealed hand slot and one Set can still be interchanged
    after their common shuffle. The announced monster effect proves
    eligibility, not which name stayed in the hand. Do not exchange or
    name them until a later observation disambiguates the locations."""
    p = s.him
    if (s.next>=len(s.asked) or at>=len(s.want) or s.want[at][0] not in ("CutinSuccess","CardHappen")
            or s.public.chain or s.public.resolving or s.public.activating or s.public.locked):
        return 0
    q = s.asked[s.next]
    end = q["end"]
    if (not 8<=end<=len(s.want) or end-at not in (2,3) or not q.get("said")
            or not s.next or s.asked[s.next-1]["end"]!=end-5):
        return 0
    shuffle = end-8
    mixed,covered,mark,move,placed,success,active,link = s.want[shuffle:end]
    source,z = move[4],place(move[3])[1]
    area = place(covered[3])[1]
    effect = active[3]>>16
    old,played = place(covered[2])[2],place(move[2])[2]
    if (not source or not effect or z>=5 or not 7<=area<=11 or old>=3 or played>=2
            or mixed!=["HandShuffle",p,0,0,0] or covered!=["CardMove",5<<16,p|HAND<<1|old<<6,p|area<<1,0]
            or mark!=["CardSet",p,area,0,0] or move!=["CardMove",2<<16,p|HAND<<1|played<<6,p|z<<1|1<<14,source]
            or placed!=["RunSummon",move[3],0,0,source] or success!=["CutinSuccess",p,0,0,source]
            or active!=["CardHappen",move[3],source,effect<<16,source] or link!=["ChainSet",257*p,z,1,source]):
        return 0
    packet = q["said"][0]
    board,facts = packet["frame"]["board"],packet["facts"]
    expected = dict(player=p,zone=z,card=source,effect=effect,number=1,state=0,now=[p,z,0],targets=[])
    if (facts.get("log_at")!=end-5 or facts.get("log")!=s.want[end-5:end] or facts.get("ask")!=q["ask"]
            or facts.get("chain")!=[expected] or facts.get("locked")!=[] or facts.get("activating") is not None
            or facts.get("resolving") is not None or not concealed_hand(s,q,1)
            or board["turn"]!=s.e("DuelGetTurnNum") or board["turn_player"]!=p or s.e("DuelWhichTurnNow")!=p
            or board["phase"] not in (2,4) or s.e("DuelGetCurrentPhase")!=board["phase"]):
        return 0
    for prior in reversed(s.asked[:s.next]):
        if prior["end"]<=shuffle:
            break
        if prior["end"] not in (shuffle+1,shuffle+3) or not concealed_hand(s,prior,3 if prior["end"]==shuffle+1 else 2):
            return 0
    hand = s.pile(p,HAND)
    if (len(hand)!=1 or s.e("DuelGetCardNum",p,HAND)!=1 or s.e("DuelGetHandCardOpen",p,0)&255
            or s.e("DuelGetCardFace",p,HAND,0)&255 or s.e("DuelGetCardNum",p,area)!=1
            or board["counts"][p][area]!=1 or s.e("DuelGetCardFace",p,area,0)&255
            or [(c["index"],c["card_id"],c["face_up"]) for c in board["cards"]
                if (c["player"],c["locate"])==(p,area)]!=[(0,0,False)]):
        return 0
    u,v,actor = hand[0],s.uid(p,area,0),s.uid(p,z,0)
    if (not u or not v or not actor or len({u,v,actor})!=3 or any(i&1!=p for i in (u,v,actor))
            or s.uid(p,HAND,0)!=u or s.e("DuelGetCardNum",p,z)!=1
            or s.uids[shuffle+1]!=v or s.uids[shuffle+3:shuffle+5]!=[actor,actor]
            or at==end-2 and s.uids[at-1]!=actor or not s.real(u) or s.real(v)
            or not s.free(v) or (at,u) in s.excluded or (at,v) in s.excluded
            or board["counts"][p][z]!=1 or not s.e("DuelGetCardFace",p,z,0)&255 or s.card(actor)!=source
            or [(c["index"],c["card_id"],c["face_up"]) for c in board["cards"]
                if (c["player"],c["locate"])==(p,z)]!=[(0,source,True)]):
        return 0
    book = s.book
    x,y = s.way(u),s.way(v)
    m = s.mixed(x,y)
    if m is None or book.shuffles[m][0]!=shuffle:
        return 0
    stays = list(book.shuffles[m][1])
    if len(stays)!=3 or len(set(stays))!=3 or book.about[shuffle+1]!=stays.pop(old):
        return 0
    if (book.about[shuffle+3]!=stays.pop(played) or book.of[stays[0]]!=x or book.of[book.about[shuffle+1]]!=y
            or s.owner(x)!=u or s.owner(y)!=v or s.owner(book.of[book.about[shuffle+3]])!=actor):
        return 0
    i,j = book.cut(x,m),book.cut(y,m)
    a,b = book.ways[x],book.ways[y]
    anonymous = b[:j]+a[i:]
    if (any(book.name[k] or k in book.confirmed_names for k in a[i:]+b[j:])
            or any(book.kind[k] or book.never.get(k) or k in book.confirmed_names for k in anonymous)
            or not book.sound(a[:i]+b[j:]) or not book.sound(anonymous)):
        return 0
    return u


def continuous_hand(s,shuffle,at,size):
    """Prove this hand remained concealed, at the same addresses,
    through intervening responses by either player."""
    p = s.him
    if not 0<=shuffle<at or s.want[shuffle]!=["HandShuffle",p,0,0,0]:
        return False
    for view,a,b,c,_ in s.want[shuffle+1:at]:
        if (view in ("TurnChange","PhaseChange","DuelEnd")
                or view in ("HandShuffle","HandOpen") and a&1==p
                or view in ("CardMove","CardSwap") and (p,HAND) in (place(b)[:2],place(c)[:2])
                or view in ("CardHappen","CardFlipTurn") and place(a)[:2]==(p,HAND)
                or view=="CardLockon" and (a&1,b&255)==(p,HAND)):
            return False
    for previous in reversed(s.asked[:s.next]):
        if previous["end"]<=shuffle:
            break
        if previous["end"]>at or not concealed_hand(s,previous,size):
            return False
    return True


def shuffled_payment(s,at,caller,group,slots,hand,old):
    """A back may stand for another only across their shared shuffle.
    Both histories must remain valid. Select the first unconstrained
    slot in hand order, independently of its private placeholder."""
    if (s.stay.get(old,-1) >= at or old in s.held or not s.real(old) or s.real(old) != s.card(old)):
        return False
    book,n = s.book,len(group)
    mark = at+group.index(old)
    stay = book.about[mark]
    if not stay or (m := book.mixed[stay]) is None:
        return False
    shuffle,stays = book.shuffles[m]
    if (not continuous_hand(s,shuffle,at,len(hand)) or len(stays) != len(hand) or len(set(stays)) != len(hand)
            or [s.owner(book.of[t]) for t in stays] != hand
            or caller in hand and book.about[at+2*n+1] != stays[hand.index(caller)]
            or any(book.about[at+k] != stays[slots[u]] or book.about[at+n+k] != stays[slots[u]]
                   for k,u in enumerate(group) if u in slots)):
        return False
    x = book.of[stay]
    if not x or book.label(x) != s.card(old):
        return False
    a,i = book.ways[x],book.cut(x,m)
    if ((at,old) in s.excluded or any(book.name[t] or book.kind[t] or book.never.get(t) for t in a[i:])
            or caller not in hand and not previous_hand_reveal(s,old,x,shuffle)):
        return False
    for new,t in zip(hand,stays):
        y = book.of[t]
        if (new == caller or new in slots or not s.loose(new) or s.card(new) != MONSTER
                or (at,new) in s.excluded or not y or x == y or s.mixed(x,y) != m
                or book.label(y) or book.must(y) or any(book.never.get(k) for k in book.ways[y])):
            continue
        b,j = book.ways[y],book.cut(y,m)
        if book.sound(a[:i]+b[j:]) and book.sound(b[:j]+a[i:]):
            return new, old, m, x, y, caller, group, slots
    return False


def interchangeable_payment(s,m,old,new,others,hand):
    """When several candidates could have paid, do not choose a name.
    An anonymous back can represent the slot only if all possible
    assignments among these histories remain consistent after the
    same shuffle. Never add a name to the log or to the ledger."""
    book,p = s.book,s.him
    shuffle,positions = book.shuffles[m]
    if len(positions)!=len(hand) or len(set(positions))!=len(hand):
        return False
    group = {old,new} | (others & set(hand))
    histories,stays = [],set()
    for u in group:
        w = s.way(u)
        i = hand.index(u)
        if (not w or s.owner(w)!=u or s.uid(p,HAND,i)!=u or u in s.held
                or (s.cursor,u) in s.excluded or s.stay.get(u,-1)>=s.cursor
                or s.e("DuelGetHandCardOpen",p,i)&255 or s.e("DuelGetCardFace",p,HAND,i)&255
                or u!=new and (not s.real(u) or s.real(u)!=s.card(u))
                or u==new and (s.real(u) or not s.loose(u))):
            return False
        way = book.ways[w]
        stay = positions[i]
        if (stay not in way or book.mixed[stay]!=m or book.of[stay]!=w
                or any(book.name[t] or book.kind[t] or book.never.get(t)
                       or t in book.confirmed_names for t in way[way.index(stay):])):
            return False
        cut = way.index(stay)
        if (u!=new)!=any(book.name[t] or t in book.confirmed_names for t in way[:cut]):
            return False
        stays.add(stay)
        histories.append((way[:cut],way[cut:]))
    return (len(stays)==len(group) and not shown_after_shuffle(s,m,stays)
            and not any(t in stays for t in book.about[shuffle+1:s.cursor])
            and all(book.sound(a+b) for a,_ in histories for _,b in histories))


def bind_anonymous_material(s):
    """Require the exact command and remaining payment menu. A hand
    summon can offer additional cards until the grave pick is made."""
    p, at = s.him, s.cursor
    if (not s.stack or s.waiting != ("RunList",p,39,0,p) or s.e.waiting != s.waiting
            or s.public.said != dict(text=78,mix=[]) or not (proof := pending_material(s,at))):
        return False
    new,old,m,x,y,caller,group,slots = proof
    grave,hand = s.pile(p,GRAVE),s.pile(p,HAND)
    if caller in hand:
        if len(s.stack) < 2 or paid_prefix(s,group) != 1:
            return False
        offered = set(s.stack[-1].offer)
        if (new not in offered or {caller,old} & offered or not offered <= set(hand+grave)):
            return False
        previous = s.stack[-2]
        command = ("DuelComDoCommand",p,HAND,hand.index(caller),2)
        wanted = {new}
    else:
        previous = s.stack[-1]
        command = ("DuelComDoCommand",p,GRAVE,grave.index(caller)+1,2)
        wanted = set(group) - {old} | {new}
    if (previous.cursor != at or previous.next != s.next or not 1 <= previous.n <= len(previous.ways)
            or previous.waiting != ("WaitInput",s.e("DuelGetCurrentPhase"),0,2,p)
            or previous.ways[previous.n-1] != [command]):
        return False
    menu = s.e.list()
    offered = {row[1] for row in menu["items"]}
    if (menu["min"] != 1 or menu["max"] != 1 or menu["multi"] or len(menu["items"])!=len(offered)
            or not wanted<=offered or old in offered or caller in offered
            or any(not uid or uid&1!=p or not mid or uid not in hand+grave
                   or s.first(s.card(uid)) != mid or zone != (HAND if uid in hand else GRAVE)
                   for mid,uid,zone,*_ in menu["items"])):
        return False
    if offered!=wanted:
        # Other eligible cards need not be paid. Check only the already
        # observed prefix up to the missing slot. The sole anonymous
        # witness may stand there without assigning a printed identity.
        if (caller in hand or group[0]==old or not interchangeable_payment(s,m,old,new,offered-wanted,hand)
                or not material_conflict(s,menu,group,old,new)):
            return False
    s.book.trade(m,x,y)
    s.exchange(p,HAND,slots[old],hand.index(new))
    s.stats["anonymous payment bound at hand shuffle"] += 1
    return True


def returned_to_hand(s, uid, way, m):
    """A public field return names the exact instance, even without
    a separate hand disclosure. Verify the last move into this shuffle."""
    p = s.him
    shuffle,stays = s.book.shuffles[m]
    if (uid in s.held or not way or not 0 < shuffle < s.cursor or not stays
            or len(set(stays)) != len(stays) or not all(stays)
            or sum(s.book.of[t] == way for t in stays) != 1):
        return False
    # An intervening hand change would need its own slot accounting.
    for k in range(shuffle-1,-1,-1):
        row = s.want[k]
        if s.uids[k] != uid:
            if (row[0] == "HandShuffle" and row[1] == p or row[0] == "CardMove"
                    and (place(row[2])[:2] == (p,HAND) or place(row[3])[:2] == (p,HAND))):
                return False
            continue
        _,reason,src,dst,mid = row
        owner,zone,index = place(src)
        stay = s.book.about[k]
        return (row[0] == "CardMove" and not reason and mid and mid not in EXTRA_MONSTERS and mid == s.card(uid)
                and owner == p and zone < HAND and not index and src >> 14 in (1,3)
                and place(dst)[:2] == (p,HAND) and not dst >> 14
                and place(dst)[2] < len(stays)
                and stay and s.book.of[stay] == way and s.book.label(way) == mid)
    return False


def deferred_hand_payment(s,at):
    """A summon may finish entirely between two questions. At the
    second pick the preceding grave choice has a receipt, and the
    caller is the card just publicly added before the hand shuffle.
    No pre-shuffle position is assumed for the anonymous payment."""
    p = s.him
    if (at!=s.cursor or at<5 or s.next>=len(s.asked) or len(s.stack)<2
            or s.next and s.asked[s.next-1]["end"] > at-5
            or not at+8 < s.asked[s.next]["end"] <= len(s.want)
            or s.public.activating or s.public.locked or s.public.said!=dict(text=78,mix=[])
            or s.stack[-1].waiting!=("RunList",p,39,0,p)
            or not (proof:=material_group(s))):
        return None
    group,slots = proof
    if (len(group)!=2 or len(slots)!=1 or group[1] not in slots or group[0] in slots
            or paid_prefix(s,group,waiting=("RunList",p,39,0,p))!=1):
        return None
    trigger,reveal,shuffle,finish,mix = s.want[at-5:at]
    _,_,old,dest,mid = s.want[at+5]
    caller = s.whose(at+5)
    first,pick = s.stack[-2:]
    hand,grave = s.pile(p,HAND),s.pile(p,GRAVE)
    if (not caller or caller not in hand or caller in group or caller&1!=p
            or dest>>14 not in (1,3) or s.e("DuelGetCardNum",p,place(dest)[1])
            or place(old)[:2]!=(p,HAND) or not mid or s.real(caller)!=mid
            or s.uids[at-5:at-3]!=[caller,caller]
            or trigger[:3]!=["CardMove",11<<16,p|DECK<<1] or trigger[4] not in (0,mid)
            or trigger[3]!=p|HAND<<1|(len(hand)-1)<<6
            or reveal!=["CardLockon",p,(len(hand)-1)<<8|HAND,2,mid]
            or shuffle!=["DeckShuffle",p,0,0,0] or finish[0]!="ChainEnd" or finish[1]&1!=p or finish[3]!=1
            or mix!=["HandShuffle",p,0,0,0]
            or first.cursor!=at or first.next!=s.next or not 1<=first.n<=len(first.ways)
            or first.waiting!=("WaitInput",s.e("DuelGetCurrentPhase"),0,2,p)
            or first.ways[first.n-1]!=[("DuelComDoCommand",p,HAND,hand.index(caller),2)]
            or not set(pick.offer)<=set(hand+grave)
            or any(s.e("DuelGetHandCardOpen",p,i)&255 or s.e("DuelGetCardFace",p,HAND,i)&255
                   for i in range(len(hand)))):
        return None
    return shuffled_payment(s,at,caller,group,slots,hand,group[1])


def remaining_back(s,proof,offered,hand):
    """Every other remaining candidate must be accounted for by its
    own subsequent public hand exit, within the same received interval."""
    new,old,m,x,y,caller,group,slots = proof
    if (offered.get(new)!=HAND or old in offered or caller in offered
            or any(zone!=HAND for zone in offered.values())):
        return False
    q,p = s.asked[s.next],s.him
    if not q.get("said"):
        return False
    packet = q["said"][0]
    frame,facts = packet["frame"],packet["facts"]
    board = frame["board"]
    ask = q.get("ask")
    if (not ask or len(ask)!=4 or facts.get("ask")!=ask or frame["window"]!=ask[0]
            or frame["subtype"]!=(0 if ask[0]=="DuelEnd" else ask[2] if ask[0]=="RunList" else ask[1])
            or board["my_player"]!=s.me):
        return False
    _,stays = s.book.shuffles[m]
    remaining = [t for u,t in zip(hand,stays) if u not in (old,caller)]
    others = set(offered)-{new}
    moved = {}
    for n in range(s.cursor+8,s.asked[s.next]["end"]):
        view,a,b,c,mid = s.want[n]
        if view=="HandShuffle" and a&1==s.him:
            return False
        if view!="CardMove":
            continue
        if place(c)[:2]==(s.him,HAND):
            return False
        if place(b) in moved:
            if moved.pop(place(b)) != (mid,s.book.about[n]) or not b>>14&1:
                return False
        if place(c) in moved:
            return False
        if place(b)[:2]!=(s.him,HAND):
            continue
        i = place(b)[2]
        if i>=len(remaining) or remaining.pop(i)!=s.book.about[n]:
            return False
        u = s.owner(s.book.of[s.book.about[n]])
        if u in others:
            owner,z,sub = slot = place(c)
            if (not mid or s.real(u)!=mid or s.card(u)!=mid or c>>14!=1 or b>>14
                    or owner!=p or not 7<=z<HAND or sub or a!=4<<16
                    or slot in moved or CARD_TYPES.get(mid) not in (2,4)
                    or n+1>=q["end"] or s.want[n+1][:3]!=["CardHappen",c,mid]
                    or s.want[n+1][4]!=mid or s.book.about[n+1]!=s.book.about[n]):
                return False
            moved[slot] = mid,s.book.about[n]
            others.remove(u)
    if others or len(remaining)!=board["counts"][p][HAND] or facts.get("hand")!=[]:
        return False
    for slot,(mid,stay) in moved.items():
        if (board["counts"][p][slot[1]]!=1 or
                [(x["card_id"],x["face_up"] is True) for x in board["cards"]
                 if (x["player"],x["locate"],x["index"])==slot] != [(mid,True)]):
            return False
    s.book.trade(m,x,y)
    s.exchange(s.him,HAND,slots[old],hand.index(new))
    s.stats["anonymous payment after a confirmed grave pick"] += 1
    return True


def bind_remaining_material(s):
    """At the actual hand pick, earlier confirmed grave choices can
    have excluded a namesake. Preserve every earlier and later material,
    and exchange only two previously revealed cards mixed together."""
    p,at = s.him,s.cursor
    if (s.waiting != ("RunList",p,39,0,p) or not s.stack or at >= len(s.want)
            or s.stack[-1].waiting != s.waiting or s.stack[-1].cursor != at
            or s.want[at][0] != "CardLockon" or s.public.activating or s.public.locked
            or not (proof := material_group(s)) or not proof[1]):
        return False
    group,slots = proof
    cut = paid_prefix(s,group)
    if not cut or cut == len(group) or (old := group[cut]) not in slots:
        return False
    menu = s.e.list()
    if menu["min"] != 1 or menu["max"] != 1 or menu["multi"] or s.e.waiting != s.waiting:
        return False
    hand,grave = s.pile(p,HAND),s.pile(p,GRAVE)
    summon = at+2*len(group)+1
    move = s.want[summon]
    owner,zone,index = place(move[2])
    origin = hand if zone == HAND else grave
    survivors = [u for u in origin if u not in group]
    caller = s.whose(summon) if zone == HAND else current(s,summon)
    if (owner != p or zone not in (HAND,GRAVE) or index >= len(survivors)
            or survivors[index] != caller
            or s.want[summon+2] not in (["CutinSuccess",p,0,5,move[4]],
                                        ["CutinSuccess",p,0,0x4005,move[4]])):
        return False
    offered = {u:z for _,u,z,*_ in menu["items"]}
    if (old in offered or len(offered) != len(menu["items"]) or set(offered).intersection(group[:cut])
            or old & 1 != p or set(hand).intersection(grave)
            or any(offered.get(u) != (HAND if u in slots else GRAVE) for u in group[cut+1:])
            or any(not u or not name or z not in (HAND,GRAVE) or u & 1 != p
                   or u not in (hand if z == HAND else grave) or s.first(s.card(u)) != name
                   for name,u,z,*_ in menu["items"])):
        return False
    if payment := deferred_hand_payment(s,at):
        return remaining_back(s,payment,offered,hand)
    candidates = [u for u in hand if u not in slots and offered.get(u) == HAND]
    if len(candidates) != 1 or candidates[0] == caller:
        return False
    new = candidates[0]
    if zone == HAND and s.loose(new):
        return bind_anonymous_material(s)
    book,mark = s.book,at+cut
    x,y = s.way(old),s.way(new)
    stay = book.about[mark]
    if (not x or not y or not stay or book.of[stay] != x or book.about[mark+len(group)] != stay
            or (m := book.mixed[stay]) is None or s.mixed(x,y) != m):
        return False
    shuffle = book.shuffles[m][0]
    if (not 0 <= shuffle < at or s.want[shuffle] != ["HandShuffle",p,0,0,0]
            or any(s.owner(w) != u or not s.real(u) or s.real(u) != s.card(u)
                   or s.e("DuelGetHandCardOpen",p,hand.index(u)) & 255
                   or s.stay.get(u,-1) >= at
                   or not (previous_hand_reveal(s,u,w,shuffle) or returned_to_hand(s,u,w,m))
                   for u,w in ((old,x),(new,y)))):
        return False
    a,b = book.ways[x],book.ways[y]
    i,j = book.cut(x,m),book.cut(y,m)
    if (any(book.about[t] in (a[i],b[j]) for t in range(shuffle+1,at))
            or any(book.name[t] for t in a[i:]+b[j:]) or not book.sound(a[:i]+b[j:])
            or not book.sound(b[:j]+a[i:])):
        return False
    book.trade(m,x,y)
    s.exchange(p,HAND,slots[old],hand.index(new))
    s.stats["remaining hand material bound by the paid prefix"] += 1
    return True


def shown_after_shuffle(s,m,stays):
    """A public slot can repeat a name already known before shuffling.
    Such a receipt need not create a second name in the ledger."""
    for prior in reversed(s.asked[:s.next]):
        if prior["end"]<=s.book.shuffles[m][0]:
            break
        fixed = {k for side,z,k,t in prior["lies"] if (side,z)==(s.him,HAND) and t in stays}
        for seen in prior.get("said",()):
            if (any(k in fixed and name for k,name in seen["facts"].get("hand",()))
                    or any(c["player"]==s.him and c["locate"]==HAND and c["index"] in fixed and c["card_id"]
                           for c in seen["frame"]["board"]["cards"])):
                return True
    return False


def complete_hand_payment(s,group,slots,offered,caller):
    """The entire eligible hand group returns anonymously to the same
    shuffled Deck. Bind the set, not an alleged post-shuffle ordering.
    Retain both groups' relative positions and never invent a name."""
    at,p,book = s.cursor,s.him,s.book
    q = s.asked[s.next]
    n = len(group)
    play = at+2*n+1
    hand,grave = s.pile(p,HAND),s.pile(p,GRAVE)
    original = [u for u in hand if u in slots]
    eligible = [u for u in hand if offered.get(u)==HAND]
    if (len(original)!=len(eligible) or len(original)<2 or len(original)==n
            or set(original).intersection(eligible) or group[0] not in slots or caller not in grave
            or any(not s.real(u) or s.card(u)!=s.real(u) for u in hand)
            or q["end"]!=play+3 or not concealed_hand(s,q,len(hand)-len(slots))):
        return False
    # The caller is a separate numbered grave visit. The seats never
    # receive either hand card's name at its public exit.
    moves = s.want[at+n:at+2*n]
    extra = sum(place(row[3])[1]==EXTRA for row in moves)
    left = [u for u in grave if u not in group and u!=caller]
    spot = place(s.want[play][3])
    if s.e("DuelGetCardNum",*spot[:2]) or spot[2] or s.want[play][3]>>14 not in (1,3):
        return False
    refs = [[k,s.arrivals.by_row[k][0]] for k in range(at+n,play+1) if k in s.arrivals.by_row]
    for packet in q["said"]:
        f,board = packet["facts"],packet["frame"]["board"]
        counts = board["counts"][p]
        if (f.get("ask")!=q["ask"] or f.get("log_at")!=at or f.get("log")!=s.want[at:q["end"]]
                or f.get("pile_refs")!=refs or f.get("chain")!=[] or f.get("resolving") is not None
                or counts[DECK]!=s.e("DuelGetCardNum",p,DECK)+n-extra
                or counts[EXTRA]!=s.e("DuelGetCardNum",p,EXTRA)+extra
                or counts[spot[1]]!=1 or not visible_order(s,packet,p,GRAVE,left)
                or [(c["card_id"],c["face_up"],c["index"]) for c in board["cards"]
                    if (c["player"],c["locate"])==spot[:2]]!=[(s.card(caller),True,0)]):
            return False
    m = book.mixed[book.about[at]]
    if m is None:
        return False
    shuffle = book.shuffles[m][0]
    if not 0<=shuffle<at or s.want[shuffle]!=["HandShuffle",p,0,0,0]:
        return False
    prefix,tail,stays = {},{},set()
    for u in original+eligible:
        w = s.way(u)
        i = hand.index(u)
        if (not w or s.owner(w)!=u or not s.real(u) or s.real(u)!=s.card(u)
                or s.uid(p,HAND,i)!=u or u in s.held or (at,u) in s.excluded
                or s.stay.get(u,-1)>=at or s.e("DuelGetHandCardOpen",p,i)&255
                or s.e("DuelGetCardFace",p,HAND,i)&255):
            return False
        history = book.ways[w]
        cut = next((j for j,t in enumerate(history) if book.mixed[t]==m),None)
        if cut is None:
            return False
        prefix[u],tail[u] = history[:cut],history[cut:]
        entry = tail[u][0]
        if (entry in stays or len(tail[u])!=1 or book.name[entry] or book.kind[entry]
                or book.never.get(entry) or entry in book.confirmed_names
                or u in slots and book.about[at+group.index(u)]!=entry
                or not any(book.name[t] or t in book.confirmed_names for t in prefix[u])
                or not book.sound(history)):
            return False
        stays.add(entry)
    if (shown_after_shuffle(s,m,stays) or any(t in stays for t in book.about[shuffle+1:at])
            or any(not book.sound(prefix[a]+tail[b]) or not book.sound(prefix[b]+tail[a])
                   for a in original for b in eligible)):
        return False
    # All pairings are equivalent. Select in stable hand order, once.
    for a,b in zip(original,eligible):
        book.trade(m,s.way(a),s.way(b))
        s.exchange(p,HAND,slots[a],hand.index(b))
    s.stats["full hidden hand group returned to shuffled deck"] += 1
    return True


def shuffled_material_gap(s,proof):
    """If a whole payment leaves exactly one back, preserve the previously
    revealed card until the actual material menu establishes its eligibility.
    The other hand slots must have survived the same observed shuffle."""
    group,slots = proof
    p,at = s.him,s.cursor
    if (len(slots)<2 or not getattr(s,"stack",None)
            or s.public.activating or s.public.locked):
        return
    hand = s.pile(p,HAND)
    if len(hand)!=len(slots)+1 or len(hand)!=len(set(hand)) or not set(slots)<set(hand):
        return
    disclosed = [u for u in slots if s.real(u)]
    if len(disclosed)!=1:
        return
    old, = disclosed
    if s.real(old)!=s.card(old):
        return
    new, = set(hand)-set(slots)
    play = at+2*len(group)+1
    if (not s.loose(new) or s.card(new)!=MONSTER
            or not grave_summon_command(s,at,play,s.asked[s.next]["end"])):
        return
    q = s.asked[s.next]
    if not concealed_hand(s,q,len(hand)-len(slots)):
        return
    # Do not attribute a later disclosure, draw, or different payment
    # to this group. A turn can end without another player prompt.
    for view,a,b,c,_ in s.want[play+3:q["end"]]:
        if (view in ("HandShuffle","HandOpen") and a&1==p
                or view in ("CardHappen","CardFlipTurn") and place(a)[:2]==(p,HAND)
                or view=="CardLockon" and (a&1,b&255)==(p,HAND)
                or view in ("CardMove","CardSwap") and (p,HAND) in (place(b)[:2],place(c)[:2])):
            return
    book = s.book
    x,y = s.way(old),s.way(new)
    if not x or not y or (m:=s.mixed(x,y)) is None:
        return
    shuffle,stays = book.shuffles[m]
    if (not 0<shuffle<at or s.want[shuffle]!=["HandShuffle",p,0,0,0]
            or not previous_hand_reveal(s,old,x,shuffle)
            or s.stay.get(old,-1)>=at or old in s.shown
            or len(set(stays))!=len(stays) or not all(stays)):
        return
    if old in s.held:
        reservations = [i for i,u in getattr(s,"held_by_row",{}).items() if u==old]
        if not reservations or any(not 0<=i<shuffle or s.uids[i]!=old for i in reservations):
            return
    # A different card can have left this hand in the meantime. Delete
    # only a public, numbered exit at its then-current position.
    remaining = list(stays)
    for i in range(shuffle+1,at):
        view,a,b,c,mid = s.want[i]
        if (view in ("TurnChange","PhaseChange","DuelEnd")
                or view in ("HandShuffle","HandOpen") and a&1==p
                or view in ("CardHappen","CardFlipTurn") and place(a)[:2]==(p,HAND)
                or view=="CardLockon" and (a&1,b&255)==(p,HAND)
                or view=="CardSwap" and (p,HAND) in (place(b)[:2],place(c)[:2])):
            return
        if view=="CardMove":
            if place(c)[:2]==(p,HAND):
                return
            if place(b)[:2]==(p,HAND):
                j = place(b)[2]
                uid = s.uids[i]
                if (not mid or not c>>14&1 or j>=len(remaining) or not uid or uid&1!=p
                        or uid in hand or remaining[j]!=book.about[i]
                        or s.owner(book.of[remaining[j]])!=uid or s.card(uid)!=mid):
                    return
                remaining.pop(j)
    if (len(remaining)!=len(hand) or shown_after_shuffle(s,m,set(remaining))
            or [s.owner(book.of[t]) for t in remaining]!=hand):
        return
    for i,u in enumerate(hand):
        t,w = remaining[i],s.way(u)
        if (not w or w!=book.of[t] or s.uid(p,HAND,i)!=u or u&1!=p or (at,u) in s.excluded
                or book.mixed[t]!=m or book.ways[w][-1]!=t or book.name[t] or book.kind[t]
                or t in book.confirmed_names or book.never.get(t)
                or s.e("DuelGetHandCardOpen",p,i)&255 or s.e("DuelGetCardFace",p,HAND,i)&255
                or u!=old and (not s.loose(u) or book.must(w) or any(book.never.get(a) for a in book.ways[w]))):
            return
        if u in slots:
            mark = at+group.index(u)
            if slots[u]!=i or book.about[mark]!=t or book.about[mark+len(group)]!=t:
                return
    a,b = book.ways[x],book.ways[y]
    i,j = book.cut(x,m),book.cut(y,m)
    if book.sound(a[:i]+b[j:]) and book.sound(b[:j]+a[i:]):
        return old,new,m,x,y


def bind_material_gap(s,group,slots,menu):
    """The actual list, not an assumed card type, rules out the old
    placement. Commit the one remaining permutation of concealed slots."""
    gap = shuffled_material_gap(s,(group,slots))
    if not gap or menu["min"]!=1 or menu["max"]!=1 or menu["multi"]:
        return False
    old,new,m,x,y = gap
    offered = {u:zone for _,u,zone,*_ in menu["items"]}
    required = {u:HAND if u in slots else GRAVE for u in group}
    del required[old]
    required[new] = HAND
    temporary = material_classes(s,s.cursor)
    if (old in offered or len(offered)!=len(menu["items"])
            or any(not mid or not uid or uid&1!=s.him or zone not in (HAND,GRAVE)
                   or uid not in s.pile(s.him,zone) or mid not in (s.first(s.card(uid)),temporary.get(uid))
                   for mid,uid,zone,*_ in menu["items"])
            or current(s,s.cursor+2*len(group)+1) in offered
            or any(offered.get(u)!=zone for u,zone in required.items())
            or {u for u,z in offered.items() if z==HAND}!=set(s.pile(s.him,HAND))-{old}):
        return False
    s.book.trade(m,x,y)
    s.exchange(s.him,HAND,slots[old],s.pile(s.him,HAND).index(new))
    s.stats["sole remaining hand card fixed by material list"] += 1
    return True


def bind_group_hand(s,group,slots):
    """Bind one missing hand member using the whole public group.

    Another selected member cannot be its substitute. Prior disclosures
    and a shared shuffle must leave exactly one admissible exchange
    before we replay the already confirmed prefix in isolation.
    """
    p,at = s.him,s.cursor
    if (not s.stack or s.waiting!=("RunList",p,39,0,p) or s.e.waiting!=s.waiting
            or s.public.said!=dict(text=78,mix=[]) or len(slots)<2 or len(group)<3):
        return False
    hand,grave = s.pile(p,HAND),s.pile(p,GRAVE)
    play = at+2*len(group)+1
    move = s.want[play]
    who,z,i = place(move[2])
    origin = hand if z==HAND else grave
    left = [u for u in origin if u not in group]
    caller = s.whose(play) if z==HAND else current(s,play)
    if (who!=p or z not in (HAND,GRAVE) or not caller or i>=len(left) or left[i]!=caller
            or caller&1!=p or s.card(caller)!=move[4] or set(hand).intersection(grave)
            or s.want[play+2][3] not in (5,0x4005)
            or len(hand)!=s.e("DuelGetCardNum",p,HAND) or len(grave)!=s.e("DuelGetCardNum",p,GRAVE)):
        return False
    command = ("DuelComDoCommand",p,z,origin.index(caller)+(z==GRAVE),2)
    prev = s.stack[-1]
    if (prev.next!=s.next or prev.cursor!=at or not 1<=prev.n<=len(prev.ways)
            or prev.waiting!=("WaitInput",2,0,2,p) and prev.waiting!=("WaitInput",4,0,2,p)
            or prev.ways[prev.n-1]!=[command]):
        return False
    menu = s.e.list()
    if bind_material_gap(s,group,slots,menu):
        return True
    offered = {u:zone for _,u,zone,*_ in menu["items"]}
    missing = [u for u in group if u not in offered]
    if (not missing or any(u not in slots for u in missing) or menu["min"]!=1 or menu["max"]!=1 or menu["multi"]
            or len(offered)!=len(menu["items"]) or caller in offered
            or any(not u or not name or u&1!=p or zone not in (HAND,GRAVE) or s.first(s.card(u))!=name
                   or u not in (hand if zone==HAND else grave) for name,u,zone,*_ in menu["items"])):
        return False
    book = s.book
    used = set()
    for offset,u in enumerate(group):
        if u not in slots:
            continue
        evidence = book.about[at+offset]
        w = s.way(u)
        if (not evidence or evidence in used or book.about[at+offset+len(group)]!=evidence
                or not w or book.of[evidence]!=w or s.owner(w)!=u or s.uid(p,HAND,slots[u])!=u):
            return False
        used.add(evidence)
    if len(missing)>1:
        return (len(missing)==len(slots) and complete_hand_payment(s,group,slots,offered,caller))
    old, = missing
    mark = at+group.index(old)
    stay,x = book.about[mark],s.way(old)
    if (not stay or not x or book.of[stay]!=x or book.about[mark+len(group)]!=stay
            or (m:=book.mixed[stay]) is None):
        return False
    shuffle = book.shuffles[m][0]
    if not 0<=shuffle<at or s.want[shuffle]!=["HandShuffle",p,0,0,0]:
        return False

    def known(u,w):
        return (w and s.owner(w)==u and s.real(u) and s.real(u)==s.card(u) and u not in s.held
                and (at,u) not in s.excluded and s.stay.get(u,-1)<at and s.uid(p,HAND,hand.index(u))==u
                and not s.e("DuelGetHandCardOpen",p,hand.index(u))&255
                and not s.e("DuelGetCardFace",p,HAND,hand.index(u))&255)

    if not known(old,x):
        return False
    candidates = []
    for new in hand:
        if new in slots or new==caller or offered.get(new)!=HAND:
            continue
        y = s.way(new)
        if not known(new,y) or s.mixed(x,y)!=m:
            continue
        a,b = book.ways[x],book.ways[y]
        first,second = book.cut(x,m),book.cut(y,m)
        if (first>=len(a) or second>=len(b) or a[first]!=stay
                or any(book.name[t] for t in a[first:]+b[second:])
                or shown_after_shuffle(s,m,(a[first],b[second]))
                or any(book.about[t] in (a[first],b[second]) for t in range(shuffle+1,at))
                or not book.sound(a[:first]+b[second:]) or not book.sound(b[:second]+a[first:])):
            continue
        candidates.append((new,y))
    if len(candidates)!=1:
        return False
    (new,y), = candidates
    # At the first pick the actual offer is already the full proof.
    if group[0]!=old and not material_conflict(s,menu,group,old,new):
        return False
    book.trade(m,x,y)
    s.exchange(p,HAND,slots[old],hand.index(new))
    s.stats["multiple hand materials bound by a shared shuffle"] += 1
    return True


def bind_shuffled_material(s):
    """One hand slot pays alongside a fully identified grave group.
    Match only previously revealed cards mixed in one hand shuffle.
    No identity is assigned to an anonymous card."""
    if (not (proof := material_group(s)) or not proof[1]
            or s.public.activating or s.public.locked):
        return False
    group, slots = proof
    if len(slots)>1:
        return bind_group_hand(s,group,slots)
    old, index = next(iter(slots.items()))
    p, book = s.him, s.book
    mark = s.cursor+group.index(old)
    stay = book.about[mark]
    m = book.mixed[stay]
    if (not stay or m is None or book.about[mark+len(group)] != stay
            or not 0 <= book.shuffles[m][0] < s.cursor
            or s.want[book.shuffles[m][0]][:2] != ["HandShuffle",p]):
        return False
    hand = s.pile(p,HAND)
    grave = set(group)-{old}
    menu = s.e.list()
    if menu["min"] != 1 or menu["max"] != 1 or menu["multi"]:
        return False
    offered = {uid:zone for name,uid,zone,*_ in menu["items"]}
    if (len(offered) != len(menu["items"]) or any(offered.get(u) != GRAVE for u in grave)
            or any(not u or not name or zone not in (HAND,GRAVE)
                   or (zone == HAND) != (u in hand) or s.first(s.card(u)) != name
                   for name,u,zone,*_ in menu["items"])):
        return False
    candidates = [u for u in hand if u != old and offered.get(u) == HAND]
    if len(candidates) != 1:
        return False
    new = candidates[0]
    summon = s.cursor+2*len(group)+1
    if place(s.want[summon][2])[:2] == (p,HAND) and new == s.whose(summon):
        return False
    x, y = s.way(old),s.way(new)
    if (not x or not y or book.of[stay] != x or s.mixed(x,y) != m
            or any(s.owner(w) != u or not s.real(u) or s.real(u) != s.card(u)
                   or s.e("DuelGetHandCardOpen",p,hand.index(u)) & 255
                   or u in s.held or s.stay.get(u,-1) >= s.cursor
                   for u,w in ((old,x),(new,y)))):
        return False
    i,j = book.cut(x,m),book.cut(y,m)
    a,b = book.ways[x],book.ways[y]
    if (any(book.name[k] for k in a[i:]+b[j:]) or not book.sound(a[:i]+b[j:])
            or not book.sound(b[:j]+a[i:])):
        return False
    if not material_conflict(s,menu,group,old,new):
        return False
    book.trade(m,x,y)
    s.exchange(p,HAND,index,hand.index(new))
    s.stats["shuffled hand material bound by public group"] += 1
    return True


def drawn_material(s, proof, uid, index):
    """An anonymous draw can still have a reservation for a later
    disclosure. Admission as the exact publicly paid material neither
    assigns a name nor frees that reservation for a different card."""
    at, p = s.cursor, s.him
    if (not at or s.next >= len(s.asked) or uid not in s.held or not s.free(uid) or s.card(uid) != MONSTER
            or s.stay.get(uid,-1) >= at or s.uid(p,HAND,index) != uid
            or not (way := s.way(uid)) or s.owner(way) != uid):
        return False
    group, slots = proof
    mark = at + group.index(uid)
    book = s.book
    stay = book.about[mark]
    if (not stay or slots[uid] != index or book.of[stay] != way
            or book.mixed[stay] is not None or book.name[stay]
            or book.about[mark+len(group)] != stay):
        return False
    start = s.asked[s.next-1]["end"] if s.next else 0
    if not 0 <= start < at:
        return False
    hand = list(s.pile(p,HAND))
    if (not 0 <= index < len(hand) or hand[index] != uid or len(hand) != len(set(hand))
            or any(not u or u & 1 != p for u in hand)):
        return False
    for i in range(at-1, start-1, -1):
        row = s.want[i]
        if row[0] == "HandShuffle" and row[1] & 1 == p:
            return False
        moved = s.uids[i]
        if moved == uid:
            return (hand and hand[-1] == uid
                    and row == ["CardMove",9<<16,p | DECK<<1,p | HAND<<1 | (len(hand)-1)<<6,0]
                    and s.book.about[i] == stay)
        if row[0] == "CardMove":
            # Reconstruct all slots in reverse, including movements on
            # the far side of the candidate and the two adjacent draws.
            player, zone, old = place(row[2])
            owner, target, new = place(row[3])
            if (owner,target) == (p,HAND):
                if new >= len(hand) or hand.pop(new) != moved:
                    return False
            if (player,zone) == (p,HAND):
                if not moved or moved & 1 != p or old > len(hand) or moved in hand or len(hand) >= 256:
                    return False
                hand.insert(old,moved)
    return False


def anonymous_hand_return(s,proof,u):
    """A concealed hand payment can have been set in the back row.
    That history alone cannot overrule the actual payment. The numbered
    grave departures, caller, and compacted hand slot must all agree."""
    group,slots = proof
    p,at = s.him,s.cursor
    n = len(group)
    if (len(slots)!=1 or u not in slots or n<3 or group[-1]!=u
            or not (pair:=getattr(s,"arrivals",None)) or s.next>=len(s.asked)
            or s.asked[s.next]["end"]!=at+2*n+4 or not s.asked[s.next].get("said")
            or s.want[at+n-1]!=["CardLockon",p,slots[u]<<8 | HAND,1,0]
            or s.want[at+2*n-1]!=["CardMove",0,1<<14 | slots[u]<<6 | HAND<<1 | p,p | DECK<<1,0]):
        return False
    call = at+2*n+1
    source = current(s,call)
    if not source or source in group or place(s.want[call][2])[:2]!=(p,GRAVE):
        return False
    packet = s.asked[s.next]["said"][0]
    board,f = packet["frame"]["board"],packet["facts"]
    dst,mid = s.want[call][3:]
    _,z,_ = place(dst)
    extra = sum(place(r[3])[1]==EXTRA for r in s.want[at+n:at+2*n])
    counts = board["counts"][p]
    survivors = [v for v in s.pile(p,GRAVE) if v!=source and v not in group]
    if (board["my_player"]!=s.me or f.get("log_at")!=at or f.get("log")!=s.want[at:call+3]
            or s.want[call+2]!=["CutinSuccess",p,0,5,mid]
            or s.e("DuelGetCardNum",p,z) or counts[z]!=1
            or [(x["index"],x["card_id"],x["face_up"]) for x in board["cards"]
                if (x["player"],x["locate"])==(p,z)]!=[(0,mid,True)]
            or counts[EXTRA]!=s.e("DuelGetCardNum",p,EXTRA)+extra
            or counts[DECK]!=s.e("DuelGetCardNum",p,DECK)+n-extra
            or not visible_order(s,packet,p,GRAVE,survivors)
            or f.get("hand")!=[] or board["counts"][p][HAND]!=len(s.pile(p,HAND))-1):
        return False
    for i,member in enumerate(group[:-1]):
        stamp = pair.by_row.get(at+n+i)
        if not stamp or stamp!=s.seat.stays.get(member) or stamp!=pair.raised.get(at+i):
            return False
    return True


def material_classes(shadow, at):
    """Do not collapse different hidden payments into a single filler
    name. The normal representatives are temporary in the private check."""
    if not (members := shadow.anonymous_materials(at)) or len(members) < 2:
        return {}
    normal = sorted({shadow.first(x) for x in LEVEL_CLASSES.get(MONSTER,{}).values()}-{shadow.first(MONSTER)})
    if len(normal) >= len(members)-1 and all(shadow.card(u) == MONSTER for u in members):
        return dict(zip(members[1:],normal))
    return {}


def material(shadow, cards, taken):
    """A contradicted mixed payment returns False. None leaves other
    group types and a completed selection to the ordinary handler."""
    if not (proof := material_group(shadow)):
        return None
    group, hand_slots = proof
    mixed = bool(hand_slots) and any(r[0]=="CardLockon" and r[2]&255<HAND
                                     for r in shadow.want[shadow.cursor:shadow.cursor+len(group)])
    missing = False if mixed else None
    if list(taken) != group[:len(taken)]:
        return missing
    if len(taken) == len(group):
        return None
    expected = group[len(taken)]
    indices = [i for i, item in enumerate(cards) if item[1] == expected]
    if len(indices) == 1:
        item = cards[indices[0]]
        mark = shadow.want[shadow.cursor+len(taken)]
        zone = mark[2]&255 if mark[0]=="CardLockon" and mark[3]==1 else GRAVE
        if item[2] != zone or (expected in hand_slots)!=(zone==HAND):
            return missing
        if (item[0] == shadow.card(expected) or expected in hand_slots
                and item[0] and material_classes(shadow,shadow.cursor).get(expected) == item[0]):
            return indices[0]
    return missing


def departing_copy(s, p, zone, name, pile, options, same):
    """Resolve one already identified printing among legal copies.

    A move can show its old position only after MD has raised the
    departing card to the top. The public stay is stronger evidence
    than any later pile ordering. A header is never a card.
    """
    if (zone not in (GRAVE, OUT) or not name or not getattr(s, "arrivals", None)
            or s.next >= len(s.asked) or len(pile) < 2):
        return None
    at, end = s.cursor, s.asked[s.next]["end"]
    start = s.asked[s.next-1]["end"] if s.next else 0
    if not 0 <= start <= at < end <= len(s.want):
        return None
    view, _, old, dest, card = s.want[at]
    if (view != "CardMove" or card != name or not exposed(old)
            or place(old) != (p, zone, len(pile)-1) or place(dest)[:2] == (p, zone)
            or len(set(pile)) != len(pile) or not all(pile)
            or not (uid := current(s, at)) or uid not in pile or uid & 1 != p
            or s.arrivals.by_row[at][1:] != (p, zone, name)
            or len(pile) != s.e("DuelGetCardNum", p, zone) or s.uid(p, zone, pile.index(uid)) != uid):
        return None
    # A group may have selected an earlier copy already. Do not let
    # its first payment identify a later, different member.
    for point in reversed(getattr(s, "stack", ())):
        if point.cursor != at:
            break
        if not point.n:
            continue
        for call in point.ways[point.n-1] or ():
            if (call[0] == "DuelComDoCommand" and call[-1] == 12
                    and call[1:4] == (p, zone, pile.index(uid)+1)):
                return None
            if (call[0] == "DuelListSetCardExData" and call[2] > 0 and point.offer
                    and 0 <= call[1] < len(point.offer) and point.offer[call[1]] == uid):
                return None
    for event in s.want[at+1:end]:
        if event[0] in ("ChainSet", "ChainRun", "ChainEnd", "PhaseChange", "TurnChange"):
            break
        if event[0] == "CardMove" and event[4] == name and place(event[2])[:2] == (p, zone):
            return None
    return menu_instance(options, same, name, uid, p, zone, pile)


def selected_departure(shadow, cards, start, stop, multi):
    """A revival identifies the selected public stay directly. Some
    costs first remove the activating card, which is not a choice."""
    _, how, old, new, name = shadow.want[start]
    p, zone, top = place(old)
    if (zone not in (GRAVE, OUT) or not exposed(old) or not name or not (uid := current(shadow, start))
            or top >= len(shadow.pile(p, zone)) or shadow.arrivals.by_row[start][1:] != (p, zone, name)):
        return None
    if not multi and how == 3 << 16:
        if (place(new)[1] >= 7 or place(new)[2] or not new >> 14 & 1 or start+1 >= stop
                or shadow.want[start+1] != ["RunSpSummon", new, 0, 0, name]):
            return None
    elif not multi and not how and zone == GRAVE:
        # An equip instruction moves the exact listed copy, then names
        # the same destination and its public host in CardEquip.
        player, z, i = place(new)
        if (start < 2 or start+2 > stop or (shadow.next and shadow.asked[shadow.next-1]["end"] > start-2)
                or shadow.waiting != ("RunList",p,6,0,p) or shadow.him != p
                or shadow.public.said != dict(text=313,mix=[])
                or player != p or not 7 <= z <= 11 or i or not new >> 14 & 1
                or top != len(shadow.pile(p,GRAVE))-1 or shadow.e("DuelGetCardNum",p,z)
                or not (link := resolving_link(shadow.public,p)) or not 0 <= link[1] < 7
                or shadow.want[start-2:start] != [["ChainRun",*link],["ChainStep",p*257,link[1],0,link[3]]]
                or shadow.want[start+1] != ["CardEquip",p | z << 8,p | link[1] << 8,0,name]):
            return None
        host = shadow.public.chain[link[2]-1]
        if (not host.get("uid") or host["uid"] in shadow.pile(p,GRAVE)
                or shadow.uid(p,link[1],0) != host["uid"]
                or not shadow.e("DuelGetCardFace",p,link[1],0) & 255 or shadow.card(host["uid"]) != link[3]):
            return None
    elif multi and not how and zone == GRAVE and place(new)[:2] == (p,HAND):
        # An effect can add the selected monster and its own source.
        # Each arrival in hand is separately shown before the link ends.
        if (p != shadow.him or start < 2 or start+5 > stop
                or shadow.next and shadow.asked[shadow.next-1]["end"] > start-2
                or shadow.waiting != ("RunList",p,73,0,p)
                or shadow.public.said != dict(text=88,mix=[])
                or not (link := resolving_link(shadow.public,p)) or link[1] != GRAVE
                or shadow.want[start-2:start] != [["ChainRun",*link],["ChainStep",p*257,GRAVE,0,link[3]]]):
            return None
        source = current(shadow,start+2)
        grave = shadow.pile(p,GRAVE)
        hand = shadow.pile(p,HAND)
        count = len(hand)
        if (not source or source == uid or source != shadow.public.chain[link[2]-1].get("uid")
                or any(x not in CARD_TYPES or x in EXTRA_MONSTERS for x in (name,link[3]))
                or uid & 1 != p or source & 1 != p or count != len(set(hand)) or not all(hand)
                or set(hand).intersection(grave)
                or any(x[1] == source for x in cards)
                or top < 1 or top != len(grave)-1 or len(set(grave)) != len(grave) or not all(grave)
                or not old >> 14 & 1 or new != p | HAND << 1 | count << 6
                or shadow.arrivals.by_row[start+2][1:] != (p,GRAVE,link[3])
                or shadow.want[start+1:start+5] != [
                    ["CardLockon",p,count << 8 | HAND,2,name],
                    ["CardMove",0,old-64,new+64,link[3]],
                    ["CardLockon",p,(count+1) << 8 | HAND,2,link[3]],["ChainEnd",*link]]):
            return None
    elif multi and how == 1 << 24 and zone == GRAVE:
        if (not start or start+3 > stop or top != len(shadow.pile(p, zone))-1
                or p != shadow.him or place(new) != (p, OUT, len(shadow.pile(p, OUT)))
                or not exposed(new) or any(x[1] == uid for x in cards)):
            return None
        source = shadow.want[start-1]
        active = shadow.public.activating
        step, link = shadow.want[start+1:start+3]
        # A public notice can name the second banished card just
        # before this activation is registered as a link.
        if link == ["RunDialog", p, 4, 1 << 16 | step[4], 0] and start+3 < stop:
            link = shadow.want[start+3]
        if (source[:3] != ["CardHappen", old, name] or not source[3] >> 16 or source[4] != name
                or not active or active.get("uid") != uid or current(shadow, start-1) != uid
                or (active.get("player"), active.get("zone"), active.get("card"), active.get("effect")) !=
                   (p, GRAVE, name, source[3] >> 16)
                or step[:2] != ["CardMove", how] or not exposed(step[2]) or not exposed(step[3])
                or place(step[2]) != (p, GRAVE, top-1) or place(step[3]) != (p, OUT, place(new)[2]+1)
                or link != ["ChainSet", p*257, GRAVE, len(shadow.public.chain)+1, name]):
            return None
        uid, name = current(shadow, start+1), step[4]
        if not uid or not name or shadow.arrivals.by_row[start+1][1:] != (p, GRAVE, name):
            return None
    else:
        return None
    matches = [i for i, item in enumerate(cards) if item[1] == uid]
    if len(matches) == 1 and tuple(cards[matches[0]][:3]) == (name, uid, zone):
        return matches


def top_arrival(s, packet, at, p, z, i, uid, mid):
    """Check the latest public promotion against both numbering systems.
    Flips advance stay numbers but not movement numbers."""
    board = packet["frame"]["board"]
    visible = [c for c in board["cards"] if (c["player"],c["locate"],c["index"]) == (p,z,i)]
    if (board["my_player"] != s.me or board["counts"][p][z] != i+1 or len(visible) != 1
            or visible[0]["face_up"] is not True or visible[0]["card_id"] != mid):
        return False
    names = packet["facts"].get("pile_names",())
    if not names:
        return True
    slot = (p,z,i)
    entries = [r for r in names if tuple(r[:3]) == slot]
    serial = getattr(s.arrivals,"movement",{}).get(s.arrivals.by_row[at][0])
    local = getattr(s.seat,"pile_entry",{}).get(uid)
    if len(entries) > 1 or entries and (len(entries[0]) not in (5,6) or entries[0][3] != mid):
        return False
    if any(len(r)==6 and r[5] in (serial,local) and tuple(r[:3]) != slot for r in names):
        return False
    if entries and len(entries[0]) == 6:
        return bool(type(entries[0][5]) is int and serial and serial == entries[0][5] == local)
    return True


def activation_receipt(s):
    """Identify a public pile effect by arrival, link and visible slot."""
    p, at = s.him,s.cursor
    if (not getattr(s,"arrivals",None) or at not in s.arrivals.by_row
            or s.next >= len(s.asked) or s.public.resolving or s.public.activating or s.public.locked):
        return None
    q = s.asked[s.next]
    if not q.get("said") or q["end"] != at+2 or at+2 > len(s.want):
        return None
    action,link = s.want[at:at+2]
    owner,z,i = place(action[1])
    mid,n = action[4],action[3]>>16
    if (action[0] != "CardHappen" or owner != p or z not in (GRAVE,OUT)
            or not action[1]>>14 & 1 or not mid or not n or action[2] != mid or action[3] != n<<16
            or link != ["ChainSet",257*p,z,len(s.public.chain)+1,mid]
            or not (uid := current(s,at)) or uid & 1 != p or s.arrivals.by_row[at][1:] != (p,z,mid)):
        return None
    packet = q["said"][0]
    receipt = s.arrival_link(packet,link)
    pile = s.pile(p,z)
    if (not receipt or receipt.get("effect") != n or receipt.get("targets") != []
            or receipt.get("now") != [p,z,i] or len(pile) != i+1 or not all(pile)
            or len(set(pile)) != len(pile)):
        return None
    if not top_arrival(s,packet,at,p,z,i,uid,mid):
        return None
    return uid, mid, z, n


def arriving_payment(s, at, uid, destination, name, mark, *, payments=None):
    """Check the movement number before the simulator pays this cost.

    The public board already includes the transfer. The local card is
    still in its source slot, so its previous stay cannot prove arrival.
    Count only the observed CardMove entries, never flips or promotions.
    """
    if (s.next >= len(s.asked) or not s.cursor <= at < s.asked[s.next]["end"] <= len(s.want)
            or not getattr(s, "arrivals", None)):
        return False
    view, flags, src, dst, mid = s.want[at]
    if (view != "CardMove" or not flags >> 24 & 1 or place(dst) != destination
            or not exposed(dst) or not name or mid != name or not uid
            or place(src)[0] != destination[0]):
        return False
    player,zone,i = place(src)
    if (payments and (zone == HAND or zone < 7 and i)
            and any(s.cursor <= n < at and s.want[n][0]=="CardMove"
                    and place(s.want[n][2])[:2] == (player,zone) for n in payments.values())):
        # A second cost can use the same hand index or material
        # depth after its predecessor is removed. Only shift by
        # already verified members of this exact payment.
        remaining = list(s.pile(player,zone))
        for n in range(s.cursor,at):
            action,why,old,new,card = s.want[n]
            owner,where,index = place(old)
            if action != "CardMove" or place(new)[:2] == (player,zone):
                return False
            if (owner,where) != (player,zone):
                continue
            if (not why>>24 & 1 or zone < 7 and not index or index >= len(remaining)
                    or payments.get(remaining[index]) != n or s.card(remaining[index]) != card):
                return False
            remaining.pop(index)
        origin = remaining[i] if i < len(remaining) else None
    else:
        origin = current(s, at) if exposed(src) else s.uid(player,zone,i)
    if origin != uid:
        return False
    # The stored arrival count includes flips. Its movement number,
    # used in pile_names, increments only on a move to an exposed pile.
    if not any(row == at+1 and s.arrivals.movement.get(number) == mark
               for number, row in s.arrivals.entered.items()):
        return False
    return mark == s.seat.pile_serial + sum(
        row[0] == "CardMove" and bool(exposed(row[3])) for row in s.want[s.cursor:at+1])


def visible_order(s, packet, p, z, after, *, payments=None, backs=()):
    """Check a whole pile after public promotions. An older packet can
    omit movement labels. Every supplied label must match the same
    physical card by both the local and the observed arrival history."""
    board = packet["frame"]["board"]
    # Only a caller tracking actual surviving backs may preserve them
    # in an opponent's banished pile. Never read their simulated names.
    closed = {i for i,u in enumerate(after) if u in backs}
    if (backs and (z != OUT or p == s.me or len(closed) != len(backs))
            or board["my_player"] != s.me or board["counts"][p][z] != len(after) or not all(after)
            or len(set(after)) != len(after)
            or any(c.get("face_up") is not (c["index"] not in closed)
                   for c in board["cards"] if (c["player"],c["locate"]) == (p,z))):
        return False
    shown = s.arrival_board(packet,p,z,len(after),require_marks=False,closed=closed)
    if not shown:
        return False
    names, marks = shown
    for i,u in enumerate(after):
        if i in closed:
            continue
        if names[i] != s.card(u):
            return False
        if i in marks:
            if payments and u in payments and payments[u] >= s.cursor:
                if not arriving_payment(s, payments[u], u, (p,z,i), names[i], marks[i],payments=payments):
                    return False
                continue
            stay = s.seat.stays.get(u)
            if (not stay or stay[1:] != (p,z,names[i])
                    or getattr(s.arrivals,"movement",{}).get(stay[0]) != marks[i]
                    or getattr(s.seat,"pile_entry",{}).get(u) != marks[i]):
                return False
    return True


def chained_grave_target(s, offered=None):
    """A responding monster can select several cards before further
    links promote them again. Bind the complete recorded target group
    at declaration, even if the next observation is the duel result."""
    p,at = s.him,s.cursor
    if (not getattr(s,"arrivals",None) or at not in s.arrivals.by_row or s.next>=len(s.asked)
            or not s.public.chain or s.public.resolving or not (active := s.public.activating)
            or s.public.said != dict(text=94,mix=[])):
        return None
    q = s.asked[s.next]
    start,end = at-len(s.public.locked),q["end"]
    who,z,mid,effect,uid = (active.get(k) for k in ("player","zone","card","effect","uid"))
    if (not 0 < start <= at < end <= len(s.want) or not q.get("said")
            or s.next and s.asked[s.next-1]["end"] >= start
            or any(c.get("number") != i or c.get("state") != 0 for i,c in enumerate(s.public.chain,1))
            or who != p or not mid or not uid or not effect or not 0 <= z < 7
            or s.waiting != (("WaitInput",8,mid,2 if at > start else 0,p) if offered is not None
                             else ("RunList",p,39,0,p))
            or s.uid(p,z,0) != uid or s.card(uid) != mid or not s.e("DuelGetCardFace",p,z,0)&255
            or s.uids[start-1] != uid or s.want[start-1] != ["CardHappen",p | z<<1 | 1<<14,mid,effect<<16,mid]):
        return None
    packet = q["said"][0]
    facts = packet["facts"]
    base = facts.get("log_at")
    if (packet["frame"]["board"]["my_player"] != s.me or facts.get("ask") != q["ask"]
            or type(base) is not int or not 0 <= base < start or facts.get("log") != s.want[base:end]):
        return None
    pile = s.pile(p,GRAVE)
    top = len(pile)-1
    if (not pile or uid in pile or not all(pile) or len(set(pile)) != len(pile)
            or s.e("DuelGetCardNum",p,GRAVE) != len(pile)):
        return None
    group,refs = [],[]
    n = start
    while n < end and s.want[n] == ["CardLockon",p,GRAVE | top<<8,0,0]:
        if (not (u := current(s,n)) or u & 1 != p or u not in pile or u in group
                or s.arrivals.by_row[n][1:] != (p,GRAVE,s.card(u))):
            return None
        group.append(u)
        refs.append([n,s.arrivals.by_row[n][0]])
        n += 1
    done = group[:at-start]
    if (not at < n < end or s.want[n] != ["ChainSet",257*p,z,len(s.public.chain)+1,mid]
            or [r for r in facts.get("pile_refs",()) if start<=r[0]<n] != refs
            or done and pile[-len(done):] != done or s.uids[start:at] != done
            or s.public.locked != [dict(slot=(p,GRAVE,top),uid=u) for u in done]):
        return None
    target = group[at-start]
    slot = p,GRAVE,pile.index(target)
    if s.uid(*slot) != target:
        return False
    if offered is None or slot in offered:
        return slot
    # A pile header can open the list containing the confirmed copy.
    # An unrelated selectable card cannot serve as its replacement.
    header = p,GRAVE,-1
    return header if header in offered else False


def reactivated_lock(s, offered=None):
    """An immediately chained activation promotes an earlier target a
    second time. Recover the actual locks before that promotion using
    public arrivals, and check their resulting order against the board."""
    p, at = s.him,s.cursor
    if (not getattr(s,"arrivals",None) or at not in s.arrivals.by_row or s.next >= len(s.asked)
            or s.public.chain or s.public.resolving or not s.public.activating):
        return None
    q = s.asked[s.next]
    end = q["end"]
    lower = s.asked[s.next-1]["end"] if s.next else 0
    start = at-len(s.public.locked)
    if (start <= lower or end-start < 5 or at >= end-3 or end > len(s.want)
            or not q.get("said") or q["ask"] != ["RunDialog",4,1,3]):
        return None
    action = s.want[start-1]
    first, again, last = s.want[end-3:end]
    pile = s.pile(p,GRAVE)
    z, mid, n = place(action[1])[1],action[4],action[3]>>16
    if (not mid or not n or z >= 7 or not pile
            or action != ["CardHappen",1<<14 | z<<1 | p,mid,n<<16,mid]
            or first != ["ChainSet",257*p,z,1,mid]):
        return None
    if offered is None:
        if (at == start or s.waiting != ("RunDialog",3,93,0,p)
                or s.e.dialog()["mix"] != [[1,595],[5,mid]]):
            return None
    elif (s.waiting != ("WaitInput",8,mid,2 if at > start else 0,p)
          or s.public.said != dict(text=94,mix=[])):
        return None
    uid, top = s.uid(p,z,0), len(pile)-1
    if (not uid or uid & 1 != p or uid in pile or s.card(uid) != mid or s.uids[start-1] != uid
            or not s.e("DuelGetCardFace",p,z,0) & 255
            or s.public.activating != dict(player=p,zone=z,uid=uid,card=mid,effect=n)):
        return None
    group, refs = [], []
    for k in range(start,end-3):
        if (s.want[k] != ["CardLockon",p,top<<8 | GRAVE,0,0]
                or not (u := current(s,k)) or u not in pile or u in group or u & 1 != p
                or s.arrivals.by_row[k][1:] != (p,GRAVE,s.card(u)) or k < at and s.uids[k] != u):
            return None
        group.append(u)
        refs.append([k,s.arrivals.by_row[k][0]])
    actor = current(s,end-2)
    card, effect = again[4],again[3]>>16
    if (not actor or actor not in group or not card or not effect or s.card(actor) != card
            or again != ["CardHappen",1<<14 | top<<6 | GRAVE<<1 | p,card,effect<<16,card]
            or last != ["ChainSet",257*p,GRAVE,2,card]):
        return None
    refs.append([end-2,s.arrivals.by_row[end-2][0]])
    done = group[:at-start]
    slot = [p,GRAVE,top]
    after = [u for u in pile if u not in group]+[u for u in group if u != actor]+[actor]
    packet = q["said"][0]
    frame, facts = packet["frame"],packet["facts"]
    expected = [dict(player=p,zone=z,now=[p,z,0],number=1,state=0,card=mid,effect=n,targets=[slot]),
                dict(player=p,zone=GRAVE,now=slot,number=2,state=0,card=card,effect=effect,targets=[])]
    board = frame["board"]
    history = [dict(player=p,turn=board["turn"],zone=where,card=name,effect=number)
               for where,name,number in ((z,mid,n),(GRAVE,card,effect))]
    if (s.public.locked != [dict(slot=tuple(slot),uid=u) for u in done] or done and pile[-len(done):] != done
            or [r for r in facts.get("pile_refs",()) if start <= r[0] < end] != refs
            or facts.get("chain") != expected or facts.get("ask") != q["ask"] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or frame.get("window") != "RunDialog" or frame.get("subtype") != 4
            or facts.get("happened",[])[-2:] != history or board["turn"] != s.e("DuelGetTurnNum")
            or not board["counts"][p][z] or board["counts"][p][z] != s.e("DuelGetCardNum",p,z)
            or [(c["card_id"],c["face_up"]) for c in board["cards"]
                if (c["player"],c["locate"],c["index"]) == (p,z,0)] != [(mid,True)]
            or not visible_order(s,packet,p,GRAVE,after)):
        return None
    target = p,GRAVE,pile.index(group[at-start])
    if offered is None or target in offered:
        return target


def just_banished(s):
    """A just-banished card was promoted to the top to announce its
    trigger. Only this instance, before the next response window, has
    public proof of passing a potentially private eligibility check.
    None leaves unrelated commands alone. Zero rejects conflicting
    evidence and must never grant permission to the prior top card."""
    at, p = s.cursor, s.him
    if (at < 2 or at >= len(s.want) or s.want[at][0] != "CardHappen"
            or place(s.want[at][1])[:2] != (p,OUT) or s.want[at-1][0] != "ChainEnd"
            or not getattr(s,"arrivals",None) or at not in s.arrivals.by_row
            or s.next >= len(s.asked) or not at < s.asked[s.next]["end"] <= at+2):
        return None
    if (s.asked[s.next]["end"] != at+2 or s.public.chain or s.want[at-1][3] != 1
            or s.want[at-1][1] != 257*s.me or not s.want[at-1][4]
            or not s.uids[at-1] or s.uids[at-1] in getattr(s.seat,"backs",{})
            or not (proof := activation_receipt(s))):
        return 0
    uid, mid, _, effect = proof
    q = s.asked[s.next]
    packet = q["said"][0]
    facts, frame = packet["facts"], packet["frame"]
    if (q.get("ask") != ["RunDialog",4,1,3] or facts.get("ask") != q["ask"]
            or frame.get("window") != q["ask"][0] or frame.get("subtype") != q["ask"][1]
            or facts.get("locked") != [] or facts.get("activating") is not None
            or facts.get("resolving") is not None or not facts.get("happened")
            or facts["happened"][-1] != dict(player=p,zone=OUT,turn=frame["board"]["turn"],card=mid,effect=effect)
            or [r for r in facts.get("pile_refs",()) if r[0] == at] != [[at,s.arrivals.by_row[at][0]]]):
        return 0
    pile = s.pile(p,OUT)
    after = [u for u in pile if u != uid] + [uid]
    backs = set()
    origins = set()
    for j,other in enumerate(pile):
        if s.up(p,j):
            continue
        # An unrelated back in the pile does not invalidate an open
        # arrival. Check only its public entry and face, never its name.
        stamp,side = getattr(s.seat,"backs",{}).get(other,(0,None))
        if (side!=p or not 0<stamp<=at or stamp in origins or other==uid
                or s.uids[stamp-1]!=other or back_entrance(s.want[stamp-1])!=p or other in s.seat.stays):
            return 0
        backs.add(other)
        origins.add(stamp)
    if (s.uids[at-1] in backs or s.card(s.uids[at-1]) != s.want[at-1][4]
            or not visible_order(s,packet,p,OUT,after,backs=backs)):
        return 0
    start = s.asked[s.next-1]["end"] if s.next else 0
    i, sources = len(pile)-1, set()
    for k in range(at-2,start-1,-1):
        move = s.want[k]
        spot = place(move[2])
        if (i < 0 or pile[i] in backs or move[:2] != ["CardMove",0]
                or spot[0] != p or spot[1] >= HAND or spot[2] or spot in sources
                or move[3] != (1<<14 | i<<6 | OUT<<1 | p) or not move[4]
                or s.uids[k] != pile[i] or s.card(pile[i]) != move[4]):
            return 0
        if spot[1]>=7:
            # A set card can be revealed by this same banishing group.
            # Its open arrival proves the transfer, never its prior name.
            stay = s.seat.stays.get(pile[i])
            if (pile[i]==uid or move[2]>>14 not in (0,1)
                    or not stay or stay[1:]!=(p,OUT,move[4])
                    or getattr(s.arrivals,"entered",{}).get(stay[0])!=k+1
                    or not any(s.want[j]==["CardLockon",p,spot[1],1,0] and s.uids[j]==pile[i]
                               and all((r[0]=="CardLockon" and r[3]==1) or
                                       (r[:2]==["CardMove",0] and place(r[3])[:2]==(p,OUT))
                                       for r in s.want[j+1:k])
                               and s.same_monster(s.want[j+1:k],spot[:2]) for j in range(start,k))):
                return 0
        elif not move[2]>>14&1:
            return 0
        if pile[i] == uid and move[4] == mid:
            entry = s.arrivals.by_row[at][0]
            if hasattr(s.arrivals,"entered") and s.arrivals.entered.get(entry)!=k+1:
                return 0
            return uid
        sources.add(spot)
        i -= 1
    return 0


def return_before_draw(s, packet, at):
    """Verify a separate temporary banishment ending between a grave
    pickup and the turn boundary. The two arrivals are independent."""
    p = s.him
    event,move = s.want[at:at+2]
    _,_,old,new,mid = move
    owner,z,index = place(new)
    if (not mid or event!=["CardHappen",2*d.NOWHERE+p,mid,0,mid]
            or move!=["CardMove",0,old,new,mid] or place(old)[:2]!=(p,OUT)
            or old>>14!=1 or owner!=p or not 0<=z<7 or index or new>>14 not in (1,3)
            or s.e("DuelGetCardNum",p,z) or not (uid:=current(s,at+1))):
        return None
    pile = s.pile(p,OUT)
    proof = s.arrivals.by_row[at+1]
    board = packet["frame"]["board"]
    if (proof[1:]!=(p,OUT,mid) or uid not in pile or uid&1!=p or not all(pile)
            or len(pile)!=len(set(pile)) or len(pile)!=s.e("DuelGetCardNum",p,OUT)
            or place(old)[2] not in (pile.index(uid),len(pile)-1)
            or board["counts"][p][z]!=1 or [(x["index"],x["card_id"],x["face_up"])
                for x in board["cards"] if (x["player"],x["locate"])==(p,z)]!=[(0,mid,True)]):
        return None
    backs = {u for i,u in enumerate(pile) if u!=uid and not s.up(p,i)}
    if visible_order(s,packet,p,OUT,[u for u in pile if u!=uid],backs=backs):
        return [at+1,proof[0]]


def pickup_source(s, at, zone, remaining, hand_size):
    """A self-return identifies the same stay at activation and exit."""
    p = s.him
    proof = s.arrivals.by_row.get(at)
    if (not remaining or hand_size >= 255 or not proof or proof[1:3] != (p,zone)
            or proof != s.arrivals.by_row.get(at+4) or not (uid := current(s,at))
            or uid & 1 != p or uid not in remaining):
        return None
    name, effect = proof[3],s.want[at][3]>>16
    top = 1<<14 | (len(remaining)-1)<<6 | zone<<1 | p
    if not effect or s.want[at:at+8] != [
            ["CardHappen",top,name,effect<<16,name],["ChainSet",p*257,zone,1,name],
            ["ChainRun",p*257,zone,1,name],["ChainStep",p*257,zone,0,name],
            ["CardMove",0,top,p | HAND<<1 | hand_size<<6,name],
            ["CardLockon",p,hand_size<<8 | HAND,2,name],["ChainEnd",p*257,zone,1,name],
            ["HandShuffle",p,0,0,0]]:
        return None
    return uid,name,zone,effect


def resolved_pickup(s):
    """A phase response can finish a link and reveal its own source in
    hand before the next prompt. Bind it by its two matching receipts,
    even after the hand is shuffled and the turn has changed."""
    p,at = s.him,s.cursor
    if (not getattr(s,"arrivals",None) or at not in s.arrivals.by_row
            or s.next >= len(s.asked) or s.public.chain or s.public.activating
            or s.public.resolving or s.public.locked):
        return None
    q = s.asked[s.next]
    if (not q.get("said") or not 0 <= at <= q["end"]-8 or q["end"] > len(s.want)
            or s.next and at < s.asked[s.next-1]["end"]):
        return None
    owner,z,_ = place(s.want[at][1])
    if owner != p or z not in (GRAVE,OUT) or s.want[at][0] != "CardHappen":
        return None
    pile,hand = s.pile(p,z),s.pile(p,HAND)
    size = len(hand)
    if (not all(pile+hand) or len(set(pile+hand)) != len(pile)+size
            or len(pile) != s.e("DuelGetCardNum",p,z) or size != s.e("DuelGetCardNum",p,HAND)
            or z == OUT and not all(s.up(p,i) for i in range(len(pile)))
            or not (first := pickup_source(s,at,z,pile,size))):
        return None
    uid,mid,_,effect = first
    proof = s.arrivals.by_row[at]
    packet = q["said"][0]
    facts,frame = packet["facts"],packet["frame"]
    board = frame["board"]
    suffix = s.want[at+8:q["end"]]
    before_draw = q.get("ask") == ["WaitInput",1,0,-1]
    refs = [[at,proof[0]],[at+4,proof[0]]]
    remaining = [u for u in pile if u != uid]
    recovered = [mid]
    # Several independent effects may return their own sources before
    # our draw prompt. Each one starts from the new top and shows the
    # newly appended hand slot before shuffling it.
    while before_draw and z == GRAVE and len(suffix) >= 10 and suffix[0][0] == "CardHappen":
        start = facts.get("log_at")
        k = q["end"]-len(suffix)
        if (type(start) is not int or not 0 <= start <= at or facts.get("log") != s.want[start:q["end"]]
                or not (following := pickup_source(s,k,z,remaining,size+1))):
            return None
        serial = s.arrivals.by_row[k][0]
        refs.extend([[k,serial],[k+4,serial]])
        remaining.remove(following[0])
        recovered.append(following[1])
        size += 1
        suffix = suffix[8:]
    if before_draw and z==GRAVE and len(suffix)==4 and suffix[0][0]=="CardHappen":
        start = facts.get("log_at")
        if (type(start) is not int or not 0<=start<=at or facts.get("log")!=s.want[start:q["end"]]
                or not (returned:=return_before_draw(s,packet,q["end"]-4))
                or any(returned[1]==ref[1] for ref in refs)):
            return None
        refs.append(returned)
        suffix = suffix[2:]
    if (facts.get("chain") != [] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or [x for x in facts.get("pile_refs",()) if at <= x[0] < q["end"]] != refs):
        return None
    if before_draw and z == GRAVE and len(suffix)>2 and suffix[0][:2]==["CardMove",10<<16]:
        # After HandShuffle the discards disclose their own printings.
        # The indices count down with the hand and no longer identify
        # which pre-shuffle copy was discarded.
        start = facts.get("log_at")
        # The shuffle preserves the multiset. Never use simulated
        # placeholder names as evidence for an unobserved hand card.
        known = Counter(recovered)
        known.update(s.shown.get(u) or s.real(u) or 0 for u in hand)
        discarded = Counter(row[4] for row in suffix[:-2])
        if (type(start) is not int or not 0<=start<=at or facts.get("log")!=s.want[start:q["end"]]
                or sum((discarded-known).values()) > known[0]
                or any(view!="CardMove" or reason!=10<<16 or not name or old>>14 not in (0,1)
                       or place(old)[:2]!=(p,HAND) or place(old)[2]>=size+1-i
                       or new!=1<<14 | (len(remaining)+i)<<6 | GRAVE<<1 | p
                       for i,(view,reason,old,new,name) in enumerate(suffix[:-2]))
                or not after_return_draw(s,packet,q["end"]-len(suffix),q["end"]-2,
                                         size+1,s.e("DuelGetCardNum",p,DECK),remaining)):
            return None
        size -= len(suffix)-2
        suffix = suffix[-2:]
    elif not visible_order(s,packet,p,z,remaining):
        return None
    # When the opponent ends their own turn, our draw prompt stops
    # the log before the draw. Only an opponent's completed draw
    # changes the size of their deck and adds a second card in hand.
    if before_draw and suffix != [["TurnChange",s.me,0,0,0],["PhaseChange",s.me,0,0,0]]:
        return None
    drew = bool(suffix) and not before_draw
    deck = board["counts"][p][DECK]
    if type(deck) is not int or deck < 0 or deck+int(drew) != s.e("DuelGetCardNum",p,DECK):
        return None
    timing = getattr(s,"battle_steps",{}).get(at)
    if s.e("DuelGetCurrentPhase") == 3:
        if timing is None or timing != d.battle_step(s.e):
            return None
    elif timing is not None:
        return None
    if suffix:
        if drew and suffix != [["TurnChange",p,0,0,0],["PhaseChange",p,0,0,0],
                               ["CardMove",9<<16,p | DECK<<1,p | HAND<<1 | (size+1)<<6,0]]:
            return None
        if (s.e("DuelWhichTurnNow") != (p if before_draw else s.me) or s.e("DuelGetCurrentPhase") != 5
                or board.get("turn") != s.e("DuelGetTurnNum")+1 or board.get("turn_player") != (s.me if before_draw else p)
                or board.get("phase") != 0 or facts.get("happened") != []):
            return None
    elif (board.get("turn") != s.e("DuelGetTurnNum") or board.get("turn_player") != s.e("DuelWhichTurnNow")
          or board.get("phase") != s.e("DuelGetCurrentPhase") or not facts.get("happened")
          or facts["happened"][-1] != dict(turn=board["turn"],player=p,zone=z,card=mid,effect=effect)):
        return None
    if (q.get("ask") != facts.get("ask") or not q.get("ask")
            or q["ask"][:2] != [frame.get("window"),frame.get("subtype")]
            or facts.get("hand") != [] or board["counts"][p][HAND] != size+1+int(drew)):
        return None
    return uid,mid,z,effect


def phase_activation(s):
    """A phase menu can contain the same effect of two public copies.
    Require the just-announced source and its own completed link."""
    p = s.him
    if (s.waiting[:2] not in (("WaitInput",4),("WaitInput",5))
            or s.waiting[-1] != p or not (proof := activation_receipt(s) or resolved_pickup(s))):
        return None
    uid, mid, z, n = proof
    items = s.items()
    hits = [k for k,x in enumerate(items) if x[1] == uid]
    if len(hits) != 1:
        return None
    k, = hits
    item = items[k]
    if (item[0] == mid and item[2]==z and item[3]==(n-1)<<16 | s.first(mid)
            and item[4]>>16 & 7 == 1 and not item[5]):
        return [("DuelComDoCommand",p,d.NOWHERE,k,3)]


def target_group(s, calls):
    """Only permute already selected, publicly equivalent copies.
    Never change a model decision, a selected set or a menu index on
    the client. Every selected UID must be witnessed by its own lock."""
    start, n = s.cursor,len(calls)-1
    if (n < 2 or 6+n >= 39 or s.waiting != ("RunList",s.me,6+n,0,s.me)
            or not getattr(s,"arrivals",None) or s.next >= len(s.asked)
            or not start+n < s.asked[s.next]["end"] <= len(s.want)
            or calls[-1] != ("DuelListSetIndex",n) or s.public.resolving or s.public.locked):
        return calls
    active = s.public.activating
    if (not active or active["player"] != s.me or not active.get("uid") or not 0 <= active["zone"] < HAND
            or not active.get("effect") or s.card(active["uid"]) != active["card"]
            or not start or s.uid(s.me,active["zone"],0) != active["uid"]
            or not s.e("DuelGetCardFace",s.me,active["zone"],0) & 255
            or s.want[start-1] != ["CardHappen",s.me | active["zone"]<<1 | 1<<14,
                                   active["card"],active["effect"]<<16,active["card"]]
            or s.want[start+n] != ["ChainSet",257*s.me,active["zone"],len(s.public.chain)+1,active["card"]]):
        return calls
    q = s.asked[s.next]
    start_link = start+n
    source = s.want[start_link]
    if q["end"] == start_link+1:
        if not q.get("said"):
            return calls
        packet = q["said"][0]
        link = s.arrival_link(packet,source)
        slots = {(row[1],row[2]&255,row[2]>>8):at for at,row in enumerate(s.want[start:start_link],start)}
        if (not link or link.get("effect") != active["effect"]
                or link.get("now") != [s.me,active["zone"],0]
                or sorted(tuple(x) for x in link.get("targets",())) != sorted(slots)):
            return calls
        board = packet["frame"]["board"]
        shown = [x for x in board["cards"] if (x["player"],x["locate"],x["index"]) == tuple(link["now"])]
        if (board["my_player"] != s.me or len(shown)!=1 or not shown[0]["face_up"]
                or shown[0]["card_id"] != active["card"]):
            return calls
        for (p,z,i),at in slots.items():
            if (p not in (0,1) or z not in (GRAVE,OUT) or not (uid := current(s,at))
                    or not top_arrival(s,packet,at,p,z,i,uid,s.card(uid))):
                return calls
    else:
        # A closed link can certify the same targets by their departures
        # in reverse order. No unrelated action can cross this boundary.
        end = q["end"]
        if (end != start_link+n+4 or s.want[start_link+1] != ["ChainRun",*source[1:]]
                or s.want[start_link+2] != ["ChainStep",source[1],source[2],0,source[4]]
                or s.want[end-1] != ["ChainEnd",*source[1:]]):
            return calls
        displaced = {}
        for k in reversed(range(n)):
            at = end-2-k
            proof = s.arrivals.by_row.get(start+k)
            if not proof or proof[2] != GRAVE or s.arrivals.by_row.get(at) != proof:
                return calls
            p = proof[1]
            count = displaced.get(p,0)
            src = len(s.pile(p,GRAVE))-1-count
            out = s.pile(p,OUT)
            if (not all(out) or len(set(out)) != len(out) or set(out).intersection(s.pile(p,GRAVE))
                    or s.want[at] != ["CardMove",0,p | GRAVE<<1 | src<<6 | 1<<14,
                                      p | OUT<<1 | (len(out)+count)<<6,proof[3]]):
                return calls
            displaced[p] = count+1
    menu = s.e.list()
    if not menu["multi"] or menu["min"] != n or menu["max"] != n:
        return calls
    items = s.items()
    lookup = {item[1]:i for i,item in enumerate(items)}
    if len(lookup) != len(items):
        return calls
    before,after = [],[]
    for j,call in enumerate(calls[:-1]):
        if (len(call) != 3 or call[0] != "DuelListSetCardExData" or call[2] != j+1
                or type(call[1]) is not int or not 0 <= call[1] < len(items) or call[1] in before):
            return calls
        view,p,slot,kind,code = s.want[start+j]
        z,top = slot & 255,slot >> 8
        if (view != "CardLockon" or kind or p not in (0,1) or z not in (GRAVE,OUT)
                or not (uid := current(s,start+j)) or uid not in lookup or lookup[uid] in after):
            return calls
        k,h = call[1],lookup[uid]
        old = items[k][1]
        pile = s.pile(p,z)
        if (not old or old & 1 != p or uid & 1 != p or len(pile) != top+1 or not all(pile)
                or len(set(pile))!=len(pile) or old not in pile
                or items[k][0] != s.card(uid) or items[h][0] != s.card(old)
                or s.card(uid) != s.card(old) or code not in (0,s.card(uid))
                or items[k][2] != z or items[k][2:] != items[h][2:]
                or s.arrivals.by_row[start+j][1:] != (p,z,s.card(uid))
                or z == OUT and not s.up(p,pile.index(old))):
            return calls
        if k != h:
            names = [s.e.basic(p,z,pile.index(u)) for u in (old,uid)]
            if not all(names) or not names[0][0] or names[0][0] != names[1][0]:
                return calls
        before.append(k)
        after.append(h)
    if before == after or set(before) != set(after):
        return calls
    return d.submit(s.e,"RunList",6+n,dict(api="multi",args=after))


def target_receipt(shadow, calls):
    """The recorded answer remains in the client's menu. Bind its
    receipt to a local index only when both offered copies have the
    same public characteristics, including the current and printed name."""
    if (not shadow.waiting or shadow.waiting[:3] != ("RunList",shadow.me,6)
            or shadow.waiting[-1] != shadow.me or shadow.next >= len(shadow.asked)
            or len(calls) != 2 or len(calls[0]) != 3):
        return calls
    i = calls[0][1]
    start, stop = shadow.cursor, shadow.asked[shadow.next]["end"]
    if (type(i) is not int or i < 0 or calls != [("DuelListSetCardExData",i,1),("DuelListSetIndex",i)]
            or not 0 <= start < stop <= len(shadow.want)):
        return calls
    view,p,slot,kind,card = shadow.want[start]
    zone, top = slot & 255, slot >> 8
    if (view != "CardLockon" or p not in (0,1) or zone not in (GRAVE,OUT) or kind
            or not (uid := current(shadow,start))):
        return calls
    # On a multi-select the last argument is a count, even when
    # the complete call pair happens to equal a single selection.
    menu = shadow.e.list()
    if menu.get("multi") != 0 or menu.get("min") != 1 or menu.get("max") != 1:
        return calls
    pile = shadow.pile(p,zone)
    if len(pile) != top+1 or len(set(pile)) != len(pile):
        return calls
    items = shadow.items()
    matches = [j for j,item in enumerate(items) if item[1] == uid]
    if i >= len(items) or len(matches) != 1 or i == matches[0]:
        return calls
    j, other, name = matches[0], items[i][1], shadow.card(uid)
    if (not name or card not in (0,name) or other not in pile
            or sum(item[1] == other for item in items) != 1
            or items[i][0] != name or items[j][0] != name or items[i][2] != zone
            or items[i][2:] != items[j][2:] or shadow.card(other) != name
            or shadow.arrivals.by_row[start][1:] != (p,zone,name)):
        return calls
    prior = shadow.seat.stays.get(other)
    if (not prior or prior[1:] != (p,zone,name) or prior == shadow.arrivals.by_row[start]
            or zone == OUT and not shadow.up(p,pile.index(other))):
        return calls
    current_names = [shadow.e.basic(p,zone,pile.index(u)) for u in (uid,other)]
    if not all(current_names) or not current_names[0][0] or current_names[0][0] != current_names[1][0]:
        return calls
    return [("DuelListSetCardExData",j,1),("DuelListSetIndex",j)]


def align_revival(shadow, calls):
    """A placement still refers to the selected instance. When the
    public exit also supplies its former slot, bind the two matching
    copies before committing that placement in the private simulator."""
    waiting = shadow.waiting
    if (not waiting or waiting[:2] != ("WaitInput", 7) or waiting[-1] != shadow.him
            or shadow.next >= len(shadow.asked)):
        return False
    at, stop = shadow.cursor, shadow.asked[shadow.next]["end"]
    if not 0 <= at < stop <= len(shadow.want) or shadow.want[at][:2] != ["CardMove", 3 << 16]:
        return False
    _, _, old, new, name = shadow.want[at]
    p, zone, index = place(old)
    uid = waiting[2]
    if (calls != [("DuelComDoCommand", *place(new), 12)] or not uid
            or not selected_departure(shadow, [(name, uid, zone)], at, stop, False)):
        return False
    pile = shadow.pile(p, zone)
    other = pile[index]
    stay = shadow.seat.stays.get(other)
    if (not stay or stay[1:] != (p, zone, name) or other == uid or shadow.card(other) != name
            or zone == OUT and not shadow.up(p, index)):
        return False
    source = pile.index(uid)
    original, replacement = shadow.e.basic(p, zone, source), shadow.e.basic(p, zone, index)
    if not original or not replacement or not original[0] or original[0] != replacement[0]:
        return False
    # Current names and any active link or target are public evidence
    # independently of the printed code. Preserve stale bindings too.
    bound = {uid, other}
    public = shadow.public
    if ((public.activating or {}).get("uid") in bound
            or any(x.get("uid") in bound for x in public.locked)
            or any(x.get("uid") in bound or any(t.get("uid") in bound for t in x["targets"]) for x in public.chain)):
        return False
    shadow.exchange(p, zone, source, index)
    return True


def end_phase_return(s, start, stop, target):
    """A delayed effect returns one public grave card and ends the
    turn. The next draw prompt confirms the complete surviving pile."""
    p = s.him
    if (start < 2 or stop != start+5 or s.next and s.asked[s.next-1]["end"] > start-2
            or getattr(s,"waiting",None) != ("RunList",p,7,0,p)
            or s.want[start-2] != ["PhaseChange",p,5,0,0] or not s.stack
            or s.public.chain or s.public.locked or s.public.activating or s.public.resolving
            or s.public.said != dict(text=78,mix=[]) or not s.public.happened):
        return False
    event = s.want[start-1]
    mid, uid = event[4],s.uids[start-1]
    turn = s.e("DuelGetTurnNum")
    last = s.stack[-1]
    if (not uid or uid & 1 != p or not mid or s.card(uid) != mid
            or event != ["CardHappen",2*d.NOWHERE+p,mid,0,mid]
            or s.public.happened[-1] != dict(turn=turn,player=p,zone=d.NOWHERE,card=mid,effect=0,uid=uid)
            or s.e("DuelGetCurrentPhase") != 5 or s.e("DuelWhichTurnNow") != p
            or last.cursor != start or last.next != s.next or not 1 <= last.n <= len(last.ways)
            or len(s.stack) > 1 and (s.stack[-2].cursor,s.stack[-2].next) == (start,s.next)
            or last.waiting != ("RunDialog",2,1,p<<16|uid,0)
            or last.ways[last.n-1] != [("DuelDlgSetResult",1)]):
        return False
    q = s.asked[s.next]
    grave = s.pile(p,GRAVE)
    if (not q.get("said") or q["ask"] != ["WaitInput",1,0,-1]
            or s.want[start] != ["CardLockon",p,(len(grave)-1)<<8 | GRAVE,1,0]
            or target not in grave or target & 1 != p or len(set(grave)) != len(grave)
            or s.want[start+1][3] != p | DECK << 1
            or s.want[start+2:stop] != [["DeckShuffle",p,0,0,0],["TurnChange",s.me,0,0,0],
                                       ["PhaseChange",s.me,0,0,0]]):
        return False
    packet = q["said"][0]
    frame, facts = packet["frame"],packet["facts"]
    board = frame["board"]
    return (frame.get("window") == "WaitInput" and frame.get("subtype") == 1
            and facts.get("ask") == q["ask"] and facts.get("happened") == []
            and facts.get("chain") == [] and facts.get("locked") == []
            and facts.get("activating") is None and facts.get("resolving") is None
            and [r for r in facts.get("pile_refs",()) if start <= r[0] < stop] ==
                [[start+1,s.arrivals.by_row[start+1][0]]]
            and board["turn"] == turn+1 and board["turn_player"] == s.me and board["phase"] == 0
            and board["counts"][p][DECK] == s.e("DuelGetCardNum",p,DECK)+1
            and visible_order(s,packet,p,GRAVE,[u for u in grave if u != target]))


def highlighted_returns(shadow, cards, low, high):
    """Match highlighted cards returned to either of the owner's decks.
    A cost has an additional envelope from activation to chain creation."""
    start, stop = shadow.cursor, shadow.asked[shadow.next]["end"]
    if not 0 <= start < stop <= len(shadow.want):
        return None
    picks, used, sizes = [], set(), {}
    at = start
    cost = start+1 < stop and shadow.want[start+1][1] == 1 << 24
    while at < stop and shadow.want[at][0] == "CardLockon":
        if at+1 >= stop or len(picks) == high:
            return None
        _, p, pos, kind, disclosed = shadow.want[at]
        zone, top = pos & 255, pos >> 8
        view, how, old, new, name = shadow.want[at+1]
        if (p not in (0, 1) or zone not in (GRAVE, OUT) or kind != 1 or disclosed not in (0, name)
                or view != "CardMove" or how != (1 << 24 if cost else 0) or not name
                or place(old) != (p, zone, top) or not exposed(old)
                or name not in CARD_TYPES):
            return None
        destination = p | (EXTRA if name in EXTRA_MONSTERS else DECK) << 1
        if name in EXTRA_MONSTERS and p != shadow.him:
            # Only the seat's own face-down Extra Deck retains its
            # public insertion index. Other hidden indices stay zero.
            extra = shadow.pile(p,EXTRA)
            if not all(extra) or len(set(extra)) != len(extra) or set(extra).intersection(shadow.pile(p,zone)):
                return None
            sizes.setdefault((p,EXTRA),len(extra))
            destination |= sizes[p,EXTRA] << 6
            sizes[p,EXTRA] += 1
        if new != destination:
            return None
        if (p, zone) not in sizes:
            sizes[p, zone] = len(shadow.pile(p, zone))
        sizes[p, zone] -= 1
        if top != sizes[p, zone]:
            return None
        uid = current(shadow, at+1)
        if (not uid or uid in used or shadow.arrivals.by_row[at+1][1:] != (p, zone, name)):
            return None
        matches = [i for i, item in enumerate(cards) if item[1] == uid]
        if len(matches) != 1 or tuple(cards[matches[0]][:3]) != (name, uid, zone):
            return None
        used.add(uid)
        picks.append(matches[0])
        at += 2
    if at < stop and shadow.want[at][0] == "CardMove":
        # A draw after a complete group returned to the Extra Deck
        # is not another unmarked departure from the selected pile.
        draw = shadow.want[at]
        if (cost or len(picks) != low or high != low or at+1 >= stop or p != shadow.him
                or any(shadow.want[i][3] != p | EXTRA << 1 for i in range(start+1,at,2))
                or draw[:3] != ["CardMove",9 << 16,p | DECK << 1]
                or place(draw[3]) != (p,HAND,len(shadow.pile(p,HAND)))
                or draw[3] >> 14 or draw[4] or not shadow.public.resolving):
            return None
        link = resolving_link(shadow.public,p)
        if (not link or shadow.want[at+1] != ["ChainEnd",*link]
                or shadow.e("DuelGetCardNum",p,DECK) <= 0):
            return None
    if cost:
        if (not start or len(picks) != 1 or low != 1 or high != 1 or at+2 > stop
                or p != shadow.him or zone != GRAVE or new != p | DECK << 1):
            return None
        source = shadow.want[start-1]
        active = shadow.public.activating
        slot = current(shadow, start-1)
        if (source[0] != "CardHappen" or source[1] != old or not source[3] >> 16
                or source[2] != source[4] or not source[4] or not slot or slot in used
                or not active or active.get("uid") != slot
                or (active.get("player"),active.get("zone"),active.get("card"),active.get("effect")) !=
                   (p, zone, source[4], source[3] >> 16)
                or shadow.want[at] != ["DeckShuffle", p, 0, 0, 0]
                or shadow.want[at+1] != ["ChainSet", p*257, zone, len(shadow.public.chain)+1, source[4]]):
            return None
    if (not cost and len(picks) == low == high == 1 and zone == GRAVE and p == shadow.him
            and end_phase_return(shadow,start,stop,uid)):
        return picks
    if len(picks) >= (1 if cost else 2) and low <= len(picks) <= high:
        return picks
