"""A Master Duel request as the facts a frame is made of (../frame.py make()).

request.py reads the board and the menu. This module adds what the request's "facts" say of cards the seat can see: the chain
with its targets, materials, the text of a choice, the card being placed, and what happened since the seat was last asked,
in order. What Master Duel does not tell is left out; "notes" counts what was missing. Nothing is guessed but which text of a card goes
with an effect the table lacks: they go by their order (rank()).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from itertools import takewhile
from .. import catalog

import numpy as np

from ..cards import matches_listing
from ..layout import MESSAGES
from ..strings import NUMBERS
from ..traits import OPTION_LINES, PAID, SCRIPTED, SHOWN, SOURCE, SPOKEN, WHOLE
from .request import (ATTACKED, ATTRIBUTES, COUNTED, DUE, ENDS, FUSED, MD_PHASE, NOWHERE, POSITIONS, RACES, SCALES, SUMMONS, ZONES, State, Unclear,
                      card_row, position, sentence, split16, words)

# state_facts.h: where each block of aux starts.
SUPPLIED, SELECTION, LIMITS, CHAIN, KNOWN, COVERAGE, ACTIVATIONS, OWN, SORT, PLACEMENT, EXTRA, NAMED, HOSTS, BLOCKED, AUX = (
    0, 4, 188, 196, 245, 503, 504, 509, 517, 614, 642, 650, 658, 706, 712)
# The blocks a Master Duel source was found for (v7_unified.h kSupplied); the others' bits stay 0, and equips() sets that of
# the equips (25). The field table leaves out what stays 0.
SUPPLY = sum(1 << b for b in (0, 1, 2, 3, 4, 8, 9, 11, 12, 13, 14, 15, 17, 19, 20, 21, 23, 24, 26))
HAND, EXTRA_DECK, DECK, GRAVE, BANISHED = 13, 14, 15, 16, 17
TOKEN, PENDULUM = 0x4000, 0x1000000  # of a card's type
ATTACK, DIRECT, ACTIVATE, CANCEL = 6, 7, 8, 9
PLACE = 8  # the command that places a card in a Pendulum Zone
SPSUMMON = 509  # YGOPro's hint for the monsters of a Special Summon (HINTMSG_SPSUMMON)
AUTO = 139  # RunList: a card Master Duel's client takes by itself, of copies of one card (ListType AutoSelect)
DEFENCE, DOWN = POSITIONS.index(4), POSITIONS.index(8)
# YGOPro's system string (HINTMSG_*) of a choice's purpose, and Master Duel's texts of the same one.
PURPOSE = {text: hint for hint, texts in {
    500: (18, 19), 501: (20, 41, 235, 347), 502: (98, 106, 109, 113, 123, 141, 148, 281),
    503: (70, 86, 164, 214, 215, 216, 217, 293, 349, 354, 760), 504: (27, 58, 90, 289, 323), 505: (107, 161, 348, 751),
    506: (51, 88), 507: (31, 76, 78, 79, 245, 393), 508: (42,),
    509: (26, 36, 37, 48, 91, 151, 233, 234, 240, 285, 286, 740), 510: (46, 54, 130, 131, 237, 239), 511: FUSED,
    513: (147, 385), 518: (69, 101, 121, 313), 519: (386,), 520: (119, 149), 526: (262, 341, 754), 527: (450, 451, 718, 725, 726),
    528: (282, 357, 737), 529: (124,), 530: (100,), 534: (322, 446, 491), 549: ATTACKED, 551: (94, 274, 278),
    560: (32, 59, 111, 152, 246, 468, 469, 591, 592), 571: (325,), 572: (342,), 573: (210,)}.items() for text in texts}
# Its general texts of an option as YGOPro's system strings, and as a script's own, which are other ones with each card.
# 193, 194: the Battle Phase or the End Phase, where the Main Phase is skipped (processor.cpp: a choice between 80 and 81)
# 374 to 376, 383, 384: a kind of monster to declare; 400, 401: a side of a coin
OPTIONS = {449: 1152, 415: 1152, 436: 1190, 440: 70, 441: 71, 442: 72, 193: 80, 194: 81,
           374: 1056, 375: 1063, 376: 1073, 383: 1057, 384: 1074, 400: 60, 401: 61}
# Those of which a card's script has two of its own: a Level goes up, goes down; a card goes to the top of a deck, to its bottom.
# Of its general texts these are told the other player too (mf_runtime_md_effects.py "told").
PAIRS = dict(levels=(366, 367), ends=(438, 439))
VAGUE = 529, 530, 551, 560  # hints that say whose card is chosen, or that one is, and not what for
TARGET = 551
DETACH = 519  # the hint YGOPro's core gives itself with the Xyz materials to detach
WORDED = {*PURPOSE.values()} - {*VAGUE}  # the hints Master Duel has words of its own for
HANDS = {505, 506}  # to a hand from the field or a graveyard, and from a deck: scripts take one for the other
PLAINLY = {246: 574}  # "Select 1 card.": the script's "Select the card to operate on" is as plain
LENT = -1  # after the hints of a cost, a target or an operation: the choices that follow are those of another effect it has done
COUNTER = 284  # "Remove %d counter(s) from your side of the field.", said with the card each of them is taken from
BOTH = 418  # "Both effects", after an option for each, where YGOPro asks for one and then for the other
NUMBERED = 10  # an option's number from here on is that of an effect of the card, less one; before it, a line of one effect
PHASES = 1, 2, 3, 4, 9, 10  # PhaseChange's phase as history_obs.h PhaseId; the core announces only a battle's start
# "Continue your Main Phase?", "Continue your Battle Step?": yes leads to the command prompt YGOPro repeats there.
CONTINUE = 66, 96
WHICH = 209  # "Use which effect of this card?", asked before the effect is activated
UNUSED = 428  # "Do not activate effect.": asked with it whether to activate one that is triggered (the driver)
WAY = 226, 500, 501  # "Use the effect of this card?", "Normal Summon without Tributing ...?", "Tribute Summon by Tributing 1 monster ...?"
NORMAL = 1  # YGOPro's string of the ordinary Normal Summon
# "Use the effect of this card?", as an effect that is not activated can apply, and "Use the effect now?", with a card's own
# activation: YGOPro's strings for the same.
NOW = 270
USES = {226: 95, 490: 95, NOW: 94}
RELEASE = 335, 336, 338  # "Release 1 (n) monsters for the Tribute Summon?", "... n monsters for the Special Summon?"
STRINGS = 10000  # a hint from here on is a card's text (its code * 16 + the text's index), below it a system string
HERE = catalog.current().folder / "md"
FACTS = 9  # the "facts" this reads (mf_runtime_md_engine.py), and those before them that say less and nothing else:
READ = 8, FACTS
EFFECTS = HERE / "effects.json"  # tools/mf_runtime_md_effects.py
ORDINARY = HERE / "hand_limit.json"  # tools/mf_runtime_v7_hand_limit_table.py
ORDER = HERE / "order.json"  # tools/mf_runtime_md_effects.py --order
OVER = "ChainSet", "ChainRun", "ChainEnd", "PhaseChange", "TurnChange"  # of the choices of an effect the seat said to use
DECLARED = {5: 7, 6: 5, 7: 6}  # what a notice says was chosen (DialogMixTextType: a card, Type, Attribute): the event
LIFE = {0: 0, 1: 0, 4: 1, 2: 2, 3: 3, 5: 2}  # LifeDamage's kind: the effect's and the battle's damage, a gain, a cost, a loss, what a card has one pay


def copies(data):
    """Whether a prompt asks for one card among copies of one card, all in the seat's own deck or all face-down in its own
    extra deck: rows that say the same, which YGOPro's seat of this view is not asked to choose among (duel_env.h
    copies/v1)."""
    rows, bounds = data["actions"], data.get("selection") or {}
    if not (len(rows) > 1 and bounds.get("min") == bounds.get("max") == 1 and not bounds.get("picked") and rows[0]["card_id"]
            and all(a["api"] in ("list", "pick") and a["card_id"] == rows[0]["card_id"] for a in rows)):
        return False
    if all(a.get("own_deck_candidate") for a in rows):
        return True
    down = {(x["player"], x["locate"], x["index"]) for x in data["cards"]
            if x["player"] == data["me"] and x["locate"] == EXTRA_DECK and not x["face_up"]}
    return all(tuple(a.get("candidate_slot") or ()) in down for a in rows)


def tables():
    """The effect table and the cards whose hand limit is the ordinary one."""
    effects = json.loads(EFFECTS.read_text())
    if effects.get("schema") != "mirrorforce.md.effects/21":
        raise ValueError("effect table")
    if effects["source"] != SOURCE:
        raise ValueError("the rules and effects must come from the same scripts")
    order = json.loads(ORDER.read_text())
    if order.get("schema") != "duelframe.md.order/1" or order.get("source") != effects["source"]:
        raise ValueError("the effect order must come from the same scripts as the effect table")
    effects["ordered"] = order["ordered"]
    effects["single"] = order.get("single", {})
    effects["system"] = order.get("system", {})
    effects["contextual"] = order.get("contextual", {})
    return effects, set(json.loads(ORDINARY.read_text())["codes"])


def system_id(text):
    return NUMBERS[text]


def place(v):
    return v & 1, v >> 1 & 31, v >> 6 & 255


def named(x, at=0):
    return int(x[at]) << 8 | int(x[at + 1])


def shows(e):
    """Whether an event shows its card to both players, by the native env's rule (history_obs.h Shown)."""
    kind, zone, up = e[4], e[14], e[17] & 5
    return (kind == 6 or kind == 5 and up or kind == 3 and (zone == 5 or e[26] & 2 or zone in (3, 4, 6, 7) and up)
            or kind == 2 and e[5] in (1, 32, 33))


def alone(facts, data):
    """The facts of a choice the reader joined with the question before it, without that question and what was said before it:
    neither is about the choice (request.py Reader.joins). Of the one effect that waits for a time, with the question YGOPro asks
    of it (Reader.sole). Those of any other request as they are."""
    if "joined" in data:
        return dict(facts, asking=None, said=None, notice=None)
    return dict(facts, asking=data["asking"]) if "asking" in data else facts


def stance(zone, up, defence):
    """The engine's position bits of a card there, as a move names them."""
    if zone < 7:
        return (4 if defence else 1) if up else 8
    return 5 if zone == GRAVE or up and zone not in (HAND, DECK) else 10


class Known:
    """The opponent's hand, deck and face-down extra deck as far as the seat knows them (F22), by the native view's rules
    (cxx/v6duel/duel/unpositioned.h): whatever the hidden cards are, at least so many copies of each card are there.

    hand is its cards in order, each as (the card the seat can place there or 0, whether it is one of those shuffled since
    the seat last placed it); mixed counts the cards known to be among the shuffled ones. shown has the cards shown in a
    pile until it changes, and piles count the others: showing one again tells nothing new. The log names a shown card by
    a number of its own, not by its place: Master Duel puts each card it shows on top (Public.shown). Which of them a card
    is that leaves is not told: one that leaves unseen may be any (Codex 21:09 PST; OpponentZones by name)."""

    def __init__(self):
        self.hand, self.mixed, self.open = [], Counter(), False  # open: a card has lain face-up in the extra deck
        self.piles, self.shown = {DECK: Counter(), EXTRA_DECK: Counter()}, {DECK: {}, EXTRA_DECK: {}}

    @staticmethod
    def drop(counts, card):
        """One card fewer: this one, or when it is not known any of them."""
        for x in [card] if card else list(counts):
            counts[x] -= 1
            if counts[x] < 1:
                del counts[x]

    def learn(self, i, card):
        if card and i < len(self.hand):
            if self.hand[i][1]:
                self.drop(self.mixed, card)
            self.hand[i] = card, False

    def show(self, z, i, card):
        if card and i not in self.shown[z]:
            if not (z == EXTRA_DECK and self.open):  # there it may be one of the face-up ones
                self.shown[z][i] = card
            if self.piles[z][card]:
                self.drop(self.piles[z], card)

    def hide(self, z):
        """The pile changed: its shown cards are among the others again."""
        self.piles[z].update(self.shown[z].values())
        self.shown[z].clear()

    def move(self, old, new, up, card, me):
        """A card goes from one place to another; up: whether it was face-up and is."""
        if old[0] != me and old[1] == HAND:
            known, mixed = self.hand.pop(old[2]) if old[2] < len(self.hand) else (0, False)
            if mixed:
                self.drop(self.mixed, card)
            card = card or known
        ends = [p != me and z in self.piles and z for p, z, _ in (old, new)]
        hidden = [z and not (z == EXTRA_DECK and face) for z, face in zip(ends, up)]
        if (EXTRA_DECK, False) in zip(ends, hidden):  # a face-up card there: a card shown may be it from now on
            self.open = True
            self.piles[EXTRA_DECK].clear(), self.shown[EXTRA_DECK].clear()
        for z in ends:
            if z:
                self.hide(z)
        if ends[0] != ends[1]:
            if hidden[0]:
                self.drop(self.piles[ends[0]], card)
            if hidden[1] and card:
                self.piles[ends[1]][card] += 1
        if new[0] != me and new[1] == HAND:
            self.hand.append((card, False))

    def hear(self, view, a, b, c, card, me):
        p, z, i = place(a)
        if view == "CardMove" and (place(b) != place(c) or place(b)[1] in self.piles):  # a place in the deck is not told
            self.move(place(b), place(c), (b >> 14 & 1, c >> 14 & 1), card, me)
        elif view == "CardHappen" and p != me and z == HAND:
            self.learn(i, card)
        elif view == "CardLockon" and c == 2 and a != me:
            if b & 255 == HAND:
                self.learn(b >> 8, card)
            elif b & 255 in self.piles:
                self.show(b & 255, b >> 8, card)
        elif view == "HandShuffle" and a != me:
            self.mixed.update(x for x, _ in self.hand if x)
            self.hand = [(0, True)] * len(self.hand)
        elif view == "DeckShuffle" and a != me:
            self.hide(DECK)

    def settle(self, counts, open_, notes):
        """Once the log was heard: the cards there now, and those of the hand that lie open. A hand of another size, or more
        known cards than there are, is what a view entered late or a move untold leaves: then nothing is known of it."""
        if len(self.hand) != counts[HAND] or sum(self.mixed.values()) > sum(x for _, x in self.hand):
            notes["opponent's hands the log does not account for"] += 1
            self.hand, self.mixed = [(0, False)] * counts[HAND], Counter()
        for z, pile in self.piles.items():
            if sum(pile.values()) + len(self.shown[z]) > counts[z]:
                notes["opponent's piles the log does not account for"] += 1
                pile.clear(), self.shown[z].clear()
        for i, card in open_:
            self.learn(i, card)

    def rows(self):
        """(card, zone, copies) in the native order: by zone, then card; past 32 rows the rest is left out."""
        out = Counter({(ZONES[HAND], x): n for x, n in self.mixed.items()})
        out.update((ZONES[HAND], x) for x, _ in self.hand if x)
        out.update({(ZONES[z], x): n for z, pile in self.piles.items() for x, n in pile.items()})
        out.update((ZONES[z], x) for z, shown in self.shown.items() for x in shown.values())
        return [(*split16(x), z, min(n, 255)) for (z, x), n in sorted(out.items())[:32]]


class Converter(State):
    """One seat's frames. hear() every request's log, frame() every request the policy answers, then answered()."""

    def __init__(self, catalog, effects, ordinary, late=False):
        self.catalog, self.ordinary = catalog, {0, *map(catalog.idx, ordinary)}
        self.effects, self.options, self.ordered, self.ranked = effects["cards"], effects["options"], effects.get("ordered", {}), {}
        self.single = effects.get("single", {})
        # The string of the effect a card gives another one, and of the one effect a card has on the field (by zone); where a
        # card has several effects (by place), and no row says which it is (mf_runtime_md_effects.py).
        self.granted, self.alone, self.unnamed = (effects.get(k, {}) for k in ("granted", "alone", "unnamed"))
        self.either = set(effects.get("either", ()))  # cards whose two ways to be activated are a question of yes or no
        self.lined = effects.get("lined", {})  # the string of the effect that asks which of its lines, of a card with several
        self.applied = effects.get("applied", {})  # the string YGOPro asks with whether to use one that is not activated
        self.applying = effects.get("applying", {})  # the hints its script gives with the choices of cards of such an effect
        # Where Master Duel asks about one of two things to do and YGOPro offers both: by the card that acts and the question's
        # text, and the string of the way a card gives to Normal Summon a monster otherwise.
        self.ways, self.procedures = (effects.get(k, {}) for k in ("ways", "procedures"))
        self.paired = {text: (effects.get(name, {}), which) for name, pair in PAIRS.items() for which, text in enumerate(pair)}
        # cards with an effect that ends in a summon by the rules: 1 a Normal Summon, 2 one from the extra deck, 3 both
        self.summoning = {int(code): kind for code, kind in effects.get("summoning", {}).items()}
        self.negating = set(effects.get("negating", ()))  # cards with an effect that negates a link, not only a card
        self.purposes = effects.get("purposes", {})  # the hints a card's script gives with its choices of cards, in order
        self.twice = effects.get("apart", {})  # the hints with which a card's script asks for one card, and again for one
        self.entire = effects.get("entire", {})  # the hints with which a card's script asks for so many cards only where there are more
        self.plain = {str(c) for c in effects.get("plain", ())}  # cards whose own activation only puts them on the field
        self.branches = {str(c) for c in effects.get("branches", ())}  # cards whose lines are activations of their own
        self.lines = {(catalog.idx(int(c)), k + 2) for c in self.branches for k in self.options.get(c, {}).values()}
        self.tells = {(catalog.idx(int(c)), k + 2) for c, found in effects.get("told", {}).items() for k in found}  # the options both players hear of
        self.tables, self.notes = frozenset(vars(self)), Counter()
        self.reset()
        self.late = late  # entered after the duel began (the caller knows): what came over before is not known

    def settled(self, data, facts, msg):
        """The row of a prompt that is answered without the network, None for a decision.

        Master Duel shows a notice with the card that acts as a question whose two answers lead to the same duel
        (RunDialog 2). It asks whether to go on with the phase, which YGOPro does by asking for the next command, or whether to
        release for the summon the seat has just commanded: yes, unless it took the choice of its tributes back, which ends
        YGOPro's summon at once. Whether to summon in a way a card gives (without a tribute ...) is the seat's to say
        where it has the tributes for the ordinary one too; else no would take the command back, which YGOPro has no word for.
        How much a material counts for YGOPro finds from the cards picked: here it counts for as much as it can. The
        counters of a cost come from the cards YGOPro's core lists first, each as many as it has, as its seat of this view has
        it (prompt_rules.h TakeCounters): of the player whose turn it is, monsters first. One card
        among copies of one in the own deck is the first of them, as YGOPro's seat of this view has it (copies()). Which
        card of a group comes next, where all of them are put on the field, is the first listed (entirely())."""
        facts, self.me = self.past(alone(facts, data), data), data.get("me", self.me)
        rows, asking = data["actions"], facts.get("asking") or {}
        if words(asking) == UNUSED:
            return None
        if msg == 15 and data.get("typed_group"):
            return None  # native SelectUnselect asks even for a single remaining row
        if msg == 15 and words(facts["said"]) == COUNTER and all(a["api"] == "target" for a in rows):  # no hint of the script's
            self.half = None
            return min(range(len(rows)), key=lambda i: (rows[i]["args"][0] != data["turn_player"], rows[i]["args"][1]))
        if msg == 15 and self.entirely(data, facts, msg):
            self.half = None
            return 0
        if len(rows) == 1:
            (a,) = rows
            self.half = (18, self.card((facts.get("placing") or {}).get("card", 0)), self.zone(a["args"])) if msg == 18 else None
            if msg == 15 and a["api"] in ("list", "pick", "target"):  # a choice of the script's like any other
                self.unuse(msg)
                self.purpose(facts, msg, self.goes_on(data, facts))
                if a["api"] == "target":
                    self.picks = [*self.picks, (0, self.catalog.md.get(a["card_id"], 0), tuple(a["args"][:3]))]
            return 0
        if data["prompt"] == "WaitInput" and {a["api"] for a in rows} == {"pass", "finish"}:
            # Cards an effect shows the seat (another player's hand: 50073633), with nothing to choose: Master Duel waits
            # for it to go on, YGOPro shows them and asks nothing (u41 game-103 seat 1 request 947).
            self.half = None
            return next(i for i, a in enumerate(rows) if a["api"] == "finish")
        if msg == 15 and copies(data):
            self.half = None
            self.unuse(msg)
            self.purpose(facts, msg, self.goes_on(data, facts))
            return 0
        if data["prompt"] != "RunDialog" or data["subtype"] not in (2, 3) or asking.get("effect"):
            return None
        yes = next(i for i, a in enumerate(rows) if a["args"] == [1])
        about = self.catalog.md.get(asking.get("card", 0), 0)
        whole = about in WHOLE and words(asking) == WAY[0] and bool(facts["resolving"])
        if data["subtype"] == 2 or asking.get("text") in CONTINUE or words(asking) in COUNTED or whole:
            return yes
        if words(asking) in RELEASE and (facts["resolving"] or self.ended or self.summon and not any(v in ENDS or v == "CardMove" for v, *_ in self.log)):
            return 1 - yes if self.last and self.last[:2] == (15, CANCEL) else yes
        fork = self.forked(facts, asking)
        if fork and fork[1] == NORMAL:
            level = self.catalog.stats.get(self.raised if self.summon else about, (0,) * 4)[3] & 255
            if sum(c["player"] == self.me and c["locate"] < 7 for c in data["cards"]) < (level > 4) + (level > 6):
                return yes
        return None

    def reset(self):
        self.log, self.turn, self.offset, self.phase, self.me = [], None, 0, 0, 0
        self.done = []  # the rows of the log the last frame has, each with what they were read as: a link, an option's text
        self.links, self.resolving, self.begun, self.happened = {}, 0, 0, {}  # begun: the link of an activation not yet set, 0 for none
        self.early = False  # begun was told before the log tells of the activation
        self.runs = 0  # the card (its code) whose link resolves
        self.calm = -1  # how long the log was when nothing was activated by the last request, -1 where that told of something (hear())
        self.ended = self.called = 0  # past(): the link that is over before Master Duel ends it, and the monster it summons
        self.used, self.pose, self.faces = {}, {}, {}  # pose and faces: how a card lies in a zone, and which
        self.equip_links = {}  # public field slot of an equip -> its monster
        self.shown = set()  # the cards both players were shown in the duel
        self.actor = 0  # the card told last to activate or apply an effect
        self.lies = {}  # the frame's row and the card of each card that lies face-up in an extra deck, by player and place
        self.remains = []  # the cards surely left in the own deck, as the last frame had them (remaining())
        self.known, self.traits = Known(), {}
        self.attached = set()  # the zones of the materials told to be under the Xyz monster before Master Duel moves them
        self.placed = None  # the place where the row of the log before this one put a card or turned it up
        self.entered = set()  # the spell and trap zones whose card came there, or was turned up there, in the log heard
        self.down = Counter()  # the seat's own face-down banished cards it saw go there: their codes, in no order
        self.turned, self.exact = None, True  # the last turn told of an own banished card in place; deck known exactly
        self.foreign, self.abroad, self.unproven, self.astray = Counter(), Counter(), set(), False  # crossed()
        self.late = False  # a new duel is seen from its start
        self.told, self.held = (), ()  # the last frame's events, and those of frames the network was not shown (ruled())
        self.forget()

    def forget(self):
        """What the seat's own answers leave for the questions after them is not known: none was given yet, or something was
        answered that the seat was not asked."""
        self.last = self.summon = self.commanded = self.fork = self.amounts = None
        self.way = None  # the line the seat chose of a card that is activated in one of two ways
        self.raised = 0  # the card (its code) the seat commanded a Normal Summon of last
        self.summoned = 0  # the card (its code) the seat commanded a Special Summon of last
        self.scaled = False  # that command was a Pendulum Summon: the card is the scale
        self.acting = self.about = 0  # the card (its code) the seat commanded an activation of last, or is asked about
        self.aim = None, 0, 0  # whose choice of cards was the last, how many of its hints were given, the last of them
        self.uses = 0  # the string of an effect the open prompt asks whether to use, which activates nothing
        self.now = 0  # the number of the effect it asks whether to use with a card's activation, where Master Duel says it
        self.limit = False  # the open prompt asks for the cards to discard for the hand's limit
        self.using = 0  # the card with an effect the seat said to use, while that effect's choices of cards may come
        self.aimed = None, 0, 0  # the choices of cards before it (aim): the link they are of goes on with them after it
        self.taken = 0  # the cards Master Duel took by itself among copies since the last choice, each a choice of the script's
        self.put = None, 0  # the link and card that put a group's cards on the field, and the lists of one of them so far (entirely())
        self.apart = False  # the open prompt asks whether to use an effect that is no link's, and the card's own script asks
        self.second = None  # the open prompt asks for the effect of it: whether its frame told of the command
        self.window = False  # the open prompt asks for a trigger while links wait: YGOPro's window of the chain
        self.offered, self.picks, self.going = set(), [], False  # going: the open choice of cards goes on with one already picked
        self.fan, self.spoke = None, 0  # of the last pick on the field or in the hand: the own hand's cards it offered, its text
        self.half = None  # what the seat has just said of a card it places: the message, the card, the zone or the position
        self.zoned = []  # the zones named so far in a choice of several, which Master Duel asks one by one
        self.due = frozenset()  # the commands of the open window for what the time has to have done, which activate nothing

    def card(self, cid):
        code = self.catalog.md.get(cid, 0) if cid else 0
        if cid and not self.catalog.idx(code):
            raise Unclear("unknown_md_id")
        return self.catalog.idx(code) if code else 0

    def given(self, cid, by):
        """The card whose effect another one activates, as an Xyz Monster that of its material: the log names it beside the
        card that activates it (u47 game-125 seat 0 request 906: 86331741's under 65305468). 0 for a card's own effect, of
        whichever of its artworks."""
        code = self.catalog.md.get(by, 0) if cid else 0
        return by if code and code != self.catalog.md.get(cid, 0) else 0

    def wording(self, code, k):
        """A string of a card's script as the frame has it: (card, index + 2), None for none. From 16 on it is another card's
        (effects.json): its code times 16, and the index."""
        return None if k is None else (self.catalog.idx(k >> 4 or code), (k & 15) + 2)

    def text(self, cid, number, by=0):
        """(card, index + 2) of the script's text for an effect by its number, None for an effect without one. by: the card
        the log names beside it (given())."""
        by = self.given(cid, by)
        if by and number < NUMBERED:
            k = self.granted.get(str(self.catalog.md[by]))
            self.notes["given effects without a known text"] += k is None
            self.card(by)
            return self.wording(self.catalog.md[by], k)
        # One of that card's own numbers is an effect this card has copied, and YGOPro's copy has the text of its script too
        # (card.cpp copy_effect runs it: 41209827 with 98684220's effect 13, xp15 game-24).
        return self.effect(self.catalog.md.get(by or cid, 0), number)

    def listed(self, code, number):
        """The table's entry for an effect by its number: the index of its text, None where its script gives it none, -1
        without an entry."""
        if not number and str(code) in self.plain:
            return None
        table = self.effects.get(str(code), {})
        k = table.get(str(number), -1)
        if k == -1 and number < 10 and len(table) == 1:  # the card's only effect has no number
            (k,) = table.values()
        if k == -1 and not table:
            k = self.single.get(str(code), {}).get(str(number), -1)
        if k == -1:
            k = self.ranked.get(str(code), self.ordered.get(str(code), {})).get(str(number), -1)
            k = -1 if k in table.values() else k  # that one is another effect's
        return k

    def rank(self, facts, data):
        """Which texts the effects of a card have that are offered at once and are not in the table (effects.json), whatever card it is: scripts have
        them in the order they are printed in, and Master Duel numbers them so. The first has the first text, unless order.json knows better; where
        two would have the same one, they have them in the order of their numbers."""
        offered, self.ranked = defaultdict(set), {}
        for text in [x[0] for x in facts.get("texts", ()) if x] + [a.get("text_id", 0) for a in data["actions"]]:
            offered[str(self.catalog.md.get(text & 0xffff, 0))].add((text >> 16) + 1)
        for code, numbers in offered.items():
            free = sorted(n for n in numbers if n >= NUMBERED and str(n) not in self.effects.get(code, {}))
            if len(free) < 2:
                continue
            table = self.ordered.get(code, {})
            named = [table.get(str(n), n % 10 - 1) for n in free]
            if len(set(named)) < len(free) or -1 in named:
                named = [k for _, k in sorted(table.items(), key=lambda x: int(x[0]))][:len(free)]
                named = named if len(set(named)) == len(free) else range(len(free))
            if {*self.effects.get(code, {}).values()} & {*named}:
                named = [k for k in range(16) if k not in self.effects[code].values()]
            self.ranked[code] = dict(zip(map(str, free), named))
            self.notes["effects named by their order alone"] += 1

    def effect(self, code, number):
        k = self.listed(code, number)
        self.notes["effects with a known text" if k != -1 else "effects without a known text"] += 1
        if k == -1:
            return None
        if str(code) in self.branches and k in self.options.get(str(code), {}).values():  # which line is told when it is chosen, not here
            self.notes["effects of a line not chosen in sight"] += 1
            return None
        return self.wording(code, k)

    def line(self, code, number):
        """(card, index + 2) of a line of a card's choice by its number, None for one the table does not have."""
        lines = self.options.get(str(code), OPTION_LINES.get(code, {}))
        return self.wording(code, lines.get(number, lines.get(str(number))))

    def activates(self, a):
        """Whether an option is an effect to activate the card for, which YGOPro offers with the commands. The other options
        are said while a card acts, and YGOPro asks for them there as well."""
        if self.acting in self.either and a["api"] == "dialog" and not a.get("option_code"):
            return a["args"] in ([0], [1])
        if a["api"] == "list" or a.get("option_code"):
            return a["api"] == "list" or a["md_effect"] >= NUMBERED or str(a["option_code"]) in self.branches
        return a["text_id"] in SPOKEN.get(self.acting, ())

    @staticmethod
    def option_source(actions):
        """A copied effect still labels its choices with the original card.
        Its closing system label belongs to that same ordered group."""
        if len(actions) < 2 or actions[-1].get("option_code") or any(a["api"] != "dialog" for a in actions):
            return 0
        label = actions[-1]["text_id"]
        named = actions[:-1]
        if not any(a.get("option_code") in SCRIPTED.get(label, {}) and a.get("option_code") in OPTION_LINES
                   for a in named):
            return 0
        # Once a compiled group is implicated, contradictory evidence
        # cannot be resolved by falling back to the activating card.
        code = named[0].get("option_code")
        lines = OPTION_LINES.get(code)
        if not lines or code not in SCRIPTED.get(label, {}) or label == BOTH and len(named) != 2:
            raise Unclear("incomplete scripted option group")
        previous = -1
        for a in named:
            number = a.get("md_effect")
            if a.get("option_code") != code or number not in lines or number <= previous:
                raise Unclear("conflicting scripted option group")
            previous = number
        return code

    def said(self, a, facts, option_source=0):
        """The script's text of an option, None for one without."""
        words = a["text_id"]
        if a["api"] == "list":  # the card whose effect it is
            code = self.catalog.md.get(a["card_id"], 0)
            if code != self.acting:
                k = self.granted.get(str(code))
            else:
                if words >> 16 >= NUMBERED and words & 0xffff == a["card_id"]:
                    explicit = self.text(a["card_id"], (words >> 16) + 1)
                    if explicit:
                        return explicit
                own = {*self.effects.get(str(code), {}).values()}
                k = own.pop() if len(own) == 1 else self.alone.get(str(code), {}).get(str(ZONES[self.last[3][1]]))
            return self.wording(code, k)
        if a.get("option_code"):
            return self.line(a["option_code"], a["md_effect"]) or self.text(words & 0xffff, a["md_effect"] + 1)
        if self.second is not None:
            return self.line(self.acting, a["args"][0]) if self.acting in self.either else self.effect(self.acting, SPOKEN[self.acting][words])
        return self.general(option_source or self.resolves(facts) or self.actor, words)

    def general(self, code, words):
        """The text of a card's script for an option Master Duel offers by a general one, None for one without."""
        table, which = self.paired.get(words, ({}, 0))
        return self.wording(code, table[str(code)][which] if str(code) in table else SCRIPTED.get(words, {}).get(code))

    def whose(self, link):
        """The card whose script a link's effect is of: its own, or the one that gives it the effect."""
        return self.catalog.md.get(self.heard(link).get("by") or link["card"], 0)

    def resolves(self, facts):
        """The card whose effect resolves, 0 for none."""
        return next((self.whose(x) for x in facts["chain"] if x["number"] == facts["resolving"]), 0)

    def forked(self, facts, asking):
        """What yes and what no stands for where Master Duel asks about one of two things and YGOPro offers both as options:
        each a system string or a card's text, (card, index + 2). None for any other question."""
        code, about = self.resolves(facts), self.catalog.md.get(asking.get("card", 0), 0)
        pair = self.ways.get(str(code), {}).get(str(words(asking)))
        if pair:
            return [(self.catalog.idx(code), k + 2) if k < 16 else k for k in pair]
        k = self.procedures.get(str(about))
        if k is None or words(asking) not in WAY:
            return None
        # It is about the way to summon the monster within a Normal Summon: the seat's own, or the one an effect ends in, whose
        # link is over for YGOPro by then (past()) or which asks so by its own words. "Use the effect of this card?" while a
        # link resolves is about an effect that is not activated.
        ends = facts.get("over") or words(asking) != WAY[0] and self.summoning.get(code, 0) & 1
        return [self.wording(about, k), NORMAL] if ends or self.summon and not code else None

    # What happened -----------------------------------------------------------------------------------------------------
    def count(self, link, by=1):
        """An activation is counted by its card and its text as it begins, one whose text is another card's as one without
        (history_obs.h OwnDescIndex); no longer when it goes by another text or lapses."""
        key = link["card"], link["text"][1] - 2 if link["text"] and link["text"][0] == link["card"] else 15
        use = link["use"] = self.used.setdefault(key, dict(turn=[0, 0], resolved=[0, 0], negated=0, duel=[0, 0], last=self.turn, order=0))
        use["turn"][link["side"]] += by
        use["duel"][link["side"]] += by
        if by > 0:
            link["before"] = use["last"], use["order"]
            use["last"], use["order"] = self.turn, max(x["order"] for x in self.used.values()) + 1
        elif any(use["duel"]):
            use["last"], use["order"] = link["before"]
        else:
            del self.used[key]

    def rename(self, link, text):
        self.count(link, -1)
        link["text"] = text
        self.count(link)

    def lapse(self):
        """What was activated and made no link is over."""
        if self.begun:
            self.count(self.links.pop(self.begun), -1)
            self.begun = 0

    def past(self, facts, data=None):
        """The request's facts as YGOPro has them when an effect ends in a summon by the rules: that comes once the link has
        resolved, with its choices, its moves and the windows after it. Master Duel has all of it within the link."""
        over = self.ended and self.ended == facts["resolving"] and all(x[0] != "ChainEnd" or x[3] != self.ended for x in self.log)
        if data and data.get("closing") is not None and facts["resolving"] and not over:
            over, self.called = True, data["closing"]
            self.ended = facts["resolving"]
            self.log.append(("Ended", 0, 0, self.ended, 0))
        if not over:
            return facts
        chain = [dict(x, state=2) if x["number"] == self.ended else x for x in facts["chain"]] if self.ended > 1 else []
        return dict(facts, resolving=None, chain=chain, over=True)

    def equipped_materials(self, log, k):
        """An equipped monster can be the first material in the zone
        the new Xyz monster will occupy. Its equip goes to the grave
        before the other materials move, without splitting the summon."""
        player,zone,index = place(log[k][3])
        if index != 1 or zone >= 7 or not self.equip_links:
            return False
        materials, fallen = set(), set()
        for i in range(k,len(log)):
            view,flags,old,new,mid = log[i]
            if view != "CardMove" or not mid:
                break
            p,z,j = place(old)
            if not flags and z < 7:
                if (p != player or j or (p,z) in materials or old>>14 not in (1,3)
                        or self.faces.get((p,z)) != self.card(mid)
                        or self.pose.get((p,z)) != stance(z,True,old>>15)
                        or new != player | zone<<1 | (len(materials)+1)<<6 | 1<<14):
                    return False
                materials.add((p,z))
            elif flags == 6<<16:
                if (not 7 <= z <= 11 or j or old>>14 != 1 or (p,z) in fallen or self.pose.get((p,z)) != 5
                        or self.faces.get((p,z)) != self.card(mid)
                        or self.equip_links.get((p,z)) not in materials
                        or place(new)[:2] != (p,GRAVE) or new>>14 != 1):
                    return False
                fallen.add((p,z))
            else:
                return (bool(fallen) and fallen == {e for e,host in self.equip_links.items() if host in materials}
                        and flags == 3<<16 and old == player | EXTRA_DECK<<1
                        and ((player,zone) in materials or (player,zone) not in self.faces)
                        and place(new) == (player,zone,0) and new>>14 in (1,3)
                        and self.kind(mid) & 0x800001 == 0x800001 and i+2 < len(log)
                        and log[i+1] == ["RunSpSummon",new,0,0,mid]
                        and log[i+2] == ["CutinSuccess",player,0,0x805,mid])
        return False

    def closes(self, log, k):
        """Whether row k of the log begins the summon by the rules that the resolving effect ends in: the monster of a Normal
        Summon comes, or the first of its tributes or of a summon's materials goes and the log goes on to the monster. Any
        other move by the effect has the same reason as a material's (0), so one alone says nothing: the cards an effect
        returns to a deck are no summon. Nor is a card of the extra deck that comes without materials: the effect itself
        summons that (30983281's, before the Synchro Summon it ends in)."""
        kinds, before = self.summoning.get(self.runs, 0), []
        if kinds & 2 and log[k][0] == "CardMove" and log[k][1] == 0:
            dest = place(log[k][3])
            if dest[1] < 7 and dest[2]:
                if dest[2] != 1:
                    return False
                # A suffix of a rejected group is not a new summon.
                # Keep the end of a link out of the material sequence
                # even when the intervening equip could not be verified.
                for i in range(k-1,-1,-1):
                    prior = log[i]
                    if prior[0] != "CardMove":
                        break
                    if prior[1] == 6<<16:
                        continue
                    previous = place(prior[3])
                    if not prior[1] and previous[:2] == dest[:2] and previous[2]:
                        return False
                    break
                if self.equipped_materials(log,k):
                    return True
        for view, a, b, c, _ in log[k:]:
            reason = a >> 16 if view == "CardMove" else None
            if reason not in (0, 8):
                break
            before.append(reason)
        else:
            return False
        if view == "RunSummon" or reason == 2 or reason == 5 and c >> 1 & 31 < 7:  # a Normal Summon, or a monster Set
            return bool(kinds & 1) and all(x == 8 for x in before)
        return reason == 3 and b >> 1 & 31 == EXTRA_DECK and bool(kinds & 2) and bool(before) and all(x == 0 for x in before)

    def hear(self, facts):
        new = []
        for row in (facts or {}).get("log", ()):
            # A card Master Duel took by itself among copies of one in the deck (ListType AutoSelect, told and not asked): a
            # choice of the script's with a hint of its own, which YGOPro's seat of this view is not asked either
            # (duel_env.h copies/v1). What ends the choices of an effect ends these.
            if row[0] == "RunList":
                self.taken += row[2] == AUTO
                continue
            if row[0] in OVER:
                self.taken, self.put = 0, (None, 0)
            new.append(row)
        for i, (one, two) in enumerate(zip(new, new[1:])):
            # A monster turned face-up as the cost of its own effect: YGOPro tells of the activation first, then of its cost.
            if one[0] == "CardFlipTurn" and one[2:4] == [1, 0] and one[1] >> 1 & 31 < 7 and two[0] == "CardHappen" and two[-1] == one[-1] and place(two[1]) == place(one[1]):
                new[i:i + 2] = two, one
                self.pose.setdefault(place(one[1])[:2], 8)
        # An Xyz monster that changes sides takes its materials along, which the log does not tell of. By the time of the next
        # frame it may be gone (u47 game-22 seat 1 requests 559, 625 and 724).
        under = {tuple(f["at"]): f.get("under", ()) for f in (facts or {}).get("field") or ()}
        hosts = [(b, c) for view, _, b, c, _ in new if view == "CardMove" and b and place(b)[0] != place(c)[0] and place(b)[1] < 7 > place(c)[1] and not place(c)[2]]
        new += [("Along", 0, b, c, x) for b, c in hosts for x in under.get(place(c)[:2], ())]
        self.log += new
        if any(view == "ChainSet" for view, *_ in new):
            # The choices of an activation are over once its link is set. Another chain's link begins them anew, though its
            # number and its effect may be the same.
            self.picks, self.aim, self.aimed = [], (None, 0, 0), (None, 0, 0)
        if "activating" in (facts or {}) and not facts["activating"]:
            # What was activated without a link is over (Codex 21:03 PST): since the seat took it back, unless the log has more
            # of it. Whether an answer took it back it does not say itself: no more targets, or no to a question, go on.
            at = len(self.log) if any(view in ("CardHappen", "ChainSet") for view, *_ in new) else len(self.log) - len(new)
            if new or self.calm != len(self.log):  # else the same question is asked again: that was told
                self.log.insert(at, ("Idle", 0, 0, 0, 0))
            self.calm = len(self.log)
        else:
            self.calm = -1

    def attachments(self, board, field):
        """The cards that go under an Xyz monster being placed, by the seat's own choice of them, each after what was under it:
        the zone, Master Duel's number of the card, whether it was a monster there."""
        below = {tuple(f["at"]): f.get("under", ()) for f in field}
        return [(z, x, last) for z, cid in getattr(board, "attached", ())
                for x, last in (*((x, False) for x in below.get((board.me, z), ())), (cid, True))]

    def events(self, board, field=()):
        """The event rows since the last frame; link rows told before are told again when the link moves on."""
        me, rows, told, landed, log = board.me, [], {}, {}, self.log
        self.log, self.done = [], []
        # The first turn has no TurnChange of its own: the duel starts with it, after the opening hands, which are no events.
        turns = sum(v == "TurnChange" or v == "DuelStart" for v, *_ in log)
        if self.turn is None:
            self.turn, self.phase = board.turn - turns, PHASES[MD_PHASE.index(board.phase)] if not turns else 0
        if self.turn + turns != board.turn:
            raise Unclear("turns")

        def add(kind, side=2, card=0, source=None, target=None, msg=0, act=0, at=0, to=0, value=0, amount=0, count=0, link=0):
            row = [self.turn, self.offset, 1, {0: 0, 2: 2, 11: 4}.get(kind, 3), kind, msg, side, self.phase, *split16(card)]
            for where in (source, target):
                p, z, i = where or (2, None, 0)
                row += [2, 0, 0] if where is None or z == 18 else [p ^ me, 0, 0] if z is None else [  # 18: where a Token goes
                    p ^ me, ZONES[z], position(z, i) if z < HAND else 0]
            rows.append(np.array(row + [at, to, 0, value, *split16(min(amount, 65535)), count, link, 15, act, 0, 0, 0], np.int16))
            self.offset += 1
            return rows[-1]

        def link():  # of what is told as an effect is activated or resolves; a card that moves, is drawn or changes its
            # position names the resolving link alone (mfenv/history.cc)
            return self.resolving or self.begun

        def lies(slot):
            """How a card lies where it is now, by the board where the log has not said it."""
            row = board.rows[board.refs[slot] - 1] if slot in getattr(board, "refs", ()) else None
            return slot[1] < HAND and self.pose.get(slot[:2]) or stance(slot[1], row is None or row[5] != DOWN, row is not None and row[5] == DEFENCE)

        def begin(side, card, host, text, number, at, index=None, by=0):
            """A link stands from its activation on, before its cost and its targets are chosen, as YGOPro tells it. spot is
            where the log leaves its card (follow()); index is its place in a hand or a pile, where the activation told it.
            by is the card whose effect it is, where that is another one (given())."""
            self.links[number] = self.done[-1][1] = dict(row=add(6, side, card, (*host[:2], 0), at=at, link=number), side=side, card=card,
                                                         text=text, spot=(*host[:2], index), by=by, cid=cid, does=Counter())
            self.count(self.links[number])

        def over(number, state):
            """A link resolves (1), has resolved (2) or failed (3): its row is told again."""
            x = self.links[number]
            x["failed"], x["row"][19] = state == 3, state
            told[tuple(x["row"][:2])] = x["row"]  # by its place: a later chain of the batch has the same numbers
            x["use"]["negated"] += state == 3
            x["use"]["resolved"][x["side"]] += state == 2

        if self.last and self.second is not False:
            msg, op, card, at = self.last
            add(0, 0, card, at, msg=msg, act=op)
        stands = {at for at in self.pose if at[1] < 7}  # the monster zones with a monster, not only with what was under one
        for k, row in enumerate(log):
            if self.resolving and row[0] != "Ended" and self.closes(log, k):
                log.insert(k + 1, row)
                row, self.ended = ("Ended", 0, 0, self.resolving, 0), self.resolving
            self.done.append([row, None])
            view, a, b, c, cid = row
            if view == "CardEquip":
                self.equip_links[a&255,a>>8] = b&255,b>>8
            elif self.equip_links and view in ("CardMove","CardSwap","CardFlipTurn","MonstShuffle"):
                if view == "MonstShuffle":
                    changed = {(a&1,z) for z in range(7) if b & (1<<z)}
                else:
                    changed = {place(x)[:2] for x in ((a,) if view=="CardFlipTurn" else (b,c))
                               if place(x)[1] < HAND and not place(x)[2]}
                self.equip_links = {x:y for x,y in self.equip_links.items() if x not in changed and y not in changed}
            if view == "ListDisplay":
                # The SDK receives the confirmation at this point. A
                # read-only list never changes pending command state.
                continue
            if view == "Idle":
                self.lapse()
                continue
            if view == "Along":  # an Xyz material, with its monster (hear())
                self.crossed(cid, place(b), place(c), me)
                continue
            turned, self.turned = self.turned, None  # the last row's turn of an own banished card where it lies
            if view in ("TurnChange", "DuelStart"):
                a = a if view == "TurnChange" else next((x[1] for x in log[k:] if x[0] == "PhaseChange"), me)  # whose it is
                if self.turn:
                    rows.append(np.array([self.turn, -1] + [0] * 27, np.int16))
                self.turn, self.offset, self.phase, self.links = self.turn + 1, 0, 0, {}
                self.begun, self.commanded, self.ended = 0, None, 0
                for use in self.used.values():
                    use.update(turn=[0, 0], resolved=[0, 0], negated=0)
                add(11, int(a != me))
                continue
            if not self.turn:  # the opening hands
                self.known.hear(view, a, b, c, 0, me)
                continue
            # Without an effect's number it is a card's own activation only right after the card came to its place or was
            # turned up there; else a lasting effect applies, which activates nothing.
            starts = view == "Begins" or view == "CardHappen" and (c >> 16 or 7 <= a >> 1 & 31 < HAND and self.placed == a)
            if starts and self.second is not None and all(x[0] != "ChainSet" for x in log[k:]):
                self.log = log[k:]  # the open question is which of its effects: YGOPro asks that before the activation
                self.done.pop()
                break
            self.placed = c if view == "CardMove" else a if view == "CardFlipTurn" and b == 1 else None
            if view != "CardLockon":  # what tells the other player of the zone just named
                self.zoned = []
            if view in ENDS:
                self.summon = None
            card = self.card(cid)
            self.known.hear(view, a, b, c, card, me)
            p, z, i = at = place(a)
            up, defence = a >> 14 & 1, a >> 15 & 1
            if view == "CardMove" and place(b) != place(c):
                old, new = place(b)[:2], place(c)[:2]
                known = not 7 <= old[1] < HAND or old in self.entered  # from another such zone it brings its equip along
                self.entered -= {old, new}
                self.entered |= {new} if known and 7 <= new[1] < HAND else set()
            elif view == "CardFlipTurn" and b == 1 and c != 4 and 7 <= z < HAND:  # face-down until now, so on no monster
                self.entered.add(at[:2])
            if view == "PhaseChange":
                self.phase = PHASES[b]
                self.lapse()  # no activation goes on into another phase
                self.commanded = None
            elif view == "CardMove":
                old, new = place(b), place(c)
                if self.begun and old[1] < 7 and (old[2] or a >> 16 & 8):  # 8: as a cost
                    self.links[self.begun]["does"]["materials" if old[2] else "released"] += 1
                if old != new:
                    self.follow(old, new, card, me)
                if b and old[0] != new[0]:
                    self.crossed(cid, old, new, me)
                down = [where[:2] == (me, BANISHED) and not v >> 14 & 1 for where, v in ((old, b), (new, c))]
                if down[0] != down[1]:
                    self.banished(cid, old if old == new else None, down[1], view, turned)
                if card and card == self.summon and new[1] < 7:
                    self.summon = None
                under = [where[1] < 7 and where[2] > 0 for where in (old, new)]  # an Xyz material, which lies no way of its own
                # In an extra deck Pendulum Monsters lie face-up; another card is turned up there only to be shown (face_up).
                open_ = [v >> 14 & 1 and (where[1] != EXTRA_DECK or self.kind(cid) & PENDULUM) for where, v in ((old, b), (new, c))]
                was, now = (0 if x else stance(v >> 1 & 31, y, v >> 15 & 1) for x, y, v in zip(under, open_, (b, c)))
                if a >> 16 == 9 and old[1] == DECK and new[1] == HAND:
                    side, count = new[0] ^ me, 1
                    if rows and rows[-1][4] == 4 and rows[-1][6] == side:  # one draw of several cards
                        count, self.offset = rows.pop()[22] + 1, self.offset - 1
                    if card and not side:  # the seat's own are named one by one before the draw is told
                        add(2, 0, card, msg=29, link=link())
                    add(4, side, source=(new[0], DECK, 0), target=(new[0], None, 0), count=count, link=self.resolving)[14] = 2
                elif under[1] and old[:2] in self.attached:
                    pass  # told when the monster's zone was asked for
                elif old != new:
                    # YGOPro names no card of the other player's that goes to a hand or a deck, or comes to lie face-down.
                    unnamed = new[0] != me and not under[1] and new[1] != GRAVE and (new[1] in (HAND, DECK) or not c >> 14 & 1)
                    row = add(3, card=0 if unnamed else card, source=old, target=new, at=was, to=now, link=self.resolving)
                    row[26] = under[0] | under[1] << 1  # as YGOPro's packet has it (v7_unified.h Aside)
                    if under[0] and old[:2] not in stands:
                        row[12] = 0  # its monster has left
                    # An Xyz Summon: under the monster while it is in the extra deck. It may come to the zone of a material.
                    moves = takewhile(lambda x: x[0] == "CardMove", log[k + 1:])
                    if under[1] and (new[:2] not in stands or any(place(x[2])[1] == EXTRA_DECK and place(x[3])[:2] == new[:2] for x in moves)):
                        row[14:16] = ZONES[EXTRA_DECK], 0
                    if not under[1]:
                        landed[new[:2]] = row
                if not under[0]:
                    self.faces.pop(old[:2], None)
                if new[1] < HAND and not under[1]:
                    self.pose[new[:2]], self.faces[new[:2]] = now, card
                for where, stays in ((old, False), (new, True)):
                    if where[1] < 7 and not where[2]:
                        (stands.add if stays else stands.discard)(where[:2])
                if old[1] == EXTRA_DECK and new[1] < 7:
                    self.attached = set()
            elif view == "CardFlipTurn" and c != 4:  # 4: a face-down card is only shown (CardLockon tells it), and lies as before
                if at[:2] == (me, BANISHED):
                    self.banished(cid, at, not up, view, turned)
                now = stance(z, up, defence)
                if c == 3:  # a card shown as it is summoned: its move named it face-down
                    self.pose[at[:2]] = now
                    if at[:2] in landed:
                        landed[at[:2]][17], landed[at[:2]][8:10] = now, split16(card)
                if c == 3 or self.pose.get(at[:2]) == now:
                    continue
                was = self.pose.get(at[:2]) if z < 7 else None
                was = was or ((8 if z < 7 else 10) if b else (5 - now if z < 7 and c == 2 and up else 1 if z < 7 else 5))
                self.pose[at[:2]] = now
                add(5, card=card or self.faces.get(at[:2], 0), source=at, target=at, at=was, to=now, link=self.resolving)
            elif view in ("CardHappen", "Begins"):
                by = self.given(cid, b)
                self.actor, begun = self.catalog.md.get(by or cid, 0), self.early and self.links.get(self.begun)
                self.early = view == "Begins"  # an activation the log is yet to tell of
                if view == "CardHappen":
                    self.happened[card] = cid, c >> 16, by
                if begun and starts and (card, p ^ me) == (begun["card"], begun["side"]):
                    text, begun["by"] = self.text(cid, c >> 16, by), by
                    self.notes["activations by another effect than their lines said"] += text != begun["text"]
                    self.rename(begun, text)
                elif view == "Begins":
                    self.lapse()
                    self.begun = 1 + sum(x["row"][19] < 1 for x in self.links.values())
                    if self.begun == 1:
                        self.links = {}
                    k = self.lined.get(str(self.actor))
                    begin(p ^ me, card, at, self.text(cid, 0) if k is None else self.wording(self.actor, k), self.begun, lies(at), i)
                elif starts:
                    self.lapse()
                    self.begun = 1 + sum(x["row"][19] < 1 for x in self.links.values())
                    if self.begun == 1:
                        self.links = {}
                    way = self.way if p == me and self.way and self.way[0] == card else None
                    begin(p ^ me, card, at, way or self.text(cid, c >> 16, by), self.begun, self.pose.get(at[:2]) if z < 7 and at[:2] in self.pose else stance(z, up, defence), i, by)
            elif view == "RunDialog":  # what a player chose, told to both
                if b == 4:
                    code, number, begun = self.catalog.md.get(c & 0xffff, 0), c >> 16, self.links.get(self.begun)
                    text = self.done[-1][1] = self.line(code, number) if code else self.general(self.runs or self.actor, c)
                    asking = begun or self.links.get(self.resolving)
                    if asking and text and text[0] == asking["card"]:
                        asking["line"] = text  # which of its choices of cards come (purpose())
                    mine = bool(begun and code) and self.catalog.idx(code) == begun["card"]
                    if mine and number >= NUMBERED:  # the effect it uses with its activation (24749710: k25 game-57 seat 1 request 1365)
                        begun["uses"] = number + 1
                    elif mine and text and str(code) in self.branches:
                        # The line it is activated for: YGOPro's script has the lines as effects of their own. The option any
                        # other effect asks for changes nothing of its link there.
                        self.rename(begun, text)
                        self.notes["links named by the line chosen"] += 1
                    elif a != me and text in self.tells:  # YGOPro tells the player nothing of its own
                        row = add(2, 1, text[0], msg=10, value=text[1], link=link())
                        row[18], row[27:29] = text[1], split16(text[0])  # the native packet has it here, and the view reads it there (v7_unified.h Aside)
                        # One chosen for an activation stands right after the link and those chosen for it before: Master Duel
                        # asks for it before the cost, a script before it or after (history_obs.h PendingTurns).
                        at = next((n for n, x in enumerate(rows, 1) if begun and x is begun["row"]), len(rows) - 1)
                        at += sum(1 for _ in takewhile(lambda x: x is not row and x[4:6].tolist() == [2, 10], rows[at:]))
                        places = [int(x[1]) for x in rows[at:]]
                        rows.insert(at, rows.pop())
                        for x, n in zip(rows[at:], places):
                            x[1] = n
                elif a != me and b in DECLARED:  # YGOPro tells a player no event of its own declaration
                    value = RACES.get(c, 0) if b == 6 else ATTRIBUTES.get(c, 0) if b == 7 else 255
                    self.notes["declared Types and Attributes not known"] += not value
                    row = add(2, 1, card, msg=DECLARED[b], value=min(255, value), link=link())
                    if b == 6:  # whole, where a move has its reason (v7_unified.h)
                        row[[18, 26, 27, 28]] = list((value & 0xffffffff).to_bytes(4, "little"))
            elif view == "ChainSet":
                side, begun = (a & 1) ^ me, self.links.get(self.begun)
                if not begun or (c, card, side) != (self.begun, begun["card"], begun["side"]):  # its activation was not heard
                    self.lapse()
                    if c == 1:
                        self.links = {}
                    known = self.happened.get(card)
                    begin(side, card, (a & 1, b, 0), self.text(*known) if known else None, c, lies((a & 1, b, 0)), by=known[2] if known else 0)
                    self.notes["links whose activation was not told"] += 1
                elif not begun["text"] and (code := self.catalog.md.get(cid, 0)) in SHOWN:
                    what, counts = SHOWN[code]
                    if begun["does"][what] in counts:
                        self.rename(begun, self.line(code, counts.index(begun["does"][what])))
                self.begun, self.commanded = 0, None
            elif view == "ChainStep" and self.resolving in self.links:
                self.links[self.resolving]["works"] = True
            elif view == "CardDisable" and c in self.links:
                self.links[c]["negated"] = True
                if self.resolving and c != self.resolving and self.runs in self.negating:  # another only negates the card, and
                    over(c, 3)  # YGOPro says that a link fails for that when its turn has come
            elif view == "ChainEnd" and c == self.ended:
                self.ended = 0
            elif view in ("ChainRun", "ChainEnd") or view == "Ended" and c == self.resolving:
                done = view != "ChainRun"
                self.resolving, self.runs = 0 if done else c, self.catalog.md.get(self.links.get(c, {}).get("by") or cid, 0)
                if view == "Ended":
                    self.ended = c
                if c in self.links and not self.links[c].get("failed"):
                    x = self.links[c]
                    # A link that did nothing failed when its card was negated; else the card had only left (it resolved).
                    over(c, 1 if not done else 3 if x.get("negated") and not x.get("works") else 2)
            elif view == "CardLockon" and c == 0 and self.begun:  # a target; of the cards chosen as a link resolves it shows some alone
                slot = a & 1, b & 255, b >> 8
                self.links[self.begun]["does"]["targets"] += 1
                add(7, target=slot, to=lies(slot), link=link())
            elif view == "CardLockon" and c == 2:  # a card shown to both players
                add(2, a ^ me, card, (a, b & 255, b >> 8), msg=1, link=link())
            elif view == "BattleAttack" and c != -1:
                source, target = (a & 1, a >> 8, 0), None if c == 7 else (b, c, 0)  # a direct attack is at no place
                add(8, source=source, target=target, at=self.pose.get(source[:2], 1),
                    to=self.pose.get(target[:2], 1) if target else 0)
            elif view == "LifeDamage" and c & 255 == 1:
                add(9, a ^ me, value=LIFE[c >> 8], amount=abs(b), link=link())
            elif view in ("RunSummon", "RunSpSummon"):
                if at[:2] not in stands and self.kind(cid) & TOKEN:  # a Token comes with no move
                    add(3, card=card, target=at, to=stance(z, up, defence), link=self.resolving)
                    stands.add(at[:2])
                    self.pose[at[:2]] = stance(z, up, defence)
                add(2, p ^ me, card, at, (p, None, 0), msg=32 if view == "RunSummon" else 33, at=stance(z, up, defence), link=link())
            elif view == "CardSet":
                slot = a, b, 0
                add(2, a ^ me, 0, slot, (a, None, 0), msg=35, at=8 if b < 7 else 10, link=link())
                # YGOPro shows both players a Spell or Trap an effect has set (operations.cpp sset_g). So does Master Duel, but for
                # one that sets itself from the graveyard, where all have seen it (53792930: u47 game-11 seat 0 request 1238).
                came = next((x for x in reversed(log[:k]) if b >= 7 and x[0] == "CardMove" and place(x[3]) == slot), None)
                shown = any(x[0] == "CardLockon" and x[3] == 2 and (x[1] & 1, x[2] & 255) == slot[:2] for x in log[k + 1:])
                if came and place(came[2])[1] == GRAVE and not shown:
                    add(2, a ^ me, self.card(came[4]), slot, msg=1, link=link())
            elif view == "CardSwap":  # YGOPro's history has no row of it
                self.swapped(place(b)[:2], place(c)[:2], stands)
            elif view == "MonstShuffle":  # b: the zones of the face-down monsters a player shuffles
                add(2, msg=14, link=link())
                hidden = {(a, z) for z in range(5) if b >> z & 1}
                self.faces = {at: card for at, card in self.faces.items() if at not in hidden}
                for x in self.links.values():
                    if x["spot"] and x["spot"][:2] in hidden:  # which of them it is now is not told
                        x["spot"] = None
            elif view in ("DeckShuffle", "HandShuffle"):
                deck = view == "DeckShuffle"  # a hand's names no link: Master Duel shuffles it only after the link, YGOPro in it
                add(2, a ^ me, source=(a, None, 0), target=(a, None, 0), msg=11 if deck else 12, link=link() if deck else 0)
                for x in self.links.values() if not deck else ():
                    if x["spot"] and x["spot"][:2] == (a, HAND):  # its place there is lost
                        x["spot"] = None
            elif view == "CardEquip":
                source, target = (a & 255, a >> 8, 0), (b & 255, b >> 8, 0)
                add(2, source=source, target=target, msg=17, at=5, to=self.pose.get(target[:2], 1), link=link())
        begun = self.links.get(self.begun)
        if begun and begun["spot"] and not begun["text"] and SHOWN.get(code := self.catalog.md.get(begun["cid"], 0), ("",))[0] == "materials":
            left = next((len(f.get("under", ())) for f in field if tuple(f["at"]) == tuple(begun["spot"][:2])), None)
            if left is not None:
                paid = begun["does"]["materials"]
                lines = [i for i, cost in enumerate(SHOWN[code][1]) if paid <= cost <= paid + left]
                if len(lines) == 1:
                    self.rename(begun, self.line(code, lines[0]))
        if not self.attached:
            for z, cid, stood in self.attachments(board, field):
                if stood:  # what was under it goes along, which Master Duel does not tell of
                    add(3, card=self.card(cid), source=(me, z, 0), target=(me, EXTRA_DECK, 0), at=self.pose.get((me, z), 1))[26] = 2
                self.attached.add((me, z))
        new = {id(x) for x in rows}
        again = [x for _, x in sorted(told.items()) if id(x) not in new]  # all of the turn the batch starts in, so before its end
        rows = again + rows
        self.shown |= {named(x, 8) for x in rows if shows(x)}
        if len(self.held):  # with what the network was not shown yet, a row told again in its last state
            late = {(int(x[0]), int(x[1]) if x[1] >= 0 else 1 << 15): x for x in [*self.held, *rows]}
            rows, self.held = [x for _, x in sorted(late.items(), key=lambda x: x[0])], ()
        self.told = np.array(rows, np.int16).reshape(-1, 29)
        return self.told

    # The frame ---------------------------------------------------------------------------------------------------------
    def kind(self, cid):
        return self.catalog.stats.get(self.catalog.md.get(cid, 0), (0,))[0]

    def face_up(self, facts):
        """The cards that lie face-up in the extra decks. One that is no Pendulum Monster is only shown there, as for a cost."""
        return {(p, i): cid for p, i, cid in facts["extra"] if self.kind(cid) & PENDULUM}

    def unlabelled_triggers(self, data, semantic, keys, seen):
        """A native chain can offer two different effects from one
        instance with description zero. Their response indices still
        differ. Preserve those rows only for explicit script entries
        without a description, never for missing effect mappings."""
        rows = data["actions"]
        if data["prompt"] != "RunList" or not len(rows) == len(semantic) == len(keys) == len(seen):
            return False
        duplicates = Counter(keys)
        sources, positions, last = {}, set(), {}
        for key, action, entry, position in zip(keys, rows, semantic, seen):
            if duplicates[key] == 1:
                continue
            msg, op, code, slot, _, api, args = entry
            mid, word = action.get("card_id"), action.get("text_id")
            if ((msg,op,api) != (16,ACTIVATE,"list") or action.get("api") != api
                    or not slot or len(slot) != 3 or any(type(v) is not int for v in slot)
                    or slot[0] != data["me"] or not 0 <= slot[1] <= BANISHED or slot[2] < 0
                    or tuple(action.get("candidate_slot") or ()) != tuple(slot)
                    or not code or self.catalog.md.get(mid) != code
                    or type(word) is not int or not matches_listing(mid,word & 0xffff)
                    or not NUMBERED <= word>>16 <= 0xffff
                    or self.effects.get(str(code),{}).get(str((word>>16)+1),-1) is not None
                    or len(args) != 1 or type(args[0]) is not int or args[0] < 0 or args[0] != position
                    or list(args) != action.get("args") or position in positions
                    or sources.setdefault(key,(code,slot,mid)) != (code,slot,mid)
                    or word>>16 <= last.get(tuple(slot),-1)):
                return False
            positions.add(args[0])
            last[tuple(slot)] = word>>16
        return bool(positions)

    def frame(self, facts, data, board, menu, groups, semantic, chosen, seen):
        self.me, me, aux = board.me, board.me, np.zeros(AUX, np.uint8)
        given = alone(facts, data)
        facts, msg = self.past(given, data), MESSAGES[menu[0, 0]]
        asking = facts.get("asking") or {}
        self.fork, self.window = self.forked(facts, asking) if msg == 13 and not asking.get("effect") else None, False
        self.amounts = PAID.get(self.acting) if msg == 143 and facts["activating"] else None
        use = USES.get(words(asking), 0) if msg == 13 and asking.get("card") and not self.fork else 0
        # A card from the hand has been given its zone by then.
        activated = self.last and self.commanded is not None and (self.last[0] == 18 or self.last[0] in (10, 11, 12, 16) and self.last[1] == ACTIVATE)
        if any((view, a & 1, self.card(cid)) == ("ChainSet", me, self.commanded) for view, a, _, _, cid in self.log):  # its link stands
            activated = False
        if msg == 13 and activated and self.acting in self.either:
            msg, self.fork = 14, None
        elif self.fork or self.amounts:
            msg = 14
        elif msg == 13 and (asking.get("effect") or use or words(asking) == UNUSED):
            msg = 12
            # Whether to activate a trigger YGOPro asks only of one trigger and without a chain. While links wait it offers
            # the effect, by its name, in a window of the chain that may be left (processor.cpp process_point_event). Master
            # Duel asks its question either way, and one trigger after the other where YGOPro's window has them all. An
            # effect that is used activates nothing, and YGOPro asks whether to use it whatever the chain.
            waits = bool(facts["chain"]) and all(x["state"] == 0 for x in facts["chain"]) and not facts["resolving"] and not facts["activating"]
            self.window = not use and waits
        if self.window:
            msg = 16
        self.msg = msg
        self.due = {tuple(a["args"]) for a in data["actions"] if a.get("phase_item") in DUE}
        self.unuse(msg)
        # The cards to discard for the hand's limit as the seat's turn ends: no effect asks, and Master Duel says nothing.
        self.limit = (msg == 15 and data["prompt"] == "WaitInput" and board.phase == MD_PHASE[5] and bool(board.global_[7])
                      and not (facts["chain"] or facts["resolving"] or facts["activating"])
                      and all(a["api"] == "target" and tuple(a["args"][:2]) == (me, HAND) for a in data["actions"]))
        if msg in (10, 11):
            self.summon = None
        self.now = asking.get("effect", 0) if use == USES[NOW] else 0
        if msg in (10, 11, 16) or use == USES[NOW]:  # with that question the card's link stands: which of its effects is its next one
            self.commanded = None
        # The second half of an activation is no act of its own. The command is told with what came of it: now, when the
        # card was already turned or placed, else once its effect is chosen, as YGOPro's network is told of it.
        self.second = None
        if msg == 14 and activated and all(map(self.activates, data["actions"])):
            self.second = any(view != "Idle" for view, *_ in self.log)
        if data["subtype"] == 6 and words(asking) == WHICH and asking["at"] and self.second is None:
            # Which line of an effect: Master Duel asks before it activates the effect, YGOPro as it is activated.
            (p, z, i), cid = asking["at"], asking["card"]
            self.log.append(("Begins", p | z << 1 | i << 6, 0, 0, cid))
            given, facts = (dict(x, activating=dict(player=p, zone=z, card=cid, effect=0, now=[p, z, i]), locked=[]) for x in (given, facts))
        if self.late and any(p != me for p, _ in self.face_up(facts)):  # one that came to lie there before the seat's view began
            self.known.open = True
        told = self.events(board, facts["field"])
        facts = self.past(given)
        self.pose = {(c["player"], c["locate"]): stance(c["locate"], c["face_up"], c.get("turned"))
                     for c in data["cards"] if c["locate"] < HAND}
        self.faces = {(c["player"], c["locate"]): self.card(c["card_id"]) for c in data["cards"] if c["locate"] < HAND}
        rows, at, public = self.rows(facts, data, board)
        if "joined" in data:
            # Such a choice lists the own deck's cards that pay a cost, which the reader has by the board alone: they may not
            # be fewer than the seat knows of its deck by all it saw, nor others where it knows the whole deck. Else the
            # frame would not be the one YGOPro's seat is shown, whose engine lists the cards that are there.
            listed = Counter(self.catalog.md.get(a["card_id"], 0) for a in data["actions"] if a.get("own_deck_candidate"))
            known = Counter(code for code in self.remains if code in data["joined"])
            if not known <= listed or self.exact and known != listed:
                raise Unclear("the own deck's cards of a joined choice")
        menu, groups = menu.copy(), np.array([at[x] for x in groups.ravel()], np.uint8)
        for x in menu:
            x[24], x[25] = at[x[24]], at[x[25]]
        aux[SUPPLIED:4] = list(SUPPLY.to_bytes(4, "big"))
        where = lambda slot: at[board.refs[tuple(slot)]] if slot and tuple(slot) in board.refs else 0
        # When it is, for the table of effects no command names (v7_branches.h Time).
        self.time = {11: 0, 10: 1}.get(msg, 2 + any(x["state"] == 0 for x in facts["chain"]) + 2 * (not board.global_[7]))
        self.asked = self.card(asking.get("card", 0)), tuple(asking["at"]) if asking.get("at") else None
        self.about = self.catalog.md.get(asking.get("card", 0), 0)
        self.uses = self.applied.get(str(self.about), use) if use == 95 else use
        # The card's own script asks about an effect of it that is not activated ("applied"). Not so where a link of the
        # card that is being activated or resolves asks within its script, or another card's script asks about this one's
        # effect, as a Witchcrafter's cost does: there the choices go on with the script that asks.
        stage, link = self.stage(facts, msg)
        asks = next((x for x in self.standing(facts, msg) if x["number"] == link), None) if stage in (1, 2) else None
        self.apart = (bool(self.uses) and str(self.about) in self.applied
                      and not (asks and self.catalog.md.get(asks["card"], 0) == self.about))
        if msg == 12 or self.window:
            menu[:, 0], menu[:, 14:18], menu[:, 24:29] = MESSAGES.index(msg), 0, 0
            # YGOPro asks whether to activate an effect of the card without naming which: ordinal 1, as here. A script's
            # description it names now and then is F42's, which the table leaves out. Its window names the effect (menu()).
            menu[menu[:, 1] == ACTIVATE, 14:18] = 1, *split16(self.asked[0]), 2
            menu[menu[:, 1] == ACTIVATE, 24] = where(self.asked[1])
        links = self.chain(facts, msg, me, where, aux)
        ordinary = self.shown <= self.ordinary
        hands = [int((rows[:, 2] == 2)[rows[:, 4] == side].sum()) for side in (0, 1)]
        if ordinary:
            for side, hand in enumerate(hands):
                aux[LIMITS + 4 * side:][:4] = 1, 6, hand, max(0, hand - 6)
        for p in (me, 1 - me):
            total, up = data["counts"][p][EXTRA_DECK], sum(at[0] == p for at in self.face_up(facts))
            aux[EXTRA + 4 * (p ^ me):][:4] = total, up, total - up, len(self.attachments(board, facts["field"])) if p == me else 0
        for p, z in facts["blocked"]:
            aux[BLOCKED + 2 * (p ^ me) + (z > 6)] |= 1 << z % 7
        self.zones(msg, menu, aux)
        own = self.own(rows, aux)
        self.known.settle(data["counts"][1 - me], [(i, self.card(cid)) for i, cid in facts["hand"]], self.notes)
        for k, row in enumerate(self.known.rows()):
            aux[KNOWN + 4 * k:][:4] = row
        used = self.activations(aux)
        self.rank(facts, data)
        menu_aux = self.menu(facts, data, menu, rows, msg, seen, 6 if not ordinary else hands[0])
        if not ordinary:
            menu_aux[:, 6] &= ~8 & 255
            menu_aux[:, 7] = 0
        if msg == 15:
            self.selection(facts, data, board, menu, rows, at, chosen, aux)
        if msg == 25:
            self.sorting(data, me, chosen, aux)
        half, self.half = self.half, None
        if msg in (18, 19):
            self.placement(facts.get("placing") or data.get("placing") or {}, msg, half, aux)
            if msg == 19:
                menu[:, 26:28] = aux[PLACEMENT:PLACEMENT + 2]
        if self.summon:
            aux[PLACEMENT + 6:PLACEMENT + 8] = split16(self.summon)
            aux[PLACEMENT + 5] |= 8
        card_aux = np.zeros((len(rows), 29), np.uint8)
        for j, (x, row) in enumerate(zip(card_aux, rows), 1):
            if row[:2].any():
                x[:2], x[28] = row[10:12], 1
                if j in self.traits:
                    attribute, race = self.traits[j]
                    x[10], x[17], x[18:22], x[28] = 1, attribute, list(race.to_bytes(4, "little")), 3
        aux[SUPPLIED] |= 2 * self.equips(facts, where, rows, card_aux)
        said = lambda: [(*m[:22], *m[23:], *x) for m, x in zip(menu.tolist(), menu_aux.tolist())]
        if msg == 14 and len(set(alike := said())) < len(menu):
            # Options whose words have no text of YGOPro's: told apart as texts of the card that asks, in the order they stand in.
            for i, (m, x) in enumerate(zip(menu, menu_aux)):
                if alike.count(alike[i]) > 1:
                    text = self.asked[0] or self.catalog.idx(self.actor or 0), i + 2
                    m[26:29], x[3:6], x[6] = (*split16(text[0]), text[1]), (*split16(text[0]), text[1]), x[6] & 253 | 4
            self.notes["options told apart by their order alone"] += 1
        if (msg != 15 and len(set(labels := said())) < len(menu)
                and not (msg == 16 and self.unlabelled_triggers(data,semantic,labels,seen))):
            raise Unclear("rows that say the same")
        glob = board.global_.copy()
        glob[57:121] = links.ravel()
        return dict(side=me, msg=msg, turn=board.turn, cards=rows, menu=menu, groups=groups, changes=told, aux=aux, menu_aux=menu_aux,
                    card_aux=card_aux, public_ids=public, own_ids=own, context=self.context(facts, msg, where),
                    activations=used, **self.common(used, aux), **{"global": glob})

    def equips(self, facts, where, rows, card_aux):
        """Which monster an equip is on, as the events since the duel began tell it; returns whether that is every equip:
        entered late, the seat may see an equip whose event it did not hear, and either card may be one it is not shown.
        An equip that came to its zone or was turned up there since then, as one just activated, is on none until its event
        (Codex 05:05 PST)."""
        ends = [(where(slot), where(host)) for slot, host in facts["equips"] if not host or tuple(host[:2]) not in self.attached]
        self.equip_links = {tuple(x[:2]):tuple(y[:2]) for x,y in facts["equips"] if x and y}
        for j, h in ends:
            if j and h and rows[j - 1][:2].any():
                card_aux[j - 1, 22] = h
                card_aux[h - 1, 23] += bool(rows[h - 1][:2].any())
        on = {tuple(slot) for slot, _ in facts["equips"] if slot}
        heard = not self.late or all((*f["at"], 0) in on or tuple(f["at"]) in self.entered for f in facts["field"] if f.get("equip"))
        return heard and all(j and h for j, h in ends)

    def common(self, used, aux):
        """What a field table without F45 reads. The activations name the lines of both seats, and there is no table without
        the other seat's: once it used one, such a field table is not supplied and refuses the frame."""
        links = [(k, int(x[0]) << 8 | int(x[1]), int(x[2])) for k, x in enumerate(aux[CHAIN + 1:CHAIN + 49].reshape(8, 6))
                 if x[5] & 1 and aux[HOSTS + 6 * k + 1]]
        return dict(common_activations=used, common_counts=aux[None, ACTIVATIONS:ACTIVATIONS + 5].copy(),
                    common_exact=not any((card, k + 2) in self.lines and use["duel"][1] for (card, k), use in self.used.items()),
                    other_lines=sum(1 << k for k, *line in links if tuple(line) in self.lines))

    def rows(self, facts, data, board):
        """The board's rows, a monster's materials before it as the engine lists them, and the public identities."""
        catalog, me, self.traits = self.catalog, board.me, {}
        under = {tuple(f["at"]): f.get("under", ()) for f in facts["field"]}
        under[me, EXTRA_DECK] = [cid for _, cid, _ in self.attachments(board, facts["field"])]
        state = {tuple(f["at"]): f for f in facts["field"]}
        slots = {ref: s for s, ref in board.refs.items()}
        order, rows, at, public = [], [], {0: 0}, []
        for i, row in enumerate(board.rows, 1):
            order.insert(len(order) - bool(row[6]), i)  # the board lists a monster first, then its materials
        deck, lying = self.remaining(facts, data, board), self.face_up(facts)
        counts, self.lies, self.remains = {}, {}, deck
        for i in order:
            at[i] = len(rows) + 1
            rows.append(board.rows[i - 1].copy())
        n = {}
        for i in order:
            row, j = rows[at[i] - 1], at[i]
            zone, p = int(row[2]), int(row[4]) ^ me
            if row[6]:  # a material: its identity, without the numbers of a card in play
                host = next(k for k in range(j, len(rows)) if not rows[k][6])
                slot = slots[order[host]]
                k = n[slot] = n.get(slot, -1) + 1
                cid = under[slot[:2]][k] if k < len(under.get(slot[:2], ())) else 0
                code = catalog.md.get(cid, 0)
                if self.card(cid):
                    x = card_row(catalog, dict(face_up=True), code, slot, me)
                    row[:2], row[7:10], row[10:16], row[16:41] = x[:2], x[7:10], 0, x[16:41]
                public.append([j, *row[:2], 2, host + 1 if rows[host][:2].any() else 0, bool(row[:2].any()) | bool(rows[host][:2].any()) << 1])
                continue
            k = counts[zone, p] = counts.get((zone, p), -1) + 1
            if zone == 1 and p == me and k < len(deck):
                row[:] = card_row(catalog, dict(face_up=False), deck[k], (p, DECK, k), me)
            elif zone == 7 and (cid := lying.get((p, k))):
                row[:2], row[5] = split16(self.card(cid)), 1
                public.append([j, *row[:2], 1, 0, 1])
                self.lies[p, k] = j, self.card(cid)
            elif zone == 2 and p != me and (cid := dict(facts["hand"]).get(k, 0)):
                self.card(cid)
                row[:] = card_row(catalog, dict(face_up=False), catalog.md[cid], (p, HAND, k), me)
            if i in slots and row[:2].any():
                f = state.get(slots[i][:2])
                if f:
                    row[10] = min(15, sum(f["counters"].values()))
                    row[11] = int(f["negated"])
                    if zone == 3 and "race" in f:  # its current Attributes as bits by their number, and its Type (facts "type")
                        self.traits[j] = (sum(bit for k, bit in ATTRIBUTES.items() if f["race"] >> k & 1),
                                          RACES.get(f["type"], 0))
            if slots.get(i) in board.down:  # an own face-down banished card as its owner sees it (own() reads it for F24)
                row[:2] = split16(catalog.idx(board.down[slots[i]]))
        self.shown |= {named(x) for x in rows if x[6] or x[2] == 5 or x[2] > 2 and POSITIONS[x[5]] & 5}  # what lies open to both
        return np.stack(rows), at, np.array(public, np.uint8).reshape(-1, 6)

    def crossed(self, cid, old, new, me):
        """A card went over to the other seat's side (Codex 15:51 PST). The side a card is on proves who controls it, not
        who owns it; a graveyard, banished cards, deck or extra deck proves its owner (a card goes to its owner's), a hand
        or a field does not, nor does what leaves the duel (zone 18). Counted by code: foreign, the opponent's cards on
        the seat's side; abroad, the seat's own cards on the opponent's side. A card that may be either seat's going over
        to the opponent's hand or field leaves its code unproven for the rest of the duel; an unnamed card coming over
        leaves the whole deck so."""
        code = self.catalog.md.get(cid, 0) if cid else 0
        home = new[1] in (EXTRA_DECK, DECK, GRAVE, BANISHED) or new[1] > BANISHED
        if new[0] == me:
            self.astray |= not code
            self.abroad[code] -= bool(self.abroad[code])
            self.foreign[code] += bool(code) and not home  # the seat's own card coming back is not told from another
        elif code and home:
            self.foreign[code] -= bool(self.foreign[code])
        elif code and not self.foreign[code]:
            self.abroad[code] += 1
        elif code:
            self.unproven.add(code)

    def banished(self, cid, at, down, view=None, turned=None):
        """An own card came to be face-down among the banished cards, or stopped being one there: one more of its code
        is there when the seat knows the card, one fewer when it left or was turned face-up, and when the seat cannot
        tell which it was, none of them is known to be there any longer.

        A card turned where it lies (at) may be told by a CardMove in place and by a CardFlipTurn, one after the other:
        the second tells the same turn and counts for nothing (Codex 15:28 PST)."""
        if at is not None:
            if turned and turned[:3] == (cid, at, down) and turned[3] != view:
                return
            self.turned = (cid, at, down, view)
        code = self.catalog.md.get(cid, 0) if cid else 0
        if down:
            if code:
                self.down[code] += 1
        elif not code:
            self.down.clear()
        elif self.down[code]:
            self.down[code] -= 1

    def remaining(self, facts, data, board):
        """The cards surely left in the own deck: the lower bound of design section 8, the same as the native view's.

        R is the recipe without every own card the seat sees elsewhere, N the cards in the deck, U = sum(R) - N those of R
        that are not in it; a card is in the deck at least R - U times, and the deck is known exactly when U is 0
        (self.exact). Its own face-down banished cards are its own, as far as face_down() proves them. One from the deck
        stays in R. A card on the seat's side is its own only as far as crossed() proves it; its own cards on the opponent's
        side are out of its deck too. A view entered after the duel began did not see what came over before: only its
        extra deck, graveyard and banished cards prove they are its own. The opponent's cards that came over are taken off
        its hand and field alone, where its own may stand too (Codex 16:01 PST: ours back from there and then to our
        graveyard), and only for this frame: a card the frame does not show (a face-down host's materials) has not left
        (Codex 16:46 PST). Seen cards the recipe cannot hold, a deck larger than R, or an unnamed card that came over
        leave the whole deck unknown."""
        left, me = Counter(data["own_deck"]["main"]), board.me
        piles = (EXTRA_DECK, GRAVE, BANISHED)
        home = Counter(code for (p, z, _), code in board.codes.items() if p == me and z in piles)
        home.update(self.face_down(board))
        away = Counter() if self.late else Counter(code for (p, z, _), code in board.codes.items() if p == me and z not in piles)
        if not self.late:
            away.update(self.catalog.md.get(c, 0) for f in facts["field"] if f["at"][0] == me for c in f.get("under", ()))
            away.update(self.catalog.md.get(c, 0) for _, c in getattr(board, "attached", ()))  # the board has them on no zone
        own = home + (away - self.foreign)
        own += self.abroad if not self.late else Counter()
        left.subtract({code: n for code, n in own.items() if code in left and code not in self.unproven})
        over = sum(left.values()) - data["counts"][me][DECK]
        if self.astray:
            self.exact = False
            self.notes["own decks an unnamed card that came over leaves unknown"] += 1
            return []
        self.exact = over == 0 and min(left.values(), default=0) >= 0
        if over < 0 or min(left.values(), default=0) < 0:
            self.notes["own decks the recipe does not fill"] += 1
            return []
        return sorted(Counter({code: n - over for code, n in left.items() if n > over}).elements(), key=self.catalog.idx)

    def face_down(self, board):
        """The seat's own face-down banished cards by code, as far as the board (board.down) and its log (self.down)
        prove them: a code as many times as the source that proves more of it says, the two never added, for they may
        tell of one card (Codex 16:54 PST). More than there are such cards is a conflict: then the board's alone."""
        named = Counter(board.down.values())
        both = named | self.down
        if sum(both.values()) > len(board.down) + self.unseen(board):
            self.notes["own face-down banished cards the log and the board disagree on"] += 1
            return named
        return both

    @staticmethod
    def unseen(board):
        """The own face-down banished cards the board names no card of."""
        return sum(1 for s, code in board.codes.items() if s[:2] == (board.me, BANISHED) and not code and s not in board.down)

    def own(self, rows, aux):
        out = []
        for k, zone in enumerate((1, 6)):
            mine = [r for r in rows if r[2] == zone and not r[4] and not r[6] and (zone == 1 or r[5] == DOWN)]
            ids = [int(r[0]) << 8 | int(r[1]) for r in mine if r[:2].any()]
            if zone == 6:  # the rows' and the log's, as face_down() takes them
                both = Counter(ids) | Counter(self.catalog.idx(code) for code in self.down.elements())
                if sum(both.values()) <= len(mine):
                    ids = list(both.elements())
            unknown = len(mine) - len(ids)
            ids.sort()
            aux[OWN + 4 * k:][:4] = len(ids), unknown, 2 | (self.exact if zone == 1 else not unknown), len(ids)
            out += [split16(x) for x in ids]
        return np.array(out, np.uint8).reshape(-1, 2)

    def activations(self, aux):
        rows = sorted(self.used.items(), key=lambda x: (not sum(x[1]["turn"]), -x[1]["order"]))
        aux[ACTIVATIONS:][:5] = *split16(len(rows)), *split16(sum(bool(sum(x["turn"])) for _, x in rows)), min(64, len(rows))
        return np.array([[1, *split16(card), k, *x["turn"], *x["resolved"], x["negated"], *x["duel"], min(255, self.turn - x["last"])]
                         for (card, k), x in rows[:64]], np.uint8).reshape(-1, 12)

    def standing(self, facts, msg):
        """The chain's links, the last of them being activated: YGOPro has it from then on, Master Duel once it is set."""
        phase, link = self.stage(facts, msg)
        if phase != 1:
            return facts["chain"]
        # set: whether the log told of its link. Until it is read, a link of that number is the chain's before.
        acts, begun = dict(facts["activating"], number=link, state=0, targets=facts["locked"], set=False), self.links.get(self.begun, {})
        if begun.get("by") == acts["card"]:  # the card whose effect it is, and not the one that activates it
            acts["card"] = begun["cid"]
        return [*facts["chain"], acts]

    def chain(self, facts, msg, me, where, aux):
        older, links = np.zeros((8, 8), np.uint8), self.standing(facts, msg)
        aux[CHAIN] = min(255, len(links))
        for k, x in enumerate(links[:8]):
            side, zone, card = x["player"] ^ me, x["zone"], self.card(x["card"])
            state = 3 if self.heard(x).get("failed") else x["state"]
            host = 1, side, *split16(card), 15, ZONES[zone], position(zone, 0) if zone < HAND else 0, state
            older[k] = host
            aux[HOSTS + 6 * k:][:6] = state + 1, side, *split16(card), host[5], host[6]
            link, text = aux[CHAIN + 1 + 6 * k:][:6], self.told_text(x)
            if text:
                link[:3], link[5] = [*split16(text[0]), text[1]], 1
            heard, now = self.heard(x), x["now"]
            spot = heard.get("spot")
            # A card that went into a deck or an extra deck is followed and has left, and YGOPro gives it no row again: not
            # the row the seat is shown of it there, as of an own card or one that lies face-up in an extra deck.
            decked = now[1] in (DECK, EXTRA_DECK) and now[:2] != [x["player"], zone] if now else heard.get("decked")
            if x["state"] == 2:
                pass
            elif decked:
                link[5] |= 2
            elif now:
                link[3], link[4], link[5] = now[:2] == [x["player"], zone], where(now), link[5] | 2 | (where(now) > 0) << 2
            elif spot and spot[0] != me and (spot[1] == EXTRA_DECK or spot[1] == HAND and spot[2] is not None):
                # In the other player's hand or extra deck the driver names the place of no card: the log still tells whether
                # the card lies where it was activated. In the hand YGOPro's view has no row of it either; a card that lies
                # face-up in the extra deck has its row there in both.
                there = not heard.get("left")
                row = self.lain(spot, card) if there and spot[1] == EXTRA_DECK else 0
                link[3], link[4], link[5] = there, row, link[5] | 2 | (row > 0) << 2
        return older

    def lain(self, spot, card):
        """The row of a link's card that lies face-up in the other player's extra deck: the card of that name there, and of
        several copies the one at the place it was activated at. The place alone does not say it: a move out of an extra
        deck tells the top of the pile for the place of the card that left (review, 12-23), so places are not followed."""
        rows = {i: j for (p, i), (j, name) in self.lies.items() if p == spot[0] and name == card}
        return rows.get(spot[2], 0) if len(rows) > 1 else next(iter(rows.values()), 0)

    def follow(self, old, new, card, me):
        """Where a move leaves the card of a link that has not resolved (F25), as YGOPro's public tracker follows it. In the
        other player's hand it is the card at a place, whose moves the log tells without a name while the places close up;
        anywhere else it is the card of that name in the zone it was last heard of. One that goes into a deck or an extra
        deck is followed no further: a card that comes out again is another. A move without a name out of a pile the seat
        cannot look into may be its move, and then it is not followed.

        The driver names the place of a card the seat is shown (a link's "now"), by the card itself: that comes first, so
        that another copy's move does not count, and a shuffle of a hand, which Master Duel does after the link and YGOPro
        within it, does not lose the card on this side."""
        for x in self.links.values():
            spot = x["spot"]
            if spot is None or x["row"][19] > 1 or old[:2] != spot[:2]:
                continue
            if spot[:2] == (1 - me, HAND):
                if spot[2] is None or old[2] > spot[2]:
                    continue
                if old[2] < spot[2]:
                    x["spot"] = (*spot[:2], spot[2] - 1)
                    continue
            elif not card:
                if spot[:2] == (1 - me, EXTRA_DECK):
                    x["spot"] = None
                continue
            elif card != x["card"]:
                continue
            decked = new[1] in (DECK, EXTRA_DECK)
            x["left"], x["decked"], x["spot"] = True, decked, None if decked else new

    def swapped(self, one, other, stands):
        """Two cards on the field change places, and what is known by the place goes with them."""
        other_of = {one: other, other: one}
        for held in (self.pose, self.faces):
            held.update([(other_of[at], held.pop(at)) for at in (one, other) if at in held])
        for held in (self.entered, stands):
            if (one in held) != (other in held):
                held ^= {one, other}
        for x in self.links.values():
            if x["spot"] and x["spot"][:2] in other_of:
                x["spot"] = (*other_of[x["spot"][:2]], x["spot"][2])

    def heard(self, link):
        """What the log told of a link."""
        told = self.links.get(link.get("number"), {})
        if link.get("number") != self.begun and (not link.get("set", True) or any(x[0] == "ChainSet" and x[3] == link.get("number") for x in self.log)):
            # The log not read yet (a prompt answered without a frame) sets the link anew: what is told is of an earlier
            # chain's link, which may be of the same card (u41 game-132 seat 1 request 1352: 33599853 after its own effect).
            return {}
        return told if (told.get("card"), told.get("side")) == (self.card(link["card"]), link["player"] ^ self.me) else {}

    def told_text(self, x):
        """The text of a link's effect, or of an activation's: the line the player chose, else that of the effect's number."""
        told, number = self.heard(x), x["effect"]
        if told.get("text"):
            return told["text"]
        # An effect with a number below those of a card's own is one that another card gives it.
        given = told.get("by") or 0 < number < NUMBERED and str(number) not in self.effects.get(str(self.catalog.md.get(x["card"], 0)), {})
        return None if given else self.text(x["card"], number)

    def unuse(self, msg):
        """The effect the seat said to use chooses its cards at once: any other prompt ends it, and so does a link that begins,
        resolves or ends, or a turn or phase. The choices of the link that went on before it are where they were."""
        if self.using and (msg != 15 or any(view in OVER for view, *_ in self.log)):
            self.using, self.aim = 0, self.aimed

    def entirely(self, data, facts, msg):
        """Whether a list asks which card comes next, of a group's cards that are all put on the field. The script asks for
        so many of the group only where it has more (effects.json "entire": 1259915 places two of its copies, and asks
        which two with three of them), and YGOPro then asks for nothing but the places, in an order of its own. Master Duel
        lists the cards for one, has it placed and lists the rest (u47 game-119 seat 1 requests 136 to 139): with as many
        listed as are still to come, whichever is taken first, the same cards get to the field. No hint of the script's
        is given for it."""
        rows, bounds = data["actions"], data.get("selection") or {}
        phase, link = self.stage(facts, msg)
        if data["prompt"] != "RunList" or phase != 2 or (bounds.get("min"), bounds.get("max")) != (1, 1) or any(a["api"] != "list" for a in rows):
            return False
        acting = next((x for x in self.standing(facts, msg) if x["number"] == link), None)
        code = self.whose(acting) if acting else 0
        number = self.entire.get(str(code), {}).get(str(PURPOSE.get(words(facts["said"]), 0)))
        if not number:
            return False
        before = self.put[1] if self.put[0] == (link, code) else 0
        self.put = (link, code), before + 1
        return len(rows) == number - before

    def purpose(self, facts, msg, goes_on):
        """What cards are chosen for, as YGOPro's hint says it: Master Duel's own text where the script still has that hint to
        give, else the script's next one, or its next choice without a hint where Master Duel does name a purpose. Without a
        list in the table, and for another effect's choices after it (LENT), Master Duel's. For the hand's limit Master Duel
        has no text: the hint is the one YGOPro's core gives, to discard. An effect the seat said to use that is no link has
        the hints of its own script, whatever resolves: one choice for each, and a choice after them is the link's again."""
        text = words(facts["said"])
        own = PURPOSE.get(text, 0)
        if text and not own:
            self.notes[f"a choice's text {text}"] += 1
        if not text and self.limit:
            return 501
        phase, link = self.stage(facts, msg)
        acting = next((x for x in self.standing(facts, msg) if x["number"] == link), None)
        if self.using and not goes_on and self.aim[0] == (self.using, None, "U", link) and self.aim[1] >= len(self.applying[str(self.using)]):
            self.using, self.aim = 0, self.aimed
        if self.using:
            code, stage, acting = self.using, "U", None
        elif phase in (1, 2):
            code, stage = self.whose(acting) if acting else self.acting, phase - 1
        else:
            code, stage = self.summoned if self.summon else self.called if self.ended else 0, "S"
        table = self.purposes.get(str(code), {})
        string = acting and self.string(acting, code, table)
        if stage == "U":
            hints = self.applying.get(str(code), ())
        elif stage == "S":
            # The monsters of a Pendulum Summon are chosen with YGOPro's hint of a Special Summon (procedure.lua
            # PendOperation), whatever summon procedure the scale has of its own.
            hints = (SPSUMMON,) if self.summon and self.scaled else table.get("S", ())
        elif string:
            # The option the player chose for the link says which of its choices come (25311006 does one of three things).
            hints = table.get(f"{string}:{self.heard(acting).get('line', (0, 0))[1] - 2}", table[string])[stage]
        else:
            hints = [hint for k, x in table.items() if k == "-" or k.isdigit() for hint in x[stage]]
        lent, hints = LENT in hints, [hint for hint in hints if hint != LENT]
        whose, (before, given, last) = (code, string, stage, link), self.aim
        if goes_on and before == whose:
            return last
        taken, self.taken = self.taken, 0  # their hints were given
        given = (given if before == whose else 0) + taken
        if lent and given >= len(hints):
            self.aim = whose, given, own
            return own
        if taken and own and list(hints[given - 1:given]) == [own]:
            # Master Duel took one card of several the script chooses with one hint (a group of a named card and another:
            # k15 game-122, seat 0, requests 65 and 66), and names that hint for the rest of them.
            self.aim = whose, given, own
            return own
        left = [(k, hint) for k, hint in enumerate(hints, 1) if k > given and (hint == DETACH) == (own == DETACH)]
        first = lambda fits: next((x for x in left if fits(x[1])), None)
        found = own and first(lambda hint: hint == own)
        if own and own not in VAGUE:
            found = found or first(lambda hint: {hint, own} == HANDS) or first(lambda hint: hint not in WORDED)
            if not found and own not in hints[:given] and not lent:
                found = left and left[0]
            hint = own
        else:
            if text and not own:  # words for a purpose no hint of YGOPro's stands for: none that has other words is meant
                found = first(lambda hint: hint not in WORDED)
            found = found or first(lambda hint: hint == PLAINLY.get(text)) or left and left[0]
            asked = [hint for hint in hints if hint != DETACH]
            hint = own if not asked or own in asked or own == TARGET else asked[-1]
        if found:
            given, hint = found
        self.notes["choices with the script's hint"] += hint != own
        self.aim = whose, given, hint
        return hint

    def string(self, acting, code, table):
        """The effect of a link or an activation as the table of purposes names it, None where that is not known: of a card
        that was only put on the field the one it uses with that. By its number where the card has several with one string, or
        without one (34447918), else by its string."""
        number = acting["effect"] or self.heard(acting).get("uses", 0)
        if f"#{number}" in table:
            return f"#{number}"
        for text in (self.told_text(acting), self.effect(code, number)):
            if text and str(text[1] - 2) in table:
                return str(text[1] - 2)
        return "-" if "-" in table and self.effects.get(str(code), {}).get(str(number), 0) is None else None

    def stage(self, facts, msg):
        """Whether an effect is being activated (1) or resolves (2), and as which link; 3 between those, 0 without a chain."""
        if facts["resolving"]:
            return 2, facts["resolving"]
        # YGOPro places a Spell or Trap before it is activated, and no card while one is; which effect it is, it asks before.
        if facts["activating"] and self.second is None and msg not in (18, 19):
            return 1, sum(x["state"] == 0 for x in facts["chain"]) + 1
        return 3 if facts["chain"] else 0, 0

    def context(self, facts, msg, where):
        out = np.zeros(48, np.uint8)
        out[:2] = self.stage(facts, msg)
        if not out[0] and msg != 15:
            self.aim = None, 0, 0
        if msg == 15 and (hint := self.purpose(facts, msg, self.going)):
            if hint < STRINGS:
                out[2:5] = 1, *split16(hint)
            else:
                out[2], out[5:7], out[7] = 3, split16(self.catalog.idx(hint >> 4)), hint & 15
        pairs = {(x["number"], where(t)) for x in self.standing(facts, msg) if x["state"] != 2 for t in x["targets"]}
        pairs = sorted(x for x in pairs if x[1])
        out[8:10] = min(16, len(pairs)), max(0, len(pairs) - 16)
        for k, x in enumerate(pairs[:16]):
            out[10 + 2 * k:][:2] = x
        out[42] = 1
        return out

    def menu(self, facts, data, menu, rows, msg, seen, hand):
        out = np.zeros((len(menu), 16), np.uint8)
        source = self.option_source(data["actions"]) if msg == 14 else 0
        for a, m, x, i in zip(data["actions"], menu, out, seen, strict=True):
            card = rows[m[25] - 1][:2] if m[25] else m[26:28] if msg in (15, 25, 142) else ()
            if len(card) and card.any() and not m[5] and not m[6]:
                x[:2], x[6] = card, 1
            if m[1] in (ATTACK, DIRECT):
                x[6] |= 192 if m[1] == DIRECT else 64
            if m[2] == 3:
                x[6], x[7] = x[6] | 8, min(15, max(0, hand - 6))
            if msg == 143:
                x[6], x[12:16] = x[6] | 32, list(int(a["args"][0]).to_bytes(4, "big"))
            text = None
            if msg != 12:
                m[14] = 0
            elif self.uses and m[1] == ACTIVATE:  # nothing is activated
                x[6], x[2] = x[6] | 2, system_id(self.uses)
            if self.window and m[1] == ACTIVATE:
                # YGOPro's window names the effect by the text its script gives it, and by none without one. Master Duel
                # gives the effect's number, which the table of effects turns into that text: where it has no entry for
                # the number, where the text is a line of the card's that is chosen later, and where the question came
                # before the choice of a line (UNUSED, without a number), the row has no text and YGOPro's may have one.
                asking, m[14] = facts.get("asking") or {}, 1
                text = self.text(asking.get("card", 0), asking.get("effect", 0))
                if not text and self.listed(self.about, asking.get("effect", 0)) is not None:
                    self.notes["triggers offered while links wait whose effect is not named"] += 1
            if a["api"] == "command" and m[1] == ACTIVATE and msg != 12:
                m[14] = 1  # an effect it does not name
                words, code, spot = facts["texts"][i][0], self.catalog.md.get(a["card_id"], 0), 0
                if a["args"][1] != NOWHERE:  # what a time offers names its effect, if it is one
                    card = rows[m[24] - 1]
                    spot = 1 if card[2] == 4 and card[5] == DOWN else card[2]  # 1: the card itself, set
                if a["args"][-1] == PLACE:
                    x[6], x[2] = x[6] | 2, system_id(1160)
                elif self.unnamed.get(str(code), {}).get(str(spot), 0) >> self.time & 1:
                    self.notes["activations of a card with several effects there"] += 1
                elif words & 0xffff:
                    text = self.text(words & 0xffff, (words >> 16) + 1)
                else:
                    self.notes["activations without a text"] += 1
            elif msg == 16 and a["api"] == "list":  # one of several effects triggered together
                m[14], text = 1, self.text(a["text_id"] & 0xffff, (a["text_id"] >> 16) + 1)
            elif msg == 14:
                way = (self.catalog.idx(self.acting), self.amounts[a["args"][0]] + 2) if self.amounts else self.fork and self.fork[not a["args"][0]]
                words, text = a["text_id"], way if isinstance(way, tuple) else None if way else self.said(a, facts, source)
                m[0], m[1], m[6], m[8:10], m[20], m[26:29] = MESSAGES.index(14), ACTIVATE, 0, 0, 0, 0
                if self.second is not None or way:
                    m[15:18], m[24] = (*split16(text[0]), 1) if text else 0, 0
                if text:
                    m[26:29] = *split16(text[0]), text[1]
                elif way:
                    x[6], x[2] = x[6] | 2, system_id(way)
                    m[28] = x[2]
                elif words in OPTIONS or words == BOTH or self.second is not None:
                    plain = words == BOTH or self.second is not None  # shown without a text
                    x[6], x[2] = x[6] | 2, 1 if plain else system_id(OPTIONS[words])
                    m[28] = x[2]
                else:
                    self.notes[f"an option's text {words}"] += 1
            if text:
                x[3:6], x[6] = [*split16(text[0]), text[1]], x[6] | 4
                if msg not in (12, 14):  # YGOPro asks whether to activate a card's effect without naming which (1)
                    m[14] = text[1]
        return out

    def goes_on(self, data, facts):
        """Whether cards were picked in this choice before: a list says so, or the reader where Master Duel asks the choice in
        a list for each card (request.py pieces()); on the field it offers only cards offered then.

        Master Duel sends each card of a choice of several where it goes as the card is picked (the two cards 38776201
        discards: u47 game-120 seat 1 requests 532 and 533), and the own hand's places close up behind it. There the choice
        goes on where nothing but that card's move is logged and the cards offered are those offered then without it, as
        cards. A pick told with another text than the pick before is another choice (the card to discard, then the one to
        summon: u47 game-56 seat 1 requests 72 and 73), and so is one that a sentence comes with after one with a text (the
        monster to summon, then its tributes, both in the hand: request.py step()). So is a pick after one that the card's
        script asks as a choice of one card and then asks again (effects.json "apart": the two targets of 29301450, u47
        game-4 seat 0 requests 848 and 849), which Master Duel asks as it asks for two cards of one choice. Where Master Duel
        summons each monster of a choice before it asks for the next (85523502), the reader says that the choice goes on."""
        if data["prompt"] == "RunList":
            self.picks = []
            return bool((data["selection"] or {}).get("picked")) or bool(data.get("goes_on"))
        aims = [a for a in data["actions"] if a["api"] == "target"]
        offered, told = {tuple(a["args"][:3]) for a in aims}, words(facts.get("said"))
        own = bool(aims) and all(a["args"][0] == self.me and a["args"][1] == HAND and a["card_id"] for a in aims)
        fan = Counter(self.catalog.md.get(a["card_id"], 0) for a in aims) if own else None
        if data.get("goes_on"):
            # A further monster of a choice whose monsters Master Duel summons one by one (request.py again()): the ones
            # picked before are the reader's (selection()), and are on the field by now.
            self.offered, self.fan, self.spoke = offered, fan, told
            return True
        last = self.picks[-1][1] if self.picks else 0
        alone = all(view == "CardLockon" or view == "CardMove" and self.catalog.md.get(card, 0) == last for view, *_, card in facts.get("log", ()))
        closed = bool(last) and alone and fan is not None and self.fan is not None and not fan - (self.fan - Counter([last]))
        other = bool(self.spoke) and (bool(told) and told != self.spoke or bool(sentence(facts)))
        whose, _, hint = self.aim  # of the pick before (purpose())
        single = whose is not None and hint in self.twice.get(str(whose[0]), ())
        there = not other and (offered <= self.offered - {p[2] for p in self.picks} or closed)
        if single or not (there or data.get("step")):  # request.py step(), which does not know the script's hints
            self.picks = []
        self.offered, self.fan, self.spoke = offered, fan, told
        return bool(self.picks)

    def selection(self, facts, data, board, menu, rows, at, chosen, aux):
        """The choice so far. Only a list tells its bounds; on the field Master Duel shows whether it may end."""
        bounds, x, self.going = data["selection"], aux[SELECTION:], self.goes_on(data, facts)
        if data["prompt"] == "RunList":
            low, high, count = bounds["min"], bounds["max"], bounds["count"]
            picked = [(at[board.refs[s]] if s in board.refs else 0, code, s) for _, s, code in chosen]
        else:
            if data.get("goes_on"):  # the monsters picked before this request and summoned since, where they were picked
                self.picks = [(0, code, slot) for _, slot, code in chosen]
            picked, low, high = self.picks, 0, 0
            count = len(self.offered) + len(picked)
        members = []
        for _, code, slot in picked:
            z, p = (slot[1], slot[0]) if slot else (DECK, board.me)
            card = self.catalog.idx(code) if code else 0
            members.append((-card, ZONES[z], p ^ board.me))
        x[:7] = (1, min(low, 255), min(high, 255), int(menu[:, 5].any()) | int(menu[:, 6].any()) << 1 | 4, min(count, 255), len(members),
                 min(16, len(members)))
        for k, (card, zone, side) in enumerate(sorted(members)[:16]):
            x[8 + 9 * k:][:5] = *split16(-card), zone, side, (card != 0) | 2

    def sorting(self, data, me, chosen, aux):
        """The order so far, and where the cards are, when that is one pile. The first card comes to lie above the others, in
        YGOPro as in Master Duel (193 of 193 orders its engine's deck was looked at after)."""
        x, piles = aux[SORT:], set()
        for a in data["actions"]:
            at = a.get("candidate_slot")
            piles.add((me, DECK) if a.get("own_deck_candidate") else tuple(at[:2] if at else a.get("candidate_pile") or ()))
        pile = piles.pop() if len(piles) == 1 else ()
        x[:3] = min(data["selection"]["count"], 255), len(chosen), min(16, len(chosen))
        x[3] = 1 | (not chosen) << 1 | (bool(pile) and pile[0] != me) << 2 | bool(pile) << 3
        x[4] = ZONES[pile[1]] if pile else 0
        for k, (number, _, code) in enumerate(chosen[:16]):
            x[5 + 3 * k:][:3] = *split16(self.catalog.idx(code)), number + 1

    def placement(self, told, msg, half, aux):
        """The card, and the half of its placement the seat said right before: the zone, or the position of one it is to
        Normal Summon or Set by an effect (placement.h)."""
        x, card = aux[PLACEMENT:], self.card(told.get("card", 0))
        if card:
            x[:2], x[5] = split16(card), 1
        known = card and half and half[:2] == (37 - msg, card)
        if known:
            x[3 + (msg == 18)] = half[2]
            x[5] |= 2 << (msg == 18)
        self.placing = card, tuple(told["at"]) if told.get("at") else None, known

    def zone(self, args):
        return args[1] + 1 + 15 * (args[0] != self.me)

    def zones(self, msg, menu, aux):
        """The zones named so far in a choice of unused ones. Master Duel does not say how many it will ask for."""
        one = lambda zone: {21: 7, 22: 6}.get(int(zone), int(zone))  # an extra monster zone, as either player's
        if msg != 24 or {one(x[19]) for x in menu} & {one(zone) for zone in self.zoned}:
            self.zoned = []
        if msg == 24:
            aux[NAMED:][:7] = 0, len(self.zoned), *sum(1 << z - 1 for z in self.zoned).to_bytes(4, "big"), 1

    def ruled(self, semantic):
        """The shared decision points answered the prompt of the last frame, not the network: the answer is an event of the
        seat's own as any other, and the network's next frame tells this one's events too (scripted_driver.h Step). What
        settled() answers is a question YGOPro does not ask, and no event."""
        self.answered(semantic)
        self.held = self.told

    def answered(self, semantic):
        """What the seat answered: the menu row's own description."""
        msg, op, code, origin, dest, api, args = semantic
        self.limit = False
        if self.second is not None:  # which effect: the command stands, and is told next if it was not yet
            self.way = self.line(self.acting, args[0]) if self.acting in self.either else None
            self.last, self.second, self.picks = None if self.second else self.last, None, []
            return
        if op == CANCEL:  # the seat may have taken back its command
            self.commanded = None
        card, at = self.catalog.idx(code) if code else 0, origin or dest
        asked = msg == 12  # whether it was asked to activate an effect of a card: the card is the one asked about
        if msg == 13:  # the frame's own kind: a question about an effect is another one (frame())
            msg = self.msg
            asked = msg == 12 or self.window
            card, at = (0, None) if asked and op == CANCEL else self.asked if asked else (self.asked[0], None)
        if self.amounts:
            msg = 14
        if msg == 14:
            way = (self.catalog.idx(self.acting), 0) if self.amounts else self.fork and self.fork[op == CANCEL]
            op, card, at = ACTIVATE, card if way is None else way[0] if isinstance(way, tuple) else 0, None
        elif msg in (18, 19):
            card, at = self.placing[0], self.placing[1] if msg == 18 else None
            if card and not self.placing[2] and api in ("target", "command"):
                self.half = msg, card, self.zone(args) if msg == 18 else POSITIONS.index(SUMMONS[args[3]])
        elif msg == 24 and api == "target":
            self.zoned.append(self.zone(args))
        elif msg == 15 and card and not at:  # a list names a card without a place where the seat cannot see it
            at = self.me, DECK, 0
        self.last = msg, op, card, at
        if msg == 15 and api == "target":
            self.picks = [*self.picks, (0, code, dest)]
        elif msg != 15:
            self.picks = []
        if msg in (10, 11, 16) or msg == 12 and api == "command":  # a command, or a window's answer: what was taken before is another effect's
            self.taken = 0
        if msg in (10, 11) and op in (3, 4, 5):
            self.summon, self.summoned, self.raised = card, code if op == 3 else 0, code
            self.scaled = op == 3 and bool(origin) and origin[1] in SCALES
        if msg in (10, 11, 12, 16) and op == ACTIVATE and not self.uses:
            self.commanded, self.acting, self.way = None if args and tuple(args) in self.due else card, self.about if asked else code, None
        if msg == 12 and op == ACTIVATE and self.now and self.begun:  # else the log tells it once it is chosen of several
            self.links[self.begun]["uses"] = self.now
        if msg == 12 and op == ACTIVATE and self.uses and self.apart and self.applying.get(str(self.about)):
            self.using, self.aimed = self.about, self.aim
