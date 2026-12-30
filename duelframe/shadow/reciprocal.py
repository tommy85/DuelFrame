"""Paired selections from anonymous groups in the two main decks.

The players choose one named candidate each. Each then gets a blind
button. The buttons have no shared permutation across simulations.
"""
import struct

from .engine import DECK, HAND, LIST_COUNT, LIST_SEAT, blind_count
from .pending import LENGTH, MEMBER_UIDS, QUEUE, word


def same_list(work, owner, n, source):
    """The outer operation can still describe an earlier activation.
    Use the live single-selection header and its actual source."""
    return (len(work) >= MEMBER_UIDS+4 and 2 <= n <= 255 and source
            and struct.unpack_from("<HHI",work,LIST_SEAT) == (256+owner,138,1)
            and struct.unpack_from("<HH",work,LIST_COUNT) == (n,source))


def paired(s, items, *, submitting=False):
    """Prove both nominations and the matching compulsory blind window.

    At the first blind question only a representative of the anonymous
    buttons is needed. At the second, require both confirmed exits in
    the interval that has actually reached this seat.
    """
    at, me, link = s.cursor, s.me, s.public.resolving
    n = len(items)
    if (not link or at < 2 or not 2 <= n <= 255 or s.next >= len(s.asked)
            or s.e.waiting != s.waiting or s.public.activating or s.public.locked
            or any(s.public.shown[DECK]) or s.public.said != dict(text=88,mix=[])
            or items != [[0,0,DECK,0,0x804,0]]*n):
        return None
    active = [x for x in s.public.chain if x["number"] == link or x["state"] == 1]
    if len(active) != 1:
        return None
    source, = active
    p, zone, mid = source["player"],source["zone"],source["card"]
    if (source["number"] != link or source["state"] != 1 or source["targets"] or not mid
            or not source.get("uid") or s.uids[at-2] != source["uid"]
            or s.want[at-2:at] != [["ChainRun",257*p,zone,link,mid],["ChainStep",257*p,zone,0,mid]]):
        return None
    first = s.waiting[1] == p
    actor = p if first else 1-p
    if ((submitting and first) or (not submitting and actor == me)
            or s.waiting != ("RunList",actor,138,0,actor) or not same_list(s.e.work,actor,n,mid)):
        return None
    # On entry to run(), the current answer has joined the stack.
    count = 2 + int(not first) + int(submitting)
    points = s.stack[-count:]
    if len(points) != count:
        return None
    for i,point in enumerate(points):
        owner = p ^ (i & 1)
        kind = 6 if i < 2 else 138
        if (point.cursor != at or point.waiting != ("RunList",owner,kind,0,owner)
                or (point.why == "mine") != (owner == me) or not 1 <= point.n <= len(point.ways)):
            return None
        commands = point.ways[point.n-1]
        if (not commands or len(commands) != 2 or len(commands[1]) != 2
                or commands[1][0] != "DuelListSetIndex" or type(commands[1][1]) is not int):
            return None
        index = commands[1][1]
        if kind == 6:
            if commands[0] != ("DuelListSetCardExData",index,1):
                return None
            if owner != me and (not point.offer or not 0 <= index < len(point.offer)
                                or point.offer[index] not in s.pile(owner,DECK)):
                return None
        elif commands[0] != ("DuelDlgSetResult",1) or not 0 <= index < n:
            return None
    own = points[me ^ p]
    k = own.next - 1
    if k < 0 or s.next != k + (1 if first else 2):
        return None
    nominate, blind = s.asked[k:k+2]
    deck = s.pile(me,DECK)
    if len(deck) < n or len(set(deck)) != len(deck) or any(not u or u & 1 != me for u in deck):
        return None
    for q,kind,text in ((nominate,6,59),(blind,138,88)):
        if q["end"] != at or q["ask"] != ["RunList",me,kind,0] or len(q["said"]) != 1:
            return None
        packet = q["said"][0]
        facts,frame = packet["facts"],packet["frame"]
        board = frame["board"]
        if (facts["ask"] != q["ask"] or facts.get("said") != dict(text=text,mix=[])
                or facts.get("resolving") != link or facts.get("locked") != [] or facts.get("activating")
                or facts["log_at"] + len(facts["log"]) != at
                or frame["window"] != "RunList" or frame["subtype"] != kind or board["my_player"] != me
                or board["turn"] != s.e("DuelGetTurnNum") or board["turn_player"] != s.e("DuelWhichTurnNow")
                or board["phase"] != s.e("DuelGetCurrentPhase")
                or any(board["counts"][i][DECK] < n or board["counts"][i][DECK] != s.e("DuelGetCardNum",i,DECK)
                       for i in (0,1))):
            return None
        if kind == 6:
            chain = facts["chain"]
            pick,choices = packet.get("row"),frame["choices"]
            if (facts["log"][-2:] != s.want[at-2:at] or not 0 < link <= len(chain)
                    or [x["number"] for x in chain if x["state"] == 1] != [link]
                    or any(chain[link-1].get(key) != source.get(key)
                           for key in ("player","number","zone","card","effect","state","targets"))
                    or type(pick) is not int or not 0 <= pick < len(choices)
                    or frame["selection"] != dict(min=1,max=1,count=len(choices),multi=False,picked=[])
                    or any(a.get("api") != "list" or a.get("args") != [j] or not a.get("card_id")
                           or a.get("own_deck_candidate") is not True or a.get("candidate_slot") is not None
                           or a.get("candidate_pile") not in (None,[me,DECK]) or a.get("text_id")
                           for j,a in enumerate(choices))):
                return None
            index = own.ways[own.n-1][1][1]
            cells = own.nomination
            if (not cells or not 0 <= index < len(cells) or cells[index][1] != DECK or cells[index][0] not in deck
                    or s.first(s.card(cells[index][0])) != s.first(choices[pick]["card_id"])):
                return None
        elif facts["chain"] != chain or facts["log"] or blind_count(frame) != n:
            return None
    if first:
        return ()
    current = s.asked[s.next]
    if not at+7 <= current["end"] <= len(s.want) or not current.get("said"):
        return None
    rows = s.want[at:at+7]
    facts = current["said"][0]["facts"]
    if (facts["log_at"] != at or facts["log"][:7] != rows
            or rows[-1] != ["ChainEnd",257*p,zone,link,mid]):
        return None
    exits = []
    for i,owner in enumerate((p,1-p)):
        move,show = rows[i*2:i*2+2]
        slot = s.e("DuelGetCardNum",owner,HAND)
        dst = owner | HAND<<1 | slot<<6
        if (not show[4] or show != ["CardLockon",owner,HAND|slot<<8,2,show[4]]
                or move != ["CardMove",11<<16,DECK<<1|owner,dst,show[4] if owner == me else 0]
                or rows[4+i] != ["DeckShuffle",owner,0,0,0]):
            return None
        exits.append((owner,dst,show[4]))
    return tuple(exits)


def settle(s, exits):
    """Bind a different private permutation to the announced printing.
    Require both move/confirm pairs, their destinations and both pending
    instance references before writing. Never assign the other deck.
    """
    work = s.e.work
    if (len(exits) != 2 or {x[0] for x in exits} != {0,1} or not 1 <= s.next < len(s.asked)
            or not 2 <= s.cursor < len(s.want) or not s.asked[s.next-1].get("said")):
        return False
    actor = exits[1][0]
    first,step = s.want[s.cursor-2:s.cursor]
    count = blind_count(s.asked[s.next-1]["said"][0]["frame"])
    if (first[:2] != ["ChainRun",257*(1-actor)] or first[3] != s.public.resolving
            or step != ["ChainStep",first[1],first[2],0,first[4]]
            or [x.get("uid") for x in s.public.chain if x["number"] == first[3] and x["state"] == 1
                and (x["player"],x["zone"],x["card"]) == (1-actor,first[2],first[4])] != [s.uids[s.cursor-2]]
            or not s.uids[s.cursor-2]
            or not same_list(work,actor,count,first[4])
            or word(work,LENGTH) != 5 or word(work,QUEUE+16)&65535 != 0x35|actor<<15):
        return False
    group = struct.unpack_from("<2H",work,MEMBER_UIDS)
    for i,(owner,dst,code) in enumerate(exits):
        u = group[owner]
        offset = QUEUE + 24*i
        if (not code or not 0 < u < 512 or u & 1 != owner or u not in s.pile(owner,DECK)
                or struct.unpack_from("<8H",work,offset) !=
                (0x3e,u<<6|DECK<<1|owner,dst,0x4000,0x53|owner<<15,u,0,1)):
            return False
        if owner == s.me:
            old, name, start = u,code,offset
    # The knowledge ledger primarily tracks opposing instances. A
    # publicly returned copy of ours can have a history with no way.
    seen = set(s.uids[:s.cursor])

    def bound(u):
        return u in seen or u in s.shown or u in s.held or s.way(u) or s.stay.get(u,-1) >= s.cursor

    if s.card(old) == name or bound(old):
        return False
    # Copies that have independent histories are not interchangeable.
    pool = [u for u in s.pile(s.me,DECK) if s.card(u) == name]
    if not pool or any(not 0 < u < 512 or u & 1 != s.me or bound(u) for u in pool):
        return False
    chosen = pool[0]
    struct.pack_into("<H",work,MEMBER_UIDS+2*s.me,chosen)
    struct.pack_into("<H",work,start+2,chosen<<6|DECK<<1|s.me)
    struct.pack_into("<H",work,start+10,chosen)
    return True
