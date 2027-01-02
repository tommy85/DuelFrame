"""One seat of a Master Duel duel, played as YGOPro's server plays a duel with a player.

    seat = Seat(cards, main, extra)   # the passcodes of the seat's deck, the extra deck in the order of its file
    out = seat.hear(request)          # a Question for the player; or the row the client is to take; or None
    out = seat.answer(response)       # the same, for the player's response
    seat.news()                       # the messages the player has not been sent: what happened, and the open question

The requests are those of ../md/server.py. Where one answer of the player's says several of Master Duel's, the later ones are given
as they are asked for, and the player hears what happened between them with its next question.
"""

from __future__ import annotations

from copy import deepcopy
from typing import NamedTuple

from ..layout import MESSAGES
from ..md import seat as md
from ..md.request import LIST, words
from ..md.view import BANISHED, DECK, GRAVE, HAND, PURPOSE
from . import covered, fusion, resolution, wire, xyz, xyz_materials
from .ask import Question, follow, typed_group
from .tell import Teller

WON = {"Win": 0, "Lose": 1, "Draw": 2}
REASONS = {1: 1, 2: 2, 3: 3, 4: 0}  # LP, no deck, time-out, surrender
EQUIP_SELECTOR, HINTMSG_EQUIP = 59, 518  # WaitInput 9 selector and native selection purpose


def disclosure_grave(data,p):
    pile = [x for x in data["cards"] if (x["player"],x["locate"])==(p,GRAVE)]
    size = data["counts"][p][GRAVE]
    if (type(size) is not int or len(pile)!=size or not size
            or any(type(x["index"]) is not int or x.get("face_up") is not True
                   or type(x.get("card_id")) is not int or x["card_id"]<=0 for x in pile)
            or {x["index"] for x in pile}!=set(range(size))):
        return None
    return {x["index"]:x["card_id"] for x in pile}


class Disclosure(NamedTuple):
    """A plan is valid only while this exact menu loses its confirmed prefix."""
    end: int
    context: tuple
    actions: list
    semantic: list
    order: tuple
    used: int

    @staticmethod
    def state(data,facts,t):
        p = data["me"]
        return (p,data.get("prompt"),data.get("subtype"),facts.get("ask"),facts.get("said"),
                facts.get("chain"),facts.get("locked"),facts.get("resolving"),t.running_link,
                data["counts"][p][DECK],disclosure_grave(data,p))

    @classmethod
    def begin(cls,question,group):
        now,facts = question.now,question.facts
        return cls(facts["log_at"]+len(facts["log"]),deepcopy(cls.state(now.data,facts,question.tell)),
                   deepcopy(now.data["actions"]),list(now.semantic),tuple(group),1)

    def advance(self,now,facts,t):
        data = now.data
        n,used = len(self.order),self.used
        prefix = list(self.order[:used])
        link = facts.get("resolving")
        if (data.get("prompt")!="RunList" or data.get("subtype")!=9
                or data.get("me")!=t.me or data.get("typed_group") or data.get("joined")
                or facts.get("log_at")!=self.end or facts.get("log")!=[] or facts.get("activating")
                or t.applied_link!=link or t.resolving!=link or link in t.disabled or link in t.negated
                or data.get("selection")!=dict(min=n,max=n,count=n,multi=True,picked=prefix)
                or self.state(data,facts,t)!=self.context):
            return None
        if used==n:
            if (len(data["actions"])==len(now.semantic)==1 and data["actions"][0].get("api")=="multi"
                    and data["actions"][0].get("args")==prefix and not data["actions"][0].get("card_id")
                    and now.semantic[0]==(wire.SELECT_CARD,0,0,None,None,"multi",self.order)):
                return 0,None
            return None
        remaining = [i for i in range(n) if i not in prefix]
        if (data["actions"]!=[self.actions[i] for i in remaining]
                or list(now.semantic)!=[self.semantic[i] for i in remaining]):
            return None
        return remaining.index(self.order[used]),self._replace(used=used+1)


def mandatory_disclosure(question):
    """The client still asks to mark every instance when a confirmation
    has exactly one possible group. Preserve the actual deck and grave
    copies for the following selection, which can be a real decision."""
    data,facts,t = question.now.data,question.facts,question.tell
    p = data.get("me")
    actions,semantics = data["actions"],question.now.semantic
    n = len(actions)
    link = facts.get("resolving")
    if (type(p) is not int or p not in (0,1) or p!=t.me or not link or not 2<=n<=255
            or type(facts.get("log_at")) is not int or facts["log_at"]<0
            or data.get("prompt")!="RunList" or data.get("subtype")!=9
            or data.get("typed_group") or data.get("joined") or data.get("goes_on")
            or data.get("selection")!=dict(min=n,max=n,count=n,multi=True,picked=[])
            or facts.get("said")!=dict(text=754,mix=[]) or facts.get("ask")!=["RunList",p,9,0]
            or facts.get("activating") or facts.get("locked")!=[]
            or question.leave is not None or question.finish is not None
            or t.applied_link!=link or t.resolving!=link or link in t.disabled or link in t.negated
            or len(semantics)!=n or question.convert.going):
        return None
    active = [v for v in facts.get("chain",()) if v["number"]==link or v["state"]==1]
    if len(active)!=1:
        return None
    source, = active
    zone,mid = source["zone"],source["card"]
    if (source["player"]!=p or source["state"]!=1 or source["number"]!=link or source.get("targets")!=[]
            or not mid or not t.code(mid) or t.running_link!=(p,zone,t.code(mid))
            or facts.get("log",[])[-2:]!=[["ChainRun",257*p,zone,link,mid],["ChainStep",257*p,zone,0,mid]]):
        return None
    public = disclosure_grave(data,p)
    if not public:
        return None
    name,grave,deck = None,{},[]
    for i,(a,row) in enumerate(zip(actions,semantics)):
        code = t.code(a.get("card_id",0))
        if (a.get("api")!="pick" or a.get("args")!=[i] or a.get("text_id") or not code
                or name and code!=name or row[0]!=wire.SELECT_CARD or row[2]!=code
                or row[5:]!=("pick",(i,))):
            return None
        name = code
        slot = a.get("candidate_slot")
        if a.get("own_deck_candidate") is True:
            if slot is not None or row[4] is not None or a.get("candidate_pile") not in (None,[p,DECK]):
                return None
            deck.append(i)
        elif (isinstance(slot,(list,tuple)) and len(slot)==3 and tuple(slot[:2])==(p,GRAVE)
              and type(slot[2]) is int and slot[2] not in grave and row[4]==tuple(slot)
              and a.get("candidate_pile") in (None,[p,GRAVE])
              and t.code(public.get(slot[2],0))==code):
            grave[slot[2]] = i
        else:
            return None
    if grave and 0<len(deck)<=data["counts"][p][DECK]:
        return [grave[i] for i in sorted(grave,reverse=True)]+deck


def field_target(data, facts, actor, row):
    """A single face-up target during activation, before any picks.

    The command names the source, or uses the generic equip selector
    with an explicit equip hint. A vacant place is never a card.
    """
    ask = facts["ask"]
    source, now = actor.get("card"), actor.get("now")
    if (data.get("subtype") != 9 or data.get("selection") is not None
            or not isinstance(ask,list) or len(ask) != 4 or ask[:2] != ["WaitInput",9]
            or any(type(x) is not int for x in ask[1:]) or ask[3] != 0
            or type(source) is not int or source <= 0
            or not isinstance(now,(tuple,list)) or len(now) != 3 or any(type(x) is not int for x in now)
            or now[0] != data["me"] or not 0 <= now[1] <= BANISHED or now[2] < 0
            or ask[2] != source and not (ask[2] == EQUIP_SELECTOR
                                         and PURPOSE.get(words(facts.get("said"))) == HINTMSG_EQUIP)
            or row.get("api") != "target" or row.get("text_id") != 0 or row.get("own_deck_candidate")
            or row.get("candidate_slot") is not None or row.get("candidate_pile") is not None):
        return False
    args = row.get("args")
    if not isinstance(args,(list,tuple)) or len(args) != 4 or any(type(x) is not int for x in args):
        return False
    p,z,i,cmd = args
    if (p not in (0,1) or not 0 <= z < HAND or i != 0 or cmd != 12 or row.get("origin",z) != z
            or type(row.get("card_id")) is not int or row["card_id"] <= 0):
        return False
    for slot, mid in ((now,source), (args[:3],row["card_id"])):
        count = data["counts"][slot[0]][slot[1]]
        occupants = [c for c in data["cards"] if (c["player"],c["locate"],c["index"]) == tuple(slot)]
        if (type(count) is not int or not slot[2] < count or len(occupants) != 1
                or occupants[0]["card_id"] != mid or occupants[0]["face_up"] is not True):
            return False
    return True


def attack_target(data, facts, phase):
    """The native server still asks for a single defending monster.
    Require the attack declaration, not just a lingering target hint.
    """
    me, actions = data.get("me"),data.get("actions",())
    log = facts.get("log") or []
    if (type(me) is not int or me not in (0,1) or data.get("turn_player")!=me or data.get("prompt")!="WaitInput"
            or phase!=3 or facts.get("ask")!=["WaitInput",8,49,2]
            or data.get("subtype")!=8 or data.get("selection") is not None or len(actions)!=1
            or "joined" in data or data.get("goes_on")
            or facts.get("activating") or facts.get("resolving") or facts.get("locked")
            or (facts.get("said") or {}).get("text")!=222 or not log or len(log[-1])!=5):
        return False
    view, attacker, defender, zone, card = log[-1]
    if (view!="BattleAttack" or type(attacker) is not int or attacker & 255 != me
            or not 0 <= attacker >> 8 < 7 or (defender,zone,card)!=(1-me,-1,0)):
        return False
    action = actions[0]
    args = action.get("args") or ()
    if (action.get("api")!="target" or len(args)!=4 or any(type(x) is not int for x in args)
            or args[0]!=1-me or not 0<=args[1]<7 or tuple(args[2:])!=(0,12)):
        return False
    for player, slot in ((me,attacker >> 8),(1-me,args[1])):
        occupants = [c for c in data["cards"] if (c["player"],c["locate"]) == (player,slot)]
        if data["counts"][player][slot]<1 or len(occupants)!=1 or occupants[0]["index"]!=0:
            return False
        unit = occupants[0]
        if player==me and (not unit["face_up"] or not unit["card_id"]):
            return False
        if player!=me and (unit["card_id"]!=action.get("card_id") or bool(unit["card_id"])!=unit["face_up"]):
            return False
    return True


def one_target(data, facts):
    """A required single target is still a native SELECT_CARD.

    The SDK can take a forced row without scoring it. Its raw reader
    still receives the target address and sends the one legal reply.
    Do not create a prompt from an animation or a follow-up click.
    """
    me = data.get("me")
    actor = facts.get("activating")
    if (type(me) is not int or me not in (0,1) or not actor or actor.get("player") != me
            or facts.get("resolving") or facts.get("locked") or not facts.get("ask")
            or "joined" in data or data.get("goes_on")
            or len(data["actions"]) != 1):
        return False
    row = data["actions"][0]
    if data.get("prompt") == "WaitInput":
        return field_target(data, facts, actor, row)
    if (facts.get("ask") != ["RunList", me, LIST, 0] or data.get("prompt") != "RunList"
            or data.get("subtype") != LIST
            or data.get("selection") != dict(count=1, min=1, max=1, multi=False, picked=[])):
        return False
    slot = row.get("candidate_slot")
    if (row.get("api") != "list" or row.get("args") != [0] or row.get("text_id")
            or row.get("own_deck_candidate") or not isinstance(slot, (list,tuple)) or len(slot) != 3
            or any(type(x) is not int for x in slot) or slot[0] not in (0,1) or slot[1] not in (GRAVE, BANISHED)
            or row.get("candidate_pile") not in (None, list(slot[:2]))):
        return False
    # A highlighted back has an address but no name. A public card
    # must agree with the same physical slot on the current board.
    player, zone, index = slot
    count = data["counts"][player][zone]
    pile = [c for c in data["cards"] if (c["player"],c["locate"]) == (player,zone)]
    if (type(count) is not int or not 0 <= index < count or len(pile) != count
            or any(type(c["index"]) is not int or type(c["face_up"]) is not bool
                   or type(c["card_id"]) is not int or c["card_id"] < 0 for c in pile)
            or {c["index"] for c in pile} != set(range(count))):
        return False
    card = next(c for c in pile if c["index"] == index)
    if card["card_id"] != row.get("card_id"):
        return False
    if not row["card_id"]:
        # The MD reader may have allocated this slot from an anonymous
        # list. A singleton can only identify the unique visible back.
        return (player != me and zone == BANISHED and not card["face_up"]
                and row.get("candidate_pile") == [player,zone]
                and all(x is card or x["face_up"] and x["card_id"] for x in pile))
    return card["face_up"] or (player == me and zone == BANISHED)


class Refused(ValueError):
    """What the player sent answers no question like the open one. That one stays open."""


class PublicMove(list):
    """The same public log row with its origin preserved across
    conversion, even when notices are interleaved or a row is deferred."""
    entry = 0
    target_entry = 0
    arrival = 0
    prior_card = 0
    source_entry = 0
    covered_pick = None
    back = 0
    back_arrival = 0
    extra_arrival = 0
    extra_entry = 0
    blind_display = None
    selected_display = None
    highlighted_arrival = 0
    grave_order = ()
    grave_exits = ()
    grave_display = False
    display_at = None

    def __init__(self, row):
        super().__init__(row)
        if isinstance(row, PublicMove):
            vars(self).update(vars(row))


def grave_highlights(rows, facts, counts):
    """Keep the public order at a lone unnamed highlight across deferred
    prompts. Later appends form a verifiable suffix. A named promotion
    can be removed from the comparison only if that exact stay then
    leaves, preserving the relative order of all the other survivors.
    """
    from ..shadow.ledger import place
    names = facts.get("pile_names")
    if not names:
        return
    positions = {}
    for k,(event,p,z,kind,mid) in enumerate(rows):
        if (event == "CardLockon" and kind == 1 and not mid and p in (0,1) and z & 255 == GRAVE
                and not getattr(rows[k],"highlighted_arrival",0)):
            positions.setdefault(p,[]).append(k)
    for p,marks in positions.items():
        if len(marks) != 1:
            continue
        k, = marks
        n = (rows[k][2]>>8)+1
        if n <= 1:
            continue
        pile, numbered = {}, set()
        for item in names:
            if (not isinstance(item,(tuple,list)) or len(item) not in (5,6)
                    or any(type(x) is not int for x in item)):
                return
            if len(item)==6:
                if item[5] <= 0 or item[5] in numbered or item[3] == item[4]:
                    return
                numbered.add(item[5])
            if tuple(item[:2]) != (p,GRAVE):
                continue
            i,mid = item[2:4]
            if not 0<=i<counts[p] or i in pile or mid <= 0:
                return
            pile[i] = mid,item[5] if len(item)==6 else 0
        if len(pile) != counts[p]:
            continue
        size = n
        appended, raised, left = [], {}, {}
        added = set()
        for move in rows[k+1:]:
            event,addr,old,new,mid = move
            if event == "CardMove":
                if place(old)[:2] == (p,GRAVE):
                    entry = getattr(move,"entry",0)
                    if not entry or not mid or old>>14 != 1 or place(old)[2] != size-1:
                        break
                    if entry in added:
                        if not appended or appended[-1] != (mid,entry):
                            break
                        appended.pop()
                    elif raised.get(entry) == mid:
                        left[entry] = raised.pop(entry)
                    else:
                        break
                    size -= 1
                if place(new)[:2] == (p,GRAVE):
                    entry = getattr(move,"arrival",0)
                    if (new>>14 != 1 or place(new)[2] != size or not mid
                            or entry and (entry in added or entry in left or entry in raised)):
                        break
                    if entry:
                        added.add(entry)
                    appended.append((mid,entry))
                    size += 1
            elif (event == "CardHappen" and place(addr)[:2] == (p,GRAVE)
                  or event == "CardLockon" and (addr & 1,old & 255)==(p,GRAVE)):
                if event == "CardHappen":
                    if addr>>14 != 1 or place(addr)[2] != size-1:
                        break
                    entry = getattr(move,"source_entry",0)
                else:
                    if new or old>>8 != size-1 or mid and mid != getattr(move,"prior_card",0):
                        break
                    entry,mid = getattr(move,"target_entry",0),getattr(move,"prior_card",0)
                if not entry or not mid or entry in left or entry in raised:
                    break
                if entry in added:
                    # These objects arrived after the unnamed highlight.
                    # Replay their exact promotions in the appended suffix.
                    if (mid,entry) not in appended:
                        break
                    appended.remove((mid,entry))
                    appended.append((mid,entry))
                else:
                    raised[entry] = mid
            elif event in ("Begins","CardFlipTurn") and place(addr)[:2]==(p,GRAVE):
                break
        else:
            kept = n-len(left)
            if (size != counts[p] or kept < 2 or raised or left.keys() & numbered
                    or any(pile[i][0] != mid or pile[i][1] and pile[i][1] != serial
                           for i,(mid,serial) in enumerate(appended,kept))):
                continue
            yield k,tuple(pile[i] for i in range(kept)),tuple(left.items())


class Standing(md.Standing):
    """Insert private notices before conversion changes public row numbering."""

    def __init__(self, cards, late=False):
        from ..shadow.piles import Arrivals

        super().__init__(cards, late)
        self.arrivals = None if late else Arrivals()
        self.public_log = []
        self.pending_notices, self.received_notices = {}, {}
        self.pending_events, self.received_displays = [], {}
        self.blind_groups, self.received_groups = {}, {}
        self.selected_groups, self.confirmed_groups = {}, {}
        self.confirmed_graves = {}
        self.returned_groups = {}
        self.disclosure = None
        self.xyz_group = self.material_plan = None
        self.resolution = None
        self.departures, self.received_departures = {}, {}
        self.covered_pick = None
        self.deck_reveal = None

    def hear(self, facts):
        """Bind visible target callbacks before the converter can
        defer their rows until a later request or insert idle notices."""
        from ..shadow.piles import EXTRA, back_entrance, references
        start = facts.get("log_at", self.heard or 0)
        if type(start) is not int or start < 0:
            raise ValueError("invalid public log offset")
        first = start if self.heard is None else self.heard
        history = None if self.heard is None and start else self.arrivals
        if history is not None:
            rows = facts["log"]
            if not start <= first <= start + len(rows):
                raise ValueError("public log cannot move backwards")
            refs = references(start,len(rows),facts.get("pile_refs", ()))
            backs = references(start,len(rows),facts.get("back_refs", ()))
            for at in range(start, first):
                if (tuple(rows[at-start]) != self.public_log[at] or
                        history.by_row.get(at, (None,))[0] != refs.get(at) or
                        history.back_by_row.get(at, (None,))[0] != backs.get(at)):
                    raise ValueError("inconsistent public log retransmission")
            fresh = rows[first-start:]
            if fresh:
                history = history.copy()
                new = [(at, stamp) for at, stamp in refs.items() if at >= first]
                new_backs = [(at, stamp) for at, stamp in backs.items() if at >= first]
                highlights = []
                for at in sorted(self.selected_groups):
                    entries = self.confirmed_graves.get(at)
                    if entries:
                        n = self.selected_groups[at][3]
                        slots = [at+i for i,r in enumerate(fresh[at-first:at-first+n])
                                 if r[0]=="CardLockon" and r[2]&255==GRAVE]
                        if len(slots)!=len(entries):
                            raise ValueError("incomplete grave disclosure")
                        highlights.extend(zip(slots,entries))
                incoming, concealed = history.read(first, fresh, new, new_backs,grave_marks=highlights)
                rows = list(rows)
                for at,stamp in highlights:
                    row = PublicMove(rows[at-start])
                    row.highlighted_arrival = history.movement[stamp]
                    row.prior_card = history.raised[at][3]
                    rows[at-start] = row
                for at, original in enumerate(fresh, first):
                    extra = original[0] == "CardMove" and original[3] >> 1 & 31 == EXTRA and original[3] >> 14 & 1
                    if back_entrance(original) is not None or at in backs or extra:
                        row = PublicMove(original)
                        row.back = backs.get(at, 0)
                        if extra and row[4]:
                            row.extra_arrival = at + 1
                        if back_entrance(original) is not None:
                            row.back_arrival = at + 1
                        rows[at-start] = row
                for at, movement in incoming.items():
                    row = PublicMove(rows[at-start])
                    row.arrival = movement
                    rows[at-start] = row
                for at, stamp in new:
                    if history.by_row[at][2] == EXTRA:
                        row = PublicMove(rows[at-start])
                        row.extra_entry = stamp
                        rows[at-start] = row
                        continue
                    kind, move = rows[at-start][0], history.movement.get(stamp, -stamp)
                    if kind == "CardMove" and at in self.received_departures and self.received_departures[at] != move:
                        raise ValueError("inconsistent public departure")
                    if kind in ("CardLockon","CardHappen","CardFlipTurn","CardMove"):
                        row = PublicMove(rows[at-start])
                        if kind == "CardLockon":
                            row.target_entry = move
                            row.prior_card = history.by_row[at][-1]
                        elif kind == "CardHappen":
                            row.source_entry = move
                        elif kind == "CardMove":
                            row.entry = move
                        else:
                            row.prior_card, row.entry = concealed[at], move
                        rows[at-start] = row
                for k,order,exits in grave_highlights(rows[first-start:],facts,history.grave_size):
                    row = PublicMove(rows[first-start+k])
                    row.grave_order = order
                    row.grave_exits = exits
                    rows[first-start+k] = row
                facts = dict(facts, log=rows)
        result = super().hear(facts)
        if history is not None:
            self.public_log.extend(map(tuple, fresh))
        self.arrivals = history
        return result

    def moved(self, event):
        at, entry = event.get("log_at"), event.get("entry")
        if type(at) is not int or at < 0 or type(entry) is not int or entry < 1:
            raise ValueError("invalid public departure")
        if at in self.received_departures:
            if self.received_departures[at] != entry:
                raise ValueError("conflicting public departure")
            return
        self.received_departures[at] = self.departures[at] = entry

    def displayed(self, event):
        at, link, p, zone, names = (event.get(k) for k in ("log_at", "link", "player", "zone", "cards"))
        if (not all(type(i) is int for i in (at, link, p, zone)) or at < 0 or p not in (0, 1)
                or zone not in (14, 15) or not 1 <= link <= 255 or not isinstance(names, list)
                or not 1 <= len(names) <= 255 or any(type(x) is not int or x <= 0 for x in names)):
            raise ValueError("invalid card display")
        key = at, link, p, zone
        names = tuple(sorted(names))
        if key in self.received_displays:
            if self.received_displays[key] != names:
                raise ValueError("inconsistent card display")
            return
        self.received_displays[key] = names
        self.pending_events.extend((at, ["ListDisplay", p, zone, link << 8 | i, mid]) for i, mid in enumerate(names))

    def selected_display(self, event):
        at,p,link,n = marker = tuple(event.get(k) for k in ("log_at","player","link","count"))
        if (not all(type(v) is int for v in marker) or at < 2 or p not in (0,1)
                or not 1 <= link <= 255 or not 2 <= n <= 255):
            raise ValueError("invalid selected display")
        entries = event.get("grave_entries",[])
        if ("grave_entries" in event and (not isinstance(entries,list) or not 0<len(entries)<n
                or any(type(i) is not int or i<=0 for i in entries) or len(set(entries))!=len(entries))):
            raise ValueError("invalid selected grave entries")
        if self.confirmed_groups.get(at) == marker:
            if self.confirmed_graves.get(at,())!=tuple(entries):
                raise ValueError("conflicting selected grave entries")
            return
        if (at < (self.heard or 0) or any(at < i+size and i < at+n
                for groups in (self.received_groups,self.confirmed_groups) for i,_,_,size in groups.values())):
            raise ValueError("late or overlapping selected display")
        self.selected_groups[at] = self.confirmed_groups[at] = marker
        if entries:
            self.confirmed_graves[at] = tuple(entries)

    def blind_display(self, event):
        start, owner, link, n = (event.get(k) for k in ("log_at","player","link","count"))
        if (not all(type(i) is int for i in (start,owner,link,n))
                or start < 0 or owner not in (0,1) or not 1 <= link <= 255 or not 2 <= n <= 255):
            raise ValueError("invalid blind display")
        marker = start,owner,link,n
        if start in self.received_groups:
            if self.received_groups[start] != marker:
                raise ValueError("conflicting blind display")
            return
        if any(start < old+size and old < start+n for groups in (self.received_groups,self.confirmed_groups)
               for old,_,_,size in groups.values()):
            raise ValueError("overlapping blind display")
        heard = self.heard or 0
        if start < heard:
            # A display-only acknowledgement may have split the group
            # before the menu identified it as a random selection. Bind
            # only buffered rows, never a message already sent to the SDK.
            end = min(start+n,heard)
            buffered = [r for r in self.convert.log if getattr(r,"display_at",None) is not None
                        and start <= r.display_at < end]
            if ([r.display_at for r in buffered] != list(range(start,end))
                    or any(not self.is_display_member(row,marker) for row in buffered)):
                raise ValueError("late or inconsistent blind display")
            for row in buffered:
                row.blind_display = marker
        self.received_groups[start] = marker
        if start+n > heard:
            self.blind_groups[start] = marker

    @staticmethod
    def is_display_member(row, marker):
        start,owner,_,count = marker
        if not isinstance(row,PublicMove) or row.display_at is None or row.blind_display:
            return False
        i = row.display_at-start
        return (0 <= i < count and row[:4] == ["CardLockon",owner,DECK | i<<8,2]
                and type(row[4]) is int and row[4] > 0)

    def missed(self, event):
        at, entry, card = event.get("log_at"), event.get("entry"), event.get("card_id")
        if (type(at) is not int or at < 0 or type(entry) is not int or entry <= 0
                or type(card) is not int or card <= 0):
            raise ValueError("invalid missed effect notice")
        key = at, entry
        if key in self.received_notices:
            if self.received_notices[key] != card:
                raise ValueError("inconsistent missed effect notice")
            return
        self.received_notices[key] = card
        self.pending_notices[key] = card
        self.pending_events.append((at, ["MissedEffect", 0, entry, 0, card]))

    def conversion_rows(self, first, rows):
        # Preserve the absolute slot only on a copy for the converter.
        # The public event log and sender's input stay immutable.
        original = rows
        if self.selected_groups or any(r[0]=="CardLockon" and r[3]==1 and r[2]&255==GRAVE for r in rows):
            from ..shadow.display import candidates, mixed_candidates
            # A selection may have been made at the very end of the
            # preceding interval. Only its two public chain rows are needed.
            before = self.public_log[max(0,first-2):first]
            base = first-len(before)
            history = [*before,*rows]
            found = {(base+at,p,link,n,0) for at,p,link,n in candidates(history,len(before))}
            for at,p,link,n,k in mixed_candidates(history,len(before)):
                # A separate blind choice or ordinary confirmation
                # authenticates exactly its own contiguous deck rows.
                positions = [base+i for i in range(at,at+n) if history[i][2]&255==DECK]
                deck = positions[0]
                if (positions==list(range(deck,deck+n-k))
                        and any(table.get(deck)==(deck,p,link,n-k)
                                for table in (self.blind_groups,self.selected_groups))):
                    continue
                if self.selected_groups.get(base+at)!=(base+at,p,link,n):
                    raise ValueError("missing audit for mixed grave display")
                found.add((base+at,p,link,n,k))
            if any((*marker,len(self.confirmed_graves.get(at,()))) not in found
                   for at,marker in self.selected_groups.items()):
                raise ValueError("selection does not match a complete public display")
            rows = list(original)
            for start,p,link,n in self.selected_groups.values():
                for i in range(start-first,start-first+n):
                    row = PublicMove(rows[i])
                    row.grave_display = start in self.confirmed_graves
                    if bool(row.highlighted_arrival)!=(row.grave_display and row[2]&255==GRAVE):
                        raise ValueError("missing grave display history")
                    row.selected_display = start,p,link,n
                    rows[i] = row
            self.selected_groups.clear()
        for i,raw in enumerate(original):
            if raw[0] == "CardLockon" and raw[3] == 2 and raw[2] & 255 == DECK:
                if rows is original:
                    rows = list(original)
                item = PublicMove(rows[i])
                item.display_at = first+i
                rows[i] = item
        if self.blind_groups:
            for marker in self.blind_groups.values():
                start,owner,_,n = marker
                if not first < start+n <= first+len(rows):
                    raise ValueError("incomplete blind display")
                for pos in range(max(0,start-first),start+n-first):
                    row = rows[pos]
                    if not self.is_display_member(row,marker):
                        raise ValueError("blind display does not match the public reveal")
                    row.blind_display = marker
            self.blind_groups.clear()
        if getattr(self, "returned_groups", None):
            from .deck_order import annotate
            markers, self.returned_groups = self.returned_groups, {}
            rows = annotate(rows, first, markers)
        if self.covered_pick is not None and rows:
            pick, self.covered_pick = self.covered_pick, None
            if first == pick.at and rows[0][0] == "CardMove":
                rows = list(rows)
                item = PublicMove(rows[0])
                item.covered_pick = pick
                rows[0] = item
        if getattr(self,"deck_reveal",None) and rows:
            (at,link,source,mid),self.deck_reveal = self.deck_reveal,None
            if first==at and rows[0][0]=="CardLockon":
                rows = list(rows)
                item = PublicMove(rows[0])
                item.deck_reveal = link,source,mid
                rows[0] = item
        if self.departures:
            rows = list(rows)
            for at, entry in self.departures.items():
                if not first <= at < first + len(rows):
                    raise ValueError("public departure outside the observed interval")
                item = PublicMove(rows[at-first])
                if (len(item) != 5 or item[0] != "CardMove" or not item[4]
                        or not (item[2] >> 1 & 31 == 16 or item[2] >> 1 & 31 == 17 and item[2] >> 14 & 1)):
                    raise ValueError("departure must reference a public pile")
                item.entry = entry
                item.arrival = getattr(rows[at-first], "arrival", 0)
                rows[at-first] = item
            self.departures.clear()
        if not self.pending_events:
            return rows
        result, used = [], 0
        for at, row in sorted(self.pending_events, key=lambda item: item[0]):
            if not first <= at <= first + len(rows):
                raise ValueError("display or missed effect outside the observed interval")
            result.extend(rows[used:at-first])
            result.append(row)
            used = at - first
        self.pending_notices.clear()
        self.pending_events.clear()
        return result + rows[used:]


class Seat(md.Seat):
    STAYS = Refused

    def __init__(self, cards, main, extra=()):
        self.teller = Teller(cards, extra)
        self.extra_request = None
        self.deck_order = self.confirmed_order = None
        self.detach_request = self.detach_confirmed = None
        self.xyz_source = None
        self.material_prefix = None
        self.top_request = None
        self.waiting = []  # messages for the player
        self.asked = None  # the open question
        self.replies, self.again = [], []  # questions and their responses: since the client took an answer; those it did not take
        self.unasked = []  # public turn and phase changes since the last converted prompt
        self.covered = None
        super().__init__(cards, main)

    def stand(self, late=False):
        out = Standing(self.cards, late)
        out.rows, out.plan = self.teller.told, ()  # rows of the log gone through; what the last answer says of the questions after it
        out.places = {}  # of the cards of the choice that goes on
        out.reader.exact = False  # better a question of Master Duel's than none
        return out

    def news(self):
        out, self.waiting = self.waiting, []
        return out

    def observe_time(self, board):
        if not board or any(k not in board for k in ("turn", "turn_player", "phase")):
            return
        point = board["turn"], board["turn_player"], board["phase"]
        if not self.unasked or point != self.unasked[-1]:
            self.unasked.append(point)

    def final_time(self, teller, board):
        """An opponent can end the game without leaving another input.
        Deliver observed transitions once, before the last LP update and WIN.
        Never infer missing turns or request a response at this boundary."""
        self.observe_time(board)
        seen = teller.board
        last, phase = seen["turn"], seen["phase"]
        out = []
        for turn, player, current in self.unasked:
            if turn < last:
                continue
            if turn != last:
                out.append(wire.say(wire.NEW_TURN, "B", teller.player(player)))
                last, phase = turn, None
            if current != phase and 0 <= current < len(wire.PHASES):
                out.append(wire.say(wire.NEW_PHASE, "H", wire.PHASES[current]))
                phase = current
        self.unasked.clear()
        return out

    def closing_news(self, teller, said, result, reason):
        """Feed the public events after our last question to the normal
        converter. This interval cannot produce another player prompt."""
        raw, closing = said["frame"]["board"], said["closing"]
        self.settle(said["events"])
        state = self.standing
        if (said["armed"] or said["frame"]["choices"] or raw["my_player"] != teller.me
                or not isinstance(closing, dict) or closing.keys()-{"pile_refs","back_refs"} != {"log", "log_at"}
                or type(closing["log_at"]) is not int or closing["log_at"] != (state.heard or 0)):
            raise ValueError("invalid final public interval")
        for key in ("pile_refs", "back_refs"):
            refs = closing.get(key,[])
            if (not isinstance(refs,list) or refs and state.arrivals is None
                    or any(not isinstance(r,list) or len(r) != 2 or any(type(n) is not int for n in r) for r in refs)):
                raise ValueError("invalid final public references")
        log = closing["log"]
        if (not isinstance(log, list) or not log or any(
                not isinstance(r, list) or len(r) != 5 or not isinstance(r[0], str)
                or not r[0].isalpha() or not r[0][0].isupper() or any(type(x) is not int for x in r[1:])
                for r in log)):
            raise ValueError("invalid final public events")
        absolute = 3 - result if teller.me and result in (1, 2) else result
        if (log[-1][:3] != ["DuelEnd", absolute, reason]
                or any(r[0] == "DuelEnd" for r in log[:-1])):
            raise ValueError("the last public row does not match the result")
        facts = dict(closing, hand=[], extra=[], field=[], resolving=0)
        state.hear(facts)
        view = state.reader.board(raw, 0)
        state.convert.events(view)
        news = teller.hear(state.convert.done, state.rows, facts, raw, final=True)
        if any(m[0] in wire.QUESTIONS for m in news):
            raise ValueError("unexpected question in the last interval")
        self.unasked.clear()
        return news

    def final_messages(self, said, outcome, opening=None):
        """One final packet group, shared by live play and offline verification."""
        if self.teller.field:
            tell, news = self.teller, self.news()
        elif opening:
            tell, news = opening
        elif ("closing" in said and said["closing"].get("log_at") == 0
              and any(row and row[0] == "DuelStart" for row in said["closing"].get("log", ()))):
            # This seat had no prompt at all. The complete public log
            # contains the deal and the starting player.
            tell, news = self.teller, []
            tell.me = said["frame"]["board"]["my_player"]
        else:
            raise ValueError("no recorded opening for this seat")
        board = said["frame"].get("board") or {}
        won, reason = WON[outcome["result"]], outcome.get("finish")
        if "closing" in said:
            closing = self.closing_news(tell, said, won + 1, reason)
            # Settling the final receipt can complete a sort before the tail.
            news += self.news() + closing
        else:
            news += tell.take_deck_shuffles()
            news += self.final_time(tell, board)
        news += [wire.say(wire.LPUPDATE, "Bi", tell.player(p), lp)
                 for p, lp in enumerate(board.get("lp") or tell.lp) if lp != tell.lp[p]]
        winner = won if won == 2 else tell.player(tell.me) ^ won
        return [*news, wire.say(wire.WIN, "2B", winner, REASONS.get(reason, 0x10))]

    def opening(self):
        """The opening messages when the only prompts so far were
        answered by the client. Leave the ordinary decision stream intact."""
        if (self.open is None or not self.facts or self.facts.get("log_at")
                or not any(row[0] == "DuelStart" for row in self.facts["log"])):
            return None
        convert = deepcopy(self.open.convert)
        convert.events(self.now.board, self.facts["field"])
        tell = Teller(self.cards, self.teller.deck)
        tell.conversion_version = self.teller.conversion_version
        messages = tell.hear(convert.done, 0, self.facts, self.open.reader.raw)
        self.unasked.clear()
        return tell, messages

    def hear(self, said):
        """Reissue an undelivered group row only for an identical prompt.

        Its earlier receipts and all SDK questions already belong to the
        same open operation. Advancing the reader again would duplicate
        updates even if it happened to choose the same row.
        """
        if (self.given and (getattr(self.standing,"resolution",None)
                            or getattr(self,"used_material_prefix",False))
                and resolution.repeated(self.said,said,self.given)):
            self.said,self.seq = said,said["seq"]
            self.given = self.seq,self.given[1]
            return self.given[1]
        self.used_material_prefix = False
        return super().hear(said)

    def settle(self, events):
        answer = self.given
        given = self.given and self.open
        super().settle(events)
        accepted = given is not None and self.standing is given
        self.material_prefix = self.deck_prefix = None
        controls = [e for e in events if e["name"] in (*md.TAKEN,*md.OTHER,"Gap","Stalled")]
        if (answer or controls or not self.said or self.said.get("seq") != self.seq-1):
            self.standing.deck_reveal = None
        if answer and self.now is not None and getattr(self.teller,"conversion_version",0)>=15:
            if self.submitted(answer,accepted,controls):
                self.standing.deck_reveal = resolution.deck_reveal(self.now,self.facts,self.teller,answer[1])
                self.deck_prefix = resolution.first_deck_pick(self.now,self.facts,self.teller,answer[1])
                self.material_prefix = resolution.MaterialPrefix.accepted(self.now,self.facts,self.teller,answer[1])
        if self.deck_order or self.confirmed_order:
            if controls:
                self.confirmed_order = None
            pending, self.deck_order = self.deck_order, None
            if pending and accepted and len(controls) == 1:
                self.deck_order = pending.accepted(self, answer, controls[0])
            markers = [e for e in events if e["name"] == "DeckBottom"]
            if markers and self.confirmed_order:
                proved, self.confirmed_order = self.confirmed_order, None
                if len(markers) != 1:
                    raise ValueError("duplicate deck return")
                proved.bottom(self, markers[0])
        if answer or events:
            if (answer or controls) and getattr(self.teller, "conversion_version", 0) >= 12:
                self.teller.fusion_proof = (
                    fusion.accepted(self.teller, self.now, self.standing.reader, self.facts)
                    if self.submitted(answer, accepted, controls) else None
                )
            if answer or controls:
                self.xyz_source = None
                if not self.submitted(answer,accepted,controls,kind="Picked"):
                    self.standing.material_plan = None
                if self.submitted(answer,accepted,controls):
                    self.xyz_source = xyz_materials.summon_command(
                        self.said,answer,self.teller,self.standing.reader.last)
                else:
                    self.standing.xyz_group = None
                    if getattr(self.standing,"resolution",None):
                        self.standing.resolution = None
                        self.replies = []
        self.confirm_detach(answer, events, accepted)
        self.confirm_selection(answer, events, accepted)
        for event in events:
            if event["name"] == "MissedEffect":
                self.standing.missed(event)
            elif event["name"] == "CardsShown":
                self.standing.displayed(event)
            elif event["name"] == "BlindDisplay":
                self.standing.blind_display(event)
            elif event["name"] == "PublicDeckBottom":
                at, p, link, n, size = values = tuple(event.get(key) for key in
                                                     ("log_at", "player", "link", "count", "size"))
                if (any(type(x) is not int for x in values) or at < (self.standing.heard or 0)
                        or p not in (0,1) or not 1 <= link <= 255 or not 2 <= n < size <= 255
                        or at in self.standing.returned_groups):
                    raise ValueError("invalid public deck return")
                self.standing.returned_groups[at] = p, link, n, size
            elif event["name"] == "SelectedDisplay":
                self.standing.selected_display(event)
            elif event["name"] == "CardMove" and (
                    event.get("entry") is not None or event.get("log_at") is not None):
                # Older recordings can carry both optional fields
                # as null for ordinary moves. A partial reference is invalid.
                self.standing.moved(event)
        if given:
            self.covered, pick = covered.acknowledge(
                self.teller,self.covered,self.said,answer,events,self.replies
            ) if self.standing is given else (None,None)
            if pick is not None:
                self.standing.covered_pick = pick
            self.again, self.replies = [] if self.standing is given else self.replies, []

    def submitted(self, answer, accepted, controls, *, kind="Submitted"):
        return (accepted and answer and self.seq == answer[0]+1 and len(controls)==1
                and controls[0]["name"] == kind and all(type(controls[0].get(k)) is int
                                                              for k in ("request","choice"))
                and (controls[0]["request"],controls[0]["choice"]) == answer)

    def confirm_detach(self, answer, events, accepted):
        """A skipped packet does not prove that the handler was accepted."""
        pending, self.detach_request = self.detach_request, None
        if not pending and not self.detach_confirmed:
            return
        controls = [e for e in events if e["name"] in (*md.TAKEN,*md.OTHER,"Gap","Stalled")]
        if controls or pending:
            self.detach_confirmed = None
        if pending and answer == pending[0] and self.submitted(answer,accepted,controls):
            self.detach_confirmed = pending[1]

    def confirm_selection(self, answer, events, accepted):
        """Promote an intended identity only after this exact list row was submitted."""
        pending, self.extra_request = self.extra_request, None
        top, self.top_request = self.top_request, None
        t = self.teller
        if not pending and not top and getattr(t,"top_menu",None) is None and not t.extra_choice:
            return
        controls = [e for e in events if e["name"] in (*md.TAKEN,*md.OTHER,"Gap","Stalled")]
        if getattr(t,"top_menu",None) is not None and controls:
            t.top_closed = True
        if not answer and not pending and not top and not controls:
            return
        if (not accepted or not answer or len(controls) != 1 or controls[0]["name"] != "Submitted"
                or any(type(controls[0].get(k)) is not int for k in ("request","choice"))
                or (controls[0]["request"],controls[0]["choice"]) != answer):
            t.extra_choice = None
            t.top_choice = None
            return
        if top:
            expected, menu = top
            t.top_choice = answer[1] if answer == expected and menu is t.top_menu and menu.current(t) else None
        if pending:
            expected, group, obj = pending
            t.extra_choice = (obj if expected == answer and t.extra_group is group
                              and obj in t.confirmed_extra(1-t.me) else None)

    def ask(self):
        # The follower reports a completed order at the next question.
        self.confirmed_order = None
        reader, convert = self.open.reader, self.open.convert
        self.now = now = reader.read(dict(self.said, facts=self.facts), self.main)
        if now.rule is None and (group := typed_group(now.data, self.facts, self.cards)):
            now.data["typed_group"] = group
        msg = MESSAGES[now.menu[0, 0]]
        operation, self.open.resolution = getattr(self.open,"resolution",None), None
        source = operation
        follow_pick = None
        if (isinstance(operation,resolution.Adding) or isinstance(operation,resolution.Detaching)
                and (operation.need_list or len(operation.depths)>1)):
            if msg!=wire.SELECT_CARD or self.open.plan:
                raise ValueError("unexpected operation during grouped selection")
            follow_pick,self.open.resolution = operation.advance(now,self.facts,self.teller)
        material_plan = getattr(self.open,"material_plan",None)
        if material_plan:
            if msg != wire.SELECT_CARD or self.open.plan:
                raise ValueError("unexpected material selection continuation")
            index, self.open.material_plan = material_plan.advance(now,self.facts,self.teller)
            if now.rule is not None and now.rule != index:
                raise ValueError("conflicting material list continuation")
            convert.frame(self.facts, **now.parts())
            return self.take(index)
        pending = getattr(self.open,"disclosure",None)
        continued = pending.advance(now,self.facts,self.teller) if pending and msg==wire.SELECT_CARD else None
        if pending and continued is None and (now.data.get("selection") or {}).get("picked"):
            # A singleton is not permission to finish a different or
            # malformed group. Reject before applying the usual rules.
            raise ValueError("inconsistent disclosure continuation")
        self.open.disclosure = None
        xyz_source, self.xyz_source = getattr(self,"xyz_source",None), None
        material, self.open.xyz_group = getattr(self.open,"xyz_group",None), None
        next_material = (material.advance(now,self.facts,self.teller,reader)
                         if material and msg == wire.SELECT_CARD else None)
        if (material and next_material is None and (self.facts.get("ask") or [])[:3] == ["WaitInput",8,material.host]
                and self.facts.get("log_at") == material.at and not self.facts.get("log")):
            raise ValueError("Xyz material group changed before the next pick")
        k = now.rule
        proof, self.detach_confirmed = getattr(self,"detach_confirmed",None), None
        host = msg == wire.SELECT_CARD and not self.open.plan and xyz.choose_host(
            proof,now,self.facts,reader,convert,self.teller)
        if (k is None and not host and msg == wire.SELECT_CARD and not self.open.plan
                and self.facts.get("resolving") and getattr(self.teller, "conversion_version", 0) >= 12):
            size = fusion.step(self.teller, reader, now, self.facts)
            if size is not None:
                now.data["fusion_size"] = size
        explicit = k is None and not host and msg == wire.SELECT_CARD and not self.open.plan and (
            "fusion_size" in now.data or
            one_target(now.data,self.facts)
            or self.teller.conversion_version>=7 and attack_target(
                now.data,self.facts,self.said.get("frame",{}).get("board",{}).get("phase")))
        if k is None and not host and not explicit:
            k = convert.settled(now.data, self.facts, msg)
        if continued is not None:
            index,self.open.disclosure = continued
            if k is not None and k!=index:
                raise ValueError("conflicting disclosure continuation")
        if next_material is not None:
            pick, self.open.xyz_group = next_material
            if continued is not None or k is not None and k != pick:
                raise ValueError("conflicting Xyz material selection")
        if follow_pick is not None and (continued is not None or next_material is not None
                                        or k is not None and k!=follow_pick):
            raise ValueError("conflicting operation continuation")
        if isinstance(operation,resolution.Adding) and self.teller.conversion_version>=5:
            # Both choices have already been made. Keep the public log
            # together until the second receipt, including when there
            # are several legal rows in this intermediate window.
            return self.give(follow_pick,own=False)
        if k is not None:
            if k==0 and msg==wire.SELECT_CARD and not self.open.plan and not operation:
                self.open.resolution = resolution.Host.first(now,self.facts,self.teller)
            return self.give(k, own=False)
        frame, done = convert.frame(self.facts, **now.parts()), convert.done
        # What a client asks again while the player thinks is the same question: that the seat has seen nothing (Idle) is no event.
        happened = any(row[0] != "Idle" for row, _ in done[max(0, self.teller.told - self.open.rows):])
        kept = len(self.waiting)
        self.waiting += self.teller.hear(done, self.open.rows, self.facts, reader.raw, convert.attachments(now.board, self.facts["field"]))
        self.unasked.clear()
        self.open.rows += len(done)
        if follow_pick is not None:
            return self.take(follow_pick)
        if next_material is not None:
            return self.take(pick)
        if continued is not None:
            return self.take(index)
        for n, step in enumerate(self.open.plan):
            k = follow(step, now, convert.going)
            if k is not None:
                self.open.plan = self.open.plan[n + 1:]
                return self.take(k)
            if step.kind != "end":
                break
        self.open.plan = ()
        address = convert.going and resolution.deck_pick_address(
            getattr(self,"deck_prefix",None),now,self.facts,self.teller)
        if address:
            key,slot = address
            self.open.places[key] = slot
        question = Question(self.teller, convert, now, frame, self.facts, self.open.places,
                            choose_host=host, xyz_source=xyz_source, resolution_source=source,
                            material_prefix=getattr(self,"material_prefix",None))
        question.used_deck_prefix = bool(address)
        before = self.asked
        if msg==wire.SELECT_CARD and not self.again and (group:=mandatory_disclosure(question)):
            # Clients still confirm each pick. Only a validated prefix
            # of this exact group can continue without an SDK question.
            self.asked = None
            self.open.disclosure = Disclosure.begin(question,group)
            return self.take(group[0])
        self.asked = question
        while self.again and not happened and question.messages == self.again[0][0]:  # the client did not take the answer to it
            out = self.answered(self.again.pop(0)[1])
            if out is not question:
                return out
        self.again = []
        if happened or not before or question.messages != before.messages or any(body[0] != wire.UPDATE_DATA for body in self.waiting[kept:]):
            self.waiting += question.messages
        else:  # the player still has it, and the cards as they are
            del self.waiting[kept:]
        return question

    def answer(self, response):
        """The player's answer to the open question, as it sends it to YGOPro's server."""
        if not self.open or self.given or not self.asked:
            raise ValueError("no question is open")
        # A continued selection updates the existing Question in place.
        # A new question in the same MD request was already queued by
        # ask(). Sending it again would make the SDK answer it twice.
        current = self.asked
        out = self.tried(self.answered, response)
        if out is current:
            self.waiting += current.messages
        return out

    def answered(self, response):
        """What the client is told for it, or the same question where the choice goes on: then with other messages."""
        question, said = self.asked, self.asked.messages
        try:
            answer = question.read(response)
        except (LookupError, TypeError, ValueError) as err:
            raise Refused(f"{response.hex()} to {said[-1].hex()}: {err!r}") from None
        self.replies.append((said, response))
        if answer is None:
            return question
        self.asked, (k, self.open.plan) = None, answer
        self.deck_order = getattr(question, "deck_order", None)
        self.open.xyz_group = getattr(question, "xyz_group", None)
        self.open.material_plan = getattr(question, "material_plan", None)
        self.open.resolution = getattr(question, "resolution", None)
        result = self.take(k)
        self.used_material_prefix = bool((getattr(question,"used_material_prefix",False)
                                          or getattr(question,"used_deck_prefix",False))
                                         and type(result) is int and self.given==(self.said["seq"],result))
        detach = getattr(question,"detach",None)
        if (detach and type(result) is int and self.given == (self.said["seq"], result)
                and question.actions[k].get("api") == "dialog" and question.actions[k].get("args") == [1]):
            self.detach_request = self.given, detach
        top = getattr(question,"top_request",None)
        if (top and type(result) is int and k == result and self.given == (self.said["seq"], result)
                and self.said["frame"]["choices"][result]["api"] == "list"
                and self.said["frame"]["choices"][result]["args"] == [result]):
            self.top_request = self.given,top
        extra = getattr(question,"extra_request",None)
        if (extra and type(result) is int and self.given == (self.said["seq"], result)
                and self.said["frame"]["choices"][result]["api"] == "list"):
            self.extra_request = self.given,*extra
        return result

    def take(self, k):
        self.open.convert.answered(self.now.semantic[k])
        return self.give(k)
