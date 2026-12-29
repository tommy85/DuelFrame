"""The state of a duel as Master Duel's client holds it in a room: the server sends it in blocks of the fields that have changed, a flag for
each field first (eight flags to a byte, read where the first of them is needed), numbers in network order. Room answers the questions the
offline driver asks of the engine (tools/mf_runtime_md_engine.py, Engine) from that state: it needs no engine and nothing the client does not hold."""

import struct

PROP, POS, UID, VALS, ICON, SKILL, RARE, ATTACK, SHOW, STEP, SUMMONING, MASKS, AFFECTS = range(1, 14)
B, SB, H, SH, UINT, SI = ">B", ">b", ">H", ">h", ">I", ">i"
INFO = (
    ("quick", B, "isQuick"),
    ("turn", UINT, "nTurnNum"),
    ("phase", UINT, "nCurrentPhase"),
    ("player", B, "bWhichTurnNow"),
    ("phases", UINT, "nMovablePhase"),
)
SIDE = (
    ("lp", UINT, "nLP"),
    ("put", UINT, "nDoPutMonst"),
    ("summoned", B, "bDoSummon"),
    ("special", B, "bDoSpSummon"),
    ("open", B, "bIsFaceDownCardOpen"),
)
PLACE = (
    ("commands", UINT, "nComBit"),
    ("text", UINT, "nComBitTextId"),
    ("card", H, "wMrk"),
    ("turns", H, "wTurnCounter"),
    ("top", B, "bTopIdx"),
    ("effect", B, "bEffectFlags"),
    ("level", B, "bMonstOrgLevel"),
    ("type", B, "bMonstOrgType"),
    ("free", B, "bZoneAvailable"),
    ("free2", B, "bZoneAvailable2"),
    ("battling", B, "bCardInBattle"),
    ("normal", B, "bNormalMonster"),
    ("scale", SB, "bPendScale"),
    ("scale0", SB, "bPendOrgScale"),
    ("rank", B, "bMonstRank"),
    ("rank0", B, "bMonstOrgRank"),
    ("trapmonster", B, "bTrapMonster"),
    ("tuner", B, "bTunerMonster"),
    ("overlay", H, "wOverlayNum"),
    ("count", H, "wCardNum"),
    ("fightable", B, "bFightable"),
    ("equip", H, "wEquip"),
    ("lasting", H, "wContinuous"),
    ("magic", B, "bIsMagic"),
    ("trap", B, "bIsTrap"),
    ("maximum", B, "bIsMaximumMode"),
)
SHOWN = (("show", SI, "nShowParam"), ("param", UINT, "nCardParam"), ("direct", SI, "nCardDirectFlag"))
VALUES = (
    ("card", SH, "CardID"),
    ("effect", SH, "EffectID"),
    ("atk", SI, "Atk"),
    ("def", SI, "Def"),
    ("atk0", SI, "OrgAtk"),
    ("def0", SI, "OrgDef"),
    ("type", SH, "Type"),
    ("attribute", SH, "Attr"),
    ("race", SH, "Element"),
    ("level", SH, "Level"),
    ("rank", B, "Rank"),
    ("magic", B, "VoidMagic"),
    ("trap", B, "VoidTrap"),
    ("monster", B, "VoidMonst"),
)
CARD = (("commands", UINT), ("text", UINT), ("pos", UINT), ("uid", H), ("id", H), ("number", H), ("flags", H)) + tuple(
    ((k,), f) for k, f, _ in VALUES
)
COUNTERS, OTHERS, ZONES = 84, 32, 19
FACE, TURNED, OPEN = 0x200, 0x400, 0x800  # of a card's flags
HAND, EXTRA, DECK, GRAVE, BANISHED = 13, 14, 15, 16, 17
PILES = GRAVE, EXTRA  # a command's index k acts on the card at k - 1 and index 0 on the pile itself
DISABLE = 7


class Bits:
    def __init__(self, data):
        self.data, self.at, self.flags, self.n = data, 0, 0, 0

    def __call__(self, table, key, kind):
        if self.n % 8 == 0:
            self.flags = self.data[self.at]
            self.at += 1
        self.n += 1
        if self.flags >> (self.n - 1) % 8 & 1:
            table[key] = struct.unpack_from(kind, self.data, self.at)[0]
            self.at += struct.calcsize(kind)


class State:
    ROW = dict(
        order=dict(pos=0, uid=0, more=0),
        index=dict(uid=0, at=0),
        cards={k: 0 for k, _ in CARD},
        icons=dict(player=0, zone=0, to_player=0, to_zone=0, icon=0),
        affects=dict(player=0, card=0, type=0, param=0),
    )

    def __init__(self):
        self.kept = {}
        self.info, self.place = {k: 0 for k, *_ in INFO}, {(p, z): {} for p in (0, 1) for z in range(ZONES)}
        self.order, self.index, self.cards, self.icons, self.attack, self.masks, self.rare = [], [], [], [], {}, {}, {}
        self.affects, self.summoning, self.shown, self.step = [], {}, {}, {}

    def take(self, kind, data, n=0):
        """Puts in a block. The bytes left over: 0 for one read as a whole."""
        data = bytes(data)
        r = Bits(data)
        info = self.info

        def rows(name, count):
            """The rows in use. The ones behind the count stay as they were: a row in use again is told as what has changed since then."""
            r(info, count, H)
            n, full = info.get(count, 0), self.kept.setdefault(name, [])
            while len(full) < n:
                full.append(dict(self.ROW[name]))
            setattr(self, name, full[:n])
            return full[:n]

        if kind == PROP:
            for k, f, _ in INFO:
                r(info, k, f)
            for p in (0, 1):
                for k, f, _ in SIDE:
                    r(info, (k, p), f)
                for z in range(ZONES):
                    t = self.place[p, z]
                    for k, f, _ in PLACE:
                        r(t, k, f)
                    for k in range(COUNTERS):
                        r(t, ("counter", k), B)
                    for k in range(OTHERS):
                        r(t, ("other", k), SI)
            r(info, "cards", H)
            r(info, "icons", H)
            r(info, "upside", B)
        elif kind == POS:
            for t in rows("order", "cards"):
                r(t, "pos", UINT)
                r(t, "uid", H)
                r(t, "more", H)
        elif kind == UID:
            for t in rows("index", "cards"):
                r(t, "uid", H)
                r(t, "at", H)
        elif kind == VALS:
            for t in rows("cards", "cards"):
                for k, f in CARD:
                    r(t, k, f)
        elif kind == ICON:
            for t in rows("icons", "marks"):
                for k, f in (("player", B), ("zone", B), ("to_player", B), ("to_zone", B), ("icon", SH)):
                    r(t, k, f)
        elif kind == ATTACK:
            for z in range(7):
                r(self.attack, z, H)
        elif kind == SHOW:
            for p in (0, 1):
                for z in range(13):
                    for k, f, _ in SHOWN:
                        r(self.place[p, z], k, f)
        elif kind == STEP:
            r(self.step, "step", UINT)
            r(self.step, "damage", UINT)
        elif kind == SUMMONING:
            r(self.summoning, "uid", UINT)
        elif kind == MASKS:
            for i in range(840):
                r(self.masks, (i // 7, i % 7 + 2), UINT)
        elif kind == AFFECTS:
            for t in rows("affects", "affects"):
                for k in ("player", "card", "type", "param"):
                    r(t, k, H)
        elif kind == RARE:
            return 0
        else:
            raise ValueError("a block of kind %d" % kind)
        return r.at + (r.n % 8 == 0) - len(data)  # a byte of flags is begun as soon as the one before is full


MULTI = {
    *range(7, 15),
    16,
    40,
    42,
    *range(72, 138),
}  # the kinds of lists that take several cards (seen of them: 7-14, 16, 40, 42, 73-79, 82, 106-108)


class Room:
    """The offline driver's Engine for a seat at a room's table."""

    def __init__(self, me):
        self.s, self.me, self.box, self.names, self.mix, self.table, self.count, self.ways = (
            State(),
            me,
            None,
            None,
            [],
            None,
            None,
            [],
        )

    @property
    def dealt(self):  # the cards of both decks; Tokens' unique ids come after them
        if self.count is None and self.s.order:
            self.count = [sum(1 for t in self.s.order if t["uid"] % 2 == p) for p in (0, 1)]
        return self.count or [0, 0]

    def changed(self):
        self.table = None

    def tables(self):
        if self.table is None:
            by = {t["pos"]: t["uid"] for t in self.s.order if "pos" in t}
            self.table = by, {t["uid"]: t for t in self.s.cards if t.get("uid")}
        return self.table

    def at(self, p, z, i):
        return self.tables()[0].get(p | z << 8 | i << 16, 0)

    def of(self, p, z, i):
        return self.tables()[1].get(self.at(p, z, i), {})

    def __call__(self, name, *args):
        return getattr(self, name)(*args)

    # What the driver calls ---------------------------------------------------------------------------------------------------
    def DuelGetCardNum(self, p, z):
        return self.s.place[p, z].get("count", 0)

    def DuelGetCardUniqueID(self, p, z, i):
        return self.at(p, z, i)

    def DuelGetTurnNum(self):
        return self.s.info.get("turn", 0)

    def DuelWhichTurnNow(self):
        return self.s.info.get("player", 0)

    def DuelGetCurrentPhase(self):
        return self.s.info.get("phase", 0)

    def DuelGetCurrentStep(self):
        return self.s.step.get("step", 0)

    def DuelGetCurrentDmgStep(self):
        return self.s.step.get("damage", 0)

    def DuelGetLP(self, p):
        return self.s.info.get(("lp", p), 0)

    def DuelGetCardFace(self, p, z, i):
        return int(self.of(p, z, i).get("flags", 0) & FACE > 0)

    def DuelGetCardTurn(self, p, z, i):
        return int(self.of(p, z, i).get("flags", 0) & TURNED > 0)

    def DuelGetHandCardOpen(self, p, i):
        return int(self.of(p, HAND, i).get("flags", 0) & OPEN > 0)

    def DuelComGetCommandMask(self, p, z, i):
        if z in PILES:
            if i == 0:
                return self.s.place[p, z].get("commands", 0)
            i -= 1
        here = self.of(p, z, i)
        return here.get("commands", 0) if here else self.s.place[p, z].get("commands", 0) if z < HAND or z == DECK else 0

    def DuelComGetTextIDOfThisCommand(self, p, z, i):
        if z in PILES:
            if i == 0:
                return self.s.place[p, z].get("text", 0)
            i -= 1
        return self.of(p, z, i).get("text", 0)

    def DuelComGetTextIDOfThisSummon(self, p, z, i):
        return next(
            (text for k, text in self.ways if (p, z, k) == (self.me, HAND, i) and text & 0xFFFF == self.card(self.at(p, z, i))), 0
        )

    def DuelComGetMovablePhase(self):
        return self.s.info.get("phases", 0)

    def DuelGetAttackTargetMask(self, p, z):
        return self.s.attack.get(z, 0) if p == self.me else 0

    def DuelGetThisCardOverlayNum(self, p, z):
        return self.s.place[p, z].get("overlay", 0)

    def DuelGetThisCardTurnCounter(self, p, z):
        return {0xFFFF: -1}.get(v := self.s.place[p, z].get("turns", 0xFFFF), v)

    def DuelGetThisCardDirectFlag(self, p, z):
        return self.s.place[p, z].get("direct", 0)

    def DuelGetThisCardEffectFlags(self, p, z):
        return self.s.place[p,z].get("effect",0)

    def DuelGetThisCardParameter(self, p, z):
        return self.s.place[p,z].get("param",0)

    def DuelGetThisCardCounter(self, p, z, k):
        return self.s.place[p, z].get(("counter", k), 0)

    def DuelIsThisEquipCard(self, p, z):
        return self.s.place[p, z].get("equip", 0)

    def DuelIsThisContinuousCard(self, p, z):
        return self.s.place[p, z].get("lasting", 0)

    def DuelIsThisTrapMonster(self, p, z):
        return self.s.place[p, z].get("trapmonster", 0)

    def DuelIsThisTrap(self, p, z):
        return self.s.place[p, z].get("trap", 0)

    def DuelIsThisNormalMonster(self, p, z):
        return self.s.place[p, z].get("normal", 0)

    def DuelIsThisTunerMonster(self, p, z):
        return self.s.place[p, z].get("tuner", 0)

    def DuelIsThisZoneAvailable2(self, p, z, _):
        return self.s.place[p, z].get("free2", 0)

    def DuelDlgGetPosMaskOfThisSummon(self):
        return (self.box or {}).get("posMaskSummon", 0)

    def DlgProcGetSummoningMonsterUniqueID(self):
        return self.s.summoning.get("uid", 0)

    def DuelDlgGetSelectItemDefault(self, i):
        return self.box["sel"][i] >> 30 & 1

    def DuelGetAttachedEffectList(self, _):
        return len(self.s.affects)

    def ints(self, name, size, kind, *args):
        if name == "DuelGetAttachedEffectList":
            out = [t.get(k, 0) for t in self.s.affects for k in ("player", "card", "type", "param")]
            return out + [0] * (size - len(out))
        if name == "DuelGetThisCardEffectList":
            p, z = args[:2]
            return [v for k in range(OTHERS) if (v := self.s.place[p, z].get(("other", k), 0))]
        raise ValueError(name)

    def basic(self, p, z, i):
        t = self.of(p, z, i)
        return [t.get((k,), 0) for k, *_ in VALUES]

    def negated(self, p, z, me):
        return any(
            t.get("icon") == DISABLE and (t["player"], t["zone"]) == (p, z) == (t["to_player"], t["to_zone"])
            for t in self.s.icons
        )

    def card(self, uid):
        t = self.tables()[1].get(uid, {}) if uid > 0 else {}
        return (t.get("id", 0) or self.s.shown.get(uid, 0)) & 0xFFFF

    def slots(self):
        for p in (0, 1):
            for z in range(18):
                n = self.DuelGetCardNum(p, z)
                for i in range(1 if z == DECK else n + 1 if z in PILES else max(1, n)):
                    yield p, z, i

    def beside(self, items, places):
        """What a window offers from no card's own place, as the list the engine keeps then."""
        uid, flags, ids, target, text = ([x[k] for x in items] for k in range(5)) if items else ([],) * 5
        self.names = dict(
            listType=0,
            itemMax=len(items),
            selMin=int(len(items) > 0),
            selMax=int(len(items) > 0),
            itemIds=list(ids),
            itemUids=list(uid),
            itemFrom=list(places),
            itemMsg=list(text),
            itemAttributes=list(flags),
            itemTargetUids=list(target),
        )

    def list(self):
        t = self.names
        n = t["itemMax"]

        def col(k):
            return t[k] or [0] * n

        return dict(
            multi=int(t["listType"] in MULTI),
            min=t["selMin"],
            max=t["selMax"],
            items=[
                list(x)
                for x in zip(
                    col("itemIds"), col("itemUids"), col("itemFrom"), col("itemMsg"), col("itemAttributes"), col("itemTargetUids")
                )
            ],
        )

    def dialog(self, text=1):
        return dict(
            mix=self.mix if text == 1 else [],
            items=[[v & 0x3FFFFFFF, v >> 31 & 1] for v in ((x & 0xFFFFFFFF) for x in (self.box or {}).get("sel", ()))],
            skip=0,
            zones=self.DuelDlgGetPosMaskOfThisSummon(),
            summoned=self.s.summoning.get("uid", 0),
        )
