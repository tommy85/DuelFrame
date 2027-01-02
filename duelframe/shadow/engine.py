"""Master Duel's own engine (duel.dll) in this process, each seat seeing what a client would see. It runs under Windows or Wine with
the standard library alone, without the game client and without a network; the library itself is the user's own copy.

    e = Engine(root, deck1, deck2, seed, first)      # root: the game's directory; decks by Master Duel's numbers {"m", "e", "s": {"ids": [...]}}
    public = Public(e); seat = Seat(e, public, 0, "name")

The engine is driven as the release's two-player server drives it: both seats human, the seat asked read from work memory. What a seat is asked and
sees is one request of the single-seat frame schema. "facts" holds what the engine's public calls say beyond that schema,
only of cards the seat can see.
"""

import ctypes as C
import hashlib
from contextlib import contextmanager

from ..cards import NAME_SEARCHES, RACES, declarations, name_catalogue, declaration_prints, matches_listing
from . import coin

VIEWS = """Null DuelStart DuelEnd WaitFrame WaitInput PhaseChange TurnChange FieldChange CursorSet BgmUpdate BattleInit
BattleSelect BattleAttack BattleRun BattleEnd LifeSet LifeDamage LifeReset HandShuffle HandShow HandOpen DeckShuffle DeckReset
DeckFlipTop GraveTop CardLockon CardMove CardSwap CardFlipTurn CardCheat CardSet CardVanish CardBreak CardExplosion CardExclude
CardHappen CardDisable CardEquip CardIncTurn CardUpdate ManaSet MonstDeathTurn MonstShuffle TributeSet TributeReset TributeRun
MaterialSet MaterialReset MaterialRun TuningSet TuningReset TuningRun ChainSet ChainRun RunSurrender RunDialog RunList RunSummon
RunSpSummon RunFusion RunDetail RunCoin RunDice RunYujyo RunSpecialWin RunVija RunExtra RunCommand CutinDraw CutinSummon
CutinFusion CutinChain CutinActivate CutinSet CutinReverse CutinTurn CutinFlip CutinTurnEnd CutinDamage CutinBreak CpuThinking
HandRundom OverlaySet OverlayReset OverlayRun CutinSuccess ChainEnd LinkSet LinkReset LinkRun RunJanken CutinCoinDice ChainStep
RunSpecialefx""".split()
ASKING = {4: "WaitInput", 55: "RunDialog", 56: "RunList"}
# The views the plugin puts into "events" (Game.cs).
TOLD = set("""DuelStart DuelEnd WaitInput RunDialog RunList CpuThinking RunCommand RunSummon RunSpSummon RunFusion ChainSet ChainRun
ChainEnd BattleAttack BattleRun BattleEnd CardMove CardSwap CardFlipTurn CardSet CardBreak CardExclude CardVanish CardHappen
CardDisable CardEquip CardUpdate TurnChange PhaseChange FieldChange LifeDamage LifeSet LifeReset DeckShuffle HandShuffle HandShow
HandOpen OverlayRun LinkRun TributeRun""".split())
# The views of "log", what happened in order, and where each holds a card's unique id: in an argument, its low half ("lo") or
# its high half ("hi"). The id is the engine's own and goes out as 0, with the card's number beside it where the seat knows it.
# Public.tell adds what both seats are shown of cards, of a choice made and of a link.
LOGGED = dict(
    DuelStart=None,
    DuelEnd=None,
    TurnChange=None,
    PhaseChange=None,
    CardMove=(0, "lo"),
    CardFlipTurn=None,
    CardSet=None,
    RunSummon=(1, ""),
    RunSpSummon=(1, ""),
    CutinSuccess=(1, ""),
    CardHappen=(2, "lo"),
    ChainSet=(2, "hi"),
    ChainRun=(2, "hi"),
    ChainEnd=(2, "hi"),
    CardLockon=None,
    CardEquip=(2, ""),
    ManaSet=None,
    BattleAttack=None,
    BattleRun=None,
    LifeDamage=None,
    LifeSet=None,
    DeckShuffle=None,
    HandShuffle=None,
    CardSwap=None,
    MonstShuffle=None,
)
COMMAND_USER, DIALOG_USER, DLL_SIZE = 15616, 15512, 19822592  # where this duel.dll keeps the seat asked
LOW, HIGH = 40000, 3200000  # the two mutable parts of the work area on either side of the card data
ACT_TYPE, DIALOG_RESULT = 15568, 15516
LIST_INDEX, LIST_COUNT, LIST_MARKS = 15832, 15834, 17048
LIST_SEAT, LIST_KIND, LIST_SOURCE, LIST_FIRST = 15824, 15826, 15836, 15848
DISPLAYS = (2, 3, 4, 5)  # Deck, Grave, Exclude, View
FUSION_DISPLAY = 1  # Extra Deck inspection, only with a zero selection range
CLOSE = 19  # DialogType.Close dismisses the view, preserving its result
DLL_SHA256 = "3699498f96d0a6ccbdfe3c2c8d423936132d4c997a7ca325f6d3a759f3b7f997"
HAND, EXTRA, DECK, GRAVE, BANISHED = 13, 14, 15, 16, 17
MIXED = 1  # the text of a dialog whose words are parts: texts, cards, numbers
NOWHERE = 18  # the zone Master Duel's client commands what the time itself offers with (Seat.wait)
SCALES = 7, 11  # the Pendulum Zones, whose cards have the command of a Pendulum Summon
COUNTERS = 80  # YgoMaster's DuelCounterType
STANCES = {0: (0, 1), 1: (0, 2), 2: (1, 2), 3: (0, 1, 2)}  # SelectStandOperation.StandType, the high half of RunDialog 10's c
INS_CARD, DISABLE = 5, 7  # DialogMixTextType, DuelAffectType
CHOSEN = 264  # the text of the notice that names a player's choice
TARGET = 1 << 12
PILES = GRAVE, EXTRA  # command index k acts on slot k - 1, and index 0 is the pile itself; also for a target (the plugin of
# 0.1.13 reads and submits a target's slot as the index). Requests name slots; submit() adds the 1.
# what a request's "facts" hold (md/view.py), and the order of the requests; 9: a window has what the phase itself offers, effects triggered together
# are one list, whose rows have their texts, and the log tells of cards that change places
FACTS = 9
COUNTED = 110, 777  # "Treat this card as n materials?" (md/request.py)
UNUSED = 428  # "Do not activate effect."
DECLINED = 452  # "Do not apply effect." A public resolution choice, not an activation.
AUTO = 139  # RunList: one of copies of one card, which the client takes by itself (ListType AutoSelect)
NOTICES = {0, 1, 5, 14, 15, 16, 17, 18, 19}  # RunDialog kinds that ask nothing
RESULTS = {1: "Win", 2: "Lose", 3: "Draw"}


def display_list(kind, items=None):
    if kind != FUSION_DISPLAY:
        return kind in DISPLAYS
    if items is not None and (items["min"] or items["max"] or items["multi"]):
        raise ValueError("unexpected selectable Extra Deck display")
    return True


def blind_count(frame):
    """Only a compulsory single pick among anonymous ordinals has no
    policy decision. Optional selections and named rows are different."""
    if frame.get("window") != "RunList" or frame.get("subtype") != 138:
        return 0
    menu, rows = frame.get("selection") or {}, frame.get("choices") or ()
    if not isinstance(menu,dict) or not isinstance(rows,(list,tuple)):
        return 0
    n = len(rows)
    if (not n or menu.get("multi") is not False or menu.get("picked") != []
            or any(type(menu.get(k)) is not int for k in ("min","max","count"))
            or (menu["min"],menu["max"],menu["count"]) != (1,1,n)):
        return 0
    for i,row in enumerate(rows):
        if (not isinstance(row,dict) or row.get("api") != "blind"
                or row.get("args") != [i] or type(row["args"][0]) is not int
                or row.get("card_id") or row.get("text_id") or row.get("candidate_slot") is not None
                or row.get("candidate_pile") is not None or row.get("own_deck_candidate")):
            return 0
    return n


def blind_observation(said):
    """Keep an explicitly revealed group distinct from a deck-top reveal.
    The marker refers only to public log rows, never to the selected
    ordinal or any native handle. A blind menu alone reveals nothing.
    """
    frame = said["frame"]
    count = blind_count(frame)
    if not count:
        return said
    result = dict(said,armed=False,frame=dict(frame,choices=[],selection=None))
    facts = said.get("facts") or {}
    me = frame.get("board",{}).get("my_player")
    at,rows,link = facts.get("log_at"),facts.get("log",()),facts.get("resolving")
    if (me not in (0,1) or facts.get("ask") != ["RunList",me,138,0]
            or type(link) is not int or not 1 <= link <= 255
            or type(at) is not int or at < 0 or not 2 <= count <= min(len(rows),255)
            or [(x["player"],x["number"]) for x in facts.get("chain",()) if x["state"] == 1] != [(1-me,link)]
            or any(row[:4] != ["CardLockon",1-me,DECK | i<<8,2] or not row[4]
                   for i,row in enumerate(rows[-count:]))):
        return result
    marker = dict(name="BlindDisplay",player=1-me,link=link,count=count,log_at=at+len(rows)-count)
    return dict(result,events=[*said["events"],marker])


def declaration_menu(kind):
    """Validate the same predicate for either seat before binding a name."""
    menu = declarations()[0].get(kind)
    if kind not in NAME_SEARCHES or not menu or menu[0] != NAME_SEARCHES[kind] or not menu[1]:
        raise ValueError("invalid declaration catalogue")
    return menu


def declaration_result(kind, mid):
    """Use the original MD printing in a free-text name declaration.
    A different art of the same name must satisfy the same predicate.
    Leave the numbered menu intact for existing recorded actions.
    """
    if type(mid) is not int or mid <= 0:
        return None
    names = declaration_menu(kind)[1]
    prints = declaration_prints()
    code = prints.get(mid)
    if not code or mid not in names and not any(prints.get(item)==code for item in names):
        return None
    return name_catalogue().original_id(mid)


def closing_interval(at, rows, refs=(), *, prefix_at=None, prefix=(), prefix_refs=(),
                     back_refs=(), prefix_backs=()):
    """Only the public interval and its public arrival references go
    to the room. Hidden simulator facts stay in the local journal."""
    start = at if prefix_at is None else prefix_at
    if type(start) is not int or type(at) is not int or start < 0 or start + len(prefix) != at:
        raise ValueError("non-contiguous public ending")
    result = dict(log_at=start,log=[*prefix,*rows])
    for key,old,new in (("pile_refs",prefix_refs,refs), ("back_refs",prefix_backs,back_refs)):
        joined = []
        for begin,end,batch in ((start,at,old),(at,at+len(rows),new)):
            previous = begin-1
            for pair in batch:
                if (not isinstance(pair,(tuple,list)) or len(pair) != 2
                        or any(type(v) is not int for v in pair)
                        or not previous < pair[0] < end or pair[1] <= 0
                        or key == "back_refs" and pair[1] > pair[0]):
                    raise ValueError("invalid public reference at ending")
                joined.append(list(pair))
                previous = pair[0]
        if joined:
            result[key] = joined
    return result


def resolution_zone(rows, at, p, zone, number, mid):
    """Return the link's original zone for the observed field monster.
    A link can still name the hand or a support zone after its source
    has moved. Require the entire public summon at this boundary."""
    if not 0 <= at < len(rows) or not 0 <= zone < 7:
        return None
    event,side,source,n,name = rows[at]
    if (event,side,n,name) != ("ChainEnd",p*257,number,mid):
        return None
    if source == zone:
        return source
    if not 7 <= source <= HAND or at < 3:
        return None
    move,summon,success = rows[at-3:at]
    origin,cell = move[2:4]
    if (move[:2] != ["CardMove",3<<16] or move[4] != mid
            or origin & 63 != (p | source<<1)
            or (origin>>14 not in (0,1) if source == HAND else origin != (1<<14 | source<<1 | p))
            or cell>>14 not in (1,3) or cell & 0x3fff != (p | zone<<1)
            or summon != ["RunSpSummon",cell,0,0,mid]
            or success != ["CutinSuccess",p,0,4,mid]):
        return None
    return source


def cost_prompt(frame, facts):
    """A field source offers an alternative while our own cost is pending."""
    if (frame.get("window"),frame.get("subtype"))!=("RunDialog",3):
        return False
    asking,active = facts.get("asking") or {},facts.get("activating") or {}
    me,mid = frame["board"]["my_player"],asking.get("card")
    slot = asking.get("at")
    if (not mid or asking.get("effect")!=0 or asking.get("text")!=1
            or asking.get("mix")!=[[1,226],[INS_CARD,mid]]
            or not slot or tuple(slot)!=(me,12,0) or active.get("player")!=me
            or not active.get("effect") or not active.get("card")
            or facts.get("resolving") or facts.get("locked")
            or len(frame["choices"])!=2 or any(r["api"]!="dialog" for r in frame["choices"])
            or sorted(r["args"] for r in frame["choices"])!=[[0],[1]]):
        return False
    own = [c for c in frame["board"]["cards"] if c["player"]==me and c["face_up"]]
    return ([(c["index"],c["card_id"]) for c in own if c["locate"]==12]==[(0,mid)]
            and any(7<=c["locate"]<12 for c in own))


def cost_slots(e, me, frame, facts):
    """Observe the normal payment branch in isolation. Only transmit
    addresses of this seat's own visible candidates, never a card UID."""
    if (not cost_prompt(frame,facts) or frame["board"]["my_player"]!=me
            or not e.waiting or e.waiting[:3]!=("RunDialog",3,1) or e.waiting[-1]!=me
            or e.dialog()["mix"]!=facts["asking"]["mix"]
            or e("DuelGetCardUniqueID",me,12,0)!=e.waiting[3]&65535
            or e.card(e.waiting[3]&65535)!=facts["asking"]["card"]):
        return None
    with aside(e):
        seen = []
        try:
            ask = after(e,[("DuelDlgSetResult",0)],seen)
        except ValueError:
            # This optional preview cannot invalidate the live prompt.
            return None
        if (ask!=("WaitInput",8,32,0) or e.waiting!=(*ask,me)
                or [r for r in seen if r[0]!="CardUpdate"]!=[("RunDialog",0,347,1),ask]):
            return None
        offered = {(p,z,i) for p,z,i in e.slots() if e("DuelComGetCommandMask",p,z,i)&TARGET}
        visible = {(me,c["locate"],c["index"]):c["card_id"] for c in frame["board"]["cards"]
                   if c["player"]==me and (c["locate"]==HAND or 7<=c["locate"]<12 and c["face_up"])}
        # Never use an incomplete menu. Only look up identities after
        # every target has been matched to a visible own address.
        if not offered or not offered<=visible.keys():
            return None
        for slot in offered:
            if not visible[slot] or e.card(e("DuelGetCardUniqueID",*slot))!=visible[slot]:
                return None
        return sorted([z,i] for _,z,i in offered)


def service_frame(said):
    """Timing evidence for the follower stays in its private journal.
    Keep the source request intact for answer acknowledgement and replay."""
    facts = said.get("facts")
    local = ("level_changes", "race_changes", "coin_marks", "grave_marks", "deck_resets")
    if facts and any(k in facts for k in local):
        return dict(said,facts={k:v for k,v in facts.items() if k not in local})
    return said


def battle_step(e):
    """The public Battle Phase step and, only during damage, its subphase.
    The last damage value can remain set outside the Damage Step."""
    step = e("DuelGetCurrentStep") if e("DuelGetCurrentPhase") == 3 else 0
    subphase = e("DuelGetCurrentDmgStep") if step == 3 else 0
    if step and (step != 3 or subphase):
        return step, subphase


def effect_keys(rows):
    """Public player, source and kind, preserving repeated attachments.
    The fourth word is local to one instance of the engine."""
    return sorted(r[:3] for r in rows)


def player_effects(e):
    """The public effects on the two players, in one snapshot."""
    count = max(0, min(256, e("DuelGetAttachedEffectList", None)))
    if not count:
        return []
    data = e.ints("DuelGetAttachedEffectList", 4 * count, C.c_ushort, ...)
    return [data[i:i + 4] for i in range(0, 4 * count, 4)]


class BasicVal(C.Structure):
    _fields_ = (
        [(n, C.c_short) for n in ("card", "effect")]
        + [(n, C.c_int) for n in ("atk", "def_", "org_atk", "org_def")]
        + [(n, C.c_short) for n in ("type", "attr", "element", "level")]
        + [(n, C.c_ubyte) for n in ("rank", "void_magic", "void_trap", "void_monst")]
    )


class Engine:
    def __init__(self, root, deck1, deck2, seed, first, *, no_shuffle=False):
        if type(no_shuffle) is not bool:
            raise ValueError("expected a boolean for the initial shuffle")
        path = root / "masterduel_Data/Plugins/x86_64/duel.dll"
        if path.stat().st_size != DLL_SIZE or hashlib.sha256(path.read_bytes()).hexdigest() != DLL_SHA256:
            raise ValueError("unsupported duel.dll build; the engine layout must be verified first")
        self.d, self.keep, data = C.CDLL(str(path)), [], root / "sim/Data/CardData"
        for name, call, sized in (
            ("#/CARD_IntID", "InternalID", 0),
            ("#/CARD_Prop", "CardProperty", 1),
            ("MD/CARD_Same", "CardSame", 1),
            ("#/CARD_Genre", "CardGenre", 0),
            ("#/CARD_Named", "CardNamed", 0),
            ("MD/CARD_Link", "CardLink", 1),
        ):
            raw = (data / (name + ".bytes")).read_bytes()
            self.keep.append(C.create_string_buffer(raw, len(raw)))
            getattr(self.d, "DLL_Set" + call)(self.keep[-1], *[len(raw)][:sized])
        self.d.DLL_SetWorkMemory.argtypes = [C.c_void_p]
        size = self.d.DLL_SetWorkMemory(None)
        self.work = C.create_string_buffer(size)
        self.d.DLL_SetWorkMemory(self.work)
        self.events, self.busy, self.waiting, self.buffer = [], {}, None, C.create_string_buffer(4096)
        run = C.CFUNCTYPE(C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)(self.on_event)
        busy = C.CFUNCTYPE(C.c_int, C.c_int)(self.on_busy)
        self.keep += [run, busy]
        self.d.DLL_SetEffectDelegate(run, busy)
        self.d.DLL_DuelSysClearWork()
        self.d.DLL_DuelSetMyPlayerNum(0)
        self.d.DLL_DuelSetRandomSeed(C.c_uint(seed))
        ints = lambda xs: (C.c_int * max(1, len(xs)))(*xs)
        # Cards have the unique ids 2, 4 ... of deck 1 and 3, 5 ... of deck 2; the ones after these are Tokens'.
        self.dealt = [sum(len(deck[k]["ids"]) for k in "mes") for deck in (deck1, deck2)]
        for seat, deck in enumerate((deck1, deck2)):
            self.d.DLL_DuelSysSetDeck2(seat, *[x for k in "mes" for x in (ints(deck[k]["ids"]), len(deck[k]["ids"]))])
        for seat in (0, 1):
            self.d.DLL_DuelSetPlayerType(seat, 0)
            self.d.DLL_DuelSetCpuParam(seat, C.c_uint(100))
        self.d.DLL_DuelSetFirstPlayer(0 if first else 1)
        self.d.DLL_DuelSetDuelLimitedType(0)
        self.d.DLL_DuelSysInitCustom(0, 0, 8000, 8000, 5, 5, int(no_shuffle))

    def on_event(self, kind, a, b, c):
        at = lambda offset: C.c_int.from_buffer(self.work, offset).value
        self.events.append((kind, a, b, c, at(COMMAND_USER), at(DIALOG_USER)))
        if kind in ASKING:
            view = ASKING[kind]
            user = a if view == "RunList" else at(DIALOG_USER if view == "RunDialog" else COMMAND_USER)
            self.waiting = view, a, b, c, user
        return 0

    def on_busy(self, kind):
        self.busy[kind] = self.busy.get(kind, 0) + 1
        return int(self.waiting is not None and ASKING.get(kind) == self.waiting[0])

    def step(self):
        """Only the callback opens an input. The engine can prepare
        ACT_TYPE before the view becomes active."""
        if self.waiting is not None:
            raise ValueError(f"input still pending: {self.waiting}")
        return self("DuelSysAct")

    def respond(self, prompt, calls):
        """Submit a single callback's answer and consume its native receipt.

        The dialog and list functions need not return a success code.
        Read the result fields before releasing the active view.
        """
        if prompt is not self.waiting:
            raise ValueError(f"answer for {prompt} while waiting for {self.waiting}")
        if prompt is None:
            if calls:
                raise ValueError("command without an input callback")
            return
        view, a, b, _, user = prompt

        def read(at):
            return C.c_uint32.from_buffer(self.work, at).value

        def short(at):
            return C.c_uint16.from_buffer(self.work, at).value

        if view == "WaitInput":
            if read(ACT_TYPE) != a or read(COMMAND_USER) != user:
                raise ValueError("the current command belongs to another window")
            if len(calls) != 1 or calls[0][0] not in ("DuelComDoCommand", "DuelComMovePhase", "DuelComCancelCommand2"):
                raise ValueError("expected one command")
        elif view == "RunDialog" and a == CLOSE:
            if calls:
                raise ValueError("closing a dialog cannot submit another result")
        elif view == "RunDialog":
            if read(DIALOG_USER) != user or len(calls) != 1 or calls[0][0] != "DuelDlgSetResult":
                raise ValueError("expected the current dialog's answer")
        elif view == "RunList" and display_list(b, self.list() if b == FUSION_DISPLAY else None):
            if calls:
                raise ValueError("a display list has no selection")
        elif view == "RunList":
            if not calls or calls[-1][0] != ("DuelDlgSetResult" if b >= 140 else "DuelListSetIndex"):
                raise ValueError("expected the current list's answer")
            if any(call[0] not in ("DuelDlgSetResult", "DuelListSetCardExData") for call in calls[:-1]):
                raise ValueError("unexpected operation in a list answer")
            for name, *args in calls:
                if name == "DuelListSetCardExData" and not 0 <= args[0] < short(LIST_COUNT):
                    raise ValueError("list row outside the pending offer")
        else:
            raise ValueError(f"unsupported input {view}")
        for name, *args in calls:
            self(name, *args)
            if name == "DuelDlgSetResult":
                if read(DIALOG_RESULT) != args[0] & 0xFFFFFFFF:
                    raise ValueError("dialog answer was not stored")
            elif name == "DuelListSetCardExData":
                if read(LIST_MARKS + 4 * args[0]) >> 6 & 0xFF != args[1]:
                    raise ValueError("list order was not stored")
            elif name == "DuelListSetIndex":
                count = short(LIST_COUNT)
                full = args[0] == count and self("DuelListIsMultiMode")
                if short(LIST_INDEX) != (0 if full else args[0]):
                    raise ValueError("list index was not stored")
            elif read(ACT_TYPE):
                raise ValueError("the engine did not consume the command")
        self.waiting = None

    def __call__(self, name, *args):
        return getattr(self.d, "DLL_" + name)(*args)

    def basic(self, p, z, i):
        v = BasicVal()
        self.d.DLL_DuelGetCardBasicVal(p, z, i, C.byref(v))
        return [getattr(v, n) for n, _ in BasicVal._fields_]

    # What the windows offer -----------------------------------------------------------------------------------------
    def slots(self):
        for p in (0, 1):
            for z in range(18):
                n = self("DuelGetCardNum", p, z)
                for i in range(1 if z == DECK else n + 1 if z in (EXTRA, GRAVE) else max(1, n)):
                    yield p, z, i

    def commands(self):
        out = []
        for p, z, i in self.slots():
            mask = self("DuelComGetCommandMask", p, z, i) & 0xFFFFFFFF
            if mask:
                out.append((p, z, i, mask))
        return out

    def list(self):
        n = self("DuelListGetItemMax")
        return dict(
            multi=self("DuelListIsMultiMode"),
            min=self("DuelListGetSelectMin"),
            max=self("DuelListGetSelectMax"),
            items=[[self("DuelListGetItem" + k, i) for k in ("ID", "UniqueID", "From", "Msg", "Attribute", "TargetUniqueID")] for i in range(n)],
        )

    def dialog(self, text=MIXED):
        """The open dialog. Only one that is made of parts (its text is MIXED) has words there: one with a text of its own leaves
        those of an earlier dialog as they were, the other player's maybe."""
        return dict(
            mix=[[self("DuelDlgGetMixType", i), self("DuelDlgGetMixData", i)] for i in range(self("DuelDlgGetMixNum"))] if text == MIXED else [],
            items=[[self("DuelDlgGetSelectItemStr", i), self("DuelDlgGetSelectItemEnable", i)] for i in range(self("DuelDlgGetSelectItemNum"))],
            skip=self("DuelDlgCanYesNoSkip"),
            zones=self("DuelDlgGetPosMaskOfThisSummon"),
            summoned=self("DlgProcGetSummoningMonsterUniqueID"),
        )

    def card(self, uid):
        return self("DuelGetCardIDByUniqueID2", uid) & 0xFFFF if uid > 0 else 0

    def ints(self, name, size, kind, *args):  # what a call writes into a buffer it is given last but for later arguments
        C.memset(self.buffer, 0, 4096)
        n = self(name, *[self.buffer if x is ... else x for x in args])
        return list(C.cast(self.buffer, C.POINTER(kind))[: n if size is None else size])

    def negated(self, p, z, me):
        """Whether the effects of the card there are negated: of the icons it has by zone, both players' 13, its own place's.
        (DuelIsThisEffectiveMonster says only that it is a monster with an effect.)"""
        return self.ints("DuelGetFldAffectIcon", 26, C.c_short, p, z, ..., me)[HAND * p + z] == DISABLE


def activation_uid(seat, view, kind, row):
    """Resolve 'activate from pile' and its list as one command.
    The pile header has no instance. Only the submitted row in the
    immediately following list can identify the activating copy."""
    pending = getattr(seat,"pile_activation",None)
    seat.pile_activation = None
    seat.from_pile = False
    args = row["args"]
    if row["api"] == "command" and args[3] == 3:
        p,z,i = args[:3]
        if z in PILES and not i:
            if view == "WaitInput" and kind in (2,3) and p == seat.me:
                seat.pile_activation = p,z,seat.seq,seat.told
            return 0
        return seat.subject(args)
    if not pending or view != "RunList" or kind != 39 or row["api"] != "list":
        return 0
    uid = pile_activation_uid(seat,pending,row)
    if uid:
        seat.from_pile = tuple(row["candidate_slot"]),seat.seq,seat.told,row["card_id"]
    return uid


def pile_activation_uid(seat,pending,row,menu=None):
    """Check a pile row before dispatch, without consuming the header."""
    if not pending or row.get("api") != "list":
        return 0
    args = row["args"]
    p,z,seq,at = pending
    slot = row.get("candidate_slot")
    if (seat.me != p or seat.seq != seq+1 or seat.told != at or not slot or len(slot) != 3
            or tuple(slot[:2]) != (p,z) or type(slot[2]) is not int or slot[2] < 0
            or len(args) != 1 or type(args[0]) is not int or not row.get("card_id")):
        return 0
    if menu is None:
        menu = seat.e.list()
    if (menu["multi"] or menu["min"] != 1 or menu["max"] != 1
            or not 0 <= args[0] < len(menu["items"])):
        return 0
    mid,uid,origin,words,*_ = menu["items"][args[0]]
    if (not uid or origin != z or words != row["text_id"] or not matches_listing(row["card_id"],mid)
            or observed_uid(seat.e,*slot) != uid or seat.e.card(uid) != row["card_id"]):
        return 0
    return uid


def observed_uid(e,p,z,i):
    """A slot beyond a pile's current size can retain an old handle."""
    if z in (GRAVE,BANISHED,EXTRA) and not 0 <= i < e("DuelGetCardNum",p,z):
        return 0
    return e("DuelGetCardUniqueID",p,z,i)


def shown_hand_card(e, player, uid):
    """One explicit hand display. A raw handle alone never identifies
    a visible card. Read its name only after locating its open face."""
    if player not in (0,1) or uid <= 0:
        return None
    indices = [i for i in range(e("DuelGetCardNum",player,HAND))
               if e("DuelGetHandCardOpen",player,i) & 255
               and e("DuelGetCardFace",player,HAND,i) & 255
               and e("DuelGetCardUniqueID",player,HAND,i) == uid]
    if len(indices) == 1 and (card := e.card(uid)) > 0:
        return ["CardLockon",player,indices[0]<<8 | HAND,2,card]


class Public:
    """What both players are told as the duel runs: the chain with its targets, activations, the text of the last message."""

    def __init__(self, e):
        self.e, self.chain, self.locked, self.happened, self.turn = e, [], [], [], None
        self.said = self.notice = self.resolving = self.activating = self.showing = None
        self.single_hand = self.hand_notice = None
        self.placed = None  # the place where the row of the log before this one put a card or turned it up
        self.told = []  # the rows of the log that an event tells both seats
        self.equips = {}  # the card an equip is on, by unique id, while both stay on the field
        self.shown = {z: ({}, {}) for z in (DECK, EXTRA)}  # by pile and player, the cards shown there until it changes: uid -> n

    def tell(self, view, a, b, c, *, room_confirmation=False):
        """The rows both seats' logs get: each card a player shows (CardLockon, 2), with its place; a choice made as an
        effect is activated or resolves (RunDialog: the player, the kind of thing chosen, it); a link that takes effect
        (ChainStep), and each open link whose card has its effects negated (CardDisable)."""
        showing, self.told = self.showing, []
        self.showing = (a & 1, b & 255, b >> 8) if view == "CardLockon" and c == 2 else None
        opened, self.single_hand = self.single_hand, None
        notice, self.hand_notice = self.hand_notice, None
        if opened and self.showing == opened[:3]:
            self.hand_notice = opened
        shown = lambda p, z, i, uid: self.told.append(["CardLockon", p, i << 8 | z, 2, self.e.card(uid)])
        if view == "RunDialog" and a == 2 and showing:  # the notice names the card: in a deck its place is not its index
            uid, (p, z, at) = c & 0xFFFF, showing
            n = self.e("DuelGetCardNum", p, z) if z >= HAND else 0
            if z in self.shown:  # each card is put on top as it is shown: its number among those shown stands for its place
                at, n = self.shown[z][p].setdefault(uid, len(self.shown[z][p])), 0
            index = next((i for i in range(n) if self.e("DuelGetCardUniqueID", p, z, i) == uid), None)
            # Some single-card displays also get a confirmation panel.
            # Fold only its immediately adjacent lock + notice, and
            # only for the same instance, place and public printing.
            confirmation = (b == 590 and c >> 16 == p) or (room_confirmation and b == 0 and c == uid)
            if notice and confirmation and notice == (p,z,index,uid,self.e.card(uid)):
                return
            shown(p,z,index if index is not None else at,uid)
        elif view == "HandOpen" and b == 3:
            if row := shown_hand_card(self.e,a,c):
                self.single_hand = a,HAND,row[2]>>8,c,row[4]
                self.told.append(row)
        elif view == "HandOpen" and b > 0 and not c:  # a whole hand
            for i in range(self.e("DuelGetCardNum", a & 1, HAND)):
                shown(a & 1, HAND, i, self.e("DuelGetCardUniqueID", a & 1, HAND, i))
        elif view == "RunDialog" and a == 1:
            mix = self.e.dialog(b)["mix"]  # a text (a card's line: its number << 16 | the card's), a card, Type, Attribute, number
            self.told += [[view, c, kind, *((0, x) if kind == INS_CARD else (x, 0))] for kind, x in mix if [1, CHOSEN] in mix and 4 <= kind <= 8]
        elif view == "CardMove":
            for v in (b, c):
                if v >> 1 & 31 in self.shown:
                    self.shown[v >> 1 & 31][v & 1].clear()
        elif view == "DeckShuffle":
            self.shown[DECK][a & 1].clear()
        elif view == "ChainStep":
            self.told.append([view, a, b, 0, c])
        elif view == "CardDisable":
            self.told += [[view, 0, 0, x["number"], x["card"]] for x in self.chain if x["uid"] == c and x["state"] != 2]

    def event(self, view, a, b, c, *, room_confirmation=False):
        self.tell(view, a, b, c, room_confirmation=room_confirmation)
        placed = self.placed
        if view in LOGGED:
            self.placed = c if view == "CardMove" else a if view == "CardFlipTurn" and b == 1 else None
        if view == "CardHappen":
            turn = self.e("DuelGetTurnNum")
            self.happened.append(dict(turn=turn, player=a & 1, zone=a >> 1 & 31, card=b, effect=c >> 16, uid=c & 0xFFFF))
            self.locked, self.said, self.notice = [], None, None
            # Until its link is set. Without an effect's number it is a spell or trap card's own activation only right after
            # the card came to its place or was turned up there; else a lasting effect applies, which activates nothing.
            if c >> 16 or 7 <= a >> 1 & 31 < HAND and placed == a:
                self.activating = dict(player=a & 1, zone=a >> 1 & 31, card=b, effect=c >> 16, uid=c & 0xFFFF)
        elif view == "CardEquip":
            equip, host = (self.e("DuelGetCardUniqueID", x & 255, x >> 8, 0) for x in (a, b))
            self.equips[equip] = host
        elif view == "CardMove":
            half = lambda v: (v >> 1 & 31) // 7 if v >> 1 & 31 < HAND else None  # of the field: monsters, spells and traps
            if half(b) is None or half(b) != half(c):
                self.equips = {k: v for k, v in self.equips.items() if a & 0xFFFF not in (k, v)}
        elif view == "WaitInput" and 1 <= a <= 6:
            self.activating = None
        elif view == "CardLockon" and c == 0:
            slot = a & 1, b & 255, b >> 8
            self.locked.append(dict(slot=slot, uid=observed_uid(self.e,*slot)))
        elif view == "ChainSet":
            uid, self.activating = c >> 16, None
            last = next((h for h in reversed(self.happened) if h["uid"] == uid), None)
            self.chain.append(
                dict(
                    player=a & 1,
                    zone=b,
                    uid=uid,
                    number=c & 0xFFFF,
                    card=self.e.card(uid),
                    effect=last["effect"] if last else 0,
                    targets=self.locked,
                    state=0,
                )
            )
            self.locked = []
        elif view in ("ChainRun", "ChainEnd"):  # a resolved link stays until the first one has resolved
            number, done = c & 0xFFFF, view == "ChainEnd"
            self.resolving = None if done else number
            for x in self.chain:
                if x["number"] == number:
                    x["state"] = 2 if done else 1
            if done and number == 1:
                self.chain = []
        elif view == "RunDialog" and a in (0, 1):
            self.said, self.notice = dict(text=b, mix=self.e.dialog(b)["mix"]), None
        elif view == "RunDialog" and a in (16, 17):
            self.said, self.notice = None, [a, b, c]
        elif view in ("TurnChange", "PhaseChange"):
            self.chain, self.locked, self.resolving, self.activating = [], [], None, None


class Seat:
    """What the local seat can observe and report for one player."""

    def __init__(self, e, public, me, duel):
        self.e, self.public, self.me, self.duel, self.seq, self.visible = e, public, me, duel, 0, {}
        self.events, self.picks, self.prompt, self.last, self.shown, self.log, self.told = [], [], None, None, set(), [], 0
        self.throws = []
        self.battle_steps = []
        self.copies = None
        self.material_places, self.hidden_materials = {}, set()
        self.set_host_slots = {}
        self.pile_serial, self.pile_entry = 0, {}
        self.pile_prints = {}
        self.pile_refs = []
        self.grave_marks, self.last_top = [], None
        self.reset_run, self.deck_resets = None, []
        self.deck_group = None
        self.inspections = []
        self.field_snapshot, self.resolved_field = None, None
        self.summoning = None
        self.level_changes, self.race_changes, self.face_types = [], [], {}
        self.coin_source,self.awaiting_coin,self.coin_marks = None,None,[]
        self.coin_prefix,self.coin_throw = [],None
        # The converter counts movements only. The shadow also assigns a
        # fresh number when a banished card becomes visible without moving.
        self.stay_count, self.stays = 0, {}
        # A back has only a public entrance row (one-based) and an owner.
        # Keep the local object handle on this side of the connection.
        self.backs, self.back_refs = {}, []
        self.met = set()  # the unique ids of cards this seat has seen or a list has named to it since its last free choice
        self.commanded = 0  # the unique id of the card it has just commanded to activate
        self.pile_activation, self.from_pile = None, False
        self.scales = False  # it has just commanded a Pendulum Summon
        self.zones = 0  # the zones offered for a monster whose position Master Duel has just asked for, while they are asked for
        self.placed = None  # the card a zone was chosen for before Master Duel asked for it, and the row chosen

    def named(self, uid):
        """The number of a card the seat places, only where it can tell: it sees the card, saw it or had it named in this
        choice, or it is a Token, which the effect that makes it names."""
        return self.e.card(uid) if uid in self.met or uid >> 1 > self.e.dealt[uid & 1] else 0

    def subject(self, args):
        """The unique id of the card a command acts with, 0 for one that need not be there any more."""
        p, z, i = args[:3]
        return self.e.list()["items"][i][1] if z == NOWHERE else self.e("DuelGetCardUniqueID", p, z, i - (z in PILES))

    def sees(self, uid):
        """Whether this seat sees which card the monster is that has just been put on the field: not the other one's that lies face-down."""
        e = self.e
        at = next(((p, z) for p in (0, 1) for z in range(7) if e("DuelGetCardNum", p, z) and e("DuelGetCardUniqueID", p, z, 0) == uid), None)
        return at is not None and (at[0] == self.me or e("DuelGetCardFace", *at, 0) & 255 > 0)

    def note(self, view, a, b, c):
        """A row of the log: the view, its arguments and the card, 0 for one this seat has not been shown."""
        args, uid, me = [a, b, c], 0, self.me
        at = lambda v: (v & 1, v >> 1 & 31, v >> 6 & 255, v >> 14 & 1)  # player, zone, index, face up
        own = lambda v: at(v)[0] == me and at(v)[1] != DECK  # its own face-down banished cards too (user, 12-21)
        seen = lambda v: at(v)[1] == GRAVE or at(v)[1] not in (HAND, DECK, EXTRA) and at(v)[3] == 1
        if LOGGED[view]:
            k, half = LOGGED[view]
            uid = args[k] & 0xFFFF if half == "lo" else args[k] >> 16 if half == "hi" else args[k]
            args[k] = args[k] & ~0xFFFF if half == "lo" else args[k] & 0xFFFF if half == "hi" else 0
        if view == "CardMove":
            self.pile_entry.pop(uid, None)
            self.pile_prints.pop(uid, None)
            if at(c)[1] in (GRAVE, BANISHED) and seen(c):
                self.pile_serial += 1
                if uid:
                    self.pile_entry[uid] = self.pile_serial
            known = own(b) or own(c) or seen(b) or seen(c)
            args[1:] = [
                v & ~(255 << 6) if at(v)[1] == DECK or at(v)[1] == EXTRA and at(v)[0] != me and not at(v)[3] else v for v in (b, c)
            ]  # not where in a pile it cannot look into
            if at(c)[1] <= BANISHED and not (own(c) or seen(c)):
                self.met.discard(uid)
            known = known or any(at(v)[1] == EXTRA and at(v)[3] for v in (b, c))  # face-up there, or turned up to be shown
        elif view == "CardFlipTurn":
            known, uid = own(a) or seen(a), observed_uid(self.e,*at(a)[:3])
            if not seen(a):
                # The flip ends just this public stay. Name no hidden
                # card and never transfer the number to a later reveal.
                self.pile_entry.pop(uid, None)
                self.pile_prints.pop(uid, None)
            if not known:
                self.met.discard(uid)
        elif view in ("RunSummon", "RunSpSummon"):
            known = own(a) or seen(a)
        else:
            known = (
                view in ("CardHappen", "CardEquip", "ChainSet", "ChainRun", "ChainEnd")
                or uid in self.visible
                or view == "CutinSuccess"
                and self.sees(uid)
            )
        self.log.append([view, *args, self.e.card(uid) if known and uid else 0])
        # Keep instance evidence private. A namesake appearing in any
        # part of the summon invalidates the moved-source observation.
        previous,self.summoning = self.summoning,None
        offset = self.told+len(self.log)-1
        if view == "CardMove" and uid and args[0] == 3<<16:
            self.summoning = uid,offset,"RunSpSummon"
        elif view in ("RunSpSummon","CutinSuccess") and previous == (uid,offset-1,view):
            self.summoning = uid,offset,"CutinSuccess" if view == "RunSpSummon" else "ChainEnd"
        if view == "CardHappen":
            coin.begin(self,uid)
        if view == "ChainEnd":
            coin.ended(self,uid)
        if view not in ("HandShuffle","DeckShuffle"):
            self.resolved_field = None
        if (view == "ChainEnd" and uid and self.field_snapshot == self.told+len(self.log)-1
                and (prior := self.visible.get(uid))):
            _,owner,source,number,mid = self.log[-1]
            z = prior.get("locate")
            if (owner == (1-me)*257 and type(z) is int and number > 0 and mid
                    and (source == z or previous == (uid,offset-1,"ChainEnd"))
                    and self.same_face(prior,1-me,z,mid)
                    and resolution_zone(self.log,len(self.log)-1,1-me,z,number,mid) is not None):
                self.resolved_field = (self.field_snapshot,uid,1-me,z,number,mid,
                                       self.level_of(prior),self.face_types.get(uid))
        if view == "CardMove" and uid in self.pile_entry and self.log[-1][4]:
            self.pile_prints[uid] = (*at(c)[:2], self.log[-1][4])
        if view == "CardMove" or view == "CardFlipTurn" and at(a)[1] == BANISHED and c != 4:
            source, dest = (b, c) if view == "CardMove" else (a, a)
            old = self.stays.pop(uid, None)
            event = self.told + len(self.log)-1
            back = self.backs.pop(uid, None)
            if back and at(source)[:2] == (back[1], BANISHED):
                if view == "CardMove" and not seen(b) or view == "CardFlipTurn" and seen(a):
                    self.back_refs.append([event, back[0]])
            if uid and at(dest)[1] == BANISHED and not seen(dest):
                self.backs[uid] = (event+1, dest & 1)
            if (old and old[1:3] == at(source)[:2]
                    and (view == "CardFlipTurn" and not seen(a)
                         or view == "CardMove" and (seen(b) or at(b)[1] == EXTRA and at(b)[3])
                         and old[3] == self.log[-1][4])):
                self.pile_refs.append([event, old[0]])
            if at(dest)[1] in (GRAVE, BANISHED) and seen(dest):
                self.stay_count += 1
                if uid and self.log[-1][4]:
                    self.stays[uid] = (self.stay_count, *at(dest)[:2], self.log[-1][4])
            elif uid and at(dest)[1] == EXTRA and at(dest)[3] and self.log[-1][4]:
                # A face-up Extra Deck entrance is a public movement.
                # Its one-based row is local to this zone and does not
                # change graveyard or banished movement counters.
                self.stays[uid] = (event+1, dest & 1, EXTRA, self.log[-1][4])

    def event(self, view, a, b, c, asked):
        # GraveTop names the already-public instance promoted before a
        # highlight. The highlight alone only contains the resulting slot.
        previous, self.last_top = self.last_top, None
        if view == "GraveTop" and b == GRAVE and a in (0,1):
            self.last_top = (a,c)
        if self.awaiting_coin:
            coin.observe(self)
        for row in self.public.told:
            if row[0] == "CardLockon" and row[3] == 2:
                self.observe_deck_reveal(row)
                # A reveal ordinal is not a position in the Extra Deck.
                # Only a card already observed entering it face-up can
                # be tied to a public arrival. Keep the handle local.
                if view == "RunDialog" and a == 2 and row[2] & 255 == EXTRA and row[4]:
                    uid, owner = c & 0xffff, row[1]
                    stay = self.stays.get(uid)
                    if (uid and owner in (0,1) and stay and stay[1:] == (owner,EXTRA,row[4])
                            and self.public.shown[EXTRA][owner].get(uid) == row[2] >> 8):
                        self.pile_refs.append([self.told+len(self.log),stay[0]])
            self.log.append(list(row))
        # A public stay ends here. The log strips game IDs, but the
        # sequential number of a visible arrival is already public.
        departure = origin = None
        if view == "CardMove" and (b >> 1 & 31 == GRAVE or b >> 1 & 31 == BANISHED and b >> 14 & 1):
            departure = self.pile_entry.get(a & 0xffff)
            origin = self.pile_prints.get(a & 0xffff)
        if view in ("RunCoin", "RunDice"):
            # The animation is public. Only its dispatched result belongs
            # to this seat. No seed, internal UID or future roll is shared.
            self.throws.append([self.told + len(self.log), view, c])
        if view in LOGGED and not (view == "CardLockon" and c == 2):  # Public.tell's, with the card
            self.note(view, a, b, c)
        if view == "DeckReset" and (a,b,c) == (1-self.me,DECK,0) and self.public.resolving:
            key = self.told + len(self.log), a, self.public.resolving
            run = self.reset_run
            self.reset_run = (key, run[1]+1 if run and run[0] == key else 1)
        elif view == "ChainEnd" and self.reset_run:
            from ..deck_display import remainder
            (at, owner, link), count = self.reset_run
            self.reset_run = None
            if at == self.told + len(self.log)-1 and (group := remainder(self.log, len(self.log)-1, owner)):
                current, shown, moved = group
                if link == current and count == len(shown)-len(moved):
                    self.deck_resets.append([at,owner,link,count])
        elif view not in ("CardUpdate","CpuThinking","WaitFrame"):
            self.reset_run = None
        # Observe a stay only while it remains public. A lock advertises
        # the current slot, never the old position before promotion. Keep
        # the ordinal of its visible arrival, never the client object ID.
        if (view == "CardLockon" and c == 1 and a in (0,1) and b & 255 == GRAVE
                and previous and previous[0] == a):
            uid = previous[1]
            i = b >> 8
            stay = self.stays.get(uid)
            if (uid > 0 and uid & 1 == a and stay and stay[1:3] == (a,GRAVE) and stay[3]
                    and i >= 0 and i == self.e("DuelGetCardNum", a, GRAVE)-1
                    and self.e("DuelGetCardUniqueID", a, GRAVE, i) == uid
                    and self.e.card(uid) == stay[3]):
                self.grave_marks.append([self.told+len(self.log)-1,stay[0]])
        if view == "CardLockon" and not c:
            slot = a & 1, b & 255, b >> 8
            targets = getattr(self.public, "locked", ())
            if targets and targets[-1]["slot"] == slot and slot[1] in (GRAVE, BANISHED, EXTRA):
                uid = targets[-1]["uid"]
                stay = self.stays.get(uid)
                if (stay and stay[1:3] == slot[:2]
                        and (slot[1] == GRAVE or self.e("DuelGetCardFace", *slot) & 255)):
                    self.pile_refs.append([self.told + len(self.log)-1, stay[0]])
                elif (slot[1] == BANISHED and (back := self.backs.get(uid)) and back[1] == slot[0]
                      and not self.e("DuelGetCardFace", *slot) & 255):
                    self.back_refs.append([self.told + len(self.log)-1, back[0]])
        elif view == "CardHappen":
            uid, z = c & 0xffff, a >> 1 & 31
            stay = self.stays.get(uid)
            if (stay and (z == GRAVE or z in (BANISHED, EXTRA) and a >> 14 & 1)
                    and stay[1:] == (a & 1, z, self.log[-1][4])):
                self.pile_refs.append([self.told + len(self.log)-1, stay[0]])
        if view == "CardHappen":
            # Several response windows can have exactly the same public
            # log offset. Bind the activation to the displayed subphase.
            if timing := battle_step(self.e):
                self.battle_steps.append([self.told + len(self.log) - 1, *timing])
            self.commanded = 0
            self.pile_activation, self.from_pile = None, False
        if view == "RunList" and b == AUTO and asked == self.me:
            # Master Duel's client takes the card by itself (EffectTaskRunList.RunList: ListSendIndex) and asks nobody:
            # the seat is told that a choice of the effect's was made, as the plugin tells it.
            self.log.append([view, a, b, 0, 0])
        if view == "RunList" and a == asked and b in (FUSION_DISPLAY, 5):
            self.displayed_list(a, b)
        if view == "RunList" and a == asked == 1-self.me and b == 138 and not c:
            self.offered_group()
        if view in ASKING.values() and asked != self.me:
            return
        if view == "RunDialog" and a == 0 and b == 1:
            self.missed_effect()
        if view in ASKING.values():
            self.prompt, self.picks = (view, a, b, c), []
        if view in TOLD:
            known = view == "CardHappen" and b > 0 and b in self.shown
            message = dict(name=view, card_id=b) if known else dict(name=view)
            if departure and origin == (b & 1, b >> 1 & 31, self.log[-1][4]):
                message.update(log_at=self.told+len(self.log)-1, entry=departure)
            self.events.append(message)

    def observe_deck_reveal(self,row):
        """Confirmation callbacks can drain the log between consecutive
        displays. Retain only their contiguous public interval."""
        _,owner,slot,_,mid = row
        previous,self.deck_group = self.deck_group,None
        link = self.public.resolving
        if not link or owner != self.me or slot & 255 != DECK or not mid:
            return
        at, index = self.told+len(self.log),slot >> 8
        if index == 0:
            self.deck_group = at,link,1
        elif previous == (at-index,link,index) and index < 255:
            self.deck_group = at-index,link,index+1

    def offered_group(self):
        """The owner also sees the public display. Never inspect the
        opponent's list. Only the preceding reveals identify the group."""
        link = self.public.resolving
        if not link or [x["player"] for x in self.public.chain if x["number"] == link
                        and x["state"] == 1] != [self.me]:
            return
        if self.deck_group:
            start, seen, n = self.deck_group
            if link == seen and n >= 2 and start+n == self.told+len(self.log):
                self.events.append(dict(name="BlindDisplay",player=self.me,link=link,count=n,log_at=start))
            self.deck_group = None

    def displayed_list(self, owner, kind):
        """Capture the explicit list at display time. Use only names
        printed in that list, never query the hidden pile for names."""
        link = self.public.resolving
        if owner not in (0, 1) or not link:
            return
        active = [x for x in self.public.chain if x["number"] == link and x["state"] == 1]
        zone = EXTRA if kind == FUSION_DISPLAY else DECK
        viewer = 1-owner if zone == EXTRA else owner
        if (len(active) != 1 or active[0]["player"] != viewer or not active[0]["card"]
                or zone == DECK and owner != self.me):
            return
        data = self.e.list()
        items = data["items"]
        if (data["min"] or data["max"] or data["multi"] or not items or len(items) > 255
                or len(items) != self.e("DuelGetCardNum", owner, zone)
                or len({x[1] for x in items}) != len(items)):
            return
        flags = 0x8010 if zone == EXTRA else 4
        if any(x[0] <= 0 or x[1] <= 0 or x[1] & 1 != owner or x[2] != zone or x[4] & 0x803f != flags
               for x in items):
            return
        # A display gives the multiset. Its order is no evidence of a
        # future draw. Only our client sees an inspection of our main deck.
        names, at = sorted(x[0] for x in items), self.told + len(self.log)
        self.events.append(dict(name="CardsShown", player=owner, zone=zone, link=link, cards=names, log_at=at))
        if zone == EXTRA and viewer == self.me:
            # A non-interactive packet can drain events before the local
            # shadow is asked. Retain just the visible multiset for it.
            self.inspections.append([at, owner, link, names.copy()])

    def missed_effect(self):
        """A missed trigger is a private notice, never a selection.
        Resolve the displayed name only against our own public cards."""
        mix = (self.public.said or {}).get("mix", ())
        if len(mix) != 2 or mix[0] != [1, 263] or mix[1][0] != INS_CARD or not mix[1][1]:
            return
        mid, entry = mix[1][1], None
        for z in (*range(HAND), GRAVE, BANISHED):
            for i in range(self.e("DuelGetCardNum", self.me, z)):
                if z != GRAVE and not self.e("DuelGetCardFace", self.me, z, i) & 255:
                    continue
                uid = self.e("DuelGetCardUniqueID", self.me, z, i)
                if uid and self.e.card(uid) == mid:
                    if z < HAND or entry is not None or uid not in self.pile_entry:
                        return
                    entry = self.pile_entry[uid]
        if entry:
            self.events.append(dict(name="MissedEffect", card_id=mid, entry=entry, log_at=self.told + len(self.log)))

    def board(self):
        e, me = self.e, self.me
        counts = [[e("DuelGetCardNum", p, z) for z in range(18)] for p in (0, 1)]
        cards, self.visible, self.under, self.face_types = [], {}, {}, {}
        self.material_places, self.hidden_materials = {}, set()
        self.set_host_slots = {}
        for p in (0, 1):
            for z, n in enumerate(counts[p]):
                if z == DECK or (p != me and z in (HAND, EXTRA)):
                    continue
                for i in range(min(1, n) if z < HAND else n):
                    face = z == GRAVE or bool(e("DuelGetCardFace", p, z, i) & 255)
                    card = dict(player=p, locate=z, index=i, face_up=face, card_id=0)
                    if face or p == me:
                        uid = e("DuelGetCardUniqueID", p, z, i)
                        card["card_id"] = e.card(uid)
                        if card["card_id"]:
                            self.visible[uid] = card
                        if z <= 6 and face and card["card_id"]:
                            v = e.basic(p, z, i)
                            # MD BasicVal.Type is the monster's current race.
                            # Do not put local instance identifiers in the frame.
                            if uid and p != me and v[6] in RACES:
                                self.face_types[uid] = v[6]
                            card.update(
                                atk=v[2],
                                **{"def": v[3]},
                                level=v[9],
                                rank=v[10],
                                overlay=e("DuelGetThisCardOverlayNum", p, z),
                                turned=bool(e("DuelGetCardTurn", p, z, i) & 255),
                            )
                    cards.append(card)
                for i in range(1, n if z <= 6 else 1):
                    uid = e("DuelGetCardUniqueID", p, z, i)
                    if not uid:
                        continue
                    if uid in self.material_places or uid in self.hidden_materials:
                        raise ValueError("repeated material instance")
                    # A set monster may still have face-up materials. Save
                    # only local addresses here. A name has to come from
                    # this seat's actual selection list, never the host.
                    if (p==me and not card["face_up"] and card["card_id"]
                            and i<=e("DuelGetThisCardOverlayNum",p,z)
                            and e("DuelGetCardFace",p,z,i)&255):
                        self.set_host_slots[uid] = p,z,i
                    if (not card["face_up"] or i > card.get("overlay",0)
                            or not e("DuelGetCardFace", p, z, i) & 255):
                        self.hidden_materials.add(uid)
                        continue
                    # Item UIDs stay local. Only the public host and its
                    # one-based material depth can travel with a row.
                    if mid := e.card(uid):
                        self.under[uid] = mid
                        self.material_places[uid] = (p,z,i)
        if self.prompt and self.prompt[0] == "WaitInput" and 1 <= self.prompt[1] <= 6:
            self.met.clear()
        self.met |= self.visible.keys() | self.under.keys()
        self.shown = {c["card_id"] for c in cards}
        return dict(
            my_player=me,
            turn=e("DuelGetTurnNum"),
            turn_player=e("DuelWhichTurnNow"),
            phase=e("DuelGetCurrentPhase"),
            lp=[e("DuelGetLP", 0), e("DuelGetLP", 1)],
            counts=counts,
            cards=cards,
        )

    # The menu --------------------------------------------------------------------------------------------------------
    def earlier(self):
        """The question the seat is asked before the one that is open, where that is YGOPro's order: whether to activate an
        effect before which line of it (unused), and the zone of a monster before its position. The mask of the zones comes
        with the dialog, and Master Duel offers the same ones next (6,795 of 6,795 times)."""
        view, a, b, c = self.prompt
        if self.unused() is not None:
            return "RunDialog", 3, UNUSED, c & 0xFFFF
        self.zones = self.e("DuelDlgGetPosMaskOfThisSummon") & 0xFFFFFFFF if view == "RunDialog" and a == 10 else 0
        return ("WaitInput", 7, c & 0xFFFF, -1) if self.zones else None

    def unused(self):
        """The item "Do not activate effect" of an open choice of which effect, or which line of one: None without it.

        It is there until the effect is activated. Right after the seat's own command it only takes that back, which YGOPro
        has no word for. For an effect that is triggered nothing else asks whether to activate it: YGOPro does that first."""
        view, a, b, c = self.prompt
        if view != "RunDialog" or a != 6:
            return None
        if c & 0xFFFF == self.commanded:
            if not self.from_pile:
                return None
            slot,seq,at,mid = self.from_pile
            if (self.seq == seq and self.told+len(self.log) == at and slot[0] == self.me
                    and observed_uid(self.e,*slot) == self.commanded and self.e.card(self.commanded) == mid):
                return None
        return next((i for i in range(len(self.e.dialog()["items"])) if self.e("DuelDlgGetSelectItemDefault", i) & 255), None)

    def menu(self, board):
        """The rows the plugin offers for the open prompt and the selection block of a list."""
        view, a, b, c = self.prompt
        rows = []
        add = lambda api, args, card=0, text=0, **more: rows.append(dict(api=api, args=list(args), card_id=card, text_id=text, **more))
        if view == "WaitInput":
            self.wait(a, c, board, add)
            return a, rows, None
        if view == "RunDialog":
            self.dialog(a, b, c, add)
            return a, rows, None
        return b, rows, self.list(b, add) if a == self.me else None

    def wait(self, kind, c, board, add):
        e, me = self.e, self.me
        mask = lambda p, z, i: e("DuelComGetCommandMask", p, z, i) & 0xFFFFFFFF
        if kind < 1 or kind > 9 or (kind <= 3 and board["turn_player"] != me):
            return

        def commands(z, k, card):
            m = mask(me, z, k)
            for command in range(11):
                if command != 1 and m >> command & 1:
                    attack = {} if command else dict(attack_targets=e("DuelGetAttackTargetMask", me, z))
                    add("command", (me, z, k, command), card, **attack)

        if kind == 1:
            if mask(me, DECK, 0) >> 13 & 1:
                add("draw", (me, DECK, 0, 13))
            return
        if self.zones:
            for k in range(32):
                if self.zones >> k & 1:
                    add("target", (k >> 4, k & 15, 0, 12))
            return
        for x in board["cards"]:
            p, z, i, card = x["player"], x["locate"], x["index"], x["card_id"]
            if kind >= 7:
                if mask(p, z, i + (z in PILES)) & TARGET:
                    add("target", (p, z, i, 12), card)
            elif p == me and z in PILES:  # command 0 is the zone's, command k the card at k - 1
                if i == 0:
                    commands(z, 0, 0)
                commands(z, i + 1, card)
            elif p == me:
                commands(z, i, card)
        if kind in (4, 5):
            # What the time itself offers, from no card's own place, by the kind it has in Master Duel's list (ListAttribute):
            # 1 an effect that waits for this phase and is activated now, 0 what an effect has left to be done in it (its card
            # need not be there any more: no unique id), 2 a cost of the phase, 4 the end of what lasted until then. But for
            # an effect that may be activated all of it has to be done: after a pass Master Duel does it in an order of its own.
            # The client lists it behind the cards that can be used, and commands it by its place in that list.
            for k, (card, uid, _, text, flags, _) in enumerate(e.list()["items"]):
                at = self.visible.get(uid)
                add(
                    "command",
                    (me, NOWHERE, k, 3),
                    max(0, card),
                    text,
                    candidate_slot=[at["player"], at["locate"], at["index"]] if at else None,
                    phase_item=flags >> 16 & 7,
                )
        if kind >= 7:
            # The other seat's hand while it is held open to this one (HandOpen): the board has none of its cards, the facts
            # name them ("hand"). One of them to choose is asked as YGOPro asks it once the hand is confirmed.
            for i in range(board["counts"][1 - me][HAND]):
                if e("DuelGetHandCardOpen", 1 - me, i) & 255 and mask(1 - me, HAND, i) & TARGET:
                    add("target", (1 - me, HAND, i, 12), e.card(e("DuelGetCardUniqueID", 1 - me, HAND, i)))
            for p in (0, 1):
                for z in range(13):
                    if not board["counts"][p][z] and mask(p, z, 0) & TARGET:
                        add("target", (p, z, 0, 12))
        if kind in (2, 3):
            phases = e("DuelComGetMovablePhase")
            for k in (3, 4, 5):
                if phases >> k & 1:
                    add("phase", (k,))
        # The client's cancel and decide buttons follow c: -1 and 0 neither, bit 0 decide, bit 1 cancel. Bit 2 is a decide
        # too: the cards picked so far suffice and more may be picked (the third material of an Xyz Monster of two or more,
        # k20 game-101 seat 1 request 901: before, the only row was the next material, and every material was taken).
        if kind >= 4 and c > 0 and c & 2:
            add("pass", ())
        if kind >= 7 and c > 0 and c & 5:
            add("finish", ())

    def dialog(self, kind, text, c, add):
        e = self.e
        seen = {x["card_id"] for x in self.visible.values()}
        if kind in (2, 3, 4):
            card = next((v for t, v in e.dialog(text)["mix"] if t == INS_CARD), 0)
            for v in (1, 0):
                add("dialog", (v,), card if card in seen else 0, text)
        elif kind == 7:
            phases = e("DuelComGetMovablePhase")
            for k in (3, 4, 5):
                if phases >> k & 1:
                    add("phase", (k,))
        elif kind == 10:
            for k, v in enumerate(STANCES.get(c >> 16, ())):  # the client answers with the row, not with the position
                add("dialog", (v,), value=k)
        elif kind == 6:
            card = next((v for t, v in e.dialog(text)["mix"] if t == INS_CARD), 0)
            for i, (words, enabled) in enumerate(e.dialog()["items"]):
                own = card > 0 and words & 0xFFFF == card
                if enabled and (own or not e("DuelDlgGetSelectItemDefault", i) & 255):
                    add("dialog", (i,), 0, words, **(dict(md_effect=words >> 16) if own else {}))
        elif kind == 8:  # the Types of the mask; the answer is the number (the plugin of 0.1.13 lists none of these four)
            for k in range(1, 26):
                if c >> k & 1:
                    add("dialog", (k,), value=k)
        elif kind == 9:  # the attributes of the mask; the answer is the bit
            for k in range(1, 8):
                if c >> 16 + k & 1:
                    add("dialog", (k,), value=1 << k)
        elif kind == 13:  # c: most, step, least, text; the answer is the number
            for k in range(c >> 16 & 15, (c >> 24 & 255) + 1, c >> 20 & 15 or 1):
                add("dialog", (k,), value=k)
        elif kind == 11:
            for v in (0, 1):
                add("dialog", (v,), value=v)

    def material_disclosure(self, frame):
        """Journal menus may permute rows or omit a pick on subsequent frames."""
        if (frame.get("selection") or {}).get("picked"):
            return
        rows = frame["choices"]
        self.legacy_materials = not any("material_slot" in r for r in rows)
        self.disclosed_materials = None if self.legacy_materials else {
            tuple(r["material_slot"]) for r in rows if r.get("material_slot") and r.get("card_id")
        }

    def list(self, kind, add):
        self.copies = None
        # A search box can retain a physical selector from an earlier
        # action, even when its only row is illegal for this question.
        if kind in NAME_SEARCHES:
            declaration, names, _ = declaration_menu(kind)
            for k, card in enumerate(names):
                add("list", (k,), card)
            return dict(min=1, max=1, count=len(names), multi=False, picked=[], declaration=declaration)
        items = self.e.list()
        low, high, multi, n = items["min"], items["max"], bool(items["multi"]), len(items["items"])
        if display_list(kind, items):
            return None
        if 140 <= kind <= 149:
            # A name to declare (ListType SelAll...): each card the engine lists, once. The engine's order is not sent: of
            # the own deck's cards (145) it is the deck's, top first. The rows are in the order of the cards' numbers, and
            # a row's argument is its place among them; the answer is the card's number.
            names = sorted({item[0] for item in items["items"]})
            if not names or multi or names[0] <= 0 or n > 256:  # 256: what the plugin reads of a list (Menus.cs)
                return None
            for k, card in enumerate(names):
                add("list", (k,), card)
            return dict(min=1, max=1, count=len(names), multi=False, picked=[])
        if kind < 6 or kind > 138 or low > high or low > n or not high or kind == 138 and multi:
            return None
        rows, material = [], []
        for i, (card, uid, origin, text, flags, _) in enumerate(items["items"]):
            if kind == 138:
                rows.append(("blind", i, 0, 0, None, False, {})), material.append(False)
                continue
            at = self.visible.get(uid)
            deck = at is None and flags & 0x803F == 4
            under = self.under.get(uid, 0) if at is None and not deck else 0
            own_offer = self.set_host_slots.get(uid)
            allowed = getattr(self,"disclosed_materials",None)
            if (own_offer and (allowed is None or own_offer in allowed)
                    and not deck and at is None and card>0 and origin==own_offer[1]
                    and not flags & 0x8000 and tuple(self.prompt[:3])==("RunList",self.me,kind)
                    and sum(item[1]==uid for item in items["items"])==1):
                under = card
            else:
                own_offer = None
            card = at["card_id"] if at else under or max(0, card)  # the list shows a card it has the number of
            if uid in self.hidden_materials and not own_offer:
                card = 0
            slot = [at["player"], at["locate"], at["index"]] if at else None
            if card:
                self.met.add(uid)
            pile = {} if card else dict(candidate_pile=[self.me ^ (flags >> 15 & 1), origin])  # shown by its back
            if uid in self.hidden_materials and not own_offer:
                # The host address alone is not the address of a material.
                # In particular it must not resolve to a face-down monster.
                pile = {"material_slot": None}
            if under and not getattr(self,"legacy_materials",False):
                place = own_offer or self.material_places.get(uid)
                if place is not None:
                    pile["material_slot"] = list(place)
            rows.append(("pick" if multi else "list", i, card, text, slot, deck and card > 0, pile)), material.append(under > 0)
        named = [x[2] for x, m in zip(rows, material) if m]
        if len(set(named)) < len(named) and getattr(self,"legacy_materials",False):
            # Historical journals omitted duplicate material positions.
            # Recreate only their old menu when checking those journals.
            if (all(material) and len(set(named)) == 1 or high > 1) and low >= 1 and not self.picks:
                self.copies = ["multi", list(range(low))] if multi else ["list", [0]]
            if high == 1:
                first = set()
                rows = [x for x, m in zip(rows, material) if not m or not (x[2] in first or first.add(x[2]))]
        if len(self.picks) < high:
            for api, i, card, text, slot, deck, pile in rows:
                if i not in self.picks:
                    add(api, (i,), card, text, candidate_slot=slot, own_deck_candidate=deck, **pile)
        if multi and len(self.picks) >= low:
            add("multi", self.picks)
        if not self.picks and (39 <= kind <= 71 or not multi and low == 0):
            add("pass", ())
        return dict(min=low, max=high, count=n, multi=multi, picked=list(self.picks))

    # Beyond the plugin's request ---------------------------------------------------------------------------------------
    def public_stack(self, p, z, count):
        positions = {slot:self.under[uid] for uid,slot in self.material_places.items()}
        return [positions.get((p,z,i),0) for i in range(1,count+1)]

    def facts(self, board, rows):
        e, me, public = self.e, self.me, self.public
        field, where = [], {u: [x["player"], x["locate"], x["index"]] for u, x in self.visible.items()}
        for x in board["cards"]:
            p, z = x["player"], x["locate"]
            if not 0 <= z < HAND or x["index"] or not x["card_id"]:
                continue
            row = dict(
                at=[p, z],
                turns=e("DuelGetThisCardTurnCounter", p, z),
                direct=e("DuelGetThisCardDirectFlag", p, z),
                negated=e.negated(p, z, me),
                counters={k: v for k in range(COUNTERS) if (v := e("DuelGetThisCardCounter", p, z, k))},
            )
            if x["face_up"]:
                v = e.basic(p, z, 0)
                # The printed ID belongs to the instance. The effective
                # name of this face-up card belongs to this refresh only.
                if v[0] > 0:
                    row["current_id"] = v[0]
                if z < 7:
                    row["trap_form"] = None
                    if e("DuelIsThisTrapMonster", p, z) & 255:
                        row["trap_form"] = dict(trap=bool(e("DuelIsThisTrap", p, z) & 255),
                                                normal=bool(e("DuelIsThisNormalMonster", p, z) & 255),
                                                tuner=bool(e("DuelIsThisTunerMonster", p, z) & 255),
                                                base_attack=v[4], base_defense=v[5])
                row.update(
                    type=v[6],
                    attribute=v[7],
                    race=v[8],
                    equip=e("DuelIsThisEquipCard", p, z) & 255,
                    lasting=e("DuelIsThisContinuousCard", p, z) & 255,
                    under=self.public_stack(p,z,x.get("overlay",0)),
                    effects=e.ints("DuelGetThisCardEffectList", None, C.c_int, p, z, ...)[:64],
                )
            field.append(row)
        hand = [
            [i, e.card(e("DuelGetCardUniqueID", 1 - me, HAND, i))]
            for i in range(board["counts"][1 - me][HAND])
            if e("DuelGetHandCardOpen", 1 - me, i) & 255
        ]
        extra = [
            [p, i, e.card(e("DuelGetCardUniqueID", p, EXTRA, i))]
            for p in (0, 1)
            for i in range(board["counts"][p][EXTRA])
            if e("DuelGetCardFace", p, EXTRA, i) & 255
        ]
        # Only exposed graveyard and banished cards have a public
        # effective name here. In particular never query deck order.
        pile_names = []
        for x in board["cards"]:
            p, z, i = x["player"], x["locate"], x["index"]
            if z in (GRAVE, BANISHED) and x["face_up"] and x["card_id"]:
                current = e.basic(p, z, i)[0]
                if current > 0:
                    row = [p, z, i, x["card_id"], current]
                    # Bind every changed name, including a different
                    # artwork of the same card. Never send a game UID.
                    if current != x["card_id"]:
                        arrival = self.pile_entry.get(e("DuelGetCardUniqueID", p, z, i))
                        if arrival:
                            row.append(arrival)
                    pile_names.append(row)
        there = lambda p, z, i: z < HAND or i < board["counts"][p][z]  # the engine leaves the number of a card behind the end of a pile
        still = lambda t: (t["uid"] or t["slot"][1] not in (GRAVE,BANISHED,EXTRA)) and there(*t["slot"]) and e("DuelGetCardUniqueID", *t["slot"]) == t["uid"]
        offered = {tuple(r["args"][:3]) for r in rows if r["api"] == "target"}
        asked = self.prompt and self.prompt[0] == "WaitInput" and self.prompt[1] >= 7
        real = lambda p, z, i: i == 0 if z < HAND else z not in PILES or i > 0  # a field zone answers for any index
        unseen = [s for s in e.slots() if e("DuelComGetCommandMask", *s) & TARGET and real(*s)] if asked else []
        unseen = [(p, z, i - (z in PILES)) for p, z, i in unseen if (p, z, i - (z in PILES)) not in offered]
        on = [[where.get(k), where.get(v)] for k, v in public.equips.items()]  # None for one the seat is not shown
        # The call says 0 for a zone an effect has blocked, with a card in it or not, and 1 for any other.
        blocked = [[p, z] for p in (0, 1) for z in range(12) if not e("DuelIsThisZoneAvailable2", p, z, 1) & 255]
        told = dict(
            unseen=unseen,
            field=field,
            equips=on,
            blocked=blocked,
            hand=hand,
            extra=extra,
            pile_names=pile_names,
            said=public.said,
            notice=public.notice,
            resolving=public.resolving,
            activating=public.activating
            and dict({k: v for k, v in public.activating.items() if k != "uid"}, now=where.get(public.activating["uid"])),
            chain=[
                dict(
                    player=x["player"],
                    zone=x["zone"],
                    number=x["number"],
                    card=x["card"],
                    effect=x["effect"],
                    state=x["state"],
                    now=where.get(x["uid"]),
                    targets=[t["slot"] for t in x["targets"] if still(t)],
                )
                for x in public.chain
            ],
            locked=[t["slot"] for t in public.locked if still(t)],
            happened=[{k: v for k, v in h.items() if k != "uid"} for h in public.happened if h["turn"] == board["turn"]],
            players=player_effects(e),
        )
        if self.prompt:
            view, a, b, c = self.prompt
            told["ask"] = [view, a, b, c]
            told["texts"] = [
                (
                    [0, 0]
                    if r["api"] != "command"
                    else (
                        [r["text_id"], 0]
                        if r["args"][1] == NOWHERE
                        else [e("DuelComGetTextIDOfThisCommand", *r["args"][:3]), e("DuelComGetTextIDOfThisSummon", *r["args"][:3])]
                    )
                )
                for r in rows
            ]
            uid = b if view == "WaitInput" and a == 7 else c & 0xFFFF if view == "RunDialog" and a == 10 else 0
            if uid:
                if view == "RunDialog" or self.zones:
                    self.met.add(uid)  # a position is asked for a card the dialog shows
                told["placing"] = dict(card=self.named(uid), at=where.get(uid), seen=uid in where)
            if view == "RunDialog" and (a in (2, 3, 4) or a == 6 and b == 1):  # the question's words, the card it is about; 3
                # also names its effect. A choice between lines names the card where it comes before the activation (text 1).
                uid = c & 0xFFFF
                told["asking"] = dict(
                    text=b, mix=e.dialog(b)["mix"], card=e.card(uid) if uid in where else 0, at=where.get(uid), effect=c >> 24 if a == 3 else 0
                )
            if view == "RunDialog":
                told["zones"] = e("DuelDlgGetPosMaskOfThisSummon") & 0xFFFFFFFF
        return told

    def ahead(self, frame, facts):
        """What Master Duel shows only once a choice has begun, tried in the engine and taken back: "opens", by the row, the lines of
        a card that says nothing of its effects before it is opened; "forced", the rows of the effects of this time that have to be
        activated; "pendulum", as the first list of a Pendulum Summon is open, the cards of the second and how many of them may be
        chosen after none, one, two ... of the first one's."""
        e, rows, kind = self.e, frame["choices"], frame["subtype"]
        if facts.get("cost_prompt") is True:
            slots = cost_slots(e,self.me,frame,facts)
            return {"cost_slots":slots} if slots else {}
        if frame["window"] == "WaitInput" and kind <= 5:
            opens = {
                str(k): lines
                for k, r in enumerate(rows)
                if r["api"] == "command"
                and r["args"][3] == 3
                and not facts["texts"][k][0]
                and (r["args"][1] not in PILES or r["args"][2])
                and len(lines := self.lines(r["args"])) > 1
            }
            forced = self.forced(kind, rows)
            return {name: x for name, x in dict(opens=opens, forced=forced).items() if x}
        if frame["window"] != "RunList" or not self.scales or self.picks or not frame["selection"]:
            return {}
        cards, most = [], []
        for n in range(frame["selection"]["max"] + 1):
            with aside(e):
                ask = after(e, submit(e, "RunList", kind, dict(api="multi", args=list(range(n)))))
                then = e.list() if ask and ask[0] == "RunList" else dict(max=0, items=[])
            most.append(then["max"])
            seen = [self.visible[uid] for _, uid, *_ in then["items"]]
            cards = cards or [[x["card_id"], [x["player"], x["locate"], x["index"]]] for x in seen]
        return dict(pendulum=dict(cards=cards, most=most))

    def forced(self, kind, rows):
        """The rows of effects that wait for this time and have to be activated: once the seat lets them go, the engine activates them
        by itself, in an order of its own."""
        texts, seen = {r["text_id"] for r in rows if r.get("phase_item") == 1}, []
        if not texts or all(r["api"] != "pass" for r in rows):
            return []
        with aside(self.e):
            from .base import FIRST
            calls, visited = submit(self.e, "WaitInput", kind, dict(api="pass", args=[])), set()
            while True:
                ask = after(self.e, calls, seen=seen)
                if not ask or any(view in ("PhaseChange", "TurnChange") for view, *_ in seen):
                    break
                # A compulsory effect of the other seat can resolve first.
                # Confirm and choose a legal item instead of cancelling it
                # forever when the first branch is greyed out.
                if ask[:2] == ("RunDialog", 6):
                    choices = [i for i, (_, on) in enumerate(self.e.dialog(ask[2])["items"]) if on]
                    calls = [[("DuelDlgSetResult", i)] for i in choices]
                else:
                    calls = [[("DuelDlgSetResult", 1)]] if ask[:2] == ("RunDialog", 2) else (
                        [[("DuelDlgSetResult", 0)]] if ask[:2] == ("RunDialog", 4) else
                        [[("DuelComCancelCommand2", 0)]] if ask[0] == "WaitInput" and ask[1] in (4, 5)
                        else [unoffered(self.e, *ask, FIRST)]
                    )
                who = C.c_int.from_buffer(self.e.work, DIALOG_USER if ask[0] == "RunDialog" else COMMAND_USER).value
                # Two consecutive response windows can look identical
                # while resolving different trigger lists. The engine's
                # work state distinguishes them. Ignore tick counters.
                state = (ask, who, question_state(self.e))
                calls = next((x for x in calls if (state, tuple(x)) not in visited), None)
                if calls is None:
                    break
                visited.add((state, tuple(calls)))
        done = {b | (c >> 16) - 1 << 16 for view, a, b, c in seen if view == "CardHappen" and a & 1 == self.me and c >> 16}
        return [k for k, r in enumerate(rows) if r.get("phase_item") == 1 and r["text_id"] in done]

    def lines(self, args):
        e = self.e
        with aside(e):
            seen = []
            ask = after(e, [("DuelComDoCommand", *args)], seen)
            if ask and ask[:2] == ("RunDialog", 6):
                return [text for text, on in e.dialog(ask[2])["items"] if on]
            # An Xyz monster can open the choice of its own activation
            # and one granted by a public material, before any card moves.
            if (ask == ("RunList", self.me, 39, 0) and args[0] == self.me and 0 <= args[1] < 7
                    and args[2:] in ([0, 3], (0, 3)) and e.waiting == (*ask, self.me)
                    and seen == [("RunDialog", 0, 276, self.me), ask]):
                return self.material_effects(args)
            return []

    def material_effects(self, args):
        p, zone = args[:2]
        host = self.subject(args)
        at = self.visible.get(host)
        group = self.e.list()
        if (not at or not at["face_up"] or (at["player"], at["locate"], at["index"]) != (p, zone, 0)
                or not at.get("overlay") or group["multi"] or group["min"] != 1 or group["max"] != 1):
            return []
        ids = {self.e("DuelGetCardUniqueID", p, zone, i) for i in range(1, at["overlay"]+1)}
        sources = {u: self.under[u] for u in ids if u and u in self.under}
        sources[host] = at["card_id"]
        words, own = [], 0
        for mid, uid, origin, word, flags, _ in group["items"]:
            if (not mid or origin != zone or sources.get(uid) != mid or flags != 1
                    or word & 0xffff != mid or word >> 16 <= 0 or word in words):
                return []
            words.append(word)
            own += uid == host
        return words if own and len(words) > own else []

    @staticmethod
    def same_face(card, p, z, mid):
        return (card and card.get("face_up") is True and card.get("card_id") == mid
                and (card.get("player"),card.get("locate"),card.get("index")) == (p,z,0))

    @staticmethod
    def level_of(card):
        if not card.get("rank") and type(card.get("level")) is int and 0 < card["level"] <= 255:
            return card["level"]

    def read_field_changes(self):
        """A source can disappear before this seat has another action.
        The public observations on either side must describe the same
        face-up monster. Never export a local instance identifier."""
        self.field_snapshot = self.told+len(self.log)
        saved,self.resolved_field = self.resolved_field,None
        if saved:
            at,uid,p,z,number,mid,level,race = saved
            card = self.visible.get(uid)
            if (self.same_face(card,p,z,mid) and self.told <= at < self.field_snapshot
                    and all(row[0] in ("HandShuffle","DeckShuffle") for row in self.log[at-self.told+1:])):
                after = self.level_of(card)
                if level and after and level != after:
                    self.level_changes.append([at,p,z,number,mid,level,after])
                current = self.face_types.get(uid)
                if race in RACES and current in RACES and race != current:
                    self.race_changes.append([at,p,z,number,mid,race,current])

    def terminal(self, result, finish, *, log=(), at=None, throws=(), battle_steps=(), pile_refs=(), back_refs=(), inspections=(),
                 level_changes=(), race_changes=(), coin_marks=(), grave_marks=(), deck_resets=()):
        """The last public events, including those with no subsequent question.
        Result and LP are in player order, not relative to the viewing seat."""
        end = dict(board=self.board(), result=result, finish=finish,
                   log_at=self.told if at is None else at, log=[*log, *self.log],
                   throws=[*throws, *self.throws])
        if battle_steps or self.battle_steps:
            end["battle_steps"] = [*battle_steps, *self.battle_steps]
        if pile_refs or self.pile_refs:
            end["pile_refs"] = [*pile_refs, *self.pile_refs]
        if back_refs or self.back_refs:
            end["back_refs"] = [*back_refs, *self.back_refs]
        if inspections or self.inspections:
            end["inspections"] = [*inspections, *self.inspections]
        if level_changes or self.level_changes:
            end["level_changes"] = [*level_changes, *self.level_changes]
        if race_changes or self.race_changes:
            end["race_changes"] = [*race_changes, *self.race_changes]
        coin.observe(self)
        if coin_marks or self.coin_marks:
            end["coin_marks"] = [*coin_marks,*self.coin_marks]
        if deck_resets or self.deck_resets:
            end["deck_resets"] = [*deck_resets,*self.deck_resets]
        if grave_marks or self.grave_marks:
            end["grave_marks"] = [*grave_marks,*self.grave_marks]
        return end

    def request(self, armed):
        if armed:
            self.last_top = None
        board = self.board()
        self.read_field_changes()
        coin.observe(self)
        kind, rows, selection = self.menu(board) if armed else (0, [], None)
        frame = dict(board=board, window=self.prompt[0] if armed else "", subtype=kind, choices=rows, selection=selection, gate=None)
        if not armed and frame == self.last and not self.events:
            return None
        self.last = frame if not armed else None
        self.seq += 1
        out = dict(
            schema="mirrorforce.md/1",
            duel=self.duel,
            seq=self.seq,
            frame=frame,
            events=self.events,
            armed=armed and bool(rows),
            gy_command=2,
            ed_command=2,
            attack_targets=1,
            facts=self.facts(board, rows) if armed else None,
        )
        self.events = []
        if armed:
            out["facts"].update(log=self.log, log_at=self.told)  # what happened since the seat was last asked, after how many rows
            if self.throws:
                out["facts"]["throws"], self.throws = self.throws, []
            if self.battle_steps:
                out["facts"]["battle_steps"], self.battle_steps = self.battle_steps, []
            if self.pile_refs:
                out["facts"]["pile_refs"], self.pile_refs = self.pile_refs, []
            if self.back_refs:
                out["facts"]["back_refs"], self.back_refs = self.back_refs, []
            if self.inspections:
                out["facts"]["inspections"], self.inspections = self.inspections, []
            if self.level_changes:
                out["facts"]["level_changes"], self.level_changes = self.level_changes, []
            if self.race_changes:
                out["facts"]["race_changes"], self.race_changes = self.race_changes, []
            if self.coin_marks:
                out["facts"]["coin_marks"],self.coin_marks = self.coin_marks,[]
            if self.deck_resets:
                out["facts"]["deck_resets"], self.deck_resets = self.deck_resets, []
            if self.grave_marks:
                out["facts"]["grave_marks"], self.grave_marks = self.grave_marks,[]
            self.coin_source = self.awaiting_coin = None
            self.coin_prefix,self.coin_throw = [],None
            if cost_prompt(frame,out["facts"]):
                out["facts"]["cost_prompt"] = True
            out["facts"].update(self.ahead(frame, out["facts"]))
            self.told, self.log = self.told + len(self.log), []
        return out


@contextmanager
def aside(e):
    """What is done in between is taken back: the engine's state is put as it was."""
    kept, state = (e.events, e.waiting, dict(e.busy)), C.string_at(e.work, C.sizeof(e.work))
    try:
        yield
    finally:
        C.memmove(e.work, state, len(state))
        e.events, e.waiting, e.busy = kept


def question_state(e):
    """Fields distinguishing two pending prompts, excluding the tick counters."""
    work = bytearray(e.work[:LOW])
    work[15356:15360] = work[15636:15640] = bytes(4)
    return bytes(work)


def after(e, calls, seen=None, *, stop_at=None):
    """What the engine asks a player next, the view and its values, once some calls are made and what asks nothing is answered as the
    client does. None where nothing is asked. seen takes what happens until then.
    An isolated observation can stop at the batch containing a given view,
    before a subsequent link has a chance to change the same object."""
    from .base import FIRST
    notices = set()
    while True:
        e.respond(e.waiting, calls)
        e.events, ask = [], None
        while True:
            over = e.step() > 0
            new, e.events = [(VIEWS[k], a, b, c) for k, a, b, c, *_ in e.events], []
            if seen is not None:
                seen += new
            ask = next((x for x in new if x[0] in ASKING.values()), None)
            if stop_at and any(x[0] == stop_at for x in new):
                return ask
            if ask or over:
                break
        if not ask or ask[0] != "RunDialog" or ask[1] not in NOTICES:
            return ask
        key = ask, question_state(e)
        if key in notices:
            raise ValueError("a notice repeated in an unchanged engine state")
        notices.add(key)
        calls = unoffered(e, *ask, FIRST)


def submit(e, view, kind, row):
    """The engine's calls for an answered row (the client's own, read back from its duel.dll's use)."""
    api, args = row["api"], row["args"]
    if api == "target":
        return [("DuelComDoCommand", args[0], args[1], args[2] + (args[1] in PILES), 12)]
    if api in ("command", "draw"):
        return [("DuelComDoCommand", *args)]
    if api == "phase":
        return [("DuelComMovePhase", args[0])]
    if api == "dialog":
        return [("DuelDlgSetResult", row.get("value", args[0]))]
    if view == "WaitInput":
        return [("DuelComCancelCommand2", int(api == "finish"))]
    if api == "pass":
        return [("DuelDlgSetResult", 0), ("DuelListSetIndex", 0)]
    if kind >= 140:
        mid = row["card_id"]
        if kind in NAME_SEARCHES:
            mid = declaration_result(kind,mid)
            if not mid:
                raise ValueError("unavailable declaration name")
        return [("DuelDlgSetResult", mid)]
    # A list that is decided (its kind from 39) takes as many of its cards as the result says, in the order marked: 0, or the
    # last dialog's 0 left there, cancels; with 1 the engine takes the first card marked alone where the number is the seat's
    # to choose (kinds from 72: k10 game-100 forked at seat 0's request 2057, game-147 at seat 1's 263, game-108 at seat 0's 201).
    decide = kind >= 39
    if api == "multi":  # the extra data of a picked card is its order from 1
        taken = [("DuelDlgSetResult", len(args))] if decide else []  # with none, none of the list's cards, as the client ends it
        return taken + [("DuelListSetCardExData", i, j) for j, i in enumerate(args, 1)] + [("DuelListSetIndex", len(args))]
    # One card of a list is marked as the first taken, as well as named by the index. In some lists the engine reads the
    # mark alone and takes the list's first card without it, whatever the index says: where an activation's targets are
    # chosen (texts 94 and 293; u38 game-101, seat 1, requests 1679 to 1681: rows 5, 9 and 1 chosen, the first rows' cards
    # went under the Deck) and in lists one may end (kind 39 with texts 1 and 92; u38 game-10, seat 0, requests 118 and
    # 392). Other lists read the index (text 51, text 70). The client's own call for one card does both: its picks hold.
    mark = [("DuelListSetCardExData", args[0], 1)] if api == "list" else []
    return [("DuelDlgSetResult", 1)] * decide + mark + [("DuelListSetIndex", args[0])]


def auto_copy(e):
    """The client issues ListSendIndex for the first equivalent copy."""
    if not e.list()["items"]:
        raise ValueError("automatic copy list has no items")
    return submit(e, "RunList", AUTO, dict(api="list", args=[0]))


def acknowledge(view, a, b):
    """Release a display or close notification without overwriting
    the native result, including the count of a multi-stage selection."""
    if view == "RunList" and display_list(b) or view == "RunDialog" and a == CLOSE:
        return []
    if view == "RunDialog" and a in NOTICES:
        return [("DuelDlgSetResult", 1)]
    raise ValueError(f"input requires a menu: {view} {a} {b}")


def unoffered(e, view, a, b, c, rng):
    """Inputs of the offline sampler and the private rules simulation."""
    if view == "RunList" and display_list(b) or view == "RunDialog" and a in NOTICES:
        return acknowledge(view, a, b)
    if view == "RunList" and b == AUTO:
        return auto_copy(e)
    if view == "WaitInput":
        hidden = [s for s in e.slots() if e("DuelComGetCommandMask", *s) & TARGET] if a >= 7 else []
        return [("DuelComDoCommand", *rng.choice(hidden), 12)] if hidden else [("DuelComCancelCommand2", rng.randrange(2))]
    if view == "RunDialog":
        if a == 8:  # a Type, by its number, of those in c's mask
            return [("DuelDlgSetResult", rng.choice([k for k in range(1, 32) if c >> k & 1]))]
        return [("DuelDlgSetResult", rng.randrange(3) if a in (11, 12) else 0)]
    if view == "RunList" and b in NAME_SEARCHES:
        raise ValueError("a typed declaration requires an explicit catalogue choice")
    items = e.list()
    if b >= 140:  # a declared name: a card's number, and no place in a list
        names = [item[0] for item in items["items"] if item[0] > 0]
        if not names:
            raise ValueError(f"a name to declare (RunList/{b}), and the engine lists none")
        return [("DuelDlgSetResult", rng.choice(names))]
    n = len(items["items"])
    if items["multi"]:
        picks = rng.sample(range(n), min(items["min"], n))
        return submit(e, view, b, dict(api="multi", args=picks))
    if not n:
        if items["min"] == 0:
            return submit(e, view, b, dict(api="pass", args=[]))
        raise ValueError(f"mandatory RunList/{b} has no items")
    return submit(e, view, b, dict(api="list", args=[rng.randrange(n)]))
