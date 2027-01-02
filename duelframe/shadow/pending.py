"""Queued public effects in the private duel.dll work buffer.

Engine checks the build before creating this buffer. Both the pending
animation and its rule data must describe the same operation.
"""

from math import gcd
import struct

QUEUE, LENGTH = 18264, 20312
OPERATION, STAGE, SOURCE, DICE = 15784, 15788, 15792, 15802
DAMAGE = 23660
TOSS, ROLL_ONE, HURT = 0x5E, 0x5F, 0x24
FORFEIT = 0x22
SINGLE = 1 << 24
SHOW_GROUP, SHOW_CURSOR, SHOW_UIDS = 0xFFFF0028, 23228, 23232
LINKS, LINKED, LINK_SIZE = 22284, 23192, 56
LINK_CAPACITY = (LINKED-12-LINKS)//LINK_SIZE
SHOW_MEMBER, MEMBER_COUNT, MEMBER_UIDS = 0x59, LINKS+32, LINKS+34
BLIND_GROUP, BLIND_UIDS = 0x0D, SOURCE + 2
BLIND_REMAINDER = 22324
DIALOG_KIND, DIALOG_PLAYER, COST_MASK = 15508, 15512, 23512


def word(work, at):
    return struct.unpack_from("<I", work, at)[0]


def target_source(s, active, now, lp):
    """Bind an otherwise unavailable grave target to an observed
    activation from this interval, not to an arbitrary copy."""
    from .base import EXTRA,EXTRA_MONSTERS,GRAVE,OUT
    from .ledger import place
    p,n = s.him,s.cursor
    field_lp = lp and active["zone"] != GRAVE
    before = n-(3 if field_lp else 4)
    if (before < 0 or s.next and s.asked[s.next-1]["end"] > before
            or s.public.said != dict(text=94,mix=[])):
        return False
    if s.public.chain:
        # An earlier link can still be waiting for this response. Only
        # accept the complete public chain, activation and payment.
        from .targets import current_interval
        q = s.asked[s.next]
        if (not lp or active["zone"]!=GRAVE or not q.get("ask")
                or not (proof:=current_interval(s))):
            return False
        facts,end = proof
        chain = facts.get("chain") or []
        if (facts["log_at"]>before or len(chain)!=len(s.public.chain)+1
                or end!=n+2 or chain[-1].get("number")!=len(chain)):
            return False
        from .eligibility import visible_object
        from .piles import current
        board = q["said"][0]["frame"]["board"]
        target = current(s,n)
        if not target:
            return False
        grave = s.pile(p,GRAVE)
        promoted = [u for u in grave if u!=target]+[target]
        def preserved(slot,u):
            # A promoted item changes every subsequent grave address.
            # Do not infer which older targets the client would retain.
            return (visible_object(s,board,slot,u)
                    and (tuple(slot[:2])!=(p,GRAVE) or promoted[slot[2]]==u))
        for number,(old,new) in enumerate(zip(s.public.chain,chain),1):
            if (old.get("number")!=number or old.get("state")!=0
                    or any(k not in old or old[k]!=new.get(k)
                           for k in ("number","player","zone","card","effect","state"))
                    or not preserved(new.get("now"),old.get("uid"))
                    or s.card(old["uid"])!=old["card"]
                    or [list(t["slot"]) for t in old["targets"]]!=new.get("targets")
                    or any(not preserved(t["slot"],t["uid"]) for t in old["targets"])):
                return False
        refs = [[i,s.arrivals.by_row[i][0]] for i in (before,before+1,n) if i in s.arrivals.by_row]
        if len(refs)!=3 or [r for r in facts.get("pile_refs",()) if before<=r[0]<end]!=refs:
            return False
    uid,z,name,effect = (active[k] for k in ("uid","zone","card","effect"))
    if uid & 1 != p:
        return False
    if field_lp:
        return (0 <= z < 7 and s.uids[before] == uid and s.e("DuelGetCardFace",p,z,0) & 255
                and s.want[before] == ["CardHappen",p | z<<1 | 1<<14,name,effect<<16,name])
    first,second,success,action = s.want[before:n]
    if lp:
        origin = first[1]
        out = s.pile(p,OUT)
        return (z == GRAVE and first == ["CardHappen",origin,name,effect<<16,name]
                and origin >> 14 & 1 and place(origin) == (p,GRAVE,len(s.pile(p,GRAVE)))
                and second == ["CardMove",1<<24,origin,p | OUT<<1 | now[2]<<6 | 1<<14,name]
                and now[2] == len(out)-1 and out[now[2]] == uid and len(set(out))==len(out) and all(out)
                and not set(out).intersection(s.pile(p,GRAVE)) and s.uids[n-4:n-2] == [uid,uid]
                and s.arrivals.by_row.get(n-4) == s.arrivals.by_row.get(n-3)
                and s.arrivals.by_row.get(n-4) is not None
                and s.arrivals.by_row[n-4][1:] == (p,GRAVE,name))
    dst = first[3]
    return (0 <= z < 7 and name in EXTRA_MONSTERS and first == ["CardMove",3<<16,p|EXTRA<<1,dst,name]
            and place(dst) == (p,z,0) and dst >> 14 & 1 and second == ["RunSpSummon",dst,0,0,name]
            and success == ["CutinSuccess",p,0,0x805,name]
            and action == ["CardHappen",p | z<<1 | 1<<14,name,effect<<16,name]
            and s.uids[n-4:n] == [uid]*4 and bool(s.e("DuelGetCardFace",p,z,0) & 255))


def recovered_target(s,pile,uid,index,source):
    """Repair the exact private list entry only when the raw entries
    agree with the public grave pile, including instance flags."""
    from . import engine as d
    from .base import GRAVE,SLOTS
    p,data,work = s.him,s.e.list(),s.e.work
    items = data["items"]
    n = len(items)
    if (data["min"] != 1 or data["max"] != 1 or data["multi"] or not 1 <= n < len(pile)
            or uid in {x[1] for x in items} or len({x[1] for x in items}) != n
            or len(work) < max(d.LIST_MARKS+4*n,SLOTS[GRAVE][p]+4*len(pile))
            or d.LIST_FIRST+4*n > d.LIST_MARKS):
        return False
    short = lambda a:struct.unpack_from("<H",work,a)[0]
    if (short(d.LIST_SEAT) != 256+p or short(d.LIST_KIND) != 6 or short(d.LIST_COUNT) != n
            or short(d.LIST_SOURCE) != source):
        return False
    def raw(i):
        return struct.unpack_from("<HBB",work,SLOTS[GRAVE][p]+4*i)
    def matches(item,mid,u):
        return (0 < u < 512 and u & 1 == p and item[0] == mid and item[1] & 1 == p
                and item[1] & 128 and item[2] == u>>1 and s.card(u) == mid)
    for i,(mid,u,z,text,flags,target) in enumerate(items):
        if (u not in pile or (z,text,flags,target) != (GRAVE,0,8,0)
                or word(work,d.LIST_MARKS+4*i) != 32+p):
            return False
        actual = raw(pile.index(u))
        if (not matches(actual,mid,u) or struct.unpack_from("<HBB",work,d.LIST_FIRST+4*i) != actual):
            return False
    replacement = raw(index)
    if not matches(replacement,s.card(uid),uid):
        return False
    before = bytes(work[d.LIST_FIRST:d.LIST_FIRST+4])
    struct.pack_into("<HBB",work,d.LIST_FIRST,*replacement)
    accepted = False
    try:
        accepted = s.e.list() == dict(data,items=[[s.card(uid),uid,GRAVE,0,8,0],*items[1:]])
        return accepted
    finally:
        if not accepted:
            work[d.LIST_FIRST:d.LIST_FIRST+4] = before


def grave_target(s):
    """One opponent activation, one publicly confirmed grave target.

    Copying an effect can require an unseen resource. The private
    simulator can then omit the actual target from its selector. Resolve
    only the completed link, without naming a single hidden card.
    """
    from . import engine as d
    from .base import GRAVE, OUT, SLOTS
    p = s.him
    if (s.waiting != ("RunList", p, 6, 0, p) or s.e.waiting != s.waiting
            or s.cursor < 2 or s.next >= len(s.asked) or s.public.resolving or s.public.locked):
        return False
    q = s.asked[s.next]
    if q["end"] != s.cursor+2 or q["end"] > len(s.want) or not q.get("said"):
        return False
    paid, debit, lock, set_link = s.want[s.cursor-2:q["end"]]
    active = s.public.activating
    lp = (paid[:2] == ["LifeDamage", p] and paid[2] < 0 and paid[3:] == [513, 0]
          and debit == [*paid[:3], 512, 0])
    receipts = getattr(s,"arrivals",None)
    labeled = receipts and s.cursor in receipts.by_row
    if (not labeled and receipts and lp and active and active.get("zone") == GRAVE
            and any(i in receipts.by_row for i in (s.cursor-4,s.cursor-3))):
        return False
    if (not lp and not labeled or lock[:2] != ["CardLockon", p]
            or lock[2] & 255 != GRAVE or lock[3:] != [0, 0] or not active
            or set_link[0] != "ChainSet" or set_link[1] & 1 != p or not active.get("effect")
            or (active["player"], active["zone"], active["card"]) != (p, set_link[2], set_link[4])):
        return False
    packet = q["said"][0]
    link = s.arrival_link(packet, set_link)
    last = lock[2] >> 8
    now = link and link.get("now")
    if (not link or link.get("effect") != active["effect"] or link.get("targets") != [[p, GRAVE, last]]
            or not active.get("uid") or s.card(active["uid"]) != active["card"]
            or not isinstance(now, (list, tuple)) or len(now) != 3
            or any(type(x) is not int or x < 0 for x in now) or now[0] != p):
        return False
    if active["zone"] == GRAVE:
        if now[1] != OUT:
            return False
    elif not (0 <= active["zone"] < 7 and list(now) == [p, active["zone"], 0]):
        return False
    board = packet["frame"]["board"]
    at = [x for x in board["cards"] if (x["player"], x["locate"], x["index"]) == tuple(now)]
    if len(at) != 1 or not at[0]["face_up"] or at[0]["card_id"] != active["card"]:
        return False
    if "counts" in board:
        counts = board["counts"][p]
        if counts[GRAVE] != last+1 or now[2] >= counts[now[1]]:
            return False
    if s.uid(*now) != active["uid"] or now[1] == OUT and not s.up(p, now[2]):
        return False
    pile = s.pile(p, GRAVE)
    rows = [x for x in board["cards"] if x["player"] == p and x["locate"] == GRAVE]
    if any(not x["face_up"] or type(x["index"]) is not int for x in rows):
        return False
    shown = sorted((x["index"], x["card_id"]) for x in rows)
    if (len(pile) != last+1 or not 1 < len(pile) <= 150 or len(set(pile)) != len(pile)
            or len(shown) != len(pile) or any(i != j or not name for j, (i, name) in enumerate(shown))):
        return False
    name = shown[-1][1]
    current = [s.card(u) for u in pile]
    if current.count(name) != 1 or active["uid"] in pile:
        return False
    index = current.index(name)
    if current[:index] + current[index+1:] != [x for _, x in shown[:-1]]:
        return False
    if labeled:
        from .piles import current as observed
        if (board.get("my_player") != s.me or "counts" not in board or len(set(pile)) != len(pile)
                or not all(pile) or set_link[1] != 257*p
                or s.arrivals.by_row[s.cursor][1:] != (p,GRAVE,name)
                or observed(s,s.cursor) != pile[index] or not target_source(s,active,now,lp)
                or board["counts"][p][now[1]] != s.e("DuelGetCardNum",p,now[1])):
            return False
        return recovered_target(s,pile,pile[index],index,active["card"])
    data = s.e.list()
    if data["min"] != 1 or data["max"] != 1 or data["multi"] or len(data["items"]) != 1:
        return False
    old, previous, zone, text, flags, target = data["items"][0]
    uid = pile[index]
    if (previous not in pile or previous == uid or old != s.card(previous)
            or (zone, text, flags, target) != (GRAVE, 0, 8, 0)
            or not 0 < uid < 512 or not 0 < previous < 512):
        return False
    # The engine module verifies the DLL build. Check the runtime
    # header, source and both identities again before binding its row.
    work = s.e.work
    short = lambda at: struct.unpack_from("<H", work, at)[0]
    if (len(work) < d.LIST_MARKS+4 or short(d.LIST_SEAT) != 256+p or short(d.LIST_KIND) != 6
            or short(d.LIST_COUNT) != 1 or short(d.LIST_SOURCE) != active["card"]
            or word(work, d.LIST_MARKS) != 32+p or uid & 1 != p or previous & 1 != p):
        return False
    spec = "<HBB"
    item = struct.unpack_from(spec, work, d.LIST_FIRST)
    real = struct.unpack_from(spec, work, SLOTS[GRAVE][p]+4*index)
    if (item != (old, 160 | (previous & 1), previous >> 1) or real[0] != name
            or real[1] & 1 != uid & 1 or real[2] != uid >> 1):
        return False
    struct.pack_into(spec, work, d.LIST_FIRST, name, 160 | (uid & 1), uid >> 1)
    try:
        if s.e.list() == dict(data, items=[[name, uid, zone, text, flags, target]]):
            return True
    except Exception:
        struct.pack_into(spec, work, d.LIST_FIRST, *item)
        raise
    struct.pack_into(spec, work, d.LIST_FIRST, *item)
    return False


def empty_cost(s):
    """Route every blank cost range through validation, including
    malformed hints that cannot provide an amount."""
    wait = getattr(s,"waiting",None)
    return bool(wait and wait[:2] == ("RunDialog",13) and wait[2] in (97,330)
                and wait[3] >> 16 == 0x10 and wait[4] == s.him)


def observed_count(s):
    from .base import GRAVE
    from .payments import amount
    if (not empty_cost(s) or s.waiting[3] & 65535 != 331 or s.e.waiting != s.waiting
            or not s.cursor or s.next >= len(s.asked)):
        return None
    work = s.e.work
    if s.waiting[2] == 330:
        return equipment_count(s)
    if (len(work) < COST_MASK+4 or word(work,DIALOG_KIND) != 13 or word(work,DIALOG_PLAYER) != s.him
            or word(work,COST_MASK) or (word(work,OPERATION),word(work,STAGE)) not in ((13,2),(20,3),(1,10))):
        return None
    active = s.public.activating or {}
    if active.get("zone") != GRAVE:
        return amount(s)
    if s.waiting[2] != 97 or (word(work,OPERATION),word(work,STAGE)) != (1,10):
        return None
    return observed_source(s)


def equipment_prompt(s):
    """Is this the opponent's nonempty field payment before the link?
    A contradictory or incomplete receipt cannot turn it into a free
    number choice. Other numeric dialogs remain independent."""
    prompt = s.waiting
    if not prompt or prompt[:3] != ("RunDialog",13,330) or prompt[4] != s.him:
        return False
    active = s.public.activating
    return bool(active and active["player"] == s.him and 0 <= active["zone"] < 7
                and not s.public.resolving and prompt[3]&65535 == 331)


def equipment_count(s, calls=None):
    """The private deck can offer the wrong Levels or no Level at all.
    Only a complete public group of equipment costs fixes the amount.
    Preserve the simulator's other options and leave unrelated quantity
    dialogs, including grave payments, untouched."""
    from .payments import amount
    prompt = s.waiting
    if (not prompt or prompt[:3] != ("RunDialog",13,330) or prompt[4] != s.him
            or prompt != s.e.waiting or prompt[3]&0xffff != 331):
        return None
    work = s.e.work
    if len(work) < COST_MASK+4 or word(work,DIALOG_KIND) != 13 or word(work,DIALOG_PLAYER) != s.him:
        return None
    mask = word(work,COST_MASK)
    low,step,high = prompt[3]>>16&15,prompt[3]>>20&15,prompt[3]>>24
    if mask:
        # The prompt describes a range, not necessarily a filled one.
        # E.g. levels 1, 4 and 6 share unit spacing, with holes. The
        # live mask must still reproduce both endpoints and the step.
        levels = [n for n in range(mask.bit_length()) if mask & (1<<n)]
        if (not 1 <= low <= high < 16 or levels[0] != low or levels[-1] != high
                or step != (gcd(*(n-low for n in levels[1:])) or 1)):
            return None
    elif (low,step,high) != (0,1,0):
        return None
    paid = amount(s)
    # A live single-choice dialog and a complete public payment agree
    # independently of the preceding operation. Submit that exact native
    # choice without altering any mask. Further intervention still
    # requires a verified operation and stage.
    if paid and mask == 1<<paid and prompt is s.e.waiting:
        return paid if calls is None or calls == [("DuelDlgSetResult",paid)] else None
    stage = word(work,OPERATION),word(work,STAGE)
    if stage==(7,3):
        # A live field activation can inherit the preceding operation.
        # Its blank private count is payable only against a recorded
        # activation and its exact group, never a stale or copied dialog.
        if (not paid or mask or prompt is not s.e.waiting
                or "log" not in s.asked[s.next]["said"][0]["facts"]):
            return None
    elif stage not in ((13,2),(20,3),(1,10),(6,6),(4,3)):
        return None
    if not paid or calls is None:
        return paid
    if calls != [("DuelDlgSetResult",paid)]:
        return None
    if not mask & 1<<paid:
        struct.pack_into("<I",work,COST_MASK,mask | 1<<paid)
    return paid


def observed_source(s):
    """A grave effect paying itself has a distinct public activation.
    Use the same evidence for an empty mask and a non-unit interval."""
    from .base import GRAVE
    from .payments import source_amount
    active = s.public.activating or {}
    if (not s.cursor or s.next >= len(s.asked) or active.get("zone") != GRAVE
            or s.waiting[:3] != ("RunDialog",13,97) or s.waiting[3] & 65535 != 331
            or s.waiting[4] != s.him or s.e.waiting != s.waiting):
        return None
    end = s.asked[s.next]["end"]
    count = end-s.cursor-1
    if (not 0 < count < 16 or end > len(s.want) or s.public.resolving or s.public.locked
            or s.next and s.asked[s.next-1]["end"] >= s.cursor
            or not active.get("effect") or not active.get("card")):
        return None
    source = s.want[s.cursor-1]
    if (source[0] != "CardHappen" or source[2] != active["card"] or source[3] != active["effect"]<<16
            or s.want[end-1][1] != s.him*257):
        return None
    return source_amount(s,count)


def observed_payment(s, calls):
    """Restore exactly the paid size in an otherwise empty private
    number dialog. The normal engine must still select and pay the cost."""
    paid = observed_count(s)
    if not paid or calls != [("DuelDlgSetResult",paid)]:
        return False
    struct.pack_into("<I",s.e.work,COST_MASK,1<<paid)
    return True


def sparse_cost(s):
    prompt = s.waiting
    return (prompt[:3] == ("RunDialog",13,97) and prompt[4] == s.him
            and (prompt[3]>>20 & 15) > 1)


def sparse_amounts(s):
    """Treat the dialog bounds and the bit set as a single observation."""
    prompt,work = s.waiting,s.e.work
    low,step,high = prompt[3]>>16&15,prompt[3]>>20&15,prompt[3]>>24
    if (not sparse_cost(s) or s.e.waiting != prompt or prompt[3]&65535 != 331
            or not 1 <= low < high < 16 or (high-low)%step or len(work) < COST_MASK+4
            or word(work,DIALOG_KIND) != 13 or word(work,DIALOG_PLAYER) != s.him):
        return ()
    amounts = range(low,high+1,step)
    return amounts if word(work,COST_MASK) == sum(1<<n for n in amounts) else ()


def restore_payment(s,paid):
    """A hidden deck can expose a proper subset of the actual amounts.
    Only the confirmed public amount can be added to the private menu."""
    prompt = s.waiting
    work = s.e.work
    inclusive = s.inclusive_payment(paid)
    confirmed = s.confirmed_source(paid)
    if sparse_cost(s):
        # An arithmetic progression can omit the actual amount entirely.
        # Confirm the complete bit set, every payment and the same link.
        amounts = sparse_amounts(s)
        if (not amounts or paid in amounts or not inclusive or not confirmed
                or observed_source(s) != paid):
            return False
        struct.pack_into("<I",work,COST_MASK,word(work,COST_MASK) | 1<<paid)
        return True
    return payment(work,prompt,s.him,paid,includes_source=inclusive,confirmed_source=confirmed)


def payment(work, prompt, player, paid, *, includes_source=False, confirmed_source=False):
    """Restore a missing count in the private numeric cost selector.

    A hidden Extra Deck cannot enumerate the payable sizes. In that case
    this operation emits an empty (0, 0, step 1) dialog and stores no bits.
    Bind just the size demonstrated by the public payment. The engine
    still builds the material list and must reproduce every actual move.
    """
    if (not 0 < paid < 16 or prompt[:3] != ("RunDialog", 13, 97) or prompt[4] != player
            or word(work, DIALOG_KIND) != 13 or word(work, DIALOG_PLAYER) != player):
        return False
    mask = word(work, COST_MASK)
    if mask:
        # A hidden deck can narrow this selector to a different range.
        # Only add the disclosed cost to an internally consistent mask.
        spec = prompt[3]
        low, step, high = spec >> 16 & 15, spec >> 20 & 15, spec >> 24 & 255
        # The animation queue can still refer to the preceding action
        # while a numeric dialog is open. Its source may also be proven
        # by the immediately preceding activation confirmation.
        queued = word(work, OPERATION) == 0x15 and word(work, STAGE) == 2
        if (not includes_source or not (queued or confirmed_source) or spec & 0xffff != 331
                or mask & (1 << paid) or step != 1 or not 1 <= low <= high < 16
                or mask.bit_length() != high + 1 or mask & -mask != 1 << low):
            return False
    elif prompt[3] != (1<<20 | 331) or word(work, OPERATION) != 1 or word(work, STAGE) != 10:
        return False
    struct.pack_into("<I", work, COST_MASK, mask | 1 << paid)
    return True


def forfeit(work, rows, result, reason, before, after):
    """Enqueue an observed timeout, surrender or disconnect in the simulator.

    The room reports FinishDisconnect (101) with the same two public
    rows as a forfeit. A local transport failure alone is never evidence.
    Never issue a player command or overwrite LP, winner or finish fields.
    The simulator must produce both public rows and the final result itself.
    """
    if (type(result) is not int or result not in (1, 2) or type(reason) is not int
            or reason not in (3, 4, 101) or word(work, LENGTH)):
        return False
    loser = 2 - result
    if rows != [["LifeSet", loser, 0, 1, 0], ["DuelEnd", result, reason, 0, 0]]:
        return False
    if len(before) != 2 or len(after) != 2 or min(before) <= 0:
        return False
    if after[loser] != 0 or after[1 - loser] != before[1 - loser]:
        return False
    struct.pack_into("<II", work, QUEUE, FORFEIT | (loser << 15) | (reason << 16), 0)
    struct.pack_into("<I", work, LENGTH, 1)
    return True


def blind_index(work, count, disclosed, moved):
    """Match an observed exit to the private permutation of a disclosed group.

    Only the instance numbers of the published group are admissible. The
    operation carries a separate source identifier which is irrelevant here.
    Equal copies have the same observable outcome, so use the first match.
    """
    if (not moved or count <= 0 or count > len(disclosed) or BLIND_UIDS + count * 2 > len(work)
            or word(work, OPERATION) != BLIND_GROUP or word(work, STAGE) != 2):
        return None
    order = struct.unpack_from(f"<{count}H", work, BLIND_UIDS)
    if len(set(order)) != count or not all(uid and disclosed.get(uid) for uid in order):
        return None
    return next((i for i, uid in enumerate(order) if disclosed[uid] == moved), None)


def blind_summon(work, disclosed, names, selected=None):
    """One of three revealed cards is summoned, the other two go to
    the grave in the order left by the blind selection. The selection
    and its pending effect keep separate copies of the permutation.
    Resolve the private index first. Only after selection may we order
    the two survivors, leaving the selected instance at its index."""
    if (len(work) < BLIND_REMAINDER + 6 or len(disclosed) != 3 or len(names) != 3
            or len(set(names)) != 3 or not all(names) or sorted(disclosed.values()) != sorted(names)
            or word(work, OPERATION) != BLIND_GROUP or word(work, STAGE) != 2):
        return None
    group = struct.unpack_from("<3H", work, BLIND_UIDS)
    if (not all(group) or set(group) != disclosed.keys()
            or group != struct.unpack_from("<3H", work, BLIND_REMAINDER)):
        return None
    uid = {card: u for u, card in disclosed.items()}
    index = group.index(uid[names[0]])
    if selected is None:
        return index
    if (selected != group[index]
            or struct.unpack_from("<HHH", work, BLIND_UIDS + 6) != (0, names[0], selected)):
        return None
    order = [uid[name] for name in names[1:]]
    order.insert(index, selected)
    if tuple(order) != group:
        for offset in (BLIND_UIDS, BLIND_REMAINDER):
            struct.pack_into("<3H", work, offset, *order)
    return index


def hand_destruction(work,player):
    """Read the single pending hand-to-grave destruction. The local
    instance is available one callback before its slot is consumed."""
    from .base import GRAVE,HAND
    if player not in (0,1) or len(work) < LENGTH+4 or word(work,LENGTH) != 1:
        return None
    command,data = struct.unpack_from("<II",work,QUEUE)
    uid = data>>16
    if (command == ((2*HAND+player)<<15 | 0x30) and data&65535 == (1<<14 | 6<<7 | GRAVE)
            and uid and uid&1 == player):
        return uid


def reveal_count(work):
    """The grouped reveal command precedes each individual display.
    Only the pending list of instance numbers is mutable at this stage.
    """
    if len(work) < SHOW_UIDS or word(work, LENGTH) != 1 or word(work, QUEUE) != SHOW_GROUP:
        return 0
    count, mode = struct.unpack_from("<HH", work, QUEUE + 4)
    end = SHOW_UIDS + 2*(word(work, SHOW_CURSOR) + count)
    return count if mode == 0xFFFD and end <= min(len(work), COST_MASK) else 0


def queued_reveal(e, player, count):
    """Verify the current group with one local callback before binding it.

    A group consumes exactly count entries starting at the engine's
    cursor. Its next callback names the owner and the first instance.
    """
    from . import engine
    from .base import EXTRA
    work = e.work
    if player not in (0,1) or not count or reveal_count(work) != count or e.waiting or e.events:
        return False
    index = word(work,SHOW_CURSOR)
    first, = struct.unpack_from("<H",work,SHOW_UIDS+2*index)
    if not first or first & 1 != player:
        return False
    with engine.aside(e):
        e.events = []
        if e.step() or e.waiting or e.events:
            return False
        return (word(work,SHOW_CURSOR) == index + count and word(work,LENGTH) == 1
                and word(work,QUEUE) == ((EXTRA*2+player)<<15 | SHOW_MEMBER)
                and word(work,QUEUE+4) == first)


def _members(work, player, link):
    """Each resolving link owns a separate selection. Never search
    other links for a matching first card or a matching group size."""
    from .base import EXTRA
    if (player not in (0,1) or len(work) < MEMBER_UIDS+2 or word(work,LENGTH) != 1
            or word(work,QUEUE) != ((EXTRA*2+player)<<15 | SHOW_MEMBER)):
        return 0,0
    shift = 0
    if link is not None:
        n = link.get("number")
        if (type(n) is not int or len(work) < LINKED+4 or link.get("state") != 1
                or not 1 <= n <= word(work,LINKED) <= LINK_CAPACITY or word(work,LINKED-12) != n):
            return 0,0
        shift = LINK_SIZE*(n-1)
        card,owner,zone,uid = struct.unpack_from("<3H16xH",work,LINKS+shift)
        if (not card or not uid or (card,owner,zone,uid) !=
                (link.get("card"),link.get("player"),link.get("zone"),link.get("uid"))):
            return 0,0
    count, first = struct.unpack_from("<HH", work, MEMBER_COUNT+shift)
    limit = min(len(work),LINKS+shift+LINK_SIZE-2)
    if (count < 2 or MEMBER_UIDS+shift+2*count > limit or not first or first & 1 != player
            or word(work, QUEUE+4) != first):
        return 0,0
    return count,MEMBER_UIDS+shift


def member_count(work, player, link=None):
    return _members(work,player,link)[0]


def single_reveal(work,player,link):
    """A single selection is not stored in the group array. On this
    engine build the resolving effect and pending presentation have
    separate references. The former shares scratch space with the
    numeric dialog, valid here only in the matching presentation state."""
    from .base import EXTRA
    if (player not in (0,1) or len(work)<COST_MASK+4 or word(work,LENGTH)!=1
            or word(work,QUEUE)!=((EXTRA*2+player)<<15 | SHOW_MEMBER)
            or (word(work,OPERATION),word(work,STAGE))!=(BLIND_GROUP,2)):
        return 0
    n = link.get("number")
    if (type(n) is not int or not 1<=n<=word(work,LINKED)<=LINK_CAPACITY
            or word(work,LINKED-12)!=n or link.get("state")!=1):
        return 0
    start = LINKS+LINK_SIZE*(n-1)
    source = struct.unpack_from("<3H16xH",work,start)
    if (not source[0] or source[1]!=1-player or not source[3]
            or source!=tuple(link.get(k) for k in ("card","player","zone","uid"))
            or struct.unpack_from("<H",work,start+32)[0]):
        return 0
    old = word(work,QUEUE+4)
    if 0<old<=65535 and old&1==player and word(work,COST_MASK)==old:
        return old
    return 0


def replace_single(work,player,link,old,new):
    """Change both private references or neither. No RNG or pile edit."""
    if (not old or type(new) is not int or not 0<new<=65535 or old==new or new&1!=player
            or single_reveal(work,player,link)!=old):
        return False
    for offset in (QUEUE+4,COST_MASK):
        struct.pack_into("<H",work,offset,new)
    return True


def reset_revealed(work,player,uid):
    from .base import EXTRA
    owner = (EXTRA*2+player)<<15
    return (word(work,LENGTH)==2 and struct.unpack_from("<4I",work,QUEUE)==
            (owner | 0x5A,1,owner | 0x28,0xFFFE0000 | uid))


def displayed(work, group, slots, shown, *, player=None, protected=(), link=None):
    """Apply a published group to the private engine's reveal buffer.
    A repeated reveal must use its existing display index. The remaining
    indices are allocated in disclosure order. Validate the whole group
    before applying any change.
    """
    if player is None:
        n = reveal_count(work)
        offset = SHOW_UIDS+2*word(work,SHOW_CURSOR) if n else 0
    else:
        n,offset = _members(work,player,link)
    if not n:
        return False
    if (not n or n != len(group) or n > len(slots) or offset+2*n > len(work)
            or not shown.keys() <= slots.keys() or set(shown.values()) != set(range(len(shown)))
            or any(type(u) is not int or not 0 < u <= 0xffff
                   or player is not None and u & 1 != player for u in slots)):
        return False
    current = struct.unpack_from(f"<{n}H", work, offset)
    if len(set(current)) != n or not all(u and u in slots for u in current):
        return False
    known = {i: u for u, i in shown.items()}
    # Bind prior public ordinals first. A new ordinal cannot take the
    # instance of an old display, even if that row comes later in this group.
    picked = [None]*n
    used = set(shown)
    next_index = len(known)
    for k, (index, name) in enumerate(group):
        if type(index) is not int or not 0 <= index <= next_index or type(name) is not int or name <= 0:
            return False
        if index in known:
            uid = known[index]
            if uid in picked or slots[uid] != name:
                return False
            picked[k] = uid
        elif index == next_index:
            next_index += 1
        else:
            return False
    # Consume matching members in their original relative order before
    # looking in the whole pile. This also preserves duplicate order.
    for k, (_, name) in enumerate(group):
        if picked[k] is not None:
            continue
        uid = next((u for u in current if u not in used and slots[u] == name), None)
        if uid is None:
            # Fresh anonymous copies have no public order. Never use a
            # tie to substitute a copy with a distinct public history.
            candidates = [u for u in slots if u not in used and slots[u] == name]
            if not candidates or len(candidates)>1 and any(u in protected for u in candidates):
                return False
            uid = candidates[0]
        picked[k] = uid
        used.add(uid)
    if tuple(picked) == current:
        return False
    # The later list (including a possible summon) reads the shared
    # selection. The first presentation has already copied its first ID.
    struct.pack_into(f"<{n}H", work, offset, *picked)
    if player is not None:
        struct.pack_into("<H", work, QUEUE+4, picked[0])
    return True


def rolls(work, events):
    """Match a complete public batch before dispatch. Each coin toss
    contributes one bit of one callback. Dice have a callback per die,
    with the number of dice and the ordinal in its upper two bytes.
    A tie schedules a new batch at the same public row.
    """
    count = word(work, LENGTH)
    if not 1 <= count <= min(6, len(events)):
        return 0
    op, stage, source = struct.unpack_from("<III", work, OPERATION)
    if op == 0x11 and stage == 1 and count == 1:
        command, data = struct.unpack_from("<II", work, QUEUE)
        kind, bits = events[0]
        size = source >> 24 & 15
        current = struct.unpack_from("<H", work, DICE)[0]
        if (kind != "RunCoin" or not size or not 0 <= bits < 1 << size
                or command & 0x7FFF != TOSS or command >> 22 & 63 != size
                or data != current << 16 | (source & 0xFFFF)):
            return 0
        struct.pack_into("<H", work, DICE, bits)
        struct.pack_into("<H", work, QUEUE + 6, bits)
        return 1
    if op != 0x12 or stage != 10:
        return 0
    faces, seen = [], set()
    for i in range(count):
        kind, value = events[i]
        command, data = struct.unpack_from("<II", work, QUEUE + i * 8)
        current = struct.unpack_from("<H", work, DICE + i * 2)[0]
        face, size, ordinal = value & 0xFFFF, value >> 24, value >> 16 & 255
        key = command >> 15 & 1, ordinal
        if (kind != "RunDice" or command & 0x7FFF != ROLL_ONE or value >> 16 != data >> 16
                or not 0 <= ordinal < size <= count or key in seen or data & 0xFFFF != current
                or not 1 <= current <= 6 or not 1 <= face <= 6):
            return 0
        faces.append(face)
        seen.add(key)
    for i, face in enumerate(faces):
        struct.pack_into("<H", work, DICE + 2 * i, face)
        struct.pack_into("<H", work, QUEUE + 8 * i + 4, face)
    return count


def damage(work, rows, source):
    """Older logs can omit dice but publish both damage notifications.
    Bind the queued effect before its first notification. The engine
    itself applies damage, processes triggers and produces the log.
    """
    if len(rows) != 2 or word(work, LENGTH) != 1 or not source:
        return False
    kind, player, amount, flag, _ = rows[0]
    if (kind != "LifeDamage" or player not in (0, 1) or not -65535 <= amount < 0
            or flag != 1 or rows[1][:4] != [kind, player, amount, 0]):
        return False
    queued, origin = struct.unpack_from("<II", work, QUEUE)
    target, value = queued >> 15 & 1, queued >> 16
    effect = word(work, DAMAGE)
    if (queued & 0x7FFF != HURT or origin != (source << 16 | target << 15)
            or effect & 65535 != value or effect >> 22 & 1 != target
            or (target, value) == (player, -amount)):
        return False
    struct.pack_into("<II", work, QUEUE, -amount << 16 | player << 15 | HURT, source << 16 | player << 15)
    struct.pack_into("<I", work, DAMAGE, effect & ~0x40FFFF | player << 22 | -amount)
    return True
