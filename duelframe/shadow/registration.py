"""Evidence retained when native resolution passes a published response.

Keep the instance and the boundaries of the verified prefix only. Never
cache an answer, an opponent menu or a reconstruction of the private cost.
The replay must still emit every public row and match each seat question.
"""
from dataclasses import dataclass

from . import engine, piles, targets
from .base import EXTRA, GRAVE, HAND
from .ledger import place


@dataclass(frozen=True)
class Registration:
    window: int
    confirmed: int
    start: int
    at: int
    own_uid: int
    uid: int
    records: tuple


def source(s,n,player):
    """Resolve the public announcement against the current local stay."""
    view,where,mid,word,name = s.want[n]
    p,z,i = slot = place(where)
    if (view!="CardHappen" or p!=player or not mid or mid!=name or word<=0 or word&65535
            or where>>14!=1 or not (z<HAND or z==GRAVE or z==EXTRA and player==s.me)):
        return None
    if z>=HAND:
        uid = piles.current(s,n)
        pile = s.pile(p,z)
        if (not uid or uid&1!=p or uid not in pile or len(set(pile))!=len(pile)
                or len(pile)!=s.e("DuelGetCardNum",p,z)
                or s.arrivals.by_row[n][1:]!=(p,z,mid)):
            return None
        slot = p,z,pile.index(uid)
    elif i or not (uid:=s.uid(*slot)) or not s.e("DuelGetCardFace",*slot)&255:
        return None
    if s.uid(*slot)!=uid or s.card(uid)!=mid:
        return None
    return uid,slot


def declaration(s,start,end,packet):
    """The observed links must still be open at the response menu."""
    chain = packet["facts"].get("chain")
    if (not isinstance(chain,list) or len(chain)<2
            or targets.snapshot(s.want[start:end])!=targets.receipt(chain)):
        return None
    rows,turn = [],packet["frame"]["board"]["turn"]
    n = start
    for j,link in enumerate(chain,1):
        if n>=end:
            return None
        rows.append(n)
        event,addr,mid,word,name = s.want[n]
        p,z,_ = place(addr)
        if (event!="CardHappen" or not mid or mid!=name or addr>>14!=1 or word<=0 or word&65535
                or p!=(s.me if j==1 else s.him) or link.get("state")!=0
                or (link["player"],link["zone"],link["card"],link["effect"])!=(p,z,mid,word>>16)):
            return None
        n+=1
        locks = []
        while n<end and s.want[n][0] in ("CardMove","CardLockon","DeckShuffle","RunDialog"):
            kind,a,b,c,card = s.want[n]
            if kind=="CardLockon":
                if a not in (0,1) or c or card:
                    return None
                locks.append([a,b&255,b>>8])
            elif kind=="DeckShuffle":
                if (a,b,c,card)!=(p,0,0,0):
                    return None
            elif kind=="RunDialog":
                if p!=s.me or a!=p or b!=4 or not c or card:
                    return None
            elif not a>>24&1 or not card or not c>>14&1:
                return None
            n+=1
        if n>=end or s.want[n]!=["ChainSet",257*p,z,j,mid] or link.get("targets")!=locks:
            return None
        n+=1
    history = [dict(turn=turn,player=x["player"],zone=x["zone"],card=x["card"],effect=x["effect"])
               for x in chain]
    if n==end and packet["facts"].get("happened",[])[-len(chain):]==history:
        return rows


def public_origin(s,n,slot,card,now,prior,final):
    """The public trigger address follows promotion. A previous link's
    payment can already have changed the size of the pile."""
    p,z,i = slot
    announced = place(s.want[n][1])
    if z<HAND:
        return announced==slot and now==list(slot)
    size = prior["frame"]["board"]["counts"][p][z]
    for kind,_,old,new,_ in s.want[s.cursor:n]:
        if kind=="CardMove":
            size += int(place(new)[:2]==(p,z))-int(place(old)[:2]==(p,z))
    if announced[2]!=size-1 and announced!=slot:
        return False
    if z==EXTRA:
        return p==s.me and now==list(slot)
    entry = s.arrivals.by_row[n][0]
    stamp = s.arrivals.movement.get(entry)
    if not stamp:
        return False
    for packet,index in (prior,i),(final,now[2]):
        for row in packet["facts"].get("pile_names",()):
            if row[:3]==[p,z,index] and (row[3]!=card or len(row)==6 and row[5]!=stamp):
                return False
    return True


def observed(s,window,confirmed,start,at):
    if (not 0<=window<confirmed<len(s.asked) or not start<at<len(s.want)
            or s.asked[window]["end"]!=start or s.asked[window]["ask"]!=["RunList",s.me,39,0]):
        return None
    q = s.asked[confirmed]
    if q["ask"]!=["RunDialog",4,1,3] or not q.get("said") or not at<q["end"]<=len(s.want):
        return None
    final = q["said"][0]
    board = final["frame"]["board"]
    if (board["my_player"]!=s.me or final["frame"]["window"]!="RunDialog" or final["frame"]["subtype"]!=4
            or final["facts"].get("locked")!=[] or final["facts"].get("resolving") is not None
            or final["facts"].get("activating") is not None):
        return None
    refs = {}
    for j in range(window,confirmed+1):
        step = s.asked[j]
        base = s.asked[j-1]["end"] if j else 0
        if not step.get("said") or not base<=step["end"]<=q["end"]:
            return None
        for prior in step["said"]:
            f,r = prior["facts"],prior["frame"]
            if (f.get("log_at")!=base or f.get("log")!=s.want[base:step["end"]] or f.get("ask")!=step["ask"]
                    or any(r["board"][k]!=board[k] for k in ("turn","phase","turn_player","my_player"))):
                return None
            if j>window:
                for index,entry in f.get("pile_refs",()):
                    if index in refs or not base<=index<step["end"]:
                        return None
                    refs[index] = entry
            base = step["end"]
    rows = declaration(s,start,q["end"],final)
    if (not rows or at not in rows[1:] or not (own:=source(s,start,s.me)) or not (other:=source(s,at,s.him))
            or own[0]==other[0]):
        return None
    initial = s.asked[window]["said"][0]
    menu = initial["frame"]
    facts = initial["facts"]
    first = final["facts"]["chain"][0]
    if (facts.get("chain")!=[] or facts.get("said")!=dict(text=403,mix=[])
            or facts.get("locked")!=[] or facts.get("activating") is not None or facts.get("resolving") is not None
            or not any(r.get("api")=="list" and r.get("card_id")==first["card"]
                       and r.get("text_id")==((first["effect"]-1)<<16|first["card"])
                       and r.get("candidate_slot")==list(own[1]) for r in menu["choices"])
            or menu.get("window")!="RunList" or menu.get("subtype")!=39):
        return None
    for k,(uid,slot) in ((0,own),(rows.index(at),other)):
        link = final["facts"]["chain"][k]
        now = link.get("now",[])
        n = rows[k]
        if (not isinstance(now,list) or len(now)!=3 or any(type(x) is not int for x in now)
                or tuple(now[:2])!=slot[:2] or not targets.open_copy(board,tuple(now),link["card"])
                or slot[1]>=HAND and refs.get(n)!=s.arrivals.by_row[n][0]
                or s.cursor==start and (not targets.open_copy(menu["board"],slot,link["card"])
                    or not public_origin(s,n,slot,link["card"],now,initial,final))):
            return None
    return Registration(window,confirmed,start,at,own[0],other[0],tuple(map(tuple,s.want[start:q["end"]])))


def executed(s,point):
    """A matching menu alone does not mean an answer was supplied.
    Validate the native callback and the calls already made for this
    seat's accepted reply. A partial pick is not an engine submission."""
    if (not 0<point.next<=s.next or not 0<point.n<=len(point.ways)
            or not point.applied or not point.waiting):
        return False
    question = s.asked[point.next-1]
    if point.cursor!=question["end"] or not question.get("said"):
        return False
    view,a,b,c = question["ask"]
    if len(point.waiting)!=5 or point.waiting[:3]!=(view,a,b) or point.waiting[-1]!=s.me:
        return False
    frame = question["said"][-1]["frame"]
    kind = b if view=="RunList" else a
    if (any(x["frame"].get("window")!=view or x["frame"].get("subtype")!=kind for x in question["said"])
            or view!="RunDialog" and point.waiting[3]!=c):
        return False
    calls = point.ways[point.n-1]
    if not calls or tuple(map(tuple,calls)) not in point.applied or view=="RunList" and kind>=140:
        return False
    allowed = {"RunList":("list","multi"),"WaitInput":("target",),"RunDialog":("dialog",)}
    return any(x.get("api") in allowed.get(view,()) and x.get("args")
               and all(type(value) is int for value in x["args"])
               and (x["api"]!="target" or len(x["args"])==4 and x["args"][3]==12)
               and calls==engine.submit(s.e,view,kind,x) for x in frame["choices"])


def remember(s,off):
    """Only record a missing link after this engine has executed
    every declaration preceding it in the same chain."""
    at = s.cursor
    if not off or not hasattr(s,"registrations"):
        return
    if (not 0<at<len(s.want) or off.want!=s.want[at] or s.want[at][0]!="CardHappen"
            or s.want[at][1]&1!=s.him or s.want[at-1][0]!="ChainSet" or s.next>=len(s.asked)
            or not s.public.chain or s.public.locked or s.public.activating):
        return
    link = s.public.chain[-1]
    number = len(s.public.chain)
    first = s.want[at-1]
    if (first!=["ChainSet",257*link["player"],link["zone"],number,link["card"]]
            or s.public.chain[0]["player"]!=s.me or link["number"]!=number or link["uid"]!=s.uids[at-1]):
        return
    if off.got:
        if (off.got!=["ChainRun",*first[1:]] or link["state"]!=1 or s.public.resolving!=number
                or off.raw!=("ChainRun",first[1],first[2],link["uid"]<<16|number)):
            return
    elif (off.raw is not None or s.waiting!=("WaitInput",5,0,2,s.him) or s.e.waiting!=s.waiting
            or link["state"]!=0 or s.public.resolving):
        return
    j = s.next-1
    while j>=0 and s.asked[j]["ask"]!=["RunList",s.me,39,0]:
        if (s.asked[j]["ask"][0] not in ("WaitInput","RunList","RunDialog")
                or s.asked[j]["end"]<s.begin(at)):
            return
        j-=1
    if j<0:
        return
    start = s.asked[j]["end"]
    # Every intervening question was matched and answered by Course.reply.
    completed = set()
    for point in reversed(s.stack):
        if point.cursor<start:
            break
        if point.why=="mine" and executed(s,point):
            completed.add((point.next-1,point.cursor))
    if (not all((i,s.asked[i]["end"]) in completed for i in range(j,s.next))
            or not (proof:=observed(s,j,s.next,start,at)) or proof.own_uid!=s.public.chain[0]["uid"]
            or s.uids[start]!=proof.own_uid):
        return
    recorded = s.asked[s.next]["said"][0]["facts"]["chain"]
    if number>=len(recorded) or sum(r[0]=="ChainSet" for r in s.want[start:at])!=number:
        return
    for i,x in enumerate(s.public.chain):
        if (any(x[k]!=recorded[i][k] for k in ("player","zone","card","number","effect"))
                or i+1<number and x["state"]!=0
                or recorded[i]["targets"]!=[list(t["slot"]) for t in x["targets"]]):
            return
    s.registrations[at] = proof


def replay(s):
    saved = getattr(s,"registrations",{})
    if not saved or s.public.chain or s.public.activating or s.public.locked or s.public.resolving:
        return ()
    group = []
    for at,proof in sorted(saved.items()):
        if proof.start!=s.cursor or proof.window!=s.next or at not in s.pushed:
            continue
        if proof.uid in group or observed(s,s.next,proof.confirmed,s.cursor,at)!=proof:
            return ()
        group.append(proof.uid)
    return tuple(group)
