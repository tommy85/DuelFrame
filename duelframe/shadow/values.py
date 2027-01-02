"""Verify a choice against the visible value of the same field instance.

One seat can receive no prompt for many links. The surviving monster's
level or stats can identify an earlier choice. Do not substitute another
printing, use another seat, or search unrelated intervening decisions.
"""
from . import engine as d, payments, targets
from .base import HAND, XYZ_RANKS
from .eligibility import follow_links, later_links
from .ledger import place
from .piles import resolving_link


def later_targets(rows):
    """A surviving monster targeted by a subsequent effect cannot, by
    itself, explain an earlier Level choice. Use only completed links
    with a visible resolution step. Both answers remain legal."""
    affected = set()
    start = None
    declaring = running = None
    pending, resolved = {}, set()
    for i,(kind,a,b,c,mid) in enumerate(rows):
        if start is None:
            if kind == "ChainEnd" and c == 1:
                start = i+1
            continue
        if kind not in ("CardLockon","ChainSet"):
            declaring = None
        if kind == "CardHappen":
            declaring = (place(a)[:2], mid, set())
        elif kind == "CardLockon" and declaring and not c and 0 <= b < 7:
            declaring[2].add((a & 1, b))
        elif kind == "ChainSet":
            if declaring and declaring[:2] == ((a & 1, b), mid) and mid and a in (0,257):
                pending[a,b,c,mid] = declaring[2]
            declaring = None
        elif kind == "ChainRun":
            running = (a, b, c, mid)
        elif kind == "ChainStep" and running:
            resolved.update(pending.get(running, ()))
        elif kind == "ChainEnd":
            running = declaring = None
            if c == 1:
                segment = rows[start:i+1]
                if (resolved and all(r[1] in (0,257) for r in segment if r[0] in
                                     ("ChainSet","ChainRun","ChainStep","ChainEnd"))
                        and later_links(segment, []) and targets.snapshot(segment) == []):
                    affected.update(resolved)
                start = i+1
                pending.clear()
                resolved.clear()
    return affected


def receipt(s,*,support=False):
    p,at = s.him,s.cursor
    if (not getattr(s,"asked",None) or s.next>=len(s.asked)
            or not s.public.resolving or s.public.activating or s.public.locked
            or not (active:=resolving_link(s.public,p))):
        return None
    q = s.asked[s.next]
    end = q["end"]
    if (not at<end<=len(s.want) or not q.get("said") or s.want[at]!=["ChainEnd",*active]
            or at in q.get("level_changes",{}) or at in q.get("race_changes",{})):
        return None
    packet = q["said"][0]
    board,facts = packet["frame"]["board"],packet["facts"]
    base = facts.get("log_at")
    _,z,n,mid = active
    link = s.public.chain[n-1]
    if (type(base) is not int or not 0<=base<=at or facts.get("log")!=s.want[base:end]
            or facts.get("ask")!=q["ask"] or board.get("my_player")!=s.me
            or not (7<=z<HAND if support else 0<=z<7)
            or not (uid:=link.get("uid")) or s.uid(p,z,0)!=uid
            or s.card(uid)!=mid or not s.e("DuelGetCardFace",p,z,0)&255):
        return None
    rows = s.want[at:end]
    close = next((i+1 for i,r in enumerate(rows) if r[0]=="ChainEnd" and r[3]==1),None)
    if (not close or targets.snapshot(rows[:close],s.public.chain[:n])!=[]
            or not targets.after_resolution(rows[close:],facts.get("chain"))):
        return None
    running = [x["number"] for x in facts["chain"] if x["state"]==1]
    if running!=([facts["resolving"]] if facts.get("resolving") is not None else []):
        return None
    return link,board,rows


def survivor(s,slot,board,rows,*,other_effect=0):
    """A negative result rejects contradictory evidence. None means
    that this monster cannot witness the result at the next prompt."""
    p,z,_ = slot
    mid = s.card(s.uid(*slot))
    q = s.asked[s.next]
    declared = False
    for offset,(kind,a,b,c,name) in enumerate(rows[1:],1):
        if kind=="CardMove" and place(b)==slot:
            return None if name==mid and b>>14 in (1,3) else False
        if kind=="ChainSet" and (a&1,b)==(p,z):
            if not declared:
                return False
            declared = False
        elif declared and kind in ("CardHappen","ChainSet","ChainRun","ChainEnd","PhaseChange","TurnChange"):
            return False
        elif kind=="CardHappen" and place(a)==slot:
            if (not other_effect or name!=mid or b!=mid or a>>14 not in (1,3)
                    or c&65535 or c>>16 in (0,other_effect)):
                return False
            declared = True
        if (kind=="CardMove" and place(c)==slot
                or kind in ("ChainSet","ChainRun","ChainStep","ChainEnd") and (a&1,b)==(p,z)
                   and (not other_effect or a!=p*257 or name!=mid)
                or any(q.get(k,{}).get(s.cursor+offset,())[:2]==(p,z)
                       for k in ("level_changes","race_changes"))):
            return False
    if declared or not s.same_monster(rows,slot[:2]):
        return False
    found = [x for x in board["cards"] if (x["player"],x["locate"],x["index"])==slot]
    if (len(found)!=1 or found[0].get("face_up") is not True or found[0].get("card_id")!=mid
            or type(board["counts"][p][z]) is not int or type(found[0].get("overlay",0)) is not int
            or found[0].get("overlay",0)<0 or board["counts"][p][z]!=1+found[0].get("overlay",0)):
        return False
    return found[0]


def verified(s,link,calls,expected):
    """Check only the indicated action and stop at this link boundary.
    Discard the isolated changes before the live shadow executes it."""
    p,z,uid,n = (link[k] for k in ("player","zone","uid","number"))
    with d.aside(s.e):
        seen = []
        d.after(s.e,calls,seen,stop_at="ChainEnd")
        if [x for x in seen if x[0]!="CardUpdate"]!=[("ChainEnd",257*p,z,uid<<16 | n)]:
            return False
        for slot,identity,mid,values in expected:
            if (s.uid(*slot)!=identity or s.card(identity)!=mid or not s.e("DuelGetCardFace",*slot)&255):
                return False
            actual = s.e.basic(*slot)
            if any(actual[k]!=v for k,v in values.items()):
                return False
    return calls


def ordered(s,calls,alternatives):
    """Only an immediate observation proves the answer. In a delayed
    snapshot later unrelated modifiers can produce the same final
    value. Prefer the verified path but retain the other legal reply."""
    rows = s.want[s.cursor+1:s.asked[s.next]["end"]]
    if all(r[0] in ("HandShuffle","DeckShuffle") for r in rows):
        return [calls]
    return [calls]+[r for r in alternatives if r!=calls]


def draw_boundary(s,board,rows):
    """The next actionable snapshot is the first draw of our turn."""
    return (rows[-2:]==[["TurnChange",s.me,0,0,0],["PhaseChange",s.me,0,0,0]]
            and not any(r[0]=="TurnChange" for r in rows[:-2])
            and s.asked[s.next]["ask"]==["WaitInput",1,0,-1]
            and board.get("turn_player")==s.me and board.get("phase")==0)


def level_transfer(s,offered,*,delayed=False):
    """Exactly two different levels. The slot selected here is the
    monster to change. The other monster supplies the common level."""
    if (len(offered)!=2 or s.public.said!=dict(text=392,mix=[]) or not (info:=receipt(s))):
        return False
    link,board,rows = info
    if any(r[0]=="TurnChange" for r in rows):
        # The first draw prompt can be the first observation available
        # after an opponent turn. It can only rank the two choices.
        if not delayed or not draw_boundary(s,board,rows):
            return False
    p = s.him
    source = p,link["zone"],0
    if (s.waiting!=("WaitInput",9,link["card"],0,p) or s.e.waiting!=s.waiting
            or source not in offered or len(link.get("targets",()))!=1):
        return False
    target, = offered.keys()-{source}
    if (target[0]!=p or not 0<=target[1]<7 or target[2] or not (uid:=s.uid(*target))
            or uid==link["uid"] or link["targets"][0]!=dict(slot=target,uid=uid)
            or not s.card(uid) or not s.e("DuelGetCardFace",*target)&255):
        return False
    prior,known = {},set()
    for slot in (source,target):
        basic = s.e.basic(*slot)
        if basic[10] or not 0<basic[9]<=255 or offered[slot]!=slot:
            return False
        prior[slot] = basic[9]
        card = survivor(s,slot,board,rows)
        if card is False:
            return False
        if card is not None:
            value = card.get("level")
            if card.get("rank") or type(value) is not int:
                return False
            known.add(value)
    return common_level(s,link,prior,known)


def common_level(s,link,prior,known):
    """Both monsters must reach the indicated level in one resolution."""
    if len(known)!=1 or len(set(prior.values()))!=2 or not known.issubset(prior.values()):
        return False
    result, = known
    change, = [slot for slot in prior if prior[slot]!=result]
    expected = [(slot,s.uid(*slot),s.card(s.uid(*slot)),{9:result,10:0}) for slot in prior]
    return verified(s,link,[("DuelComDoCommand",*change,12)],expected)


def increase(s,uid,*,delayed=False):
    """A self-modifier at resolution must explain both visible values."""
    if (not uid or s.waiting!=("RunDialog",3,1,uid,s.him) or s.e.waiting!=s.waiting
            or not (info:=receipt(s))):
        return False
    link,board,rows = info
    mid = link["card"]
    if (link["uid"]!=uid or link.get("targets")!=[]
            or s.e.dialog()["mix"]!=[[1,445],[d.INS_CARD,mid]]):
        return False
    slot = s.him,link["zone"],0
    effect = 0
    if any(r[0]=="TurnChange" for r in rows):
        # Later effects can change the same values. A delayed match can
        # prioritize a response only. ordered() retains the alternative.
        if not delayed or not draw_boundary(s,board,rows):
            return False
        close = next(i for i,r in enumerate(rows) if r[0]=="ChainEnd" and r[3]==1)
        original,later = rows[:close+1],rows[close+1:]
        active = [(c["player"],c["zone"],c["number"],c["card"])
                  for c in s.public.chain[:link["number"]]]
        # Earlier links were declared before this observation. They
        # cannot supply a new activation by the same field monster.
        if (any(c[:2]==slot[:2] for c in active[:-1])
                or any(r[0] in ("CardHappen","ChainSet") for r in original)
                or any(r[1] not in (0,257) for r in rows if r[0] in
                       ("ChainSet","ChainRun","ChainStep","ChainEnd"))
                or not follow_links(original,[],active,set())
                or slot[:2] in later_targets(rows) or not later_links(later,[])):
            return False
        effect = link.get("effect",0)
    card = survivor(s,slot,board,rows,other_effect=effect)
    if not card:
        return False
    old = s.e.basic(*slot)
    a,b = card.get("atk"),card.get("def")
    if type(a) is not int or type(b) is not int or a<=old[2] or b<=old[3]:
        return False
    return verified(s,link,[("DuelDlgSetResult",1)],[(slot,uid,mid,{2:a,3:b})])


def target_level(s, bounds):
    """An unchanged target can prove an increase. For successive
    identical effects use only a uniquely determined common extreme."""
    if (not s.public.resolving or not (info:=receipt(s))):
        return False
    link,board,rows = info
    if (not draw_boundary(s,board,rows) or len(link.get("targets",()))!=1
            or s.waiting!=("RunDialog",13,218,bounds,s.him) or s.e.waiting!=s.waiting):
        return False
    target, = link["targets"]
    slot,uid = target["slot"],target["uid"]
    p,z,i = slot
    if (not uid or not 0<=z<7 or i or s.uid(*slot)!=uid or not s.e("DuelGetCardFace",*slot)&255
            or not s.same_monster(rows,slot[:2])):
        return False
    cells = [x for x in board["cards"] if (x["player"],x["locate"],x["index"])==slot]
    if (len(cells)!=1 or cells[0].get("face_up") is not True or cells[0]["card_id"]!=s.card(uid)
            or not cells[0].get("level") or cells[0].get("rank")):
        return False
    total = cells[0]["level"]-s.e.basic(*slot)[9]
    choices = range(bounds>>16&15,(bounds>>24&255)+1,bounds>>20&15 or 1)
    count = 1
    while len(rows)>=7 and rows[1][0]=="CardHappen":
        action,lock,begin,run,step,close = rows[1:7]
        owner,zone,index = place(action[1])
        mid = link["card"]
        if (owner!=s.him or zone>=7 or index or action[1]>>14 not in (1,3)
                or action[2:]!=[mid,link["effect"]<<16,mid]
                or lock!=["CardLockon",p,z,0,0] or begin!=["ChainSet",257*owner,zone,1,mid]
                or run!=["ChainRun",*begin[1:]] or step!=["ChainStep",257*owner,zone,0,mid]
                or close!=["ChainEnd",*begin[1:]]):
            break
        count += 1
        rows = rows[6:]
    if (slot[:2] in later_targets(rows) or not choices or total%count
            or count>1 and total//count not in (choices[0],choices[-1])):
        return False
    amount = total//count
    if amount not in choices:
        return False
    level = s.e.basic(*slot)[9]+amount
    try:
        return verified(s,link,[("DuelDlgSetResult",amount)],[(slot,uid,s.card(uid),{9:level})])
    except ValueError:
        return False


def material_rank(s,slot,mid,rows,*,allow_activation=False):
    """Only a direct material departure during this continuous stay
    can suggest a Rank. Ignore a card paid for a different summon."""
    p = s.him
    q = s.asked[s.next]
    for k,row in enumerate(rows[1:],1):
        if row[0] in ("TurnChange","PhaseChange"):
            return None
        if s.same_monster([row],slot[:2]):
            continue
        if row[0]!="CardMove" or place(row[2])!=slot or row[4]!=mid or row[2]>>14 not in (1,3):
            return False
        owner,z,depth = place(row[3])
        if owner!=p or z>=7 or not depth or row[1]:
            return None
        group = payments.xyz_group(s,q["said"][0],s.cursor+k,q["end"])
        if not group:
            return False
        start,_,_,host,materials = group
        if len(materials)<2 or any(start>s.cursor+i and (
                r[0]=="CardHappen" and place(r[1])==slot and (not allow_activation or r[4]!=mid) or
                r[0]=="CardLockon" and r[1]==p and r[2]==slot[1] or
                q.get("level_changes",{}).get(s.cursor+i,())[:2]==slot[:2])
                for i,r in enumerate(rows[1:k],1)):
            return None
        return XYZ_RANKS[host]
    return None


def paired_selection(s,offered):
    """A support card has targeted two monsters of different levels.
    Prefer the level compatible with a later public Xyz group. Alternative
    summoning procedures exist, so this is never a hard constraint."""
    if (len(offered)!=2 or s.public.said!=dict(text=392,mix=[])
            or not (info:=receipt(s,support=True))):
        return False
    link,_,rows = info
    if (s.waiting!=("WaitInput",9,link["card"],0,s.him) or s.e.waiting!=s.waiting
            or len(link.get("targets",()))!=2):
        return False
    prior,ranks,ids = {},set(),{link["uid"]}
    for slot in offered:
        p,z,i = slot
        if (p!=s.him or not 0<=z<7 or i or offered[slot]!=slot
                or not (uid:=s.uid(*slot)) or uid in ids or not s.e("DuelGetCardFace",*slot)&255
                or dict(slot=slot,uid=uid) not in link["targets"] or not (mid:=s.card(uid))):
            return False
        ids.add(uid)
        basic = s.e.basic(*slot)
        if basic[10] or not 0<basic[9]<=255:
            return False
        prior[slot] = basic[9]
        rank = material_rank(s,slot,mid,rows)
        if rank is False:
            return False
        if rank:
            ranks.add(rank)
    return common_level(s,link,prior,ranks)
