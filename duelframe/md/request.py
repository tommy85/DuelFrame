"""A Master Duel request as a board and a menu, for the converter (view.py).

It reads what the client side sends (the room client or the offline driver): the board the seat sees, the rows it can answer
with and the "facts". A request that does not fit together, or whose meaning is not known, raises Unclear: nothing is guessed.

    reader = Reader(cards, face_down)            # one for each seat and duel
    read = reader.read(request, main)            # every request with a prompt
    read.rule                                    # a row to answer with that is no decision, else None
    read.menu, read.board, read.semantic ...     # what the frame is made of, by the rows the network is offered
    read.seen[k]                                 # the request's row that answers with row k of the menu
    reader.answered(row)                         # the row answered, by its place in the request
    reader.answered(row, k)                      # and by its row of the menu, where several of them are answered alike
    reader.answered(row, k, own=False)           # where a rule of the caller's answered, not the seat

One choice of YGOPro's that Master Duel asks as a question and then a choice (Reader.joins) is read as YGOPro's: the
question's request has the rows of the whole choice, each answered with the question's yes or no, and the request after
it has a rule, the card that was picked.
"""

from __future__ import annotations

from collections import Counter
from copy import copy, deepcopy
from dataclasses import dataclass, field

import numpy as np

from ..cards import ATTRIBUTES as ATTRIBUTES, RACES as RACES
from ..layout import MESSAGES, TYPES
from ..md_prompts import ORDER
from ..seat import Unclear
from ..traits import HALVES, LAID as LAID, TYPED

HAND, EXTRA, DECK, GRAVE, BANISHED = 13, 14, 15, 16, 17  # Master Duel's zones from 13; before them 7 for monsters, 6 for spells
ZONES = (3,) * 7 + (4,) * 6 + (2, 7, 1, 5, 6)  # the frame's number of each
MD_PHASE = 1, 2, 4, 128, 256, 512  # YGOPro's bit of each phase
POSITIONS = 0, 1, 2, 3, 4, 5, 8, 10, 12  # by their number in a row
XYZ, PENDULUM, LINK = 0x800000, 0x1000000, 0x4000000
MENU_COLS, CARD_COLS, GLOBAL_COLS = 36, 61, 141
# A menu row's action: a summon, a special summon, a change of position, a set monster, a set spell, an attack ...
SUMMONS = {4: 1, 6: 8}  # the commands that Normal Summon and Set a monster, and how it then lies
COMMANDS = {0: 6, 2: 3, 3: 8, 4: 4, 5: 2, 6: 5, 7: 1, 8: 8, 9: 2, 10: 2}
SPECIAL, DIRECT, ACTIVATE, CANCEL = 3, 7, 8, 9
DIRECT_ATTACK = 0x80  # the bit of an attacker's targets that stands for the opponent
WINDOWS = {1: 11, 2: 11, 3: 10, 4: 16, 5: 16, 7: 18, 8: 15, 9: 15}  # WaitInput's kinds as YGOPro's messages; 6: Reader.summons()
DIALOGS = {2: 13, 3: 13, 4: 12, 6: 14, 7: 11, 9: 141, 10: 19, 8: 140, 11: 14, 12: 14, 13: 143}  # RunDialog's
PLACES = ("WaitInput", 7), ("RunDialog", 10)  # the choices of the zone and of the position of a card that comes to the field
NAMES = range(140, 150)  # RunList: a card's name to declare, of those the engine lists (ListType SelAll...)
SCALES = 7, 11  # the Pendulum Zones: the left one, which has YGOPro's Pendulum Summon, and the right one
# The zone of what a time itself offers in its window (WaitInput 4 and 5), from no card's own place, and the kinds of that ("phase_item"):
# an effect that waits for the time and is activated now (WAITS); and what has to be done in it (DUE), which is what an effect has left to
# do, a cost of the phase and the end of what lasted until then.
NOWHERE, WAITS, DUE = 18, 1, (0, 2, 4)
BLIND = 138  # RunList: one of cards the seat may not see
ATTACKED = 15, 16, 163, 222  # the texts of the choice of an attack's target (YGOPro's hint 549; 222 where an attack is declared)
FUSED = 12, 92  # the texts of the choice of a Fusion Summon's materials (YGOPro's hint 511)
VARIED, FUSION = 92, 91  # those of a Fusion Monster that takes a varying number of them; the list of the Fusion Monsters
DETACHED = 386  # the list of a monster's materials, of which one is detached
# "Treat this card as n materials?", asked for each material that may count as one or as n. YGOPro asks no such thing: with
# such a card picked its group may be finished or go on. The view answers that the card counts as n (view.py settled()),
# and YGOPro's seat of the unified view has its Link Materials counted the same way, and their group finished where they
# make the rating (duel_env.h counted/v2).
COUNTED = 110, 777
ENDS = "RunSummon", "RunSpSummon", "CardSet", "ChainSet", "PhaseChange", "TurnChange"  # of the summon a prompt is part of
OPENED = 6, 8, 9  # the windows of a choice on the field or in the hand: a summon's command, cards to pick, a card to aim at
# The lists of a Pendulum Summon by their texts: the monsters of the Extra Deck, those of the hand after them, those of the
# hand where the Extra Deck has none.
PARTS = {26: "extra", 151: "hand", 285: "hand"}
MATERIALS = ("WaitInput", 8), ("RunList", 7)  # where the materials of a summon are chosen
CHOSEN = (0x2000, 4), (XYZ, 8), (LINK, 16)  # a monster's type, and what "summoning" has where a script chooses the materials of such a one
ANOTHER = 33, 35, 81, 83, 93, 117, 134, 312, 315  # "Select another card?", "Destroy another card?" and the like
NOTICES = 16, 17  # a notice that is the client's sentence for a choice of cards ("Tribute the necessary monsters ...")
SUMMON_ANOTHER = 35  # "Special Summon another monster?": asked once the monster picked before has been summoned
KINDS = {440: 1, 441: 2, 442: 4}  # a type as an option's text (Monster, Spell, Trap), and its bit
WHOSE = 39  # RunList after an activation is commanded: the card's own effect, or that of a card that gives it one
TRIGGERED = 402, 403  # the texts of a list of the effects triggered together: which that have to be activated goes first; one that need not
CHAIN = 1  # the text of "activate or chain a card or effect?", which Master Duel asks before it shows what can be chained
LEFT = 4  # the bit of that question's last number for the window that was just left (1: a card can be used, 2: the time's own list has something)
USE = 226  # "Use the effect of this card?"
LIST = 6  # RunList: cards to choose from, as the choice a question is joined with is read
# RunDialog 10's answers are Master Duel's three positions. It offers face-up Attack and face-down Defense where the engine
# gives the second as face-up Defense, but for the cards whose script allows the face-down one (face_down).
STANCES = {(0, 1): (1, 4), (0, 2): (1, 4), (1, 2): (4, 8), (0, 1, 2): (1, 4, 8)}
FACE_DOWN = {**STANCES, (0, 2): (1, 8)}


def need(value, reason):
    if not value:
        raise Unclear(reason)


def words(said):
    """The text of a message or a question: its own, or the first it is made of."""
    text = (said or {}).get("text", 0)
    return text if text != 1 else next((v for kind, v in said.get("mix", ()) if kind == 1), 0)


def sentence(facts):
    """The notice that is the client's sentence for a choice of cards, None without one."""
    notice = facts.get("notice")
    return notice if notice and notice[0] in NOTICES else None


def split16(n):
    return n >> 8 & 255, n & 255


def position(z, i):
    return z if z < 7 else z - 7 if z < HAND else i


def slot(value):
    p, z, i = value
    need(p in (0, 1) and 0 <= z <= BANISHED and 0 <= i <= 255, "a slot")
    return p, z, i


@dataclass
class Board:
    """The seat's rows of cards, with the row (from 1) and the card of each slot (player, zone, index)."""

    me: int
    turn: int
    phase: int
    rows: np.ndarray
    refs: dict
    codes: dict
    down: dict  # its own face-down banished cards, which their owner sees and the rows leave unnamed
    global_: np.ndarray
    attached: tuple = ()  # materials of the Xyz monster being placed: the zone each was in and Master Duel's number of it

    def sees(self, s):
        return self.codes.get(s) or self.down.get(s, 0)


@dataclass
class Read:
    data: dict
    board: Board
    menu: np.ndarray
    groups: np.ndarray
    semantic: list  # of each row offered: message, action, card, source slot, candidate slot, api, arguments
    chosen: list  # the cards of a list picked so far: place in the list, slot, card
    seen: list  # each row offered by its place in the request
    rule: int | None = None
    before: int = 0  # how many of chosen were picked in the list before this one (a Pendulum Summon's Extra Deck list)
    same: dict = field(default_factory=dict)  # a row of the request that is another one of it: the row that is offered for both
    pendulum: str | None = None  # a list of a Pendulum Summon: "extra", the Extra Deck's monsters, or "hand"
    aliases: dict = field(default_factory=dict)  # two controls for a single activation, never two trigger entries

    def parts(self):
        """What the converter reads of a request."""
        return {k: getattr(self, k) for k in ("data", "board", "menu", "groups", "semantic", "chosen", "seen")}


def card_row(cards, card, code, s, me):
    """A card's row of the board. A face-up monster has the numbers it has now, but for a Link monster, whose rating and
    arrows Master Duel gives as 0: those are the printed ones, as every other card's."""
    (p, z, i), up, row = s, card["face_up"], np.zeros(CARD_COLS, np.uint8)
    if z == EXTRA:  # a card shown there, as for a cost, has its face up too for that time
        up = up and code and cards.stats[code][0] & PENDULUM
    row[2:5] = ZONES[z], position(z, i) + 1 if z < HAND or z == GRAVE else 0, p ^ me
    if z in (HAND, EXTRA, DECK):
        now = 0 if up else 10
    elif z < 7:
        now = 8 if not up else 4 if card.get("turned") else 1
    else:
        now = 1 if up else 8
    row[5] = POSITIONS.index(now)
    if not code:
        return row
    kind, attribute, race, level, attack, defense = cards.stats[code]
    row[:2] = split16(cards.idx(code))
    row[7:10] = attribute.bit_length(), race.bit_length(), level & 255
    if z < 7 and up:
        if card.get("atk") is not None:
            attack = card["atk"]
        if not kind & LINK:
            if card.get("def") is not None:
                defense = card["def"]
            if card.get("level") is not None or card.get("rank") is not None:
                row[9] = card.get("level") or card.get("rank") or 0
    row[12:16] = *split16(attack), *split16(defense)
    row[16:41] = [bool(kind & bit) for bit in TYPES]
    return row


class State:
    """What a seat's requests and answers leave for the ones after them. A deep copy goes its own way from there; the tables
    it was made with are shared."""

    tables = frozenset()  # the attributes that never change, by name

    def __deepcopy__(self, memo):
        out = copy(self)
        vars(out).update((name, deepcopy(x, memo)) for name, x in vars(self).items() if name not in self.tables)
        return out


class Reader(State):
    def __init__(self, cards, face_down=frozenset(), summoning=(), instead=(), materials=(), groups=()):
        """cards: .md (Master Duel's number: passcode), .idx(passcode) (a card's number in the frame), .stats[passcode] (type,
        attribute, race, level, attack, defense) and .art (another artwork's card). summoning: the cards with an effect that
        ends in a summon by the rules, each with its kinds: 1 a Normal Summon, 2 one from the extra deck, and more where it
        chooses that one's materials itself (effects.json, CHOSEN).
        instead: the cards that let a cost be paid from the deck, each with the cards that have such a cost ("by"), the
        cards that pay it from the deck ("deck"), the types of those that pay it from the hand ("hand") and the cards that
        go from the Spell & Trap Zones in their place ("field") (effects.json). materials: the Fusion Monsters that take
        a varying number of materials, each with the fewest it takes (effects.json). groups: the cards whose script
        chooses a group of cards under a condition on the whole of it (effects.json)."""
        self.exact = True  # a question that is joined with the choice after it is refused where that cannot be known; else it is asked alone
        self.cards, self.face_down, self.summoning = cards, face_down, {int(code): kind for code, kind in dict(summoning).items()}
        self.groups = frozenset(int(code) for code in groups)
        self.fewest = {int(code): n for code, n in dict(materials).items()}
        self.instead = {int(code): x for code, x in dict(instead).items()}
        self.numbers = None  # Master Duel's number of each card (number())
        self.tables = frozenset(vars(self))
        self.spent, self.turn = {}, 0  # the turn in which each of the cards of swaps last went; the turn of the request read last
        self.forget()

    def forget(self):
        """What the seat's own answers leave for the requests after them is not known: none was given yet, or something was
        answered that the seat was not asked."""
        self.joining = None  # the cards of the choice the request read last joins with its question: by the answer to that
        self.join = None  # the answer to such a question: the cards it leaves, the one picked
        self.swaps = set()  # the cards that may go from the Spell & Trap Zones in place of the cost now paid
        self.last = self.last_pick = None  # the row answered last; as a card picked in a list
        self.left = False  # that left a window of the client's (WaitInput): where nothing is logged since, the same window is offered again
        self.acted = None  # the card activated by the command answered last, and its slot: until another answer than its confirmation
        self.yes = False  # the answer before was the seat's own yes to a question (RunDialog 3)
        self.accepted = 0  # the source of an optional effect the seat just agreed to apply outside a summon
        self.chose = False  # or its own choice of one of a dialog's options (RunDialog 6)
        self.opened = False  # read() left out the way back out of what that answer opened
        self.acting = 0  # the card whose activation the request read last is part of
        self.source = None  # the card whose act the next questions are about: the slot it acted at, the card
        self.pick = None  # a card picked on the field: the slots offered, the one picked, the board, the text and the sentence told then
        self.procedure = False  # the picks on the field since a command to summon are that summon's own
        self.commanded = 0  # the card of that summon
        self.picked, self.now, self.raw, self.told, self.sentence = [], None, None, 0, None
        self.materials = None  # the monsters chosen for the Xyz Summon the seat has commanded: their zones and cards
        self.another = False  # the request read last asks whether to choose another target; answered so before this one: more
        self.asking = {}  # what it asks
        self.more = False
        # The monsters picked where they are for one choice as a link resolves, each summoned before the next is asked for
        # (again()): the link, the text they were asked with, the turn, the picks; whether the open request is a further one.
        self.placed, self.further, self.link = None, False, 0
        self.extra = False  # the last request offered monsters of the extra deck in a list
        self.called = None  # the monster an effect is about to have summoned: its code, 0 for a Normal Summon, None for none
        self.early = False  # the request read last asks for materials that the effect itself has the seat choose
        # A Pendulum Summon the seat has commanded: "command" until its first list, then the part the list asks ("extra",
        # "hand"); and the monsters picked in its Extra Deck list.
        self.pendulum, self.before = None, []
        # A choice Master Duel asks card by card, each in a request of its own that shows nothing picked (pieces()): the link
        # and the text it is asked with, its picks so far, whether its first card had to be picked, the Fusion Monster whose
        # materials it is; and what the request read last is of one.
        self.series = self.piece = None
        # The request answered last is asked again, before Master Duel is given an answer: the seat said yes to the first half
        # of a question with two (halves()). halved: what the request read last is of one, and whether a yes leads to more.
        self.open = self.halved = False
        self.either = ()  # the cards of the request read last that an effect can have Normal Summoned as well as Set

    def code(self, cid):
        code = self.cards.md.get(cid, 0) if cid else 0
        need(not cid or self.cards.idx(code), "unknown_md_id")
        return code

    # The board -------------------------------------------------------------------------------------------------------
    def board(self, raw, base, opened=()):
        """The frame's board. opened: the cards of the other seat's hand that it holds open to this one, each its place
        and Master Duel's number (the facts' "hand"). The plugin's board leaves them out, and a choice may be among them."""
        me, counts = raw["my_player"], raw["counts"]
        there, codes, down = {}, {}, {}
        shown = {(1 - me, HAND, i): self.code(cid) for i, cid in opened}
        need(len(shown) == len(opened) and all(s[2] < counts[1 - me][HAND] and code for s, code in shown.items()), "an opened hand's cards")
        for x in raw["cards"]:
            s = slot([x["player"], x["locate"], x["index"]])
            hidden = not x["face_up"] and (s[0] != me or s[1] == BANISHED)
            need(s not in there and s[2] < counts[s[0]][s[1]] and (s[0] == me or not (hidden and x["card_id"])), "a card's place")
            there[s], codes[s] = x, 0 if hidden else self.code(x["card_id"])
            if hidden and x["card_id"]:
                down[s] = self.code(x["card_id"])
        rows, refs = [], {}
        for p in (me, 1 - me):
            for z in (DECK, HAND, *range(HAND), GRAVE, BANISHED, EXTRA):
                closed = z == DECK or p != me and z in (HAND, EXTRA)
                for i in range(min(1, counts[p][z]) if z < HAND else counts[p][z]):
                    s = p, z, i
                    if closed:
                        rows.append(card_row(self.cards, dict(face_up=False), shown.get(s, 0), s, me))
                        if z == DECK and p != me:  # as the native rows have it
                            rows[-1][5] = 0
                        if s in shown:
                            refs[s], codes[s] = len(rows), shown[s]
                        continue
                    need(s in there, "a card the board leaves out")
                    rows.append(card_row(self.cards, there[s], codes[s], s, me))
                    refs[s] = len(rows)
                    for _ in range(there[s].get("overlay", 0) if z < 7 or z == EXTRA else 0):
                        under = np.zeros(CARD_COLS, np.uint8)
                        under[2:7] = ZONES[z], z + 1 if z < 7 else 0, p ^ me, POSITIONS.index(5), 1
                        rows.append(under)
        need(0 < len(rows) <= 255 and len(refs) == len(there) + len(shown), "the number of cards")
        rows, g = np.stack(rows), np.zeros(GLOBAL_COLS, np.uint8)
        need(0 <= raw["phase"] < len(MD_PHASE), "a phase")
        turn, phase = raw["turn"] - base + 1, MD_PHASE[raw["phase"]]
        g[:4] = *split16(raw["lp"][me]), *split16(raw["lp"][1 - me])
        g[4:8] = min(turn, 16), (8 if phase == 128 else phase).bit_length() - 1, me == 0, raw["turn_player"] == me
        for side, p in enumerate((me, 1 - me)):
            g[8 + 7 * side:15 + 7 * side] = [((rows[:, 2] == z) & (rows[:, 4] == side)).sum() for z in range(1, 8)]
            hand = counts[p][HAND]
            g[133 + 4 * side:137 + 4 * side] = 1, 6, hand, max(0, hand - 6)
        return Board(me, turn, phase, rows, refs, codes, down, g)

    # The menu --------------------------------------------------------------------------------------------------------
    def read(self, said, main, base=0):
        """The request "said" as the unified view's prompt (Read); main: the seat's own recipe, base: the turn the duel began
        with. Its answer goes to answered(), which says whether this same request has to be read once more."""
        frame = said["frame"]
        raw, window, kind, rows, bounds = (frame[k] for k in ("board", "window", "subtype", "choices", "selection"))
        need(rows and len({(a["api"], *a["args"]) for a in rows}) == len(rows), "the rows")
        placing = said["facts"].get("placing") or {}
        told = [view for view, *_ in said["facts"].get("log", ())]
        if "RunSpSummon" in told or "ChainSet" in told:
            self.materials = None  # the summon they were chosen for is over; a lasting effect may apply (CardHappen) within it
        if any(view in ENDS for view in told):
            self.procedure = False  # so is the summon whose procedure asked for cards: a later choice is not one of its
            self.commanded = 0
        raw, attached = self.attach(raw, placing.get("at")) if (window, kind) in PLACES and self.materials else (raw, ())
        board = self.board(raw, base, said["facts"].get("hand") or ())
        board.attached = attached
        acting = self.acting = self.cards.md.get((said["facts"].get("activating") or {}).get("card", 0), 0)
        self.swaps = {code for x in self.instead.values() if acting in x["by"] for code in x["field"]}
        join, self.join, self.turn = self.join, None, raw["turn"]
        joined = self.joins(window, kind, rows, said["facts"], board, raw, main) or self.typed(window, kind, rows, said["facts"], board, raw)
        self.joining = joined and joined[2]
        repeated, self.open = self.open, False
        halves = self.halves(window, kind, rows, said["facts"], repeated)
        self.halved, both = halves[1:] if halves else (False, {})
        if halves:
            answers = halves[0]
            kind, rows = 3, [dict(api="dialog", args=[k], card_id=0, text_id=1) for k in (1, 0)]
        if joined:  # the question and the choice after it, as the one choice of YGOPro's
            rows, answers, _, deck = joined
            window, kind, bounds = "RunList", LIST, dict(min=1, max=1, count=len(rows), multi=False, picked=[])
            if rows[0]["api"] == "target":
                window, kind, bounds = "WaitInput", 8, None
        # Master Duel asks for an unused zone with the window that aims at a card: its targets are places without a card.
        aims = [a for a in rows if window == "WaitInput" and kind == 9 and a["api"] == "target"]
        zones = bool(aims) and not any(a["card_id"] or tuple(a["args"][:3]) in board.refs for a in aims)
        # The effects of the seat that are triggered together are YGOPro's window of the chain, not cards to choose.
        text = (said["facts"].get("said") or {}).get("text")
        triggers = window == "RunList" and text in TRIGGERED and all(a["api"] == "pass" or a["text_id"] >> 16 for a in rows)
        whose = window == "RunList" and kind == WHOSE and not triggers and self.whose(rows, said["facts"])
        summons = window == "WaitInput" and kind == 6 and self.summons(rows, repeated)
        closing = self.closes(window, kind, rows, summons, said["facts"])
        sole = self.sole(rows, said["facts"], triggers)
        # Such a list of cards that all have to be picked asks for their order alone, as YGOPro's sort does.
        sorts = window == "RunList" and text == ORDER and bool(bounds) and 1 < bounds["count"] == bounds["min"] == bounds["max"]
        # What the seat's yes has just opened as an effect resolves, Master Duel lets it leave again, which takes the yes back
        # and asks the question again: a list by its row that ends it with no card, a choice on the field or in the hand by
        # its pass. YGOPro asks the question and then for the cards outright: one at least, and no way back. An effect
        # replacing destruction can apply outside a chain. Its pick names the source just accepted with SelectEffectYesNo.
        # Returning would ask the same question again. A summon the seat commanded keeps its cancel on tributes. A few
        # scripts have that way back as an effect resolves too, and a seat of the unified view is not given it there:
        # duel_env.h no_way_back/v1.
        # So with the cards that the option the seat has just chosen in a dialog asks for: Master Duel shows a way out of
        # their choice, YGOPro asks for the option and then for the cards (c45041488.lua: SelectOption, then a Select of
        # one; k24 game-26 seat 0 requests 921 and 922).
        applying = (window, kind) == ("WaitInput", 8) and self.accepted and said["facts"]["ask"][2] == self.accepted
        opened = self.yes and bool(said["facts"].get("resolving") or applying) and not said["facts"].get("log")
        back = opened and window == "RunList" and bool(bounds) and not bounds["min"] and not bounds["picked"]
        chose = self.chose and not said["facts"].get("log")
        held = window == "WaitInput" and (opened and kind in OPENED or chose and kind == 8)
        # A choice asked card by card: the cards picked in its requests before this one, how many of them have left their
        # places since, and whether this request's pass ends it.
        earlier, gone, ends = self.pieces(window, kind, rows, bounds, said["facts"], raw, bool(joined or whose or triggers or sorts))
        again = self.again(window, kind, rows, said["facts"], raw)
        self.further = again is not None
        if self.further:  # the monsters picked before have all been summoned, and this request's pass ends the choice
            earlier, gone, ends = again, len(again), True
        left = [] if ends else self.later(window, kind, rows, zones or whose or held or closing is not None, raw, said["facts"], back)
        self.opened = bool((back or held) and left)
        # Master Duel has the Pendulum Summon as a command of either scale, YGOPro as one of the left scale's alone
        # (procedure.lua PendCondition): the right scale's row is the left one's, and an answer with it is one with that.
        scale = {a["args"][1]: i for i, a in enumerate(rows) if window == "WaitInput" and a["api"] == "command"
                 and a["args"][0] == raw["my_player"] and a["args"][1] in SCALES and a["args"][2:] == [0, 2]}
        same = {scale[SCALES[1]]: scale[SCALES[0]]} if len(scale) == 2 else {}
        # What a time offers is told by its card alone, and a triggered effect by its card and place, also where it was triggered
        # twice: of two that tell the same of themselves the first stands for both.
        offers = {}
        for i, a in enumerate(rows):
            if a["api"] == "command" and a["args"][1] == NOWHERE or triggers and a["api"] == "list":
                first = offers.setdefault((a["card_id"], a["text_id"], *(a.get("candidate_slot") or ())), i)
                if first != i:
                    same[i] = first
        # Which monster an effect has the seat summon, and then how it comes, where it can be either (summons()).
        ways, self.either = {}, ()
        for i, a in enumerate(rows if summons else ()):
            ways.setdefault((a["api"], *a["args"][:3]), []).append(i)
        if summons == 15:
            self.either = {slot(at[1:]) for at, rows_ in ways.items() if len(rows_) > 1}
            same = {i: rows_[0] for rows_ in ways.values() for i in rows_[1:]}
        elif repeated and summons:
            left = [i for i in range(len(rows)) if i not in ways[("command", *self.last[6][:3])]]
        aliases = self.phase_aliases(rows,raw,said["facts"]) if window == "WaitInput" and kind in (4,5) else {}
        shown = [i for i in range(len(rows)) if i not in left and i not in same and i not in aliases]
        if window == "RunList" and kind in NAMES:
            # YGOPro's rows of a name to declare are in the order of the catalog (announce_law.h by_id). The request's are in
            # the order of Master Duel's numbers: the engine's own order, of the deck's cards, would be the deck's.
            shown.sort(key=lambda i: self.cards.idx(self.code(rows[i]["card_id"])))
        rows = [rows[i] for i in shown]
        chosen = [*self.picked, self.last_pick] if self.last and self.last[5] == "pick" else []
        bounds = None if whose or triggers else dict(bounds, min=1) if back else bounds
        need([x[0] for x in chosen] == (bounds or {}).get("picked", []), "the cards picked")
        # The monsters of a Pendulum Summon are one choice of YGOPro's, asked of the unified view's seat in Master Duel's two
        # parts (duel_env.h summon_parts/v1): the hand's part has the Extra Deck's picks among its own.
        before = self.before if self.part(window, rows, text, joined) == "hand" else earlier
        chosen = [*before, *chosen]
        self.raw, self.asking, groups = raw, said["facts"].get("asking") or {}, np.zeros((5, 8), np.uint8)
        self.told, self.sentence = words(said["facts"].get("said")), sentence(said["facts"])
        # "Select another card?" comes between the targets of one choice, and again when the seat then picks none. YGOPro has it
        # as a row that ends the choice.
        self.more = self.another and self.last[1] == ACTIVATE or ends
        # It follows the target at once: once a link has begun or begun to resolve since, the words are another question's.
        # Whether to summon another monster follows the summon of the one picked before (again()).
        since = any(view in ("ChainSet", "ChainRun", "ChainEnd") for view, *_ in said["facts"].get("log", ()))
        summoned = bool(self.placed) and self.asking.get("text") == SUMMON_ANOTHER
        self.another = (window == "RunDialog" and kind == 3 and self.asking.get("text") in ANOTHER and bool(self.last)
                        and (self.last[5] in ("target", "pass") or summoned) and not since)
        for j, (_, s, code) in enumerate(chosen[:8]):
            # A card picked in an earlier request of the choice may have gone on already (a monster summoned as it is picked).
            if s is not None and j >= gone and (j >= len(earlier) or before is not earlier or board.sees(s) == code):
                need(board.sees(s) == code, "a picked card changed")
                groups[4, j] = board.refs[s]
        low, high = (bounds["min"], bounds["max"]) if bounds and kind not in NAMES else (0, 0)  # YGOPro's names to declare have none
        if window == "RunList":
            rows = self.backs(rows, board, {s for _, s, _ in chosen})
        actions = [self.option(window, kind, a) for a in rows]
        stances = None
        if window == "RunDialog" and kind == 10:
            face_down = self.source and self.cards.art.get(self.source[1], self.source[1]) in self.face_down
            offered = tuple(sorted(a["args"][0] for a in rows))
            stances = dict(zip(offered, (FACE_DOWN if face_down else STANCES).get(offered, ())))
        parent = self.asks(board, actions) if window == "RunDialog" and kind == 6 else None
        menu, semantic = np.zeros((len(rows), MENU_COLS), np.uint8), []
        for a, x in zip(actions, menu):
            semantic.append(self.row(window, kind, a, x, board, zones, whose, stances, parent, sorts, summons, 12 if sole else 16 if triggers else 0))
        n, ends = len(chosen), [menu[:, 5].any(), (menu[:, 1] == CANCEL).any()]
        menu[:, 3] = np.isin(menu[:, 0], [MESSAGES.index(15), MESSAGES.index(25)])
        menu[:, 4], menu[:, 7:14], menu[:, 34] = min(n, 15), [n < low, *ends, min(low, 255), min(high, 255), n, 0], (groups[4] > 0).sum()
        menu[menu[:, 2] == 3, 29] = min(15, board.global_[136])
        # YGOPro has no rows that only open the list of a pile.
        keep = [i for i, a in enumerate(rows) if not (a["api"] == "command" and a["args"][1] in (GRAVE, EXTRA) and not a["args"][2])]
        need(keep, "nothing to choose")
        menu, semantic = menu[keep], [semantic[i] for i in keep]
        board.global_[121:133] = *menu[0, [0, 3, 4, 10, 11, 13, 12, 8, 9, 7, 23]], min(len(menu), 255)
        data = dict(prompt=window, subtype=kind, selection=bounds, me=board.me, turn_player=raw["turn_player"], counts=raw["counts"],
                    cards=raw["cards"], own_deck=dict(main=main), actions=[actions[i] for i in keep], closing=None if self.early else closing)
        if earlier and before is earlier:  # the choice goes on: its purpose is the one it began with
            data.update(goes_on=True)
        if self.step(window, kind, rows, raw, said["facts"]):  # the picks on the field before this one are members of it
            data.update(step=True)
        if joined:  # the cards that pay from the deck: the converter holds the rows of them against what it knows of the deck
            data.update(joined=deck)
        if joined or halves:
            shown = answers
        rule = None
        if join:  # Master Duel's own choice after the question: the seat has made it
            rule = self.follows(join, window, kind, rows, bounds)
        if window == "RunDialog" and kind == 4 and sorted(a["args"] for a in rows) == [[0], [1]] and all(a["text_id"] == CHAIN for a in rows):
            # A window the seat leaves without a command comes back as this question (LEFT in what is asked), at once and for as
            # long as it says yes: no is what ends it, as the cancel of YGOPro's window does. A room's server goes on instead,
            # and what comes then with nothing logged is the next window.
            left = self.left and not said["facts"].get("log") and said["facts"]["ask"][3] & LEFT
            rule = next(i for i, a in enumerate(rows) if a["args"] == [int(not left)])
        if self.another:
            rule = next(i for i, a in enumerate(rows) if a["args"] == [int(self.last[5] != "pass")])
        if summons == 19:
            data.update(placing=dict(card=rows[0]["card_id"], at=rows[0]["args"][:3]))
            rule = 0 if len(rows) == 1 else None
        if sole:
            data.update(asking=sole)
        self.now = Read(data, board, menu, groups, semantic, chosen, [shown[i] for i in keep], rule, len(before), {**same, **both}, self.pendulum if window == "RunList" else None)
        self.now.aliases = aliases
        return self.now

    @staticmethod
    def phase_aliases(rows,raw,facts):
        """The field button and a compulsory phase entry can activate the
        same instance and effect. Keep the phase command with its timing
        and forced bit. Genuine repeated triggers still use Read.same.
        """
        forced, texts = facts.get("forced"),facts.get("texts")
        if not forced or not texts or len(texts) != len(rows):
            return {}
        # Count every raw occurrence, including a cost or expiry sharing
        # the text. An alias must never point into a Read.same group.
        occurrences = Counter((a["text_id"],a["card_id"],*(a.get("candidate_slot") or ()))
                              for a in rows if a["api"] == "command" and a["args"][1] == NOWHERE)
        me, phases, direct = raw["my_player"],{},{}
        for i,(action,words) in enumerate(zip(rows,texts)):
            if (action["api"] != "command" or len(action["args"]) != 4 or not words
                    or len(words) > 2 or any(words[1:]) or type(words[0]) is not int
                    or (words[0] >> 16) + 1 < 10 or words[0] & 0xffff != action["card_id"]
                    or (facts.get("opens") or {}).get(str(i))):
                continue
            p,z,k,cmd = action["args"]
            if p != me or cmd != 3:
                continue
            if z == NOWHERE:
                slot = action.get("candidate_slot")
                if (action.get("phase_item") != WAITS or action["text_id"] != words[0]
                        or not slot or len(slot) != 3 or slot[0] != me or not 0 <= slot[1] < HAND or slot[2]
                        or occurrences[(words[0],action["card_id"],*slot)] != 1):
                    continue
                phases.setdefault((slot[1],words[0]),[]).append(i)
            elif (0 <= z < HAND and not k and "phase_item" not in action and not action.get("text_id")
                  and any(card["player"] == me and card["locate"] == z and not card["index"]
                          and card["face_up"] and card["card_id"] == action["card_id"] for card in raw["cards"])):
                direct[z,words[0]] = i
        return {direct[key]:parts[0] for key,parts in phases.items()
                if len(parts) == 1 and key in direct and parts[0] in forced and direct[key] not in forced}

    @staticmethod
    def sole(rows, facts, triggers):
        """The question about an effect that is triggered or waits for this time, as Master Duel's of one are told ("asking"), where that
        effect is all there is to choose and need not be activated; None for any other request. YGOPro asks about one such effect by yes
        and no unless links wait, and about more in its window (processor.cpp process_point_event, process_phase_event)."""
        a = next((a for a in rows if a["api"] != "pass"), None)
        waits = triggers and any(x["state"] == 0 for x in facts.get("chain") or ())
        if a is None or len(rows) != 2 or rows[0]["api"] == rows[1]["api"] or waits or facts.get("forced") or not (triggers or a.get("phase_item") == WAITS):
            return None
        return dict(text=0, mix=[], card=a["card_id"], at=a.get("candidate_slot"), effect=(a["text_id"] >> 16) + 1)

    def halves(self, window, kind, rows, facts, repeated):
        """The rows a dialog with a card's two things to do is answered with by yes and by no (HALVES), whether a yes leads to
        the question for the other one too, and then the row of both, which begins with that yes as the first thing's does.
        None for any other request. repeated: the first of its questions was answered yes."""
        resolving = next((x["card"] for x in facts.get("chain") or () if x["number"] == facts.get("resolving")), 0)
        if window != "RunDialog" or kind != 6 or len(rows) < 2 or self.cards.md.get(resolving, 0) not in HALVES:
            return None
        at = {a["args"][0]: i for i, a in enumerate(rows)}
        need({*at} == {*range(len(rows))} and len(rows) <= 3, "the things to do")
        need(not repeated or len(at) == 3, "the other thing to do")
        return ([at[2], at[0]], False, {}) if repeated else ([at[0], at[1]], len(at) == 3, {at[2]: at[0]} if len(at) == 3 else {})

    def part(self, window, rows, text, joined):
        """Which part of a Pendulum Summon a request asks for, None for any other request. Master Duel lists the monsters
        of the Extra Deck and then those of the hand; a list's row of no card ends its part, and no monster in either takes
        the summon back. The summon is known by its command, as in YGOPro, and not by its lists' texts, which other lists
        have too: one an effect performs is read as any two lists until it has been seen."""
        lists = window == "RunList" and not joined
        if not self.pendulum or not lists:
            if not (self.pendulum == "command" and window == "RunDialog"):  # a question of the summon's own may come before its lists
                self.pendulum, self.before = None, []
            return None
        part = PARTS.get(text)
        need(part, "a Pendulum Summon's list")
        need(text != 151 or self.pendulum != "command", "the hand's list without the Extra Deck's")
        need(not (self.pendulum == "hand" and part == "extra"), "the Extra Deck's list after the hand's")
        zones = {a["candidate_slot"][1] for a in rows if a["api"] == "pick" and a.get("candidate_slot")}
        need(zones <= {EXTRA if part == "extra" else HAND}, "a Pendulum Summon's monsters")
        if part == "extra":
            self.before = None  # until the part's own row has ended it
        need(self.before is not None or part == "extra", "the hand's list before the Extra Deck's was ended")
        self.pendulum = part
        return part

    def number(self, code):
        """Master Duel's number of a card, the lowest of several."""
        if self.numbers is None:
            self.numbers = {}
            for cid, card in sorted(self.cards.md.items(), reverse=True):
                self.numbers[card] = cid
        need(code in self.numbers, "a card without a number")
        return self.numbers[code]

    def joins(self, window, kind, rows, facts, board, raw, main):
        """The one choice YGOPro makes of a cost that another card lets pay from the deck, where Master Duel asks whether to
        use that card's effect and then for a card of the deck (yes) or of the hand and the field (no): a list's rows of all
        those cards, for each the row of the question it is answered with, and the cards either answer leaves. None for
        any other request.

        The cards of the hand and the field are on the board; one of the Spell & Trap Zones goes in place of the cost once
        a turn by its name. Those of the deck are what the recipe has left of them without the seat's own cards it sees
        elsewhere, which is sure only where that leaves as many cards as the deck has: else the request is refused (exact), as it
        is when Master Duel's own choice after the answer has other cards (follows())."""
        asking = facts.get("asking") or {}
        entry = self.instead.get(self.cards.md.get(asking.get("card", 0), 0)) if (window, kind) == ("RunDialog", 3) else None
        text = next((v for k, v in asking.get("mix", ()) if k == 1), 0) if asking.get("text") == 1 else asking.get("text")
        if not entry or text != USE or asking.get("effect") or self.cards.md.get((facts.get("activating") or {}).get("card", 0), 0) not in entry["by"]:
            return None
        need(sorted(a["args"] for a in rows) == [[0], [1]], "a question's answers")
        no, yes = (next(i for i, a in enumerate(rows) if a["args"] == [x]) for x in (0, 1))
        me, there = board.me, {}
        for x in raw["cards"]:
            s, code = (x["player"], x["locate"], x["index"]), board.codes.get((x["player"], x["locate"], x["index"]), 0)
            held = s[1] == HAND and code and self.cards.stats[code][0] & entry["hand"]
            lies = 7 <= s[1] < HAND and x["face_up"] and code in entry["field"] and self.spent.get(code) != self.turn
            if s[0] == me and (held or lies):
                there[s] = x["card_id"], code
        if facts.get("cost_prompt") is True and "cost_slots" not in facts:
            # No exact preview. Keep the original dialog and let its
            # actual follow-up supply the ordinary or replacement menu.
            return None
        if "cost_slots" in facts:
            # A card's printed ability to pay a cost is not sufficient.
            # The private rules engine must also offer its actual slot.
            slots = facts["cost_slots"]
            need(facts.get("cost_prompt") is True and isinstance(slots,list) and slots
                 and all(isinstance(x,list) and len(x)==2 and all(type(v) is int for v in x)
                         and (me,*x) in there for x in slots)
                 and len({tuple(x) for x in slots})==len(slots), "the current cost menu")
            there = {(me,*x):there[(me,*x)] for x in slots}
        left = Counter(main)
        mine = [code for s, code in board.codes.items() if s[0] == me] + list(board.down.values())
        mine += [self.cards.md.get(cid, 0) for f in facts.get("field", ()) if f["at"][0] == me for cid in f.get("under", ())]
        left.subtract(Counter(code for code in mine if code in left))
        if min(left.values(), default=0) < 0 or sum(left.values()) != raw["counts"][me][DECK]:
            need(not self.exact, "the own deck")
            return None  # a card of it went where the seat has not seen it: the question is asked as Master Duel asks it
        deck = sorted((code for code in left.elements() if code in entry["deck"]), key=self.cards.idx)
        need(there or deck, "nothing to choose")
        listed = [dict(api="list", args=[0], card_id=cid, text_id=0, candidate_slot=list(s)) for s, (cid, _) in sorted(there.items())]
        listed += [dict(api="list", args=[0], card_id=self.number(code), text_id=0, candidate_slot=None, own_deck_candidate=True) for code in deck]
        listed = [dict(a, args=[j]) for j, a in enumerate(listed)]
        cards = {yes: Counter(deck), no: {s: code for s, (_, code) in there.items()}}
        return listed, [no] * len(there) + [yes] * len(deck), cards, sorted(entry["deck"])

    def typed(self, window, kind, rows, facts, board, raw):
        """The first card of a group of one type (TYPED), where Master Duel asks for the type before it: a card of any type
        offered, each answered with its type's option (u47 game-119 seat 1 requests 1523 to 1526). YGOPro lists the cards of
        all those types, and the first one picked says which (c65861210.lua: SelectSubGroup). Where the types offered are not
        those the seat's cards fill as they are counted here, the question is read as Master Duel asks it. None for any other
        request."""
        link = next((x for x in facts.get("chain") or () if x["number"] == facts.get("resolving")), dict(card=0))
        least, texts = TYPED.get(self.cards.md.get(link["card"], 0)), [a["text_id"] for a in rows]
        if not least or (window, kind) != ("RunDialog", 6) or len(rows) < 2 or not {*texts} <= KINDS.keys():
            return None
        found = {bit: {} for bit in KINDS.values()}
        # The live field marks a Continuous Spell (1) or Trap (2)
        # independently of the printed card type. A monster placed in
        # the back row can currently be either.
        continuous = {tuple(x["at"]): x.get("lasting") for x in facts.get("field", ())}
        for x in raw["cards"]:
            s, itself = (x["player"], x["locate"], x["index"]), (link["player"], link["zone"], link["card"])
            if s[0] == board.me and (s[1] == HAND or s[1] < HAND and x["face_up"]) and (*s[:2], x["card_id"]) != itself:
                bits = self.cards.stats[board.codes[s]][0]
                kind = 1 if s[1] < 7 or s[1] == HAND and bits & 1 else bits & 4 or 2
                if 7 <= s[1] < HAND:
                    kind = {1: 2, 2: 4}.get(continuous.get(s[:2]), kind)
                found[kind][s] = x["card_id"], board.codes[s]
        if {bit for bit, cards in found.items() if len(cards) >= least} != {KINDS[text] for text in texts}:
            return None
        listed = sorted((s, cid, i) for i, text in enumerate(texts) for s, (cid, _) in found[KINDS[text]].items())
        cards = {i: {s: code for s, (_, code) in found[KINDS[text]].items()} for i, text in enumerate(texts)}
        return [dict(api="target", args=[*s, 0], card_id=cid, text_id=0) for s, cid, _ in listed], [i for *_, i in listed], cards, []

    def follows(self, join, window, kind, rows, bounds):
        """The row that answers Master Duel's own choice after a question joined with it: the card the seat picked. Its cards
        must be those the joined choice had for the answer."""
        cards, (code, at) = join
        if at is None:
            need(window == "RunList" and bounds and bounds["min"] == bounds["max"] == 1 and not bounds["picked"]
                 and all(a["api"] == "list" and a.get("own_deck_candidate") for a in rows)
                 and Counter(self.code(a["card_id"]) for a in rows) == cards, "a joined choice's cards")
            return next(i for i, a in enumerate(rows) if self.code(a["card_id"]) == code)
        need(window == "WaitInput" and kind in (8, 9) and all(a["api"] == "target" for a in rows)
             and {tuple(a["args"][:3]): self.code(a["card_id"]) for a in rows} == cards, "a joined choice's cards")
        return next(i for i, a in enumerate(rows) if tuple(a["args"][:3]) == at)

    def closes(self, window, kind, rows, summons, facts):
        """The monster whose summon by an effect this request is part of, its code or 0 for a Normal Summon: what comes once the
        seat has chosen what to summon, from its extra deck a choice of materials. None for any other request. YGOPro performs
        such a summon when the link has resolved, and by then there is no way back out of it. Where the effect has the seat
        choose the materials (c30581601.lua: xp14 game-1 seat 1 requests 422 to 426) the link resolves until they are chosen
        (early), and there is no way back either."""
        if any(view in ("RunSummon", "RunSpSummon", "CardSet", "ChainEnd", "ChainRun", "ChainSet") for view, *_ in facts.get("log", ())):
            self.called = None
        listed = [a.get("candidate_slot") or (0, 0) for a in rows if a["api"] in ("list", "pick")]
        extra, self.extra = self.extra, bool(listed) and all(z == EXTRA for _, z, *_ in listed)
        link = next((x["card"] for x in facts.get("chain", ()) if x["number"] == facts.get("resolving")), 0)
        kinds = self.summoning.get(self.cards.md.get(link, 0), 0) if link else 0
        if not kinds:
            self.called = None
        elif summons:
            self.called = 0 if kinds & 1 else None
        elif extra and self.last[2] and (window, kind) in MATERIALS and kinds & 2:  # not an effect's own summon, as a Fusion Summon
            self.called = self.last[2]
        elif self.extra:
            self.called = None
        form = self.cards.stats[self.called][0] if self.called else 0
        self.early = (window, kind) in MATERIALS and any(form & type_ and kinds & bit for type_, bit in CHOSEN)
        return None if summons else self.called

    def summons(self, rows, repeated):
        """How YGOPro asks what Master Duel does as an effect lets the seat Normal Summon or Set a monster, with a row for each
        of the two: which of several cards (15), and then of one that can be both its position (19: repeated, or that card is
        alone), or nothing when it can be one of the two alone."""
        cards = [tuple(a["args"][:3]) for a in rows if a["api"] == "command"]
        need(cards and all(a["args"][3] in SUMMONS for a in rows if a["api"] == "command"), "a summon by an effect")
        return 19 if repeated or len(cards) == len(rows) and len(set(cards)) == 1 else 15

    def attach(self, raw, at):
        """The board with the materials chosen for an Xyz Summon under the monster, which is still in the extra deck, as YGOPro
        has them when it asks for its zone and its position. Master Duel attaches them once both are chosen. Both take them by
        their zones, whatever the order they were chosen in (card.cpp xyz_overlay)."""
        me, zones = raw["my_player"], sorted(z for z, _ in self.materials)
        if not at or tuple(at[:2]) != (me, EXTRA):
            return raw, ()
        there = {c["locate"]: c for c in raw["cards"] if c["player"] == me and c["locate"] in zones}
        need(len(there) == len(zones) and all(self.code(there[z]["card_id"]) == code for z, code in self.materials), "a material changed")
        counts = [list(x) for x in raw["counts"]]
        under = sum(counts[me][z] for z in zones)
        for z in zones:
            counts[me][z] = 0
        cards = [dict(c, overlay=under) if [c["player"], c["locate"], c["index"]] == list(at) else c for c in raw["cards"]
                 if c["player"] != me or c["locate"] not in zones]
        return dict(raw, counts=counts, cards=cards), tuple((z, there[z]["card_id"]) for z in zones)

    def backs(self, rows, board, taken):
        """A face-down field card is public by its zone alone. An anonymous
        banished group uses the order of the backs in that pile."""
        used = set(taken)
        used.update(tuple(a["candidate_slot"]) for a in rows if a.get("candidate_slot"))
        def concealed(s):
            return (s in board.refs and board.codes.get(s) == 0
                    and board.rows[board.refs[s] - 1][5] == POSITIONS.index(8))
        free = (s for s in board.refs if s[:2] == (1 - board.me, BANISHED) and s not in used and concealed(s))
        out = []
        for action in rows:
            at = action.get("candidate_pile")
            if action["api"] in ("list", "pick") and at and not action.get("candidate_slot"):
                if at == [1 - board.me, BANISHED]:
                    action = dict(action, candidate_slot=next(free, None))
                elif (not action["card_id"] and len(at) == 2 and all(type(v) is int for v in at)
                      and at[0] == 1 - board.me and 0 <= at[1] < HAND):
                    position = (*at, 0)
                    need(position not in used and concealed(position),
                         "a face-down field candidate must identify exactly one public slot")
                    used.add(position)
                    action = dict(action, candidate_slot=list(position))
            out.append(action)
        return out

    def whose(self, rows, facts):
        """Whether a list asks which card's effect is activated: that of the card just commanded, or of one that gives it an
        effect. Lists of other cards have the same number."""
        if not self.last or self.last[5] != "command" or self.last[6][-1] != 3 or facts.get("log"):
            return False
        _, _, code, origin, _, _, args = self.last
        gives = {x for f in facts["field"] if f["at"] == list(args[:2]) for x in f.get("effects", ())}
        return all(a["api"] == "pass" or a["card_id"] in gives or self.code(a["card_id"]) == code for a in rows)

    def pieces(self, window, kind, rows, bounds, facts, raw, other):
        """What a request is of a choice Master Duel asks card by card, each card in a request of its own that shows nothing
        picked: the cards picked in its requests before this one, how many of those have left their places since, and
        whether this request's pass ends the choice. other: the list is read as something else.

        YGOPro asks such a choice as one group: after each pick it shows the cards picked, and from the fewest on a row that
        finishes. Master Duel asks for the first card in a list that must be answered and for each further one in a list
        that may be left (its kinds from 39): "1 or 2 of them" (u41 game-71 seat 0 requests 583 and 587, of 83232904;
        game-19 seat 0 requests 1718 and 1719, of 16922142). A monster so picked is summoned before the next is asked for.
        The materials of a Fusion Monster that takes a varying number of them (VARIED) it asks for in lists and on the field
        that may all be left: before the fewest are picked that takes the seat back to the Fusion Monsters (later()), from
        then on it performs the summon with those picked (k17 game-86 seat 0 requests 2566 to 2571, u39 game-105 seat 1
        requests 1386 to 1390). The request does not say which: the picks are counted, and the fewest come from the table.
        That is how it asks where the number is all the procedure rules (the table's monsters). Where the materials are of
        several parts it asks for one of each part so, with only cards that fill a part not yet filled, and then for the
        rest at once: on the field with its own row that finishes, elsewhere in a list of none to all of them. A material
        the effect prescribes (its own card: c87814728.lua) it asks for first, alone in its request, and then for the others
        among other cards (u47 game-112 seat 0 requests 88 to 91). YGOPro's group has it among its picks from the start.

        A group of cards under a condition on the whole of it (Group.SelectSubGroup: three with different names) it asks for
        in a list for each card, all of one kind: lists that have to be answered (u47 game-101 seat 1 requests 1005 to 1007,
        of 24088928), or lists that may each be left (k25 game-56 seat 0 requests 950 to 952, of 65541655's own summon).
        YGOPro shows the cards picked so far and has a way out before the first alone (later()). Two cards a script chooses
        one after the other are asked the same way and are two choices of YGOPro's (c25274141.lua): the cards whose
        scripts choose such a group are the table's (groups), and it is one choice while its lists follow one another
        (answered())."""
        link, spoken = facts.get("resolving") or 0, words(facts.get("said"))
        if self.series and (raw["turn"] != self.series["turn"]
                            or any(view in ("ChainSet", "ChainRun", "ChainEnd") for view, *_ in facts.get("log", ()))):
            self.series = None
        single = (window == "RunList" and not other and bool(bounds) and bounds["min"] == bounds["max"] == 1
                  and not bounds["multi"] and not bounds["picked"] and kind not in NAMES)
        fused = bool(link) and spoken in FUSED and (single or (window, kind) == ("WaitInput", 8))
        self.piece = None
        if not fused and not (single and spoken):
            if (bool(link) and spoken in FUSED and window == "RunList" and not other and bool(bounds) and bounds["multi"]
                    and self.series and self.series["key"] == (link, FUSED)):
                # The materials beyond those the monster has to have, asked in one list of which any number may be picked
                # (3410461 by 71490127: the first two each in a list of their own, the second the named card alone where
                # the first was not it). The ones picked before are of the choice, as in YGOPro's group.
                return self.series["picks"], 0, False
            return [], 0, False
        key = link, FUSED if fused else spoken
        going, step = self.series if self.series and self.series["key"] == key else None, False
        if fused:
            ends = spoken == VARIED and going is not None and 0 < self.fewest.get(going["monster"], 0) <= len(going["picks"])
        else:
            ends = going is not None and going["open"] and 39 <= kind <= 71
            # A group chosen under a condition on the whole of it: each further card in the next list. The card picked
            # before may have gone where the group goes already (38776201 adds each card to the hand as it is picked: u47
            # game-119 seat 1 requests 809 to 813), so what is logged does not tell; that its lists follow one another
            # does (answered()).
            step = going is not None and not ends and going["grouped"]
            going = going if ends or step else None
        ends = ends and 0 < sum(a["api"] == "pass" for a in rows) < len(rows)
        self.series = going
        self.piece = dict(key=key, going=going, fusion=bool(link) and spoken == FUSION and not fused, open=kind < 39,
                          grouped=not fused and self.grouped(facts), step=step)
        if not going:
            return [], 0, ends
        return going["picks"], 0 if fused or step else len(going["picks"]), ends

    def again(self, window, kind, rows, facts, raw):
        """The monsters picked before in a choice that Master Duel asks one by one where the monsters are, each summoned
        before the next is asked for: None for any other request.

        85523502 summons one to three monsters of the hand: YGOPro asks for them as one group and then places them
        (c85523502.lua: SelectMatchingCard of 1 to 3, SpecialSummon of the group). Master Duel asks for one in the hand,
        summons it, asks "Special Summon another monster?", and after a yes for the next with a pass that brings the
        question back (u47 game-101 seat 0 requests 1895 to 1902; game-1 seat 1 requests 685 to 688). The question is
        answered yes after a summon and no after the pass (read()), and the request after the yes is the group's next
        card: told with the text of the first, with the cards picked before as its members and its pass the row that
        finishes, as YGOPro shows a group from its fewest on. The cards picked before are on the field by then, which
        YGOPro's are not until all are picked: the order of the questions is Master Duel's."""
        link, since = facts.get("resolving") or 0, any(view in ("ChainSet", "ChainRun", "ChainEnd") for view, *_ in facts.get("log", ()))
        if self.placed and (since or link != self.placed["link"] or raw["turn"] != self.placed["turn"]):
            self.placed = None
        self.link = link
        # The question, answered yes right before; not the one about another card to aim at, whose cards stay where they are.
        asked = self.asking.get("text") == SUMMON_ANOTHER and bool(self.last) and self.last[1] == ACTIVATE
        if not (self.placed and asked and (window, kind) == ("WaitInput", 8) and words(facts.get("said")) == self.placed["text"]):
            return None
        return self.placed["picks"] if 0 < sum(a["api"] == "pass" for a in rows) < len(rows) else None

    def grouped(self, facts):
        """Whether the card that acts chooses a group of cards under a condition on the whole of it (groups): the card that
        is activated, else the one whose link resolves, else the one the seat has commanded to summon by its procedure."""
        link = next((x["card"] for x in facts.get("chain", ()) if x["number"] == facts.get("resolving")), 0)
        return (self.acting or self.cards.md.get(link, 0) or self.commanded or None) in self.groups

    def later(self, window, kind, rows, committed, raw, facts, back=False):
        """The rows of Master Duel's cancel that YGOPro does not have: in the choice of an attack's target, in the choice of the
        materials of a Fusion Summon an effect performs, in the choice of a
        zone or of the card whose effect it is, for a summon an effect performs, in what the seat's yes opened as an effect
        resolves or the option it chose in a dialog asks for (committed), in a list
        that its own row ends with no card picked (the client shows a cancel beside that row; that row too where the list
        is what the seat's yes to a question opened: back), and in a choice of several cards on the field once one is
        picked. A step is a later one when nothing happened since a card was picked and it offers only cards offered then."""
        cancels = [i for i, a in enumerate(rows) if a["api"] == "pass"]
        if len(cancels) == len(rows):  # the only thing to do
            return []
        if any(a.get("phase_item") in DUE for a in rows) or facts.get("forced"):
            # What a phase has to have done, or an effect that has to be activated in it ("forced", by the row): Master Duel does all of it
            # by itself after a pass, in an order of its own, and YGOPro has no way out of its window (playerop.cpp select_chain).
            return cancels
        if self.piece and self.piece["step"]:
            # A further card of a group asked card by card (pieces()). YGOPro's group has its way out with nothing picked
            # alone (duel_env.h MSG_SELECT_UNSELECT_CARD).
            return cancels
        if window == "WaitInput" and kind == 8 and (facts.get("said") or {}).get("text") in ATTACKED:
            # YGOPro's seat does not take an attack back where its target is chosen: the way out would only repeat the
            # commands (duel_env.h MSG_SELECT_CARD), and the one target there is is no question.
            return cancels
        if (window == "RunList" or (window, kind) == ("WaitInput", 8)) and facts.get("resolving") and words(facts.get("said")) in FUSED:
            # The materials of a Fusion Summon an effect performs as it resolves: out of their list, or of their choice
            # on the field, Master Duel takes the seat back to the Fusion Monsters, back to the first material, or out of
            # the summon altogether (u39 game-10 seat 0 request 393, k17 game-86 seat 0 request 2568, k17 game-100 seat 0
            # request 2343, u40 game-101 seat 1 request 1412). YGOPro's seat has chosen the monster and goes on with its
            # materials (Duel.SelectFusionMaterial is not cancelable).
            return cancels
        if window == "RunList" and words(facts.get("said")) == DETACHED and self.last and self.last[5] == "target":
            # The materials of the monster the seat has just chosen to detach one from: out of their list Master Duel takes
            # it back to the choice of the monster (u41 game-126 seat 0 requests 572 to 575), and so does the list's own
            # row that ends it with no material picked (u46 game-93 seat 0 requests 1006 to 1011). YGOPro lists the
            # materials of every monster at once, and that list has no way out.
            return cancels + [i for i, a in enumerate(rows) if a["api"] == "multi" and not a["args"]]
        ends = [i for i, a in enumerate(rows) if a["api"] == "multi" and not a["args"]]
        if window == "RunList" and ends:
            # The list has its own row that ends it with no card picked, and YGOPro that row alone; and not even that one
            # where it would take the seat's yes back (back).
            return cancels + ends if back else cancels
        if committed:
            return cancels
        return cancels if self.step(window, kind, rows, raw, facts) else []

    def step(self, window, kind, rows, raw, facts):
        """Whether a pick on the field is a later step of the choice the last pick was of: nothing happened since, and it
        offers only cards offered then, or both are told with the same text and are picks of a group under a condition on the
        whole of it (groups), which Master Duel asks kind by kind in its own order of the kinds (a cost of one card of each
        of several kinds to show: c29280200.lua; a card of each player's to aim at: c3434362.lua, u47 game-119 seat 0
        requests 708 and 709, with the first card pointed at in the log; the materials of the Synchro Summon 30581601
        performs, the Tuner first: xp14 game-1 seat 1 requests 423 and 424), or of one summon's procedure (the
        materials of a Synchro Summon after the Tuner are other cards than those it was chosen from: u42 game-59 seat 1
        requests 1878 to 1880). YGOPro asks a procedure's cards as one group, with the cards picked so far and no way out
        after the first (duel_env.h MSG_SELECT_UNSELECT_CARD; the Tuner is a card that has to count in the core's sum of
        the others, and a member for the unified view's seat: state_facts.h WriteSelection). What a procedure asks for
        under another text is another choice, with its own way out (c74631897: the card to send, then the one to
        Tribute; k22 game-165 seat 1 requests 80 and 81), and so are cards offered then that are asked for with another
        text (a cost of a card to show and then one to discard: c13997673.lua)."""
        log = facts.get("log") or ()
        if not self.pick or window != "WaitInput" or kind not in (8, 9) or any(view != "CardLockon" for view, *_ in log):
            return False
        offered, picked, then, told, spoken = self.pick
        there, now, says = {tuple(a["args"][:3]) for a in rows if a["api"] == "target"}, words(facts.get("said")), sentence(facts)
        same = all(raw[k] == then[k] for k in ("cards", "counts", "turn", "turn_player", "phase", "lp"))
        own = self.procedure and not facts.get("resolving") and not facts.get("activating") and now == told
        kinds = self.grouped(facts) and now == told  # a group's cards, kind by kind; the card aimed at is pointed at
        # Nor is a choice that a sentence of its own comes with in place of a text ("notice"): the tributes of a Ritual Summon after
        # its monster, both picked in the hand (49721684: u47 game-56 seat 0 requests 249 and 250).
        other = bool(told) and (bool(now) and now != told or bool(says))
        whole = bool(says) and says == spoken and not now and not told  # one sentence for all the cards of a summon
        return same and (kinds or not log and (there <= offered - {picked} and not other or whole or bool(own)))

    def option(self, window, kind, a):
        """The row with the card whose text an option is, and which text of it (from 0)."""
        words = a["text_id"]
        if window != "RunDialog" or kind != 6 or words <= 0 or words & 0xffff not in self.cards.md:
            return a
        return dict(a, md_effect=words >> 16, option_code=self.cards.md[words & 0xffff])

    def asks(self, board, rows):
        """The slot of the card whose texts the options are, when it was activated just before (answered(): acted)."""
        codes = {a["option_code"] for a in rows if "option_code" in a}
        if len(codes) == 1 and self.acted:
            card, origin = self.acted
            if origin and {card, board.codes.get(origin)} == codes:
                return origin
        return None

    def row(self, window, kind, a, x, board, zones, whose, stances, parent, sorts=False, summons=0, chain=0):
        """Fills a menu row with what does not depend on the others and returns its description. chain: YGOPro's message for an effect that
        is triggered or waits for this time, where that is all there is to choose (12), and for the triggered effects of a list (16)."""
        api, args, code, me = a["api"], tuple(a["args"]), self.code(a["card_id"]), board.me
        origin = dest = None

        def stands():
            """Where the card of such an effect is, which may be anywhere by now, None where the seat does not see it."""
            at = slot(a["candidate_slot"]) if a.get("candidate_slot") else None
            return at if board.codes.get(at) == code else None

        op, phase, place = CANCEL if api == "pass" and not self.more else 0, 0, 0
        if window == "WaitInput":
            need(kind in WINDOWS or summons, "a window's kind")
            msg = 24 if zones else summons or chain or WINDOWS[kind]
            if api == "command" and summons:
                at = slot(args[:3])
                need(at[0] == me and board.codes.get(at) == code != 0, "a command's card")
                dest = at if msg == 15 else None
                x[18] = POSITIONS.index(SUMMONS[args[3]]) if msg == 19 else 0
            elif api == "command":
                p, z, i, command = args
                need(command in COMMANDS, "a command")
                op = COMMANDS[command]
                if not command:
                    need(kind == 3 and z < 7 and a.get("attack_targets"), "an attack")
                    op = DIRECT if a["attack_targets"] & DIRECT_ATTACK else op
                if z == NOWHERE:
                    need(p == me and op == ACTIVATE and code, "what a time offers")
                    origin = stands()
                elif z not in (GRAVE, EXTRA):
                    origin = p, z, i
                elif i:
                    origin = p, z, i - 1
                need(origin is None or z == NOWHERE or p == me and board.codes.get(origin) == code != 0, "a command's card")
            elif api == "target":
                if msg in (18, 24):
                    place = args[1] + 1 + 15 * (args[0] != me)
                else:
                    dest = args[:3]
            elif api == "phase":
                phase = args[0] - 2
        elif window == "RunDialog":
            need(kind in DIALOGS, "a dialog's kind")
            msg = DIALOGS[kind]
            if kind in (2, 3, 4):
                op = ACTIVATE if args[0] else CANCEL
            elif kind == 7:
                phase = args[0] - 2
            elif kind == 10:
                need(stances, "the positions offered")
                x[18] = POSITIONS.index(stances[args[0]])
            elif kind == 8:
                x[20] = RACES[args[0]].bit_length()
            elif kind == 9:
                x[21] = ATTRIBUTES[args[0]].bit_length()
            elif kind == 13:
                x[20] = args[0] if args[0] <= 255 else 0  # one that is larger is told in menu_aux alone
            elif kind == 6:
                origin, code = parent, a.get("option_code", 0)
        else:
            need(window == "RunList" and (6 <= kind <= 138 or kind in NAMES), "a list's kind")
            msg = 142 if kind in NAMES else 14 if whose else 25 if sorts else chain or 15
            if sorts:
                x[20], x[23] = args[0] + 1 if api == "pick" else 0, 3  # the card's number in the list; how it is chosen
            if chain and api != "pass":
                need(code, "an effect without its card")
                op, origin = ACTIVATE, stands()
            elif a.get("candidate_slot") is not None and not whose and not sorts:
                dest = slot(a["candidate_slot"])
            need(dest or code or api in ("pass", "multi", "finish") or kind == BLIND, "a card the list does not name")
        x[:3], x[5:7], x[19] = [MESSAGES.index(msg), op, phase], [api in ("multi", "finish") or api == "pass" and self.more, op == CANCEL], place
        need(dest is None or dest in board.refs and board.sees(dest) == code, "a candidate")
        if origin is not None:
            x[24], x[15:17], x[17] = board.refs[origin], split16(self.cards.idx(board.codes[origin])), 2 if msg in (10, 11, 16) else 1
        elif (msg in (13, 19, 25) or msg >= 140) and self.source:  # a question asked while the card the player used acts
            where, used = self.source
            there = where in board.refs
            x[15:17], x[17] = split16(self.cards.idx(there and board.codes[where] or used)), there
            x[24] = board.refs[where] if there else 0
        elif msg in (12, 14, 16) and code:
            x[15:17], x[17] = split16(self.cards.idx(code)), 1
        if dest is not None:
            x[25] = board.refs[dest]
        elif code and (msg in (14, 15, 19, 25) or msg >= 140):
            x[26:28] = split16(self.cards.idx(code))
        return msg, op, code, origin, dest, api, args

    def answered(self, row, k=None, own=True):
        """The request's row that was answered; and the menu's (k), where several of its rows are answered with that one.
        own: the seat chose it; not so where a rule of the caller's answered for it (view.py settled()).

        True where the request has another question (open): the caller reads the same request again, has that answered too,
        and gives Master Duel the last answer's row alone. The first one's row would have it do the first of two things and
        nothing more (halves()), or summon a monster the seat may want to Set (summons())."""
        now = self.now
        row = now.aliases.get(row,row)
        row = now.same.get(row, row)
        if k is not None:
            need(0 <= k < len(now.seen) and now.seen[k] == row, "removed_row")
        elif now.rule is None:
            need(row in now.seen, "removed_row")
            need(now.seen.count(row) == 1, "a row of several")
            k = now.seen.index(row)
        else:
            k = row
        msg, op, code, origin, dest, api, args = self.last = now.semantic[k]
        self.left = op == CANCEL and now.data["prompt"] == "WaitInput"
        self.open = self.halved and op == ACTIVATE or msg == 15 and dest is not None and dest in self.either
        # The offline driver has Master Duel's "activate this card's effect?" between the command and what the effect asks,
        # the client does not show it: it is a notice, and after either answer the activation goes on (k10 game-105, seat 0,
        # requests 213 to 217).
        confirms = self.acted and (now.data["prompt"], now.data["subtype"]) == ("RunDialog", 2) and code == self.acted[0]
        if api == "command" and args[-1] == 3 or api == "list" and msg in (12, 16):
            self.acted = code, origin
        elif not confirms:
            self.acted = None
        self.yes = own and now.rule is None and (now.data["prompt"], now.data["subtype"]) == ("RunDialog", 3) and op == ACTIVATE
        self.accepted = self.asking.get("card", 0) if self.yes and not self.procedure and words(self.asking) == USE else 0
        self.chose = own and now.rule is None and (now.data["prompt"], now.data["subtype"]) == ("RunDialog", 6)
        if self.joining:
            self.join = self.joining[row], (code, dest)
        if msg == 15 and dest and dest[0] == now.board.me and 7 <= dest[1] < HAND and code in self.swaps:
            self.spent[code] = self.turn
        # Whether a material counts as several is asked between two picks of one choice (COUNTED): the choice goes on.
        counted = now.data["prompt"] == "RunDialog" and words(self.asking) in COUNTED
        self.picked, self.last_pick, self.pick = now.chosen[now.before:], (args[0] if args else 0, dest, code), self.pick if counted else None
        if api == "command":  # to summon by a procedure: Special Summon, Normal Summon, Set (plugin Menus.cs Commands)
            self.procedure = args[-1] in (2, 4, 6)
            self.commanded = code if self.procedure else 0
        elif not counted and not (api == "target" and now.data["subtype"] in (8, 9)):
            self.procedure = False
        if msg == 15 and api == "target" and now.data["subtype"] == 8 and dest is not None and self.link:
            # A card picked where it is as a link resolves: the first of a choice, or a further one of it (again()).
            before = self.placed["picks"] if self.further and self.placed else []
            self.placed = dict(link=self.link, text=self.told, turn=self.turn, picks=[*before, self.last_pick])
        elif own and now.rule is None and msg not in (18, 19):  # another answer of the seat's than where to put it
            self.placed = None
        piece, self.piece = self.piece, None
        if piece:  # of a choice asked card by card (pieces())
            if api not in ("list", "target"):
                self.series = None
            elif piece["going"] is not None:
                piece["going"]["picks"].append(self.last_pick)
            elif piece["fusion"]:  # the Fusion Monster: its materials come next
                self.series = dict(key=(piece["key"][0], FUSED), picks=[], monster=code, open=False, grouped=False, turn=self.turn)
            elif piece["key"][1] != FUSED:
                self.series = dict(key=piece["key"], picks=[self.last_pick], monster=0, open=piece["open"], grouped=piece["grouped"],
                                   turn=self.turn)
        elif self.series and own:
            # The seat answered another request between: a list after it is no further card of that group, whatever its
            # text (the group of a second summon by the same procedure; a card chosen once the group's were summoned and a
            # question was asked, c89450409.lua). A notice between two of its lists is none of the seat's answers (the card
            # just added to the hand, shown to its owner: u47 game-57 seat 0 requests 330 to 335).
            self.series["grouped"] = False
        if api == "command" and args[-1] == 2 and origin and origin[1] in SCALES:  # a special summon of a Pendulum Zone's card
            self.pendulum, self.before = "command", []
        elif self.pendulum == "extra" and api == "multi":  # the Extra Deck's part ends with these monsters
            self.before = list(now.chosen)
        if msg in (10, 11):
            summons = op == SPECIAL and origin and origin[1] == EXTRA and code and self.cards.stats[code][0] & XYZ
            self.materials = [] if summons else None
        elif self.materials is not None and msg == 15 and api in ("list", "pick", "target") and dest and dest[0] == now.board.me and dest[1] < 7:
            self.materials.append((dest[1], code))
        if api == "target" and now.data["subtype"] in (8, 9) and dest is not None:  # a card, known to the seat or not
            offered = frozenset(tuple(a["args"][:3]) for a in now.data["actions"] if a["api"] == "target")
            self.pick = offered, tuple(args[:3]), self.raw, self.told, self.sentence
        if now.rule is None:
            about = self.asking
            if api in ("command", "list") and msg in (10, 11, 12, 16):
                self.source = origin, code
            elif op == ACTIVATE and (msg == 12 or msg == 13 and about.get("effect")):  # yes, it activates that card's effect
                self.source = (slot(about["at"]), self.code(about["card"])) if about.get("at") else None
            elif now.menu[k, 2]:
                self.source = None
        return self.open
