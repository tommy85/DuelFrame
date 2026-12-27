"""What Master Duel's server and its client send each other in a duel over the network: the commands in a packet of the server's, and MessagePack."""

import struct

DATA, LATENCY, TIME, LEAVE, LAST = (
    50,
    19,
    22,
    14,
    98,
)  # of the server's messages; 22 is the client's: it shows an input ("start"), the player has decided ("end")
COMMAND, CANCEL, RESULT, LIST, PHASE = 4, 6, 7, 11, 12  # the client's answers
ANSWERS = COMMAND, CANCEL, RESULT, LIST, PHASE
INPUT, RUNLIST, DIALOG, EFFECT, FIELD, FUSION, CLOCK, PLACES, FLIPS = 0, 1, 2, 3, 4, 6, 7, 8, 9  # the commands of a DATA message


def command(b, p, end):
    """One command at p: (type, params, data, where the next one is); None if it is none."""
    if p + 17 > end:
        return None
    t = b[p]
    v = struct.unpack_from(">4i", b, p + 1)
    q = p + 17

    def i32(n):
        return struct.unpack_from(">%di" % n, b, q)

    if t > 14:
        return None
    try:
        if t == 0:
            if v[0] != 4 or not 0 <= v[1] < 12:
                return None
            if v[1] == 7:
                mix, many = i32(2)
                return (
                    (
                        t,
                        v,
                        dict(
                            mix=list(struct.unpack_from(">%dI" % mix, b, q + 8)[:many]),
                            extra=struct.unpack_from(">i", b, q + 8 + 4 * mix)[0],
                        ),
                        q + 12 + 4 * mix,
                    )
                    if 0 <= mix < 64
                    else None
                )
            if v[1] in (4, 5):  # with a list: what can be used without a place of its own
                mix, n = struct.unpack_from(">iH", b, q)
                q += 6
                items = []
                for _ in range(n):
                    items.append(struct.unpack_from(">HIiiI", b, q))
                    q += 18
                    if items[-1][4]:
                        q += 4 + 4 * mix
                return t, v, dict(items=items), q
            if v[1] == 2:
                n = i32(1)[0]
                return (
                    (t, v, dict(ways=[i32(2 * n + 1)[2 * k + 1 : 2 * k + 3] for k in range(n)]), q + 4 + 8 * n)
                    if 0 <= n < 100
                    else None
                )  # the words for the way a card of the hand is Special Summoned by, by its place there
            # SummonChance (6) asks for a command from the current board.
            # Selection and LockOn alone have a trailing selection word.
            return (t, v, dict(extra=i32(1)[0]), q + 4) if v[1] in (8, 9) else (t, v, None, q)
        if t == 1:
            if v[0] != 56:
                return None
            mix, kind, high, low, n = struct.unpack_from(">ihBBh", b, q)
            q += 10
            if not 0 <= mix < 64 or not 0 <= n < 1000:
                return None

            def text(q):
                return list(struct.unpack_from(">%dI" % mix, b, q + 4)[: struct.unpack_from(">i", b, q)[0]]), q + 4 + 4 * mix

            items, own = [], []
            for _ in range(n):
                items.append(struct.unpack_from(">HIiiI", b, q))
                q += 18
                if items[-1][4]:
                    x, q = text(q)
                    own.append(x)  # a line of its own
                else:
                    own.append([])
            mixes, q = text(q)
            return (
                t,
                v,
                dict(
                    listType=kind,
                    selMax=high,
                    selMin=low,
                    itemMax=n,
                    itemUids=[x[0] for x in items],
                    itemAttributes=[x[1] for x in items],
                    itemIds=[x[2] for x in items],
                    itemTargetUids=[x[3] for x in items],
                    itemMsg=[x[4] for x in items],
                    itemMix=own,
                    mix=mixes,
                ),
                q,
            )
        if t == 2:
            if v[0] != 55:
                return None
            mask, mix, n, kind, player, many = struct.unpack_from(">IiiiiI", b, q)
            q += 24
            if not 0 <= mix < 64 or not 0 <= n < 200 or not 0 <= kind < 30:
                return None
            mixes = struct.unpack_from(">%dI" % mix, b, q)
            q += 4 * mix
            sel = struct.unpack_from(">%dI" % n, b, q)
            q += 4 * n
            return t, v, dict(posMaskSummon=mask, selMax=n, dlgType=kind, player=player, sel=list(sel), mix=list(mixes[:many])), q
        if t == 3:
            return (t, v, None, q) if 0 < v[0] < 110 else None
        if t == 4:
            if not 0 <= v[0] < 20000 or not 1 <= v[1] <= 13 or q + v[0] > end:
                return None
            return t, v, b[q : q + v[0]], q + v[0]
        if t == 6:
            n = i32(1)[0]
            if not 0 <= n < 60:
                return None
            q += 4
            return (
                t,
                v,
                dict(material=list(struct.unpack_from(">%di" % n, b, q)), mrk=list(struct.unpack_from(">%di" % n, b, q + 4 * n))),
                q + 8 * n,
            )
        if t == 8:
            n = v[0]
            if not 0 <= n < 1000 or v[3] != 4 * n:
                return None
            return t, v, list(struct.unpack_from(">%di" % n, b, q)), q + 4 * n
        if t == 9:
            if v[1] != -1 and v[2] != -1:
                return t, v, None, q
            if not 0 < v[0] < 200:
                return None
            return t, v, [list(struct.unpack_from(">ii", b, q + 8 * k)) for k in range(v[0])], q + 8 * v[0]
        if t == 11:
            return (t, v, list(struct.unpack_from(">%dH" % v[0], b, q)), q + 2 * v[0]) if 0 <= v[0] < 1000 else None
        return t, v, None, q
    except struct.error:
        return None


def chain(b, p, end):
    out = []
    while p < end:
        c = command(b, p, end)
        if c is None or not p < c[3] <= end:
            break
        out.append((p, *c[:3]))
        p = c[3]
    return out, p


def unpack(b, p=0):
    """What a message holds (MessagePack: numbers, strings, arrays, maps)."""
    k = b[p]
    p += 1
    if k < 0x80:
        return k, p
    if k >= 0xE0:
        return k - 256, p
    if k < 0x90 or k in (0xDE, 0xDF):
        n = k & 15
        if k >= 0xDE:
            w = 2 if k == 0xDE else 4
            n = int.from_bytes(b[p : p + w], "big")
            p += w
        out = {}
        for _ in range(n):
            key, p = unpack(b, p)
            out[key], p = unpack(b, p)
        return out, p
    if k < 0xA0 or k in (0xDC, 0xDD):
        n = k & 15
        if k >= 0xDC:
            w = 2 if k == 0xDC else 4
            n = int.from_bytes(b[p : p + w], "big")
            p += w
        out = []
        for _ in range(n):
            v, p = unpack(b, p)
            out.append(v)
        return out, p
    if k < 0xC0:
        n = k & 31
        return b[p : p + n].decode("utf8", "replace"), p + n
    if k in (0xD9, 0xDA, 0xDB):
        w = 1 << (k - 0xD9)
        n = int.from_bytes(b[p : p + w], "big")
        p += w
        return b[p : p + n].decode("utf8", "replace"), p + n
    if k in (0xC4, 0xC5, 0xC6):
        w = 1 << (k - 0xC4)
        n = int.from_bytes(b[p : p + w], "big")
        p += w
        return b[p : p + n], p + n
    if k == 0xC0:
        return None, p
    if k in (0xC2, 0xC3):
        return k == 0xC3, p
    if k == 0xCA:
        return struct.unpack_from(">f", b, p)[0], p + 4
    if k == 0xCB:
        return struct.unpack_from(">d", b, p)[0], p + 8
    if 0xCC <= k <= 0xCF:
        w = 1 << (k - 0xCC)
        return int.from_bytes(b[p : p + w], "big"), p + w
    if 0xD0 <= k <= 0xD3:
        w = 1 << (k - 0xD0)
        return int.from_bytes(b[p : p + w], "big", signed=True), p + w
    raise ValueError(hex(k))
