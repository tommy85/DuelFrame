"""A fixed YGOPro operation can span several confirmed MD windows.

The last host receipt, resolving link and positions in the visible stack
bind the first menu. Every later step consumes a particular move or receipt.
"""
from __future__ import annotations

from typing import NamedTuple

from ..md.request import BANISHED, DECK, DETACHED, GRAVE, HAND, XYZ
from ..md.view import DETACH, place
from . import wire, xyz
from .scripts import scripts
from .selection import deck_sequences
from .tell import ADDED

ADD = 506


def repeated(old,new,given):
    """No receipt, other input or new evidence may intervene."""
    seq,k = given
    if (not old or old.get("seq")!=seq or type(new.get("seq")) is not int or new["seq"]!=seq+1
            or not old.get("armed") or not old.get("facts") or not 0<=k<len(old["frame"]["choices"])):
        return False
    prompt = old["frame"]["window"]
    return (prompt in ("WaitInput","RunList") and isinstance(new.get("events"),list)
            and all(e=={"name":prompt} for e in new["events"])
            and dict(new,seq=seq,events=old["events"])==old)


class Effect(NamedTuple):
    me: int
    zone: int
    mid: int
    number: int
    effect: int

    @classmethod
    def current(cls, f, me):
        link = f.get("resolving")
        if (type(link) is not int or not 0<link<=255 or f.get("activating")
                or f.get("locked") or type(f.get("log_at")) is not int):
            return None
        active = [a for a in f["chain"] if a["state"]==1 or a["number"]==link]
        if len(active)!=1:
            return None
        a, = active
        z, mid, effect = a["zone"], a["card"], a.get("effect")
        if (a["state"]==1 and a["number"]==link and a["player"]==me
                and type(z) is int and 0<=z<7 and a.get("now")==[me,z,0]
                and type(mid) is int and mid>0 and type(effect) is int):
            return cls(me,z,mid,link,effect)

    def bound(self, q, hint):
        t, cv = q.tell,q.convert
        code = t.code(self.mid)
        if (not code or not t.kind(code) & XYZ or t.conversion_version<4
                or t.resolving!=self.number or t.applied_link!=self.number
                or t.running_link!=(self.me,self.zone,code)
                or t.chain_cards.get(self.number)!=(*t.running_link,self.effect)
                or self.number in t.negated or self.number in t.disabled
                or self.current(q.facts,t.me)!=self or q.hint()!=hint):
            return None
        index = cv.listed(code,self.effect)
        owner, _, purpose = cv.aim
        if type(index) is not int or owner!=(code,str(index),1,self.number) or purpose!=hint:
            return None
        return next((size for k,kind,size in scripts().get("resolution_groups",{}).get(str(code),())
                     if k==index and kind==hint),None)

    def stack(self, data, f, *, explicit_host=False):
        """Without a direct material address, only one host may carry materials."""
        shown = [x for x in data["cards"] if x["player"]==self.me and x["locate"]<7
                 and (x["locate"]==self.zone or not explicit_host and x.get("overlay"))]
        stacks = [x for x in f["field"] if x["at"][0]==self.me and x["at"][1]<7
                  and (x["at"][1]==self.zone or not explicit_host and x.get("under"))]
        if len(shown)!=1 or len(stacks)!=1:
            return None
        c,s = shown[0],stacks[0]
        under = s.get("under")
        if (data["me"]==self.me and c["locate"]==self.zone and c["index"]==0 and c["face_up"] is True
                and s["at"]==[self.me,self.zone] and s.get("current_id")==c["card_id"]==self.mid
                and s.get("negated") is False and isinstance(under,list)
                and len(under)==c.get("overlay") and all(type(mid) is int and mid>0 for mid in under)):
            return tuple(under)

    def host(self, now, f, t):
        args = [self.me,self.zone,0,12]
        data = now.data
        return (f["ask"]==["WaitInput",9,self.mid,-1] and f["said"]==dict(text=DETACHED,mix=[])
                and (data["prompt"],data["subtype"])==("WaitInput",9) and not data["selection"]
                and data["actions"]==[dict(api="target",args=args,card_id=self.mid,text_id=0)]
                and now.seen==[0] and now.semantic==[
                    (wire.SELECT_CARD,0,t.code(self.mid),None,tuple(args[:3]),"target",tuple(args))])


def list_items(now, f, t, subtype, *, player=None):
    """Check one compulsory list and the bijection to its original rows."""
    data = now.data
    rows = data["actions"]
    n = len(rows)
    player = t.me if player is None else player
    if (not 1<=n<=255 or f["ask"]!=["RunList",player,subtype,0] or data["me"]!=player
            or (data["prompt"],data["subtype"])!=("RunList",subtype)
            or data["selection"]!=dict(min=1,max=1,count=n,multi=False,picked=[])
            or data.get("typed_group") or data.get("joined") or now.seen!=list(range(n))
            or len(now.semantic)!=n):
        return None
    for i,a in enumerate(rows):
        code = t.code(a.get("card_id",0))
        if (not code or a["api"]!="list" or a["args"]!=[i] or a.get("text_id")!=0
                or a.get("candidate_slot") is not None or a.get("candidate_pile") is not None
                or now.semantic[i]!=(wire.SELECT_CARD,0,code,None,None,"list",(i,))):
            return None
    return rows


def deck_reveal(now,facts,t,selected):
    """Bind an accepted own-deck reveal to the immediately following log."""
    if (facts.get("said") != dict(text=59,mix=[]) or not facts.get("resolving")
            or now.data.get("subtype") != 6 or not t.running_link or not t.running_link[2]
            or not facts["resolving"] == t.resolving == t.applied_link
            or not (rows := list_items(now,facts,t,6)) or not 0<=selected<len(rows)
            or any(x.get("own_deck_candidate") is not True for x in rows)):
        return None
    active = [x for x in facts.get("chain",()) if x.get("number")==t.resolving]
    if len(active)!=1 or active[0].get("state")!=1:
        return None
    link = active[0]
    source = link["player"],link["zone"],t.code(link["card"]),link["effect"]
    if source[:3]!=t.running_link or t.chain_cards.get(t.resolving)!=source:
        return None
    return facts["log_at"]+len(facts["log"]),t.resolving,t.running_link,rows[selected]["card_id"]


def first_deck_pick(now, facts, t, selected):
    """A compulsory first list may have been handled without an SDK
    request. Its deck address is synthetic, as for an ordinary listing.
    The next SelectUnselect renumbers the selected suffix independently."""
    if (selected!=0 or len(now.data.get("actions",()))!=1 or now.chosen
            or not now.data["actions"][0].get("own_deck_candidate")):
        return None
    player = now.data.get("me")
    if type(player) is not int or player not in (0,1):
        return None
    rows = list_items(now,facts,t,6,player=player)
    if not rows or rows[0].get("material_slot") or rows[0].get("own_deck_candidate") is not True:
        return None
    return player,now.semantic[0][2],facts["log_at"]+len(facts["log"])


def deck_pick_address(prefix,now,facts,t):
    """Map the confirmed MD seat only after the SDK opening is available."""
    if prefix is None or not t.field:
        return None
    player,code,at = prefix
    if (now.data.get("prompt")=="RunList" and now.data.get("me")==t.me==player
            and now.before==1 and now.chosen==[(0,None,code)] and facts.get("log_at")==at
            and facts.get("log")==[]):
        return (0,None,code),(t.player(player),wire.DECK,0,8)


class MaterialPrefix(NamedTuple):
    """An accepted list row keeps its position when a later list restarts at zero."""
    effect: Effect
    next_row: int
    hint: dict
    stack: tuple
    row: dict
    code: int

    @classmethod
    def accepted(cls, now, facts, t, selected=0):
        data = now.data
        menu = data.get("actions",())
        if (type(selected) is not int or not 0<=selected<len(menu) or not menu[selected].get("material_slot") or now.chosen
                or not (effect:=Effect.current(facts,t.me)) or not list_items(now,facts,t,6)):
            return None
        row = menu[selected]
        stack = effect.stack(data,facts,explicit_host=True)
        if not stack or row["material_slot"][:2]!=[t.me,effect.zone]:
            return None
        return cls(effect,facts["log_at"]+len(facts["log"]),facts.get("said"),stack,row,
                   now.semantic[selected][2])

    def place(self, q, rows, cards):
        t,f,now = q.tell,q.facts,q.now
        if (now.before!=1 or now.chosen!=[(self.row["args"][0],None,self.code)] or f.get("log")!=[]
                or f.get("log_at")!=self.next_row or f.get("said")!=self.hint
                or f.get("ask")!=["RunList",t.me,39,0] or Effect.current(f,t.me)!=self.effect
                or self.effect.stack(now.data,f,explicit_host=True)!=self.stack
                or not rows or q.finish is None or q.leave is not None
                or any((q.actions[k].get("material_slot") or [])[:2]!=self.row["material_slot"][:2]
                       for k in rows)):
            return None
        at = xyz.material_place(t,f,self.row,self.code)
        if any(c[1:]==at for c in cards):
            raise ValueError("previous material is still selectable")
        return (self.code,*at)


def public_counts(data):
    return tuple(data["counts"][p][z] for p in (0,1) for z in (GRAVE,BANISHED))


class Host(NamedTuple):
    source: Effect
    at: int
    stack: tuple
    piles: tuple

    @classmethod
    def first(cls, now, f, t):
        if ((f.get("ask") or [])[:2]!=["WaitInput",9] or getattr(t,"conversion_version",1)<4
                or not f["log"]):
            return None
        source = Effect.current(f,t.me)
        if not source or not source.host(now,f,t):
            return None
        p,z,mid = source[:3]
        if (f["log"][-1]!=["ChainStep",257*p,z,0,mid]
                or str(t.code(mid)) not in scripts().get("resolution_groups",{})):
            return None
        stack = source.stack(now.data,f)
        if stack:
            return cls(source,f["log_at"]+len(f["log"]),stack,public_counts(now.data))

    def rows(self, now, f, t):
        s = self.source
        if (f["log_at"]!=self.at or f["log"] or f["said"]!=dict(text=DETACHED,mix=[])
                or s.current(f,t.me)!=s or s.stack(now.data,f)!=self.stack
                or public_counts(now.data)!=self.piles):
            return None
        items = list_items(now,f,t,39)
        if not items or len(items)!=len(self.stack):
            return None
        positions = []
        for a in items:
            slot = a.get("material_slot")
            if (a.get("own_deck_candidate") is not False or not isinstance(slot,(list,tuple)) or len(slot)!=3
                    or tuple(slot[:2])!=s[:2] or type(slot[2]) is not int or not 1<=slot[2]<=len(self.stack)
                    or self.stack[slot[2]-1]!=a["card_id"]):
                return None
            positions.append(slot[2])
        if len(set(positions))==len(items):
            return positions

    def question(self, q, rows, cards):
        n = self.source.bound(q,DETACH)
        if (not n or n>len(cards) or q.convert.going or q.leave is not None or q.finish is not None
                or not self.rows(q.now,q.facts,q.tell)):
            return None
        positions = [(q.me,wire.MZONE|wire.OVERLAY,self.source.zone,i) for i in range(len(cards))]
        if [item[1:] for item in cards]!=positions:
            return None
        q.say(wire.SELECT_CARD,bytes([q.me,0,n,n,len(rows)])+q.shown(cards),DETACH)

        def answer(response):
            # The core detaches in original stack order, irrespective of
            # response order. The list can use a different row order.
            chosen = sorted(q.picked(response,n,n,len(rows)))
            plan = tuple(q.actions[rows[i]]["material_slot"][2] for i in chosen)
            q.resolution = Detaching(self,plan)
            return rows[chosen[0]],()
        return answer


class Detaching(NamedTuple):
    host: Host
    depths: tuple
    need_list: bool = False

    def moved(self, now, f):
        """Remove exactly the selected depth, then renumber survivors."""
        old, depth = self.host,self.depths[0]
        s = old.source
        if (f["log_at"]!=old.at or len(f["log"])!=1 or s.current(f,s.me)!=s):
            return None
        name,reason,src,dst,mid = f["log"][0]
        p,z,i = place(dst)
        if (name!="CardMove" or reason!=0 or src!=(1<<14 | depth<<6 | s.zone<<1 | s.me)
                or old.stack[depth-1]!=mid or z not in (GRAVE,BANISHED) or dst>>14!=1):
            return None
        expected = list(old.piles)
        slot = p*2+(z==BANISHED)
        if expected[slot]!=i:
            return None
        expected[slot]+=1
        dest = [card for card in now.data["cards"] if (card["player"],card["locate"],card["index"])==(p,z,i)]
        if (tuple(expected)!=public_counts(now.data) or len(dest)!=1 or dest[0]["card_id"]!=mid
                or dest[0]["face_up"] is not True):
            return None
        stack = old.stack[:depth-1]+old.stack[depth:]
        return Host(s,old.at+1,stack,tuple(expected))

    def advance(self, now, f, t):
        if self.need_list:
            positions = self.host.rows(now,f,t)
            if not positions:
                raise ValueError("material menu changed during detachment")
            return positions.index(self.depths[0]),self._replace(need_list=False)
        s = self.host.source
        host = self.moved(now,f)
        if not host or not s.host(now,f,t) or s.stack(now.data,f)!=host.stack:
            raise ValueError("wrong material or host after detachment")
        rest = tuple(d-int(d>self.depths[0]) for d in self.depths[1:])
        return 0,Detaching(host,rest,True)

    def question(self, q, rows, cards):
        """The next choice can begin only after the last material left."""
        t,f = q.tell,q.facts
        src = self.host.source
        if self.need_list or len(self.depths)!=1 or f.get("ask")!=["RunList",t.me,6,0]:
            return None
        host = self.moved(q.now,f)
        size = src.bound(q,ADD)
        # A chosen suffix containing two cards or more uses the native
        # group's private creation order (libgroup.cpp). A concealed
        # deck menu cannot establish it. Only contract when all nonfinal
        # choices have at most one selected card.
        if (not host or not size or size-1>1 or q.convert.going or q.leave is not None or q.finish is not None
                or src.stack(q.now.data,f)!=host.stack or not own_deck(q.now,f,t)
                or len({c[0] for c in cards})<size
                or any(not code or (p,z,pos)!=(q.me,wire.DECK,8) for code,p,z,_,pos in cards)):
            return None
        return distinct(q,rows,cards,host,size)


def own_deck(now,f,t):
    items = list_items(now,f,t,6)
    if (items and f["said"] in (dict(text=51,mix=[]),dict(text=88,mix=[]))
            and len(items)<=now.data["counts"][t.me][DECK]
            and all(r.get("own_deck_candidate") is True and "material_slot" not in r for r in items)):
        return tuple(r["card_id"] for r in items)


class Adding(NamedTuple):
    """Submit the next chosen name only after a visible addition and reveal."""
    host: Host
    offered: tuple
    choices: tuple
    hand_size: int
    deck_size: int

    def advance(self,now,f,t):
        src = self.host.source
        if (f["log_at"]!=self.host.at or len(f["log"])!=2 or src.current(f,t.me)!=src
                or public_counts(now.data)!=self.host.piles
                or src.stack(now.data,f)!=self.host.stack):
            raise ValueError("unexpected chain during a deck selection")
        move, reveal = f["log"]
        name,reason,begin,end,mid = move
        p,z,i = place(end)
        hand = [x for x in now.data["cards"] if (x["player"],x["locate"])==(t.me,HAND)]
        if (name!="CardMove" or reason!=ADDED<<16 or (p,z)!=(t.me,HAND) or end>>14
                or begin!=(DECK<<1 | t.me) or mid!=self.choices[0]
                or i!=self.hand_size or self.deck_size-1!=now.data["counts"][t.me][DECK]
                or i+1!=now.data["counts"][t.me][HAND] or len(hand)!=i+1
                or sorted(x["index"] for x in hand)!=list(range(i+1))
                or not any(x["index"]==i and x["card_id"]==mid for x in hand)
                or reveal!=["CardLockon",p,i<<8 | HAND,2,mid]):
            raise ValueError("unconfirmed addition from deck")
        seen = own_deck(now,f,t)
        left = [x for x in self.offered if t.code(x)!=t.code(mid)]
        if not seen or sorted(seen)!=sorted(left) or self.choices[1] not in seen:
            raise ValueError("different remaining deck candidates")
        # Only copies in the unrevealed deck are interchangeable. The
        # selected printing must still be offered.
        return seen.index(self.choices[1]),None


def distinct(q,rows,cards,host,size):
    """SelectSubGroup with a fixed size and different names.

    Finish all native SELECT_UNSELECT_CARD requests before the first MD
    action. A change of mind in the chosen suffix is then reversible.
    """
    chosen = []

    def ask():
        selected = {cards[k][0] for k in chosen}
        remaining = [k for k,c in enumerate(cards) if c[0] not in selected]
        free = deck_sequences([cards[k] for k in remaining],q.me)
        used = deck_sequences([cards[k] for k in chosen],q.me,len(free))
        head = bytes([q.me,0,0,size,size,len(free)])
        q.messages = []
        q.say(wire.SELECT_UNSELECT_CARD,head+q.shown(free)+bytes([len(used)])+q.shown(used),
              0 if q.asked else ADD)
        q.asked = True

        def select(response):
            i, = q.picked(response,1,1,len(free)+len(used))
            if i<len(free):
                chosen.append(remaining[i])
            else:
                chosen.pop(i-len(free))
            if len(chosen)<size:
                q.read = ask()
                return None
            offered = tuple(r["card_id"] for r in q.actions)
            if q.tell.conversion_version>=5:
                # The hidden-deck menu was sorted by card_operation_sort.
                # The same native comparator moves the completed group.
                # Do not change either of the agent's recorded replies.
                chosen.sort()
            counts = q.now.data["counts"][host.source.me]
            q.resolution = Adding(host,offered,tuple(offered[rows[k]] for k in chosen),counts[HAND],counts[DECK])
            return rows[chosen[0]],()
        return select
    return ask()
