"""Queued public effects in the private duel.dll work buffer.

Engine checks the build before creating this buffer. Both the pending
animation and its rule data must describe the same operation.
"""

import struct

QUEUE, LENGTH = 18264, 20312
OPERATION, STAGE, SOURCE, DICE = 15784, 15788, 15792, 15802
DAMAGE = 23660
TOSS, ROLL_ONE, HURT = 0x5E, 0x5F, 0x24
FORFEIT = 0x22
SINGLE = 1 << 24
SHOW_GROUP, SHOW_UIDS = 0xFFFF0028, 23290
BLIND_GROUP, BLIND_UIDS = 0x0D, SOURCE + 2
BLIND_REMAINDER = 22324
DIALOG_KIND, DIALOG_PLAYER, COST_MASK = 15508, 15512, 23512


def word(work, at):
    return struct.unpack_from("<I", work, at)[0]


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
    if (paid[:2] != ["LifeDamage", p] or paid[2] >= 0 or paid[3:] != [513, 0]
            or debit != [*paid[:3], 512, 0] or lock[:2] != ["CardLockon", p]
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
    from .payments import amount,source_amount
    if (not empty_cost(s) or s.waiting[3] & 65535 != 331 or s.e.waiting != s.waiting
            or not s.cursor or s.next >= len(s.asked)):
        return None
    work = s.e.work
    if (len(work) < COST_MASK+4 or word(work,DIALOG_KIND) != 13 or word(work,DIALOG_PLAYER) != s.him
            or word(work,COST_MASK) or (word(work,OPERATION),word(work,STAGE)) not in ((13,2),(20,3),(1,10))):
        return None
    active = s.public.activating or {}
    if active.get("zone") != GRAVE:
        return amount(s)
    # A grave effect that includes the source is a distinct selector.
    # It must start with the grave activation, not a field payment that
    # happens to be made from a graveyard.
    end = s.asked[s.next]["end"]
    count = end-s.cursor-1
    if (s.waiting[2] != 97 or (word(work,OPERATION),word(work,STAGE)) != (1,10)
            or not 0 < count < 16 or end > len(s.want) or s.public.resolving or s.public.locked
            or s.next and s.asked[s.next-1]["end"] >= s.cursor
            or not active.get("effect") or not active.get("card")):
        return None
    source = s.want[s.cursor-1]
    if (source[2] != active["card"] or source[3] != active["effect"]<<16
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
    """Enqueue the public time-out or surrender on the private simulator.

    This is the single native event following surrender confirmation.
    Never issue a player command or overwrite LP, winner or finish fields.
    The simulator must produce both public rows and the final result itself.
    """
    if (type(result) is not int or result not in (1, 2) or type(reason) is not int
            or reason not in (3, 4) or word(work, LENGTH)):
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


def reveal_count(work):
    """The grouped reveal command precedes each individual display.
    Only the pending list of instance numbers is mutable at this stage.
    """
    if word(work, LENGTH) != 1 or word(work, QUEUE) != SHOW_GROUP:
        return 0
    count, mode = struct.unpack_from("<HH", work, QUEUE + 4)
    return count if mode == 0xFFFD else 0


def displayed(work, group, slots, shown):
    """Apply a published group to the private engine's reveal buffer.
    A repeated reveal must use its existing display index. The remaining
    indices are allocated in disclosure order. Validate the whole group
    before applying any change.
    """
    n = reveal_count(work)
    if not n or n != len(group) or n > len(slots):
        return False
    current = struct.unpack_from(f"<{n}H", work, SHOW_UIDS)
    if len(set(current)) != n or not all(u and u in slots for u in current):
        return False
    known = {i: u for u, i in shown.items()}
    picked = []
    for old, (index, name) in zip(current, group):
        if not name or index > len(known):
            return False
        if index in known:
            uid = known[index]
        else:
            uid = next((u for u in (old, *slots) if slots[u] == name and u not in known.values()), None)
            known[index] = uid
        if not uid or uid in picked or slots.get(uid) != name:
            return False
        picked.append(uid)
    if tuple(picked) == current:
        return False
    struct.pack_into(f"<{n}H", work, SHOW_UIDS, *picked)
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
