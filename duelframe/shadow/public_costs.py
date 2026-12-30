"""Hands and deck slots are anonymous. Only a public declaration and its
complete field payment can establish a private eligibility requirement."""
from collections import Counter
from functools import lru_cache

from .base import DECK, EXTRA, GRAVE, OUT, HAND, FUSION_LEVELS, FUSION_GROUPS, LARGE, MONSTER, PRINTED, SERIES, SYNCHROS, TUNERS
from .ledger import place

RELEASE = 1<<24 | 8<<16
SEND = 1<<24
TOKEN = 0x4000


def declaration(s,at,end):
    """Locate one paid activation ending exactly at this seat's prompt.
    A follow-up chain or a partial interval is not a receipt."""
    p = s.him
    if (end-at < 2 or end < 4 or s.want[at][0] not in ("CardHappen","CardMove")
            or s.want[end-1][0] != "ChainSet" or not s.asked[s.next].get("said")
            or s.public.chain or s.public.resolving or getattr(s.public,"locked",None) != []):
        return None
    action = at
    if s.want[at][:2] == ["CardMove",4<<16]:
        action += 1
    elif s.want[at][0] == "CardMove":
        action -= 1
    if (action < 1 or action+2 >= end
            or s.next and s.asked[s.next-1]["end"] > action-1):
        return None
    start,act = s.want[action-1:action+1]
    who,z,i = place(act[1])
    mid,number = act[4],act[3]>>16
    if (who != p or not 7 <= z <= 11 or i or not mid or not number
            or act != ["CardHappen",p|z<<1|1<<14,mid,number<<16,mid]
            or start != ["CardMove",4<<16,start[2],act[1],mid] or place(start[2])[:2] != (p,HAND)
            or s.want[end-1] != ["ChainSet",257*p,z,1,mid]):
        return None
    packet = s.asked[s.next]["said"][0]
    board,facts = packet["frame"]["board"],packet["facts"]
    base = facts.get("log_at")
    if (board.get("my_player") != s.me or type(base) is not int or not 0 <= base < action
            or facts.get("ask") != s.asked[s.next]["ask"]
            or facts.get("log") != s.want[base:end] or facts.get("locked") != []
            or facts.get("activating") is not None or facts.get("resolving") is not None
            or facts.get("chain") != [dict(player=p,zone=z,number=1,card=mid,effect=number,state=0,
                                          now=[p,z,0],targets=[])]
            or board["counts"][p][z] != 1 or [(x["index"],x["face_up"],x["card_id"]) for x in board["cards"]
                if (x["player"],x["locate"]) == (p,z)] != [(0,True,mid)]):
        return None
    before = at < action
    hand = s.pile(p,HAND)
    previous_size = board["counts"][p][HAND]+1
    index = place(start[2])[2]
    if (start[2]>>14 not in (0,1) or not 0 <= index < previous_size
            or len(hand) != previous_size-int(not before) or not all(hand) or len(set(hand)) != len(hand)):
        return None
    uid = s.uid(*place(start[2] if before else act[1]))
    if (not uid or s.card(uid) != mid or (hand[index] != uid if before else uid in hand)
            or not before and not s.e("DuelGetCardFace",p,z,0)&255
            or s.e("DuelGetCardNum",p,HAND) != board["counts"][p][HAND]+before
            or s.e("DuelGetCardNum",p,z) != int(not before)
            or s.uids[action-1:at] != [uid]*(at-action+1)
            or s.public.activating != (dict(player=p,zone=z,uid=uid,card=mid,effect=number) if at>action else None)):
        return None
    return action,uid,mid,board


def continuous_target(s,side,z,u,card,spent):
    """Continuous cards can leave with a monster without being equips.
    Require the original target, resolution and both continuous stays."""
    if PRINTED.get(card,(0,))[0] & 0x20006 not in (0x20002,0x20004):
        return False
    for k in range(s.cursor-1,1,-1):
        link = s.want[k]
        if link[0] != "ChainSet" or s.uids[k] != u:
            continue
        action,lock = s.want[k-2:k]
        target = s.uids[k-1]
        slot = lock[1],lock[2]
        number = link[3]
        if (number <= 0 or link != ["ChainSet",257*side,z,number,card]
                or action != ["CardHappen",side | z<<1 | 1<<14,card,0,card] or s.uids[k-2] != u
                or lock != ["CardLockon",s.him,slot[1],0,0] or not 0 <= slot[1] < 7
                or target not in spent or s.uid(*slot,0) != target
                or not s.same_monster(s.want[k+1:s.cursor],slot)
                or not s.same_monster(s.want[k+1:s.cursor],(side,z))):
            return False
        for j in range(k+1,s.cursor):
            v = s.want[j]
            if v[0] in ("TurnChange","PhaseChange") or v[0] == "ChainEnd" and v[3] <= number:
                return False
            if v[0] == "ChainRun" and v[3] == number:
                return (j+2 < s.cursor and v == ["ChainRun",*link[1:]]
                        and s.want[j+1:j+3] == [["ChainStep",257*side,z,0,card],["ChainEnd",*link[1:]]]
                        and s.uids[j] == s.uids[j+2] == u)
        return False
    return False


def field_cost(s,action,src,board,end):
    """Check the occupants and every exit, including an attached
    card that falls with its host. Destination ownership can differ
    from current control. Tokens leave play instead of entering a pile."""
    p = s.him
    moves = s.want[action+1:end-1]
    if not moves or moves[0][1] not in (RELEASE,SEND):
        return None
    flag = moves[0][1]
    spent,fallen,equipped,counts,materials,levels = set(),set(),set(),Counter(),[],[]
    for view,reason,old,new,card in moves:
        side,z,i = place(old)
        owner,pile,k = place(new)
        kind = PRINTED.get(card,(0,))[0]
        if (view != "CardMove" or not card or i or old>>14 not in (1,3)
                or z >= HAND or not s.e("DuelGetCardFace",side,z,0)&255
                or s.e("DuelGetCardNum",side,z) != 1 or not (u := s.uid(side,z,0))
                or u == src or u in spent or u in fallen or s.card(u) != card
                or board["counts"][side][z] or any((x["player"],x["locate"]) == (side,z) for x in board["cards"])):
            return None
        if reason == flag and side == p and z < 7 and not fallen and kind & 1:
            spent.add(u)
            materials.append(card)
            levels.append(s.e.basic(p,z,0)[9])
        elif reason == 6<<16 and 7 <= z <= 11:
            if s.public.equips.get(u) in spent:
                equipped.add(u)
            elif u in s.public.equips or not continuous_target(s,side,z,u,card,spent):
                return None
            fallen.add(u)
        else:
            return None
        if kind & TOKEN:
            if reason != RELEASE or new != (u&1) | 18<<1 | 1<<14:
                return None
            continue
        if (owner != u&1 or pile not in (GRAVE,OUT) or new>>14!=1
                or k != s.e("DuelGetCardNum",owner,pile)+counts[owner,pile]
                or [(x["card_id"],x["face_up"]) for x in board["cards"]
                    if (x["player"],x["locate"],x["index"]) == (owner,pile,k)] != [(card,True)]):
            return None
        counts[owner,pile] += 1
    if (equipped != {u for u,v in s.public.equips.items() if v in spent}
            or any(board["counts"][owner][pile] != s.e("DuelGetCardNum",owner,pile)+count
                   for (owner,pile),count in counts.items())):
        return None
    return flag,tuple(materials),tuple(levels)


@lru_cache(maxsize=256)
def recruits(group):
    """Stable, low-Level representatives of distinct names in a family."""
    return tuple(mid for _,mid in sorted((level&255,mid) for mid,(kind,_,_,level) in PRINTED.items()
                 if kind in (0x11,0x21) and 1 <= level&255 <= 4 and group in SERIES.get(mid,())))


def products(materials,levels):
    """Two visible sends, one Tuner. Supply separate Fusion and
    Synchro classes only for the public attribute and Level total."""
    if len(materials) != 2 or len(levels) != 2 or any(lv<=0 for lv in levels):
        return ()
    tuners = [m for m in materials if m in TUNERS]
    if len(tuners) != 1 or len(SERIES.get(tuners[0],())) != 1:
        return ()
    group, = SERIES[tuners[0]]
    attr = PRINTED[materials[0]][1]
    if not attr or attr != PRINTED[materials[1]][1]:
        return ()
    fusion = [m for m in FUSION_GROUPS.get(group,()) if PRINTED[m][1] == attr]
    # Both monsters have left the field when the second part resolves.
    # Their field-only Level changes do not change the printed total.
    values = [PRINTED[mid][3]&255 for mid in materials]
    if not all(values) or any(PRINTED[mid][0] & (0x800000 | 0x4000000) for mid in materials):
        return ()
    total = sum(values)
    synchro = {m for m in SYNCHROS if PRINTED[m][3]&255 == total}
    if not fusion or not synchro:
        return ()
    options = [m for m in synchro if group in SERIES.get(m,()) or not SERIES.get(m)]
    if not options:
        return ()
    # Different products of one kind are alternatives. Never expand a
    # class into multiple slots just because there is room for them.
    return (sorted(fusion,key=lambda m:(PRINTED[m][3]&255,m)),
            sorted(options,key=lambda m:(group not in SERIES.get(m,()),PRINTED[m][1] != attr,m)))


def classes(s,at,end,available):
    """Supply local witnesses for the eligibility predicate alone.
    evaluate() restores all anonymous entries before public events
    are processed. Only the actual observation can name a later exit."""
    proof = declaration(s,at,end)
    if not proof:
        return {}
    action,src,mid,board = proof
    cost = field_cost(s,action,src,board,end)
    if not cost:
        return {}
    reason,materials,levels = cost
    if reason == RELEASE and len(materials) == 1:
        # The ordinary same-controller grave payment is already covered.
        if place(s.want[action+1][3])[:2] == (s.him,GRAVE) or levels[0] not in FUSION_LEVELS:
            return {}
        zone,default,options = EXTRA,LARGE,((FUSION_LEVELS[levels[0]],),)
    elif reason == RELEASE:
        common = set(SERIES.get(mid,()))
        for name in materials:
            common.intersection_update(SERIES.get(name,()))
        if len(common)!=1:
            return {}
        zone,default = DECK,MONSTER
        options = recruits(next(iter(common)))
    else:
        zone,default,options = EXTRA,LARGE,products(materials,levels)
    if not options or s.e("DuelGetCardNum",s.him,zone)!=board["counts"][s.him][zone]:
        return {}
    pile = s.pile(s.him,zone)
    if (len(pile) != board["counts"][s.him][zone] or not all(pile)
            or len(set(pile)) != len(pile) or src in pile):
        return {}
    slots = available(s,zone,default)
    present = {s.first(s.card(u)) for u in pile}
    if zone == DECK:
        unique = dict.fromkeys(s.first(m) for m in options)
        needed = len(materials)
        if len(unique)<needed:
            return {}
        remaining = max(0,needed-len(present.intersection(unique)))
        missing = [m for m in unique if m not in present][:remaining]
    else:
        missing = []
        for group in options:
            if not any(s.first(m) in present for m in group):
                missing.append(s.first(group[0]))
    if len(slots)<len(missing):
        return {}
    return dict(zip(slots,missing))
