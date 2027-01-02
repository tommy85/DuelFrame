"""What happened in a Master Duel duel, as the messages YGOPro's server sends to one of its players.

The converter (../md/view.py) goes through the rows of the client's log for each frame, and leaves them with what it made of them
(Converter.done): the link of an activation, the text of an option. Here each row becomes what YGOPro says of the same thing, with
the cards at YGOPro's places (field.py) and under their passcodes. What Master Duel does not tell is left out.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import takewhile

from ..cards import EXTRA_MONSTER_TYPES, declarations
from ..traits import INSPECT_EXTRA, NEGATE_ACTIVATION
from ..md.request import ATTRIBUTES, LINK, RACES
from ..md.seat import lookup
from ..md.view import BANISHED, DECK, EXTRA_DECK, GRAVE, HAND, PENDULUM, TOKEN, place
from . import fusion, wire
from .field import Card, Field, spot
from .scripts import scripts
from .selection import TopMenu, DeckSelector
from .wire import CLOSED, OPEN

GONE = 18  # the zone of what leaves the duel, as a Token does
FUSION, RITUAL, SYNCHRO, XYZ = 0x40, 0x80, 0x2000, 0x800000  # of a card's type, with LINK
MONSTER_TYPE, NORMAL_TYPE, EFFECT_TYPE, TRAP_MONSTER, TUNER_TYPE = 1, 0x10, 0x20, 0x100, 0x1000
# Why a card moved (CardMove): by an effect, or as a material; to another zone; Normal Summoned, Special Summoned; a Spell or Trap
# placed to be activated; Set; destroyed by an effect, by battle; released; drawn; discarded; by an effect, from a deck or a pile;
# once it has resolved; placed by an effect. More than one of 256 and up: as a cost, to the top of a deck, to its bottom.
MOVED, ZONE, NORMAL, SPECIAL, PLACED, LAID, DESTROYED, BATTLE, RELEASED, DRAWN, DISCARDED, ADDED, RESOLVED, SETTLED = range(14)
COST, BOTTOM = 256, 1024
# YGOPro's reasons, by those: the ones that are not here stay what they were. And of the materials of each kind of a summon.
REASONS = {MOVED: 0x40, SPECIAL: 0x800, DESTROYED: 0x41, BATTLE: 0x21, RELEASED: 0x42, DISCARDED: 0x4040, ADDED: 0x40, RESOLVED: 0x400}
MATERIALS = {LINK: 0x10000008, SYNCHRO: 0x80008, FUSION: 0x40008, XYZ: 0x200008}
EFFECT, PAID, TRIBUTED, OFFERED, UNDER, DROPPED = 0x40, 0x80, 0x1A, 0x10004A, 0x200008, 0x20000400
BY_RULE, BY_EFFECT = 0x2000400, 0x2000040  # drawn
# YGOPro's numbers of the counters that are put on any card, by Master Duel's: Spell, Guard, Wedge, String, ... The others are of the
# cards that have a place for them, and go by those (scripts.py).
COUNTERS = {0: 0x1, 56: 0x1002, 57: 0x102a, 58: 0x1024, 59: 0x1038, 60: 0x1039, 61: 0x1041, 62: 0x1045, 63: 0x1049, 64: 0x104d, 65: 0x104f, 66: 0x105c, 67: 0x1063,
            69: 0x1065, 71: 0x106b}
DISABLED, PROPER = 1, 8  # a card's status: negated; summoned by its own rules
RULE = 5  # the edition of the rules (Master Rule 2020)


@dataclass(frozen=True)
class HandPayment:
    owner: int
    link: int
    source: tuple
    deck_card: int
    move: list
    shown: Card
    following: int


class Teller:
    def __init__(self, cards, deck=()):
        """deck: the passcodes of the seat's extra deck, in the order of its deck file."""
        self.cards, self.deck = cards, [cards.art.get(x, x) for x in deck]
        self.field, self.me = None, 0  # before the first question; Master Duel's number of the seat
        self.told = 0  # the rows of the duel's log so far
        self.lp, self.turn, self.phase = [0, 0], None, 0  # turn: whose
        self.resolving = self.acting = 0  # the link that resolves; the card of the last one
        self.summoned = 0  # the message that ends the summon under way
        self.arriving, self.summon_source = {}, {}
        self.closing = self.struck = False  # the chain has resolved, and its end is not told; in the damage step
        self.fight = ()  # the monsters that battle
        self.attack_announced = False
        self.attached = set()  # the zones of materials told to be under the Xyz monster before Master Duel moves them
        self.over = 0  # the link that is over before Master Duel ends it
        self.skip = 0  # the row of the log up to which all is told
        self.rows = ()
        self.amended = []  # where the duel reckoned from the events was not the one the request shows, since that was last looked at
        self.moved = None
        self.pile_serial = 0
        self.staying = set()
        self.last_piles = {}
        self.declaring, self.declared = None, {}
        self.name_links, self.applied_names = {}, {}
        self.chain_cards, self.negated, self.disabled = {}, set(), set()
        self.pending_link = self.running_link = self.applied_link = None
        self.extra_display = None
        self.extra_group = self.extra_choice = None
        self.extra_placing = None
        self.conversion_version = wire.CONVERSION_VERSION
        self.hand_order = {}
        self.display_slots = {}
        self.top_menu = self.top_choice = self.repeated_top = None
        self.top_closed = False
        self.pending_shuffle = None
        self.deferred_decks = ()
        self.fusion_proof = None
        self.deck_selector = None
        self.shown_hand = self.shown_selection = None
        self.before_search = None

    def code(self, card):
        """A card's passcode by Master Duel's number, that of the card itself where it is one with another artwork."""
        code = self.cards.md.get(card, 0)
        return self.cards.art.get(code, code)

    def kind(self, code):
        return self.cards.stats.get(code, (0,))[0]

    def player(self, p):
        return p ^ self.field.first

    def say(self, msg, form="", *values):
        self.out.append(wire.say(msg, form, *values))

    def hear(self, done, at, facts, board, attachments=(), *, final=False):
        """The messages of what the converter went through for a frame, after at rows of the duel. It goes through some again where
        the client did not take an answer: those are told. board: the request's; attachments: the materials of the Xyz Monster
        whose zone is asked for (Converter.attachments), which are under it there and which Master Duel moves once it is placed."""
        self.facts, self.board, self.out, self.me = facts, board, [], board["my_player"]
        self.moved = [] if not final and "pile_names" in facts else None
        # One interval can include both a promotion and the departure
        # of the promoted copy. Its old public position is needed before
        # emitting the target and move, ahead of the final refresh.
        self.staying = set()
        if self.moved is not None:
            for row in facts["pile_names"]:
                if len(row) == 6:
                    p, z, _, mid, _, entry = row
                    self.staying.add((p, z, self.code(mid), entry))
        new = done[max(0, self.told - at):]
        self.told = max(self.told, at + len(done))
        self.rows, self.made = [row for row, _ in new], [made for _, made in new]
        self.repeated_top = (self.top_menu if self.top_choice is None and not self.top_closed
                             and all(row[0] == "Idle" for row in self.rows) else None)
        if self.field is None:
            self.begin()
        self.skip = 0
        emitted = None
        for k, (view, a, b, c, card) in enumerate(self.rows):
            if k < self.skip or k == emitted:
                continue
            self.skip = k + 1
            if self.deferred_decks and not self.before_shuffle_boundary(view, b, c):
                self.flush_decks()
            if view not in ("Idle","CardLockon"):
                self.shown_hand = None
                self.top_menu = self.top_choice = None
            if view == "DeckShuffle" and (self.search_disclosure(k,a) or self.selection_shuffles(k,a)):
                # Both invalidations are already public, contiguous with
                # the end of this link and in the same seat interval.
                emitted = k + 2
                self.HandShuffle(emitted,a,0,0,0)
            if self.closing and view != "HandShuffle" and not (view == "CardMove" and a >> 16 == RESOLVED):
                self.close()
            if self.deck_selector and self.deck_selector.observe(self, k):
                continue
            if view == "CardMove" and a == 0 and self.public_grave_return(k):
                self.CardMove(k,a,b,c,card)
                # The face-up source and the new hand slot are on MOVE.
                # MD highlights that same object once before shuffling.
                self.skip = k+2
                emitted = k+3
                self.HandShuffle(emitted,b&1,0,0,0)
                continue
            if view == "CardMove" and a == 0 and fusion.payment(self, k):
                continue
            if tell := getattr(self, view, None):
                tell(k, a, b, c, card)
        if final:
            self.flush_decks()
        self.close()
        self.top_menu = self.top_choice = None  # only the interval immediately after the list
        self.top_closed = False
        if self.extra_choice and facts.get("ask",[])[:2] not in (["WaitInput",7],["RunDialog",10]):
            self.extra_choice = None
        if not final:
            self.early(attachments, facts.get("placing") or {})
            self.refresh()
            if self.moved is not None:
                self.refresh_moved()
            self.moved = None
        return self.out

    def ListDisplay(self, k, owner, zone, mark, card):
        """Send a full inspection before any optional action. Do not
        treat the displayed order as the order of a hidden deck."""
        link = mark >> 8
        self.extra_group = self.extra_choice = None
        rows = self.run(k, lambda r: r[1:3] == [owner, zone] and r[3] >> 8 == link)
        viewer = 1-owner if zone == EXTRA_DECK else owner
        if (zone not in (EXTRA_DECK, DECK) or zone == DECK and owner != self.me
                or not link or self.resolving != link or not self.running_link
                or self.running_link[0] != viewer or any(r[3] & 255 != i for i, r in enumerate(rows))):
            return
        pile = self.field.pile(owner, zone)
        codes = sorted(self.code(r[4]) for r in rows)
        if not codes or not all(codes) or len(codes) != len(pile):
            return
        player = self.player(owner)
        skip = 0
        if zone == EXTRA_DECK:
            order = self.field.slots(owner, zone, codes)
            if order is None:
                raise ValueError("extra display disagrees with previously disclosed cards")
            for code, i in zip(codes, order):
                pile[i].code = code
            codes = [x.code for x in pile]
            if self.extra_display == (link, player, tuple(codes)):
                return
            self.extra_display = link, player, tuple(codes)
            mode = self.inspection(owner)
            skip = int(mode in ("immediate", "selected"))
            if mode == "immediate":
                self.pending_shuffle = link, owner
        loc = wire.EXTRA if zone == EXTRA_DECK else wire.DECK
        body = [v for i, code in enumerate(codes) for v in (code, player, loc, i)]
        self.say(wire.CONFIRM_CARDS, "3B" + "I3B" * len(codes), self.player(viewer), skip, len(codes), *body)

    def MissedEffect(self, k, a, entry, c, card):
        """Use the address at the instant the game displayed this notice."""
        code = self.code(card)
        for z in (GRAVE, BANISHED):
            for obj in self.field.pile(self.me, z):
                if entry and obj.arrival == entry and code and obj.code == code and obj.position & OPEN:
                    self.say(wire.MISSED_EFFECT, "4BI", *self.field.place(obj), code)
                    return

    def inspection(self, owner):
        """A verified operation of the currently resolving link."""
        n = self.resolving
        source = self.chain_cards.get(n)
        if (not n or n != self.applied_link or not source or source[:3] != self.running_link
                or source[0] != 1-owner or n in self.disabled or n in self.negated or not source[3]):
            return None
        modes = INSPECT_EXTRA.get(source[2], {})
        return modes.get(source[3], modes.get(0))

    def reported_extra(self, owner, shown):
        """The choosing seat may bind only the cards it actually saw."""
        if owner == self.me or self.inspection(owner) not in ("immediate", "selected"):
            return False
        pile = self.field.pile(owner, EXTRA_DECK)
        if not shown or {i: x.code for i, x in enumerate(pile) if not x.position & OPEN} != shown:
            return False
        self.extra_display = self.resolving, self.player(owner), tuple(x.code for x in pile)
        if self.inspection(owner) == "immediate":
            self.pending_shuffle = self.resolving, owner
        return True

    def own_extra(self, owner):
        """An inspection of this seat's own Extra Deck. No remote list is consulted."""
        if owner != self.me or self.pending_shuffle or self.extra_display:
            return
        codes = tuple(x.code for x in self.field.pile(owner, EXTRA_DECK))
        if not codes or not all(codes):
            return
        player = self.player(owner)
        body = [v for i, code in enumerate(codes) for v in (code, player, wire.EXTRA, i)]
        self.say(wire.CONFIRM_CARDS, "3B" + "I3B" * len(codes), 1-player, 1, len(codes), *body)
        self.extra_display = self.resolving, player, codes
        self.pending_shuffle = self.resolving, owner

    def extra_departure(self, owner):
        mode = self.inspection(owner)
        if mode == "panel_move":
            if self.extra_display and self.extra_display[:2] == (self.resolving, self.player(owner)):
                self.pending_shuffle = self.resolving, owner
        elif mode == "selected":
            self.own_extra(owner)
            self.pending_shuffle = self.resolving, owner

    def shuffle_extra(self, owner):
        """YGOPro sends the size of the full pile. Only its owner gets
        the names. The face-up tail never joins the shuffled portion."""
        self.extra_placing = None
        self.extra_group = self.extra_choice = None
        self.field.extra_shown[owner].clear()
        pile = self.field.pile(owner, EXTRA_DECK)
        if not pile:
            return
        for card in pile:
            if not card.position & OPEN:
                card.enabled_at = 0
                if owner != self.me:
                    card.code = 0
        codes = [x.code if owner == self.me else 0 for x in pile]
        self.say(wire.SHUFFLE_EXTRA, f"2B{len(codes)}I", self.player(owner), len(codes), *codes)
        if owner == self.me:
            self.zone(owner, EXTRA_DECK)

    def run(self, k, same):
        """The rows from k on that same() is true of, which are told in one message."""
        rows = list(takewhile(lambda row: row[0] == self.rows[k][0] and same(row), self.rows[k:]))
        self.skip = k + len(rows)
        return rows

    # The beginning ---------------------------------------------------------------------------------------------------
    def begin(self):
        """The duel's start; or, where the seat came later, the duel as it is, with what happened before left out."""
        rows, board, counts = self.rows, self.board, [list(x) for x in self.board["counts"]]
        k = next((k for k, row in enumerate(rows) if row[0] == "DuelStart"), None)
        late, now = k is None, board["turn_player"]
        first = now ^ board["turn"] & 1 if late else next((a for view, a, *_ in rows[k:] if view == "PhaseChange"), now)
        self.lp = list(board["lp"])
        if late:
            self.rows, self.made, self.resolving = [], [], self.facts["resolving"] or 0
        else:
            # The first question can be after damage, or the whole duel
            # may arrive with the result. Only the public deal establishes
            # the starting LP. Damage is clamped at zero and is not invertible.
            opening = {a & 1: b for view, a, b, *_ in rows[:k] if view == "LifeSet"}
            for player, life in opening.items():
                self.lp[player] = life
            if any(view in ("LifeSet", "LifeDamage") and (a & 1) not in opening
                   for view, a, *_ in rows[k:]):
                raise ValueError("life changed without a public starting value")
        for view, a, b, c, _ in self.rows:
            if view == "CardMove":
                for v, by in ((b, 1), (c, -1)):
                    p, z, _ = place(v)
                    if z != GONE:
                        counts[p][z] += by
        self.field = Field(first)
        if not late and self.conversion_version >= 11 and (rules := scripts().get("deck_order")):
            self.deck_selector = DeckSelector(first, rules)
        for p in (0, 1):
            self.field.pile(p, DECK).extend(Card(position=8) for _ in range(counts[p][DECK]))
            own = [self.code(x["card_id"]) for x in board["cards"] if (x["player"], x["locate"]) == (p, EXTRA_DECK)] if p == self.me else []
            own += [self.code(card) for view, _, b, _, card in self.rows if view == "CardMove" and place(b)[:2] == (p, EXTRA_DECK) and p == self.me]
            known = p == self.me and len(own) == counts[p][EXTRA_DECK] and sorted(self.deck) == sorted(own)
            codes = self.deck[::-1] if known else (own + [0] * counts[p][EXTRA_DECK])[:counts[p][EXTRA_DECK]]
            pile = self.field.pile(p, EXTRA_DECK)
            for code in codes:
                obj = Card(code, 8)
                if known and not late:
                    # The native host registers the submitted Extra Deck in
                    # reverse file order, before either player draws a hand.
                    self.field.enable(obj)
                pile.append(obj)
        order = (first, 1 - first)
        self.say(wire.START, "2B2i4H", int(self.me != first), RULE, *(self.lp[p] for p in order), *(counts[p][z] for p in order for z in (DECK, EXTRA_DECK)))
        self.zone(self.me, EXTRA_DECK)

    # The log's rows ----------------------------------------------------------------------------------------------------
    def LifeSet(self, k, a, b, c, card):
        if self.lp[a & 1] != b:
            self.lp[a & 1] = b
            self.say(wire.LPUPDATE, "Bi", self.player(a & 1), b)

    def DuelStart(self, k, a, b, c, card):
        self.TurnChange(k, self.field.first, b, c, card)

    def TurnChange(self, k, a, b, c, card):
        self.calm()
        self.turn = a
        self.say(wire.NEW_TURN, "B", self.player(a))

    def PhaseChange(self, k, a, b, c, card):
        self.calm()
        self.phase = wire.PHASES[b]
        self.say(wire.NEW_PHASE, "H", self.phase)

    def calm(self):
        """Nothing goes on into another phase."""
        self.fusion_proof = None
        self.stop()
        self.arriving.clear()
        self.summon_source.clear()
        self.extra_placing = None
        self.extra_group = self.extra_choice = None
        self.summoned, self.fight, self.resolving = 0, (), 0
        self.attack_announced = False

    def concealed_exit(self, p, index, options):
        """A previously anonymous banished card is first revealed on
        departure. Use only a block of interchangeable closed objects
        whose removal agrees with the entire observed pile."""
        if (p == self.me or not options or any(x.code or x.position != CLOSED or x.pile_name or x.arrival
                or x.status or x.under or x.counters or x.kinds or x.now != (0, 0) for x in options)):
            return None
        for view, a, b, c, _ in self.rows[self.skip:]:
            if (view in ("CardSwap", "MonstShuffle")
                    or view == "CardMove" and (p, BANISHED) in (place(b)[:2], place(c)[:2])
                    or view == "CardLockon" and (a & 1, b & 255) == (p, BANISHED)
                    or view in ("CardHappen", "CardFlipTurn") and place(a)[:2] == (p, BANISHED)):
                return None
        order = self.observed_order(p, BANISHED)
        if index != len(order)-1 or self.board["counts"][p][BANISHED] != index:
            return None
        seen = [x for x in self.board["cards"] if (x["player"], x["locate"]) == (p, BANISHED)]
        if (len(seen) != index or sorted(x["index"] for x in seen) != list(range(index))
                or any(bool(x["face_up"]) != bool(x["card_id"]) or x["face_up"] and not self.code(x["card_id"])
                       for x in seen)):
            return None
        before = [(True, x.code) if x.position & OPEN else (False, 0) for x in order]
        after = [(bool(x["face_up"]), self.code(x["card_id"])) for x in sorted(seen, key=lambda x: x["index"])]
        if any(x.position & OPEN and not x.code for x in order):
            return None
        # The original SDK order supplies a stable representative.
        # The move itself supplies the name. No other slot is named.
        for i, x in enumerate(order):
            if x in options and before[:i] + before[i+1:] == after:
                return x

    def banished_back(self, p, index, stamp, code=0):
        """Bind one public card back before it is raised to the top.
        Its original SDK address remains unchanged until it leaves."""
        order = self.observed_order(p, BANISHED)
        pile = self.field.pile(p, BANISHED)
        matches = [x for x in pile if x.back == stamp]
        if (not stamp or len(matches) != 1 or not 0 <= index < len(pile)
                or len(order) != len(pile) or set(order) != set(pile)):
            raise ValueError("unmatched banished back")
        obj = matches[0]
        if (obj.position != CLOSED or obj.arrival or obj.pile_name
                or code and obj.code not in (0,code)):
            raise ValueError("conflicting banished back")
        if index == len(order)-1:
            self.field.promoted[self.player(p), wire.REMOVED] = [x for x in order if x is not obj] + [obj]
        elif order[index] is not obj:
            raise ValueError("conflicting banished back position")
        return obj

    def extra_copy(self, p, z, index, code, stamp):
        """The highlight may have moved this particular face-up copy.
        A disclosure of the face-down Extra Deck is never an entrance."""
        if z != EXTRA_DECK or type(stamp) is not int or stamp <= 0:
            raise ValueError("invalid face-up Extra Deck source")
        pile = self.field.pile(p,z)
        matches = [x for x in pile if x.extra_stay == stamp]
        if (len(matches) != 1 or not matches[0].position & OPEN or not matches[0].code
                or code and matches[0].code != code or not 0 <= index < len(pile)
                or not pile[index].position & OPEN):
            raise ValueError("unmatched face-up Extra Deck source")
        obj = matches[0]
        order = self.observed_order(p,z)
        if len(order) != len(pile) or set(order) != set(pile):
            raise ValueError("stale face-up Extra Deck order")
        if index == len(order)-1:
            self.field.promoted[self.player(p),wire.EXTRA] = [x for x in order if x is not obj] + [obj]
        elif order[index] is not obj:
            raise ValueError("conflicting face-up Extra Deck position")
        return obj

    def leaving(self, source, code, entry=0, back=0, extra=0, *, summon=False):
        """Keep public arrivals that are still present in this exact pile."""
        p, z, i = place(source)
        if extra:
            if entry or back or not source >> 14 & 1:
                raise ValueError("conflicting face-up Extra Deck departure")
            return self.extra_copy(p,z,i,code,extra)
        if back:
            if entry or z != BANISHED or source >> 14 & 1:
                raise ValueError("expected a concealed banished departure")
            return self.banished_back(p,i,back,code)
        if entry:
            if z != GRAVE and not (z == BANISHED and source >> 14 & 1):
                raise ValueError("non-public pile departure")
            matches = [x for x in self.field.pile(p, z) if x.arrival == entry and x.code == code
                       and x.position & OPEN and (p, z, code, entry) not in self.staying]
            if len(matches) != 1:
                raise ValueError("unmatched public pile departure")
            return matches[0]
        if summon and z == EXTRA_DECK and self.extra_placing and source >> 14 & 1:
            owner, link, index, shown = self.extra_placing
            if (link == self.resolving == self.applied_link and link not in self.disabled | self.negated
                    and (p, i) == (owner, index) and shown.code == code and shown in self.field.pile(p, z)
                    and not shown.position & OPEN):
                return shown
        if z==HAND and self.conversion_version>=6:
            shown = self.display_slots.get(p,{}).get(i)
            if (shown is not None and self.hand_order.get(p,{}).get(i) is shown
                    and shown in self.field.pile(p,HAND) and code in (0,shown.code)):
                return shown
        obj = self.field.find(p, z, i, code)
        if (z == EXTRA_DECK and p != self.me and source == (p | EXTRA_DECK<<1)
                and code and (any(x.code == code and x.position & OPEN for x in self.field.pile(p,z))
                              or any(x.code == code for x in self.confirmed_extra(p)))):
            # A face-down departure carries no public pile index.
            # Matching its print must not consume an established face-up
            # stay. Resolve it from the closed part of this seat's view.
            closed = [x for x in self.field.pile(p,z) if x.position & CLOSED and not x.position & OPEN and not x.extra_stay]
            named = [x for x in closed if x.code == code]
            group = [x for x in self.confirmed_extra(p) if x in named]
            if self.extra_choice in group:
                return self.extra_choice
            if len(group) == 1:
                return group[0]
            if len(named) == 1:
                return named[0]
            if named:
                raise ValueError("ambiguous concealed Extra Deck departure")
            disclosed = set(self.field.extra_shown[p].values())
            for candidate in closed:
                if (not candidate.code and candidate not in disclosed and not candidate.status
                        and not candidate.pile_name and not candidate.arrival and not candidate.under
                        and not candidate.back and not candidate.counters):
                    return candidate
            raise ValueError("no compatible concealed Extra Deck card")
        if z not in (GRAVE, BANISHED) or not obj:
            return obj
        up = z == GRAVE or bool(source & (1 << 14))
        promoted_hidden = (not up and p != self.me and code and i == len(self.field.pile(p,z))-1)
        if (not promoted_hidden and bool(obj.position & OPEN) == up
                and (p, z, obj.code, obj.arrival) not in self.staying):
            return obj
        # A previously concealed card can be named for the first
        # time as it leaves. It cannot be the public copy it passed.
        others = [x for x in self.field.pile(p, z) if bool(x.position & OPEN) == up
                  and (not code or x.code in (0, code))
                  and (p, z, x.code, x.arrival) not in self.staying]
        if not up and code and len(others) > 1:
            if equivalent := self.concealed_exit(p, i, others):
                return equivalent
        if len(others) != 1:
            raise ValueError("ambiguous public pile departure")
        return others[0]

    def vacant_until_snapshot(self, rows, player, zones, finished):
        """The two seats can receive their next questions at different
        links or even on different turns. Follow the two initially
        empty cells to the snapshot. A later named summon can occupy
        a cell without being evidence for a prior unnamed move."""
        cells = dict.fromkeys(zones,0)

        def vacant(p,z):
            return p == player and cells.get(z) == 0

        links = {n:source[:3] for n,source in self.chain_cards.items() if n < finished}
        if links and (len(links) != finished-1 or set(links) != set(range(1,finished))):
            return False
        excluded = self.disabled | self.negated
        cancelled = set()
        resolving = bool(links)
        stage = None
        for k,(kind,a,b,c,mid) in enumerate(rows):
            if kind == "Idle":
                continue
            if kind in ("ChainSet","ChainRun","ChainStep","ChainEnd"):
                actor = a&1,b,self.code(mid)
                if not actor[2] or a != 257*actor[0] or actor[0] == player and b in cells and cells[b] != mid:
                    return False
                if kind == "ChainSet":
                    if resolving or c != len(links)+1:
                        return False
                    if c == 1:
                        excluded = set()
                        cancelled.clear()
                    links[c] = actor
                    continue
                link = len(links)
                if (not link or links.get(link) != actor or link in excluded
                        or c != (0 if kind == "ChainStep" else link)):
                    return False
                if link in cancelled and kind == "ChainStep":
                    return False
                if kind == "ChainRun":
                    if stage is not None:
                        return False
                    resolving = True
                elif stage is None or kind == "ChainStep" and stage != "ChainRun":
                    return False
                if kind == "ChainEnd":
                    del links[link]
                    resolving = bool(links)
                    stage = None
                else:
                    stage = kind
                continue
            if kind == "CardDisable":
                # A lower link can be disabled while this seat has no
                # question. It still runs and ends without a ChainStep.
                if (self.conversion_version < 15 or stage!="ChainStep" or a or b
                        or not 0<c<len(links) or c in excluded or c in cancelled
                        or not mid or links[c][2]!=self.code(mid)):
                    return False
                cancelled.add(c)
                continue
            if kind in ("PhaseChange","TurnChange","BattleAttack"):
                if links or (kind == "BattleAttack" and
                             (vacant(a & 1,a >> 8) or vacant(b,c))):
                    return False
            elif kind == "CardMove":
                p,z,i = place(b)
                dest,zone,index = place(c)
                if p == player and z in cells:
                    if (i or not mid or cells[z] != mid or b >> 14 not in (1,3)
                            or not HAND <= zone <= BANISHED or c >> 14 not in (0,1)
                            or zone == GRAVE and not c >> 14):
                        return False
                    cells[z] = 0
                elif dest == player and zone in cells:
                    if (index or not mid or not self.code(mid) or cells[zone] or c >> 14 not in (1,3)
                            or a != SPECIAL << 16 or not HAND <= z <= BANISHED or b >> 14 not in (0,1)
                            or z == GRAVE and not b >> 14 or k+2 >= len(rows)
                            or rows[k+1] != ["RunSpSummon",c,0,0,mid]
                            or rows[k+2][:3] != ["CutinSuccess",dest,0] or rows[k+2][4] != mid
                            or rows[k+2][3] & ~0x4880 not in (4,5)):
                        return False
                    cells[zone] = mid
            elif kind == "RunSpSummon":
                p,z,i = place(a)
                if p == player and z in cells and (i or not mid or cells[z]!=mid
                        or not k or rows[k-1][0]!="CardMove" or rows[k-1][3:]!=[a,mid]):
                    return False
            elif kind == "CardHappen":
                p,z,i = place(a)
                if p == player and z in cells and (i or not mid or cells[z]!=mid):
                    return False
            elif kind == "CardLockon":
                if vacant(a & 1,b & 255):
                    return False
            elif kind == "CardEquip":
                if any(vacant(v & 255,v >> 8) for v in (a,b)):
                    return False
            elif kind in ("CardFlipTurn","RunSummon","CardSet"):
                # A seat can go through a whole opponent turn between
                # snapshots. Unrelated field actions cannot fill a cell.
                owner,slot = (a,b) if kind == "CardSet" else place(a)[:2]
                if owner == player and slot in cells:
                    return False
            elif kind not in ("HandShuffle","DeckShuffle","RunDialog","LifeDamage","LifeSet","BattleRun","CutinSuccess"):
                return False
        for z,mid in cells.items():
            count = self.board["counts"][player][z]
            visible = [(x.get("index"),x.get("card_id"),x.get("face_up")) for x in self.board["cards"]
                       if x["player"] == player and x["locate"] == z]
            if (type(count) is not int or count != int(bool(mid))
                    or visible != ([(0,mid,True)] if mid else [])):
                return False
        return True

    def empty_relocation(self, k, reason, old, new, card):
        """A declined optional relocation can report two empty zones.
        An SDK move would create an unobserved face-down monster there."""
        # A zero-reason address pair can point from an empty spell/trap
        # slot to an empty monster slot after an optional placement.
        across = self.conversion_version>=15 and reason==0 and 14<=old<24
        if (not across and (reason != ZONE << 16 or not 0<=old<10) or card or not 0<=new<10
                or old & 1 != new & 1 or not self.resolving or self.resolving != self.applied_link
                or self.resolving in self.disabled or self.resolving in self.negated
                or not self.running_link or not self.running_link[2] or k+1 >= len(self.rows)):
            return False
        p = old & 1
        view, owner, zone, n, source = self.rows[k+1]
        if (view != "ChainEnd" or n != self.resolving
                or (owner & 1, zone, self.code(source)) != self.running_link):
            return False
        # A location prompt can point at an empty cell on the other
        # side of the field. No card travels from this cell to itself.
        if across and (owner & 1 == p or self.board["counts"][p][old>>1]):
            return False
        if owner & 1 != p and (self.conversion_version < 15 or owner not in (0,257)
                                or not across and old != new
                                or self.chain_cards.get(n,())[:3]!=self.running_link):
            return False
        zones = old >> 1, new >> 1
        if not self.vacant_until_snapshot(self.rows[k+2:],p,zones,n):
            return False
        for kind, _, b, c, _ in reversed(self.rows[:k]):
            if kind == "ChainStep":
                break
            if (kind in ("CardSwap", "MonstShuffle")
                    or kind == "CardMove" and any(place(v)[0] == p and place(v)[1] in zones for v in (b,c))):
                return False
        return not any(self.field.on(p,z) for z in zones)

    def CardMove(self, k, a, b, c, card, *, top=None):
        if self.empty_relocation(k, a, b, c, card):
            return
        proof = self.shown_selection
        if proof and proof.move is self.rows[k]:
            if (top or self.resolving != proof.link or self.running_link != proof.source
                    or proof.shown not in self.field.pile(proof.owner,HAND)):
                raise ValueError("the confirmed hand payment is no longer present")
            top = proof.shown
        attaching_confirmed = self.move_card(k, a, b, c, card, top=top)
        if not attaching_confirmed:
            self.extra_group = self.extra_choice = None
        for player,zone,_ in (place(b),place(c)):
            if zone == EXTRA_DECK:
                self.field.extra_shown[player].clear()
            if zone == HAND:
                self.hand_order.pop(player,None)
                self.display_slots.pop(player,None)
        if EXTRA_DECK in (place(b)[1], place(c)[1]):
            self.extra_placing = None
        # Keep the pre-move order until the departing object has been
        # identified. A returned copy starts another stay thereafter.
        for p, z, _ in (place(b), place(c)):
            if z in (GRAVE, BANISHED):
                self.last_piles.pop((self.player(p), spot(z)[0]), None)

    def move_card(self, k, a, b, c, card, *, top=None):
        why, old, new, code = a >> 16, place(b), place(c), self.code(card)
        if old[1] == EXTRA_DECK and new[:2] != old[:2]:
            self.extra_departure(old[0])
        if EXTRA_DECK in (old[1], new[1]):
            self.extra_display = None
        if old[1] < 7 and not old[2] and (new[1] >= 7 or new[2]):
            leaving = self.field.on(*old[:2])
            self.arriving.pop(leaving, None)
            self.summon_source.pop(leaving, None)
        if why == DRAWN:
            return self.draw(k, old[0])
        if new[1] < 7 and new[2]:
            return self.attach(k, b, new, code)
        if new[1] < 7 and k + 1 < len(self.rows):
            view, _, b2, c2, other = self.rows[k + 1]
            if view == "CardMove" and place(b2) == new and place(c2) == old:
                self.skip = k + 2
                return self.swap((old, new), (code, self.code(other)))
        if old[1] == EXTRA_DECK and new[1] < 7:
            self.attached = set()
        up, side, mine = c >> 14 & 1, c >> 15 & 1, new[0] == self.me
        for view, at, _, how, shown in self.rows[k + 1:]:  # one that is only turned up as it is summoned
            if view == "CardFlipTurn" and how == 3 and place(at)[:2] == new[:2] and new[1] < 7:
                up, side, code = at >> 14 & 1, at >> 15 & 1, code or self.code(shown)
            elif view != "CardMove":
                break
        row = self.rows[k]
        x = top or self.leaving(b, code, getattr(row,"entry",0), getattr(row,"back",0),
                                getattr(row,"extra_entry",0),
                                summon=why == SPECIAL and mine and new[1] < 7 and not new[2]) or Card(code)
        if old[1] == EXTRA_DECK and new[1] == BANISHED:
            x = self.disclosed_banish(k,old[0],code) or x
        if (old[1] == EXTRA_DECK and old[0] != new[0] and new[1] < 7 and not new[2]
                and why == SPECIAL and not b >> 14 & 1 and not getattr(row,"extra_entry",0)):
            matches = [obj for obj in self.confirmed_extra(old[0]) if obj.code == code]
            if self.extra_choice in matches:
                x = self.extra_choice
            elif len(matches) == 1:
                x = matches[0]
            elif matches:
                # Only the choosing seat can know which reply was sent.
                # The owner still knows it came from this public group.
                if (mine or len({(m.status,m.extra_stay,m.pile_name,m.position) for m in matches}) > 1):
                    raise ValueError("unconfirmed same-printing Extra Deck choice")
                x = matches[0]
        if self.declaring and self.declaring[2] is x:
            self.declaring = None
        if self.declared:
            self.declared = {number: info for number, info in self.declared.items() if info[2] is not x}
        x.code = code or x.code
        reason, material = self.reason(k, why, old, x)
        was = self.field.take(x) or (self.player(old[0]), 0, 0, 0)
        if new[1] == GONE:
            now = self.player(new[0]), 0, 0, 0
        else:
            self.field.zones.pop((self.player(new[0]), *spot(new[1])), None)
            now = self.field.put(x, *new[:2], self.lies(new[1], up, side, x.code), why >= BOTTOM)
        named = mine or new[1] == GRAVE or up and new[1] not in (HAND, DECK) or new[1] == GONE
        self.say(wire.MOVE, "I4B4BI", x.code * named, *was, *now, reason)
        x.reason = reason
        x.arrival = x.pile_name = 0
        x.back = getattr(self.rows[k], "back_arrival", 0)
        x.extra_stay = getattr(self.rows[k], "extra_arrival", 0)
        if new[1] == GRAVE or new[1] == BANISHED and up:
            self.pile_serial += 1
            x.arrival = self.pile_serial
        if new[1] >= HAND:
            x.now, x.counters, x.kinds, x.status = (0, 0), {}, {}, x.status & PROPER * (new[1] in (GRAVE, BANISHED))
            if (self.moved is not None and was[:2] != now[:2]
                    and now[1] in (wire.GRAVE, wire.REMOVED, wire.EXTRA)):
                # Remember the *then* address, even if this pile is
                # renumbered by subsequent events in the same interval.
                self.moved.append((len(self.out), x, now, Card(x.code if named else 0, now[3], x.reason, x.status)))
        elif why & 255 == SPECIAL and material:
            x.status = PROPER

    def lies(self, zone, up, side, code):
        """A card's position there."""
        if zone < 7:
            return (4 if side else 1) if up else 8
        if zone == EXTRA_DECK:
            return OPEN if up and self.kind(code) & PENDULUM else 8
        return OPEN if zone == GRAVE or up and zone not in (HAND, DECK) else CLOSED

    def reason(self, k, why, old, x):
        """YGOPro's reason of a move, and whether a monster comes for whose summon cards went before it."""
        why, cost = why & 255, why & COST
        if why == SPECIAL:
            before = self.rows[k - 1] if k else ("", 0)
            return REASONS[why], old[1] == EXTRA_DECK and (bool(self.attached) or before[0] == "CardMove" and before[1] >> 16 == MOVED)
        if why not in REASONS:
            return x.reason, False
        if cost:
            return REASONS[why] & ~EFFECT | PAID, False
        if why == MOVED and old[1] < 7 and old[2]:
            return EFFECT if self.field.on(*old[:2]) else DROPPED, False
        if why in (MOVED, RELEASED):
            coming, kind = self.coming(k)
            if why == RELEASED:
                return TRIBUTED if coming in (NORMAL, LAID) else OFFERED if kind & RITUAL else REASONS[why], False
            for bit, reason in MATERIALS.items():
                if coming == EXTRA_DECK and kind & bit:
                    return reason | EFFECT * bool(self.resolving), False
        return REASONS[why], False

    def coming(self, k):
        """What the moves from row k on are made for: how the monster after them comes, or that it is from an Extra Deck, and its
        type. The request asks where to place it where the log does not have it yet."""
        for view, a, b, c, card in self.rows[k:]:
            why = a >> 16
            if view != "CardMove" or why not in (MOVED, RELEASED):
                if view == "CardMove" and why in (NORMAL, LAID, SPECIAL) and place(c)[1] < 7:
                    return EXTRA_DECK if place(b)[1] == EXTRA_DECK else why, self.kind(self.code(card))
                return 0, 0
        placing = self.facts.get("placing") or {}
        at = placing.get("at") or (0, 0, 0)
        return EXTRA_DECK if at[1] == EXTRA_DECK else SPECIAL, self.kind(self.code(placing.get("card", 0)))

    def draw(self, k, player):
        pile, codes = self.field.pile(player, DECK), []
        reason = BY_EFFECT if self.resolving else BY_RULE
        for *_, card in self.run(k, lambda row: row[1] >> 16 == DRAWN and place(row[2])[0] == player):
            x = pile[-1] if pile else Card()
            x.code, x.reason = self.code(card), reason
            self.field.take(x)
            self.field.put(x, player, HAND, CLOSED)
            codes.append(x.code * (player == self.me))
        self.say(wire.DRAW, f"2B{len(codes)}I", self.player(player), len(codes), *codes)

    def attach(self, k, source, new, code):
        """A card goes under a monster: under one that comes from an Extra Deck, while it is still there."""
        old = place(source)
        if old[:2] in self.attached:
            return
        prepared = None
        contiguous = old[1] != EXTRA_DECK
        for step in self.rows[k+1:]:
            view,flags,b,c,card = step
            if view != "CardMove":
                break
            if place(b)[1] == EXTRA_DECK and place(c) == (*new[:2], 0):
                # YGOPro attaches materials before the summon. Resolve
                # this source with exactly the same face and arrival
                # rules used by the following move of the host.
                confirmed = self.confirmed_extra(place(b)[0])
                if ((not contiguous or flags>>16 != SPECIAL)
                        and any(x.code == self.code(card) for x in confirmed)):
                    raise ValueError("interrupted attachment to a disclosed Extra Deck card")
                host = self.leaving(b,self.code(card),extra=getattr(step,"extra_entry",0),
                                    summon=flags>>16==SPECIAL and new[0]==self.me)
                if host is None:
                    raise ValueError("missing Xyz host in the Extra Deck")
                prepared = step,confirmed,contiguous,host
                break
            contiguous = (contiguous and place(b)[1] != EXTRA_DECK
                          and place(c)[:2] == new[:2] and place(c)[2] > 0)
        if not prepared and old == (*new[:2],0):
            raise ValueError("a material needs a distinct Xyz host")
        while self.skip < len(self.rows):  # what was under it and goes elsewhere goes first
            view, *move = self.rows[self.skip]
            at = place(move[1])
            if view != "CardMove" or not at[2] or at[:2] != old[:2] or at[1] > 6:
                break
            self.skip += 1
            self.CardMove(self.skip - 1, *move)
        host = self.field.on(*new[:2])
        retain = False
        if prepared:
            step,confirmed,contiguous,selected_host = prepared
            _,flags,b,_,card = step
            if confirmed and self.confirmed_extra(place(b)[0]) != confirmed:
                raise ValueError("Extra Deck selection changed while detaching materials")
            host = self.leaving(b,self.code(card),extra=getattr(step,"extra_entry",0),
                                summon=flags>>16==SPECIAL and new[0]==self.me)
            if host is not selected_host:
                raise ValueError("Xyz host changed while detaching materials")
            host.code = self.code(card) or host.code
            # The first material is sent before the host moves.
            # Keep only this verified selection, only across
            # consecutive materials for this exact destination.
            retain = contiguous and flags>>16 == SPECIAL and host in confirmed
        if host:
            from .covered import attached
            selected = attached(self,getattr(self.rows[k],"covered_pick",None),k,source,new,code,host)
            back = getattr(self.rows[k], "back", 0)
            if back or not selected:
                actual = self.leaving(source, code, getattr(self.rows[k], "entry", 0), back,
                                      getattr(self.rows[k],"extra_entry",0))
                if selected and selected is not actual:
                    raise ValueError("blind attachment differs from the selected back")
                selected = actual
            self.under(selected or Card(code), host, code)
        return retain

    def under(self, x, host, code=0):
        if x is host:
            raise ValueError("a material needs a distinct Xyz host")
        # Preserve both address spaces throughout an overlay transfer.
        # MD reports the old host as the incoming material. The core
        # moves the old materials individually before moving their host.
        addresses = ([*host.materials(), x, *x.materials()]
                     if x.under and self.conversion_version>=3 else None)
        for y in list(x.under):  # what was under it goes along
            self.under(y, host)
        x.code = code or x.code
        was, now = self.field.attach(x, host)
        if addresses is not None:
            host.md_under = addresses
        x.extra_stay = x.back = x.arrival = x.pile_name = 0
        x.reason, x.position = UNDER, OPEN
        self.say(wire.MOVE, "I4B4BI", x.code, *(was or (now[0], 0, 0, 0)), *now, UNDER)

    def early(self, attachments, placing):
        host = attachments and not self.attached and placing.get("at") and self.field.find(*placing["at"], self.code(placing["card"]))
        if host:
            for zone, card, stood in attachments:
                if stood:
                    self.under(self.field.on(self.me, zone) or Card(), host, self.code(card))
                    self.attached.add((self.me, zone))

    def CardSwap(self, k, a, b, c, card):
        self.swap((place(b), place(c)), (0, 0))

    def MonstShuffle(self, k, a, b, c, card):
        """The same MD event shuffles either row of the field. The SDK
        uses separate locations. Only the owner sees the new identities."""
        player = a & 1
        for location, zones in ((wire.MZONE, range(7)), (wire.SZONE, range(7, HAND))):
            active = [z for z in zones if b >> z & 1 and self.field.on(player, z)]
            if not active:
                continue
            cards = [self.field.on(player, z) for z in active]
            for x in cards:
                x.enabled_at = 0
            places = [n for x in cards for n in self.field.place(x)]
            self.say(wire.SHUFFLE_SET_CARD, f"2B{len(places)}B{4 * len(cards)}x", location, len(cards), *places)
            if player == self.me:
                visible = {c["locate"]: self.code(c["card_id"]) for c in self.board["cards"]
                           if c["player"] == player and not c["index"] and c["locate"] in active}
                if sorted(visible.values()) == sorted(x.code for x in cards):
                    left = list(cards)
                    for zone in active:
                        x = next(x for x in left if x.code == visible[zone])
                        left.remove(x)
                        self.field.zones[(self.player(player), *spot(zone))] = x
                    continue
            for x in cards:
                x.code = 0

    def swap(self, places, codes):
        """Two monsters change places: on one side, or as they change sides."""
        cards, at = [self.field.find(*x, code) or Card(code) for x, code in zip(places, codes)], []
        for x in cards:
            at += [x.code, *(self.field.take(x) or (0, 0, 0, 0))]
        for x, to in zip(cards, places[::-1]):
            self.field.put(x, *to[:2], x.position)
            x.enabled_at = 0  # swapping places is not evidence of registration order
        self.say(wire.SWAP, "I4BI4B", *at)

    def CardFlipTurn(self, k, a, b, c, card):
        """c: 1 by an attack, 3 as it is summoned, which its move or its summon tells, 4 only to be shown."""
        if c in (3, 4):
            return
        at = place(a)
        if at[1] == BANISHED and (back := getattr(self.rows[k],"back",0)):
            x = self.banished_back(at[0], at[2], back, self.code(card))
        elif at[1] == BANISHED and (entry := getattr(self.rows[k],"entry",0)):
            x = self.leaving(a | 1<<14, self.code(self.rows[k].prior_card), entry)
        else:
            x = self.field.find(*at, self.code(card))
        if not x:
            return
        if c == 1 and self.fight:
            self.strike()
        x.code, was, now = self.code(card) or x.code, x.position, self.lies(at[1], a >> 14 & 1, a >> 15 & 1, x.code)
        if at[1] == BANISHED:
            x.arrival = getattr(self.rows[k], "arrival", 0)
            x.pile_name = 0
            x.back = getattr(self.rows[k], "back_arrival", 0)
        if was != now:
            x.position = now
            if at[1] < HAND and now & OPEN and not was & OPEN:
                self.field.enable(x)
            if not now & OPEN:
                x.enabled_at = 0
                self.arriving.pop(x, None)
                self.summon_source.pop(x, None)
            visible = at[1] != BANISHED or at[0] == self.me or now & OPEN
            self.say(wire.POS_CHANGE, "I5B", x.code if visible else 0, *self.field.place(x)[:3], was, now)

    def RunSummon(self, k, a, b, c, card):
        """c: 1 a Flip Summon."""
        self.summon(a, card, *((wire.FLIPSUMMONING, wire.FLIPSUMMONED) if c == 1 else (wire.SUMMONING, wire.SUMMONED)))

    def RunSpSummon(self, k, a, b, c, card):
        self.summon(a, card, wire.SPSUMMONING, wire.SPSUMMONED)

    def summon(self, a, card, msg, end):
        at, code = place(a), self.code(card)
        x, position = self.field.on(*at[:2]), self.lies(at[1], a >> 14 & 1, a >> 15 & 1, code)
        if not x or self.kind(code) & TOKEN and x.code != code:  # a Token comes with no move
            x = Card(code, reason=REASONS[SPECIAL])
            self.say(wire.MOVE, "I4B4BI", code, self.player(at[0]), 0, 0, 0, *self.field.put(x, *at[:2], position), x.reason)
        x.code, x.position = code or x.code, position
        self.say(msg, "I4B", x.code, *self.field.place(x))
        x.reason = 0x10 if msg == wire.SUMMONING else x.reason
        self.summoned = end
        if msg == wire.SPSUMMONING:
            self.arriving[x] = self.player(at[0]), self.public_level(at, code, position)

    def public_level(self, at, code, position):
        """Use the current public Level where disclosed. An unnamed or
        face-down summon supplies no eligibility evidence for this trigger."""
        if not code or not position & OPEN or self.kind(code) & (XYZ | LINK):
            return 0
        for item in getattr(self, "board", {}).get("cards", ()):
            if (item["player"], item["locate"], item["index"]) != at:
                continue
            if not item.get("face_up") or self.code(item["card_id"]) != code:
                return 0
            if item.get("level") is not None:
                return item["level"]
        return self.cards.stats[code][3] & 255

    def CutinSuccess(self, k, a, b, c, card):
        """A summon has succeeded, or a monster was Set."""
        if self.summoned:
            self.say(self.summoned)
        if self.summoned == wire.SPSUMMONED:
            # Keep object identity across requests and zone changes.
            # A simultaneous summon of the source itself takes priority
            # over a field trigger on another newly summoned monster.
            contextual = lookup()[0].get("contextual", {})
            for (side, location, _), monster in self.field.zones.items():
                if location != wire.MZONE or not (monster.position & OPEN):
                    continue
                for number, variant in contextual.get(str(monster.code), {}).items():
                    if "summon" not in variant:
                        continue
                    if monster in self.arriving:
                        self.summon_source.setdefault(monster, {})[number] = 0
                    elif any(side != p and level >= variant["opposing_face_up_level"]
                             for p, level in self.arriving.values()):
                        self.summon_source.setdefault(monster, {}).setdefault(number, 1)
        self.arriving.clear()
        self.summoned = 0

    def CardSet(self, k, a, b, c, card):
        if x := self.field.on(a, b):
            self.say(wire.SET, "I4B", 0, *self.field.place(x))

    def CardHappen(self, k, a, b, c, card):
        """An effect is activated; or a lasting one applies, which makes no link."""
        p, z, i = place(a)
        origin = self.code(b or card)
        self.pending_link = (p, z, origin, c >> 16) if origin and origin == self.code(card) else None
        source = self.field.on(p, z) if not i and z < HAND else None
        if self.pending_link and source and source.code == origin and source.code in declarations()[1]:
            self.declaring = (p, z, source, source.code, 0)
        else:
            self.declaring = None
        if link := self.made[k]:
            at = place(a)
            description = self.system_description(b or card, c >> 16, at)
            entry = getattr(self.rows[k], "source_entry", 0) if 0 <= k < len(self.rows) else 0
            extra = getattr(self.rows[k],"extra_entry",0) if 0 <= k < len(self.rows) else 0
            self.chaining(link, *at, self.code(card), description, entry=entry, extra=extra)
            if description and at[1] < 7 and not at[2]:
                source = self.field.on(*at[:2])
                if source in self.summon_source and source.code == self.code(b or card):
                    self.summon_source[source].pop(str(c >> 16), None)

    Begins = CardHappen

    def system_description(self, mid, number, at=None):
        """Native wire descriptions supplied by a helper or a trigger clone."""
        tables, code = lookup()[0], self.code(mid)
        variant = tables.get("contextual", {}).get(str(code), {}).get(str(number))
        if variant and at is not None and len(at) == 3 and not at[2] and 0 <= at[1] < HAND:
            if "zone" in variant:
                return variant["zone"][int(at[1] >= 7)]
            if "summon" in variant and at[1] < 7:
                card = self.field.on(*at[:2])
                if card is not None and card.code == code and card.position & OPEN:
                    source = self.summon_source.get(card, {}).get(str(number))
                    if source is not None:
                        return variant["summon"][source]
        return tables.get("system", {}).get(str(code), {}).get(str(number), 0)

    def chaining(self, link, p, z, i, code, system=0, *, entry=0, extra=0):
        if extra:
            x = self.extra_copy(p,z,i,code,extra)
        else:
            x = self.public_promotion(p,z,i,code,entry) if entry else self.field.find(p, z, i, code)
        at = self.field.place(x) if x else (self.player(p), spot(z)[0], spot(z)[1] or 0, CLOSED)
        if x:
            x.code = code or x.code
        self.say(wire.CHAINING, "I4B3BIB", code, *at, self.player(link["side"] ^ self.me), *at[1:3],
                 system or self.text(link["text"]), int(link["row"][23]))

    def text(self, text):
        """A card's text as YGOPro numbers it, 0 for none."""
        return self.cards.codes[text[0]] * 16 + text[1] - 2 if text and text[1] > 1 else 0

    def ChainSet(self, k, a, b, c, card):
        self.fusion_proof = None
        self.attack_announced = False
        if c == 1:
            self.chain_cards.clear()
            self.negated.clear()
            self.disabled.clear()
        location = (a & 1, b, self.code(card))
        effect = self.pending_link[3] if self.pending_link and self.pending_link[:3] == location else None
        self.chain_cards[c] = (*location, effect)
        if c==1:
            self.name_links.clear()
        self.name_links.pop(c,None)
        if (self.conversion_version>=15 and k and effect and location[0]==self.me
                and self.rows[k-1][:4]==["RunDialog",self.me,5,0]
                and (name:=self.code(self.rows[k-1][4]))):
            self.name_links[c] = (self.chain_cards[c],name)
        self.pending_link = None
        if link := self.made[k]:  # its activation was not told
            self.chaining(link, a & 1, b, 0, self.code(card))
        self.declared.pop(c, None)
        if self.declaring:
            p, z, source, code, name = self.declaring
            if ((p, z) == (a & 1, b) and name and source.code == code == self.code(card)
                    and source is self.field.on(p, z)):
                self.declared[c] = self.declaring
            self.declaring = None
        self.say(wire.CHAINED, "B", c)

    def ChainRun(self, k, a, b, c, card):
        self.before_search = None
        self.shown_hand = self.shown_selection = None
        self.extra_group = self.extra_choice = None
        self.extra_placing = None
        self.extra_display = None
        self.pending_shuffle = None
        self.resolving, self.acting = c, self.code(card)
        self.pending_link = self.applied_link = None
        self.running_link = (a & 1, b, self.acting)
        if info := self.declared.get(c):
            p, z, source, code, _ = info
            if ((p, z, code) != (a & 1, b, self.acting) or source.code != code
                    or source is not self.field.on(p, z)):
                del self.declared[c]
        self.say(wire.CHAIN_SOLVING, "B", c)

    def ChainStep(self, k, a, b, c, card):
        """Only scripts that set a card hint when resolving keep a marker."""
        actor = (a & 1, b, self.code(card))
        if actor == self.running_link == self.chain_cards.get(self.resolving, ())[:3]:
            self.applied_link = self.resolving
            if (self.conversion_version>=5 and self.before_search is None and self.field
                    and str(actor[2]) in scripts().get("resolution_groups",{})):
                p = actor[0]
                self.before_search = (self.resolving, self.chain_cards[self.resolving],
                                      len(self.field.pile(p,HAND)), len(self.field.pile(p,DECK)))
            owner = 1-actor[0]
            if self.inspection(owner) == "immediate":
                self.own_extra(owner)
                self.pending_shuffle = self.resolving, owner
        if info := self.declared.pop(self.resolving, None):
            p, z, source, code, name = info
            if ((a & 1, b) == (p, z) and source is self.field.on(p, z)
                    and source.code == code == self.acting == self.code(card) and source.position & OPEN):
                self.say(wire.CARD_HINT, "5BI", *self.field.place(source), wire.CHINT_CARD, name)

    def CardDisable(self, k, a, b, c, card):
        if c:
            self.declared.pop(c, None)
            if c in self.negated:
                return
            source, target = self.chain_cards.get(self.resolving), self.chain_cards.get(c)
            if (self.resolving == self.applied_link == c + 1 and source and target and target[2]
                    and self.resolving not in self.disabled and self.resolving not in self.negated
                    and source[3] in NEGATE_ACTIVATION.get(source[2], ())
                    and target[2] == self.code(card)):
                self.negated.add(c)
                self.say(wire.CHAIN_NEGATED, "B", c)
            else:
                self.disabled.add(c)
                self.say(wire.CHAIN_DISABLED, "B", c)

    def Ended(self, k, a, b, c, card):
        """A link is over before the summon by the rules that it leads to."""
        self.ChainEnd(k, a, b, c, card)
        self.over = c

    def ChainEnd(self, k, a, b, c, card):
        declared = self.name_links.pop(c,None)
        if (declared and c==self.resolving==self.applied_link and c not in self.disabled|self.negated
                and self.chain_cards.get(c)==declared[0]
                and declared[0][:3]==self.running_link==(a&1,b,self.code(card))):
            (_,_,source,effect),name = declared
            self.applied_names.setdefault((source,effect),[]).append(name)
        self.fusion_proof = None
        self.flush_decks()
        self.before_search = None
        if k < len(self.rows) and getattr(self.rows[k], "public_return", None):
            from .deck_order import public_return
            public_return(self, k, (a & 1, b, self.code(card)))
        self.shown_hand = self.shown_selection = None
        self.extra_group = self.extra_choice = None
        self.extra_placing = None
        self.extra_display = None
        self.declared.pop(c, None)
        if c == self.over:
            self.over = 0
            return
        if self.pending_shuffle:
            link, owner = self.pending_shuffle
            if (c == link == self.resolving and self.inspection(owner)
                    and self.running_link == (a & 1, b, self.code(card))):
                self.shuffle_extra(owner)
            self.pending_shuffle = None
        # Native YGOPro starts processing a negated link but skips
        # MSG_CHAIN_SOLVED for that link. Disabled effects still solve.
        self.chain_cards.pop(c, None)
        if c not in self.negated:
            self.say(wire.CHAIN_SOLVED, "B", c)
        self.negated.discard(c)
        self.disabled.discard(c)
        self.running_link = self.applied_link = None
        self.closing, self.resolving = c == 1, 0

    def close(self):
        if self.closing:
            self.say(wire.CHAIN_END)
            self.closing = False

    def targeted_move(self, p, z, i):
        """Only the same link and an unchanged pile can bind an anonymous target."""
        link, running = self.resolving, bool(self.resolving)
        for event, _, old, new, shown in self.rows[self.skip:]:
            if event in ("CardLockon", "ChainEnd", "Ended", "PhaseChange", "TurnChange", "CardHappen"):
                return
            if event == "ChainSet":
                if link:
                    return
                link = new
            elif event == "ChainRun":
                if running or not link or new != link:
                    return
                running = True
            elif event == "CardMove":
                start = place(old)
                if start == (p, z, i) and (running or not link):
                    return old, self.code(shown)
                if (p, z) in (start[:2], place(new)[:2]):
                    return

    def observed_order(self, p, z):
        """Use a previous snapshot only while it contains these exact objects."""
        key, pile = (self.player(p), spot(z)[0]), self.field.pile(p, z)
        if key in self.field.promoted:
            return self.field.promoted[key]
        order = self.last_piles.get(key)
        return order if order is not None and set(order) == set(pile) else pile

    def public_promotion(self, p, z, index, code, entry):
        """One named stay was promoted before the next selection.
        Preserve its MD order without changing the SDK zone addresses."""
        if z not in (GRAVE, BANISHED) or type(entry) is not int or not entry or z == GRAVE and entry < 0:
            raise ValueError("invalid public promotion")
        pile = self.field.pile(p,z)
        matches = [x for x in pile if x.arrival == entry]
        if (len(matches) != 1 or not matches[0].position & OPEN or not matches[0].code
                or code and matches[0].code != code or not 0 <= index < len(pile)):
            raise ValueError("unmatched public promotion")
        obj = matches[0]
        key = self.player(p), spot(z)[0]
        order = self.observed_order(p,z)
        if len(order) != len(pile) or set(order) != set(pile):
            raise ValueError("stale public pile order")
        if index != len(pile)-1 and key in self.field.promoted and order[index] is not obj:
            raise ValueError("conflicting public promotion slot")
        # Final snapshot numbers are independent evidence only if no
        # later event could have changed the order or ended this stay.
        for view,a,b,c,_ in self.rows[self.skip:]:
            if (view == "CardMove" and (p,z) in (place(b)[:2],place(c)[:2])
                    or view == "CardLockon" and (a & 1,b & 255) == (p,z)
                    or view in ("CardHappen","Begins","CardFlipTurn") and place(a)[:2] == (p,z)):
                break
        else:
            for row in self.facts.get("pile_names", ()):
                if (len(row) == 6 and tuple(row[:2]) == (p,z)
                        and (row[2] == index) != (row[5] == entry)):
                    raise ValueError("conflicting public promotion and snapshot")
        if index == len(pile)-1:
            self.field.promoted[key] = [x for x in order if x is not obj] + [obj]
        return obj

    def untouched(self, p, z, count, prefix):
        """Copies whose order in the unselected part proves they stayed there."""
        if not prefix or not all(prefix):
            return set()
        for view, a, b, c, _ in self.rows[self.skip:]:
            if view == "CardMove":
                if any(place(at)[:2] == (p, z) and place(at)[2] < len(prefix) for at in (b, c)):
                    return set()
            elif (view == "CardLockon" and (a & 1, b & 255) == (p, z)
                  or view in ("CardHappen", "CardFlipTurn") and place(a)[:2] == (p, z)):
                return set()
        order = self.observed_order(p, z)
        if not all(x.code and x.position & OPEN for x in order) or len(order) != len(prefix) + count:
            return set()
        # Promotions keep the other cards in order. Only positions
        # shared by the leftmost and rightmost alignments are forced.
        def align(cards, codes):
            remaining = iter(cards)
            return [next((x for x in remaining if x.code == code), None) for code in codes]

        left = align(order, prefix)
        if None in left:
            return set()
        right = align(reversed(order), reversed(prefix))
        return {x for x, y in zip(left, reversed(right)) if x is y}

    def departed_grave_group(self, player, locks, events, final, serials):
        """A fully numbered group that left the grave is independent of
        any later promotion there. Check its stays forward through every
        observed transfer without guessing the order of later namesakes.
        Partial histories still require the reverse reconstruction."""
        if (not locks or any(not getattr(r,"target_entry",0) or not getattr(r,"prior_card",0)
                             for r in locks)):
            return False
        pile = self.field.pile(player,GRAVE)
        if any(not x.code or not x.position & OPEN or x.arrival<=0 for x in pile):
            return False
        present = {x.arrival:x.code for x in pile}
        if len(present)!=len(pile):
            raise ValueError("duplicate public grave arrival")
        targets = {r.target_entry for r in locks}
        exits = {getattr(r,"entry",0) for r in events
                 if r[0]=="CardMove" and place(r[2])[:2]==(player,GRAVE)}
        if not targets<=exits:
            return False
        if len(targets)!=len(locks):
            raise ValueError("repeated grave target instance")
        if not targets<=present.keys():
            raise ValueError("inconsistent public grave target")
        visible = [x for x in self.board["cards"] if (x["player"],x["locate"])==(player,GRAVE)]
        if (len(visible)!=len(final) or {x["index"] for x in visible}!=set(range(len(final)))
                or any(type(x["index"]) is not int or x.get("face_up") is not True
                       or not self.code(x.get("card_id")) for x in visible)):
            raise ValueError("incomplete final grave snapshot")
        occupied = set()
        for row in self.facts.get("pile_names",()):
            if tuple(row[:2])!=(player,GRAVE):
                continue
            i = row[2]
            if (i in occupied or not 0<=i<len(final) or final[i]!=row[3]
                    or len(row)==6 and (type(row[5]) is not int or row[5]<=0)):
                raise ValueError("inconsistent final grave position")
            occupied.add(i)
        order = [x.arrival for x in self.observed_order(player,GRAVE)]
        if len(order)!=len(present) or set(order)!=present.keys():
            raise ValueError("inconsistent initial grave order")
        prints = {}

        def match(entry,index,mid):
            if (entry not in present or not 0<=index<len(order)
                    or mid and (self.code(mid)!=present[entry] or prints.get(entry,mid)!=mid)):
                raise ValueError("inconsistent public grave reference")
            if mid:
                prints[entry] = mid
            if index==len(order)-1:
                # A top callback can include a promotion. When its old
                # position is unknown, only the interval between the
                # earliest and latest possible holes can have shifted.
                if entry in order:
                    order.remove(entry)
                elif None in order:
                    left,right = order.index(None),len(order)-1-order[::-1].index(None)
                    order[left:right+1] = [None]*(right-left)
                else:
                    raise ValueError("inconsistent promoted grave position")
                order.append(entry)
            elif order[index]!=entry and (order[index] is not None or entry in order):
                raise ValueError("inconsistent public grave position")
            else:
                order[index] = entry

        seen = set(present)
        for event in events:
            view,a,b,c,mid = event
            if view=="CardMove":
                src,dest = place(b),place(c)
                if src[:2]==(player,GRAVE):
                    entry = getattr(event,"entry",0)
                    if not entry or not mid:
                        return False
                    if not b>>14 & 1:
                        raise ValueError("inconsistent public grave departure")
                    match(entry,src[2],mid)
                    order.pop(src[2])
                    del present[entry]
                if dest[:2]==(player,GRAVE):
                    entry = getattr(event,"arrival",0)
                    if not entry or not self.code(mid):
                        return False
                    if not c>>14 & 1 or dest[2]!=len(present) or entry in seen:
                        raise ValueError("inconsistent public grave arrival")
                    seen.add(entry)
                    present[entry] = self.code(mid)
                    order.append(entry)
                    prints[entry] = mid
            elif view in ("CardHappen","CardLockon"):
                pos = place(a) if view=="CardHappen" else (a&1,b&255,b>>8)
                if pos[:2]!=(player,GRAVE):
                    continue
                entry = getattr(event,"source_entry" if view=="CardHappen" else "target_entry",0)
                if not entry:
                    if pos[2]==len(order)-1:
                        order[:] = [None]*len(order)
                    continue
                prior = getattr(event,"prior_card",0)
                if mid and prior and mid!=prior:
                    raise ValueError("inconsistent public target printing")
                match(entry,pos[2],mid or prior)
        if sorted(map(self.code,final))!=sorted(present.values()):
            raise ValueError("inconsistent public grave arrivals")
        for i,entry in enumerate(order):
            if entry is not None and (self.code(final[i])!=present[entry] or prints.get(entry,final[i])!=final[i]):
                raise ValueError("inconsistent surviving grave position")
        checked = set()
        for (p,z,i),number in serials.items():
            if (p,z)!=(player,GRAVE):
                continue
            if (number in checked or not 0<=i<len(final) or present.get(number)!=self.code(final[i])
                    or prints.get(number,final[i])!=final[i] or order[i] not in (None,number)
                    or number in order and order[i]!=number):
                raise ValueError("inconsistent final grave reference")
            checked.add(number)
            order[i] = number
        # Revealing an unnumbered slot can obscure order but cannot
        # change the printing of any remaining numbered card.
        unseen = set(present)-set(order)
        needed = Counter(prints[u] for u in unseen if u in prints)
        offered = Counter(final[i] for i,u in enumerate(order) if u is None)
        if needed-offered:
            raise ValueError("inconsistent surviving grave prints")
        return True

    def highlight_chain(self, events, first, highlight):
        """Validate each declaration and the order of all resolutions
        before attributing a re-highlight to a higher link."""
        links = self.facts.get("chain",())
        if (not 1 <= first < len(links) or self.resolving or self.running_link
                or set(self.chain_cards) != set(range(1,first))
                or any(x.get("number")!=i for i,x in enumerate(links,1))):
            return False
        for i,source in self.chain_cards.items():
            x = links[i-1]
            if source[:3] != (x["player"],x["zone"],self.code(x["card"])):
                return False
        top, running, stepped, closing = first-1, 0, False, False
        for i,(view,a,b,c,mid) in enumerate(events):
            if i == highlight:
                if running <= first or not stepped:
                    return False
            if view not in ("ChainSet","ChainRun","ChainStep","ChainEnd"):
                continue
            if view == "ChainSet":
                if closing or c != top+1:
                    return False
                top = c
            elif view == "ChainRun":
                if top != len(links) and not closing or running or c != top:
                    return False
                closing,running,stepped = True,c,False
            elif view == "ChainStep":
                if not running or c or stepped:
                    return False
                stepped = True
            elif not running or c != running:
                return False
            if not 1 <= top <= len(links):
                return False
            x = links[top-1]
            if (a,b,mid) != (x["player"]*257,x["zone"],x["card"]):
                return False
            if view == "ChainEnd":
                running,top = 0,top-1
        return (closing and (self.facts.get("resolving") or 0) == running
                and all(x.get("state") == (1 if i==running else 2 if i>top else 0)
                        for i,x in enumerate(links,1)))

    def raised_target_group(self, p, ns, events, final, serials, shown, chain):
        """A higher link can highlight a previous target in the grave.
        Walk the numbered targets forward, then require the one observed
        promotion to explain the complete surviving order. Later link
        metadata alone need not list every previously selected target."""
        link = shown.get(ns[0])
        if not link or any(shown.get(i) != link for i in ns):
            return False
        pile = self.field.pile(p,GRAVE)
        if not pile or len(pile) != len(final):
            return False
        top = GRAVE | (len(pile)-1)<<8
        locks = [events[i] for i in ns]
        if any(r != ["CardLockon",p,top,0,0] or not getattr(r,"target_entry",0)
               or not getattr(r,"prior_card",0) for r in locks):
            return False
        raised = None
        for i,row in enumerate(events):
            view,a,b,c,name = row
            if view == "CardMove" and (p,GRAVE) in (place(b)[:2],place(c)[:2]):
                return False
            if (view in ("CardHappen","Begins","CardFlipTurn") and place(a)[:2] == (p,GRAVE)
                    or view in ("PhaseChange","TurnChange","Ended")):
                return False
            if view != "CardLockon" or (a&1,b&255) != (p,GRAVE) or i in ns:
                continue
            if (raised is not None or row != ["CardLockon",p,top,1,0]
                    or not getattr(row,"grave_order",()) or getattr(row,"target_entry",0)
                    or i <= ns[-1]+2 or i+1 >= len(events)):
                return False
            previous,after = events[i-1],events[i+1]
            if (previous[0] != "ChainStep" or previous[3] or after[0] != "ChainEnd"
                    or previous[1:3] != after[1:3] or previous[4] != after[4]
                    or after[3] <= link or after[3] not in chain):
                return False
            if not self.highlight_chain(events,link,i):
                raise ValueError("inconsistent chain history for a later grave highlight")
            raised = row
        if raised is None:
            return False
        order = list(self.observed_order(p,GRAVE))
        visible = tuple((name,serials.get((p,GRAVE,i),0)) for i,name in enumerate(final))
        exposed = [x for x in self.board["cards"] if (x["player"],x["locate"]) == (p,GRAVE)]
        if (raised.grave_order != visible or len(order) != len(pile) or set(order)!=set(pile)
                or len({x.arrival for x in order}) != len(order)
                or len(exposed) != len(final) or {c["index"] for c in exposed} != set(range(len(final)))
                or any(c["face_up"] is not True for c in exposed) or any(not mid for mid in final)):
            raise ValueError("inconsistent grave evidence for a later highlight")
        targets = []
        for r in locks:
            obj = next((x for x in order if x.arrival == r.target_entry),None)
            if not obj or obj in targets or obj.code != self.code(r.prior_card):
                raise ValueError("conflicting original grave targets")
            targets.append(obj)
        order = [x for x in order if x not in targets] + targets
        result = self.highlight_order(order,visible)
        if (not result or result[-1] not in targets
                or any(final[result.index(x)] != r.prior_card for x,r in zip(targets,locks))):
            raise ValueError("inconsistent surviving grave targets")
        indices = [i for side,z,i in chain[link] if (side,z)==(p,GRAVE)]
        # A surviving target retains its original registered slot. Only
        # the one now back on top can still occupy that exact position.
        if indices != [len(result)-1]:
            raise ValueError("conflicting grave targets after promotion")
        return True

    def repeated_targets(self, k, rows):
        """Project the public suffix after successive promotions onto the original SDK pile."""
        groups = {}
        for n, (_, player, slot, _, _) in enumerate(rows):
            if slot & 255 in (GRAVE, BANISHED):
                groups.setdefault((player & 1, slot), []).append(n)
        for key, ns in list(groups.items()):
            if any(getattr(rows[n], "back", 0) or getattr(rows[n], "target_entry", 0) < 0 for n in ns):
                if any(not (getattr(rows[n],"back",0) or getattr(rows[n],"target_entry",0)) for n in ns):
                    raise ValueError("missing reference in mixed banished targets")
                # Replay the exact promotions in callback order.
                del groups[key]
        if all(len(ns) == 1 for ns in groups.values()):
            return {}
        from ..shadow.ledger import aims, target_links

        end = {(p, z): [0] * self.board["counts"][p][z] for p in (0, 1) for z in (GRAVE, BANISHED)}
        faces, final, result = {}, {}, {}
        for card in self.board["cards"]:
            p, z, i = card["player"], card["locate"], card["index"]
            if z in (GRAVE, BANISHED):
                faces[p, z, i] = bool(card["face_up"])
                end[p, z][i] = card["card_id"] if p == self.me or faces[p, z, i] else 0
        serials = {tuple(r[:3]): r[5] for r in self.facts.get("pile_names", ()) if len(r) == 6}
        events = self.rows[k:]
        shown, chain = target_links(events, self.facts.get("chain"))
        departed = {}
        # A different pile may change repeatedly before we get another
        # question. Its activations are already identified by arrival
        # when processed in order. Reconstruct only the promoted groups.
        watched = {(p,slot & 255) for (p,slot),ns in groups.items() if len(ns)>1}
        resolved = set()
        for (p,slot),ns in groups.items():
            if (len(ns)>1 and slot&255==GRAVE
                    and all(q!=p or other&255!=GRAVE or other==slot for q,other in groups)
                    and (self.departed_grave_group(p,[rows[n] for n in ns],events,end[p,GRAVE],serials)
                         or self.raised_target_group(p,ns,events,end[p,GRAVE],serials,shown,chain))):
                resolved.add((p,GRAVE))
        watched -= resolved
        aimed = aims(events, {key:end[key] for key in watched}, (), faces, shown, chain,
                     final_slots=final, departures=departed,
                     final_entries=serials)
        for (p, slot), ns in groups.items():
            if len(ns) == 1:
                continue
            z = slot & 255
            pile = self.field.pile(p, z)
            if len(ns) > len(pile) or slot >> 8 != len(pile) - 1:
                raise ValueError("ambiguous repeated public target")
            prefix = [self.code(mid) for mid in end[p, z][:len(pile)-len(ns)]]
            retained = set() if (p,z) in resolved else self.untouched(p,z,len(ns),prefix)
            choices = {}
            for n in ns:
                mid, face = aimed.get(n, (0, None))
                code = self.code(rows[n][4] or mid)
                direct = getattr(rows[n], "target_entry", 0)
                evidence = {value for value in (direct, serials.get(final.get(n)), departed.get(n)) if value}
                if len(evidence) > 1:
                    raise ValueError("conflicting repeated public target")
                entry = next(iter(evidence), None)
                choices[n] = [x for x in pile if (not code or x.code == code) and x not in retained
                              and (z == GRAVE or face is None or bool(x.position & OPEN) == bool(face))
                              and (not direct or x.position & OPEN)
                              and (x.arrival == entry if entry else (p, z, x.code, x.arrival) not in self.staying)]
            # Bind named arrivals before otherwise equivalent copies.
            for n in sorted(ns, key=lambda n: len(choices[n])):
                options = [x for x in choices[n] if x not in result.values()]
                if not options:
                    raise ValueError("unmatched repeated public target")
                # All copies can be selected together despite different
                # summon histories. A partial group needs stronger proof.
                entire = sum(choices[j] == choices[n] for j in ns) == len(choices[n])
                # A fresh arrival has no refresh yet. Its effective
                # name is the printing until a different name is shown.
                if (len({(x.code, x.pile_name or x.code, x.position) for x in options}) != 1
                        or not entire and len({x.status for x in options}) > 1):
                    raise ValueError("ambiguous repeated public target")
                result[n] = options[0]
            if all((other, loc & 255) != (p, z) or loc == slot for other, loc in groups):
                order = self.observed_order(p, z)
                raised = [result[n] for n in ns]
                self.field.promoted[self.player(p), spot(z)[0]] = [
                    x for x in order if x not in raised] + raised
        return result

    def confirmed_extra(self, owner):
        """Only this resolving link's still-valid partial display."""
        if not self.extra_group:
            return ()
        link, p, rows = self.extra_group
        if (owner != p or not link or link != self.resolving or link != self.applied_link
                or link in self.disabled or link in self.negated or not self.running_link
                or self.running_link[0] != 1-owner):
            return ()
        pile = self.field.pile(owner,EXTRA_DECK)
        if any(i >= len(pile) or pile[i] is not obj or obj.code != code or obj.position & OPEN
               or self.field.extra_shown[owner].get(order) is not obj for order,i,obj,code in rows):
            return ()
        return tuple(obj for _,_,obj,_ in rows)

    def disclosed_banish(self, k, owner, code):
        """An immediately banished reveal can leave from the top of
        MD's display. Preserve the closed object already sent in CONFIRM_CARDS."""
        if not code or not k or k+1 >= len(self.rows):
            return None
        shown = self.confirmed_extra(owner)
        if len(shown) != 1 or shown[0].code != code:
            return None
        lock,move,end = self.rows[k-1:k+2]
        pile = self.field.pile(owner,EXTRA_DECK)
        if (lock[:4] != ["CardLockon",owner,EXTRA_DECK,2] or self.code(lock[4]) != code
                or getattr(lock,"extra_entry",0) or getattr(move,"extra_entry",0)
                or move[:2] != ["CardMove",0] or move[2] >> 14 != 1 or move[3] >> 14 != 1
                or place(move[2]) != (owner,EXTRA_DECK,len(pile)-1)
                or place(move[3]) != (owner,BANISHED,len(self.field.pile(owner,BANISHED)))
                or any(x.position & OPEN for x in pile)
                or end[0] != "ChainEnd" or end[3] != self.resolving
                or (end[1]&1,end[2],self.code(end[4])) != self.running_link):
            return None
        return shown[0]

    def bind_extra_display(self, owner, rows):
        # Main Deck Pendulums in this pile are already face-up. A
        # Fusion, Synchro or Xyz Pendulum can also be in the closed part.
        extra = {i: (slot >> 8, self.code(mid)) for i,(_,_,slot,_,mid) in enumerate(rows)
                 if slot & 255 == EXTRA_DECK and self.code(mid)}
        if not extra:
            return {}
        members = list(extra.values())
        face_only = {code for _,code in members if self.kind(code) & PENDULUM
                     and not self.kind(code) & EXTRA_MONSTER_TYPES}
        origins = {order: stamp for i,(order,_) in extra.items()
                   if (stamp := getattr(rows[i],"extra_entry",0))}
        objects = self.field.confirm_extra(owner,members,face_only=face_only,origins=origins)
        if (len(extra) == len(rows) and self.resolving and self.applied_link == self.resolving
                and self.running_link and self.running_link[0] == 1-owner and not self.inspection(owner)
                and self.resolving not in self.disabled and self.resolving not in self.negated):
            pile = self.field.pile(owner,EXTRA_DECK)
            self.extra_group = self.resolving,owner,tuple((order,pile.index(obj),obj,code)
                                                           for obj,(order,code) in zip(objects,members))
        return dict(zip(extra,objects))

    def inspected_exit(self, owner, obj, highlight, following):
        """Suppress only a verified repeat of the complete inspection."""
        v, _, old, new, moved = following
        if (v != "CardMove" or place(old)[:2] != (owner,EXTRA_DECK)
                or place(new)[:2] == place(old)[:2] or self.code(moved) != obj.code):
            return False
        shown, leaving = (getattr(row,"extra_entry",0) for row in (highlight,following))
        pile = self.field.pile(owner,EXTRA_DECK)
        if (shown != leaving or bool(obj.position & OPEN) != bool(old >> 14 & 1)
                or not shown and sum(x.code == obj.code for x in pile) != 1):
            return False
        # The owner's conditional group is known only when its selection
        # actually leaves. Check the entire display, including the owner.
        self.extra_departure(owner)
        return (self.extra_display == (self.resolving,self.player(owner),tuple(x.code for x in pile))
                and self.pending_shuffle == (self.resolving,owner))

    def hand_places(self, owner, codes):
        """Reserve publicly identified hand objects before matching
        anonymous positions, including a partially revealed hand."""
        pile = self.field.pile(owner,HAND)
        anchors = self.hand_order.get(owner,{})
        used = set(anchors.values())
        if (len(codes) != len(pile) or len(used) != len(anchors) or not used <= set(pile)
                or any(not 0 <= i < len(pile) or codes[i] not in (0,obj.code)
                       for i,obj in anchors.items())):
            return None
        if not anchors:
            return self.field.match_slots(pile,codes)
        indices = [i for i in range(len(codes)) if i not in anchors]
        free = [x for x in pile if x not in used]
        slots = self.field.match_slots(free,[codes[i] for i in indices])
        if slots is None:
            return None
        assigned = {**anchors, **{i:free[k] for i,k in zip(indices,slots)}}
        return [pile.index(assigned[i]) for i in range(len(pile))]

    def displayed_hand(self,owner,rows):
        """Reserve every disclosed copy before mapping any one row to an SDK slot."""
        pile = self.field.pile(owner,HAND)
        codes = [0]*len(pile)
        slots = {}
        for n,(_,p,slot,kind,mid) in enumerate(rows):
            if slot&255!=HAND:
                continue
            i,code = slot>>8,self.code(mid)
            if (p!=owner or kind!=2 or not 0<=i<len(pile) or not code
                    or codes[i] not in (0,code)):
                raise ValueError("conflicting public hand positions")
            codes[i]=code
            slots[n]=i
        if not slots:
            return {}
        places=self.hand_places(owner,codes)
        if places is None:
            raise ValueError("conflicting public hand disclosure")
        objects={i:pile[places[i]] for i in slots.values()}
        self.hand_order.setdefault(owner,{}).update(objects)
        self.display_slots.setdefault(owner,{}).update(objects)
        return {n:objects[i] for n,i in slots.items()}

    def confirm_selected(self, marker, rows):
        """A selected group discloses names but cannot set the deck top.
        Each seat receives one confirmation. Only hand cards have slots."""
        from ..shadow.display import public_group
        _,owner,link,n = marker
        if (not public_group(rows,owner) or len(rows) != n or self.resolving != link
                or self.applied_link != link or not self.running_link or self.running_link[0] != owner
                or link in self.disabled or link in self.negated):
            raise ValueError("selected display outside its resolving link")
        p = self.player(owner)
        deck,hand = [],{}
        pile = self.field.pile(owner,HAND)
        for _,_,slot,_,mid in rows:
            code = self.code(mid)
            if not code:
                raise ValueError("unnamed selected card")
            if slot & 255 == DECK:
                deck.append(code)
            else:
                i = slot >> 8
                if i >= len(pile):
                    raise ValueError("conflicting selected hand position")
                hand[i] = code
        if len(deck) > len(self.field.pile(owner,DECK)):
            raise ValueError("too many selected deck cards")
        # MD and the SDK can number a hand differently. Reuse the last
        # verified positions until a shuffle or movement invalidates them.
        # Otherwise reserve a separate copy for every row in one pass.
        places = self.hand_places(owner,[hand.get(i,0) for i in range(len(pile))])
        if places is None:
            raise ValueError("conflicting displayed hand")
        body = [v for i,code in enumerate(deck) for v in (code,p,wire.DECK,i)]
        for i,code in hand.items():
            obj = pile[places[i]]
            obj.code = code
            self.hand_order.setdefault(owner,{})[i] = obj
            body.extend((code,p,wire.HAND,places[i]))
        self.say(wire.CONFIRM_CARDS,"3B"+"I3B"*n,self.player(self.me),0,n,*body)

    def confirm_grave_group(self, marker, k):
        """Highlight individual public copies for both seats. The
        selected deck cards are disclosed to the other seat only.
        They have no known position in the deck."""
        _,owner,link,n = marker
        rows = self.rows[k:k+n]
        if (len(rows)!=n or self.resolving!=link or self.applied_link!=link
                or not self.running_link or self.running_link[0]!=owner
                or link in self.disabled or link in self.negated
                or any(getattr(r,"selected_display",None)!=marker or getattr(r,"blind_display",None)
                       for r in rows)):
            raise ValueError("incomplete grave display or wrong resolving link")
        pile = self.field.pile(owner,GRAVE)
        top = len(pile)-1
        shown,deck = [],[]
        for row in rows:
            entry = getattr(row,"highlighted_arrival",0)
            if not entry:
                deck.append(row)
                continue
            copies = [x for x in pile if x.arrival==entry]
            if (row!=["CardLockon",owner,top<<8 | GRAVE,1,0] or len(copies)!=1
                    or copies[0] in shown or not copies[0].position&OPEN or not copies[0].code
                    or copies[0].code!=self.code(row.prior_card)):
                raise ValueError("unmatched grave display")
            shown.append(copies[0])
        if (not shown or not 0<len(deck)<=len(self.field.pile(owner,DECK))
                or any(r[:4]!=["CardLockon",owner,i<<8 | DECK,2] or not self.code(r[4])
                       or getattr(r,"highlighted_arrival",0) for i,r in enumerate(deck))):
            raise ValueError("invalid deck confirmation after grave display")
        order = self.observed_order(owner,GRAVE)
        if len(order)!=len(pile) or set(order)!=set(pile):
            raise ValueError("stale grave display order")
        self.field.promoted[self.player(owner),wire.GRAVE] = [x for x in order if x not in shown]+shown
        for obj in sorted(shown,key=pile.index):
            self.say(wire.BECOME_TARGET,"5B",1,*self.field.place(obj))
        if self.me!=owner:
            body = [v for i,r in enumerate(deck) for v in (self.code(r[4]),self.player(owner),wire.DECK,i)]
            self.say(wire.CONFIRM_CARDS,"3B"+"I3B"*len(deck),self.player(self.me),0,len(deck),*body)
        self.skip = k+n

    def highlight_order(self, order, visible):
        """A move to the last slot preserves both the preceding prefix
        and the following suffix. Only a unique alignment identifies a
        physical copy, even when several copies have the same name.
        """
        n = len(visible)
        if (not n or len(order) != n
                or len({x.arrival for x in order}) != n
                or any(not x.position & OPEN or not x.code or x.arrival<=0 for x in order)):
            return
        def matches(obj, i):
            mid,arrival = visible[i]
            return obj.code == self.code(mid) and (not arrival or obj.arrival == arrival)
        lo = next((i+1 for i in range(n-2,-1,-1) if not matches(order[i+1],i)),0)
        hi = next((i for i in range(n-1) if not matches(order[i],i)),n-1)
        eligible = [i for i in range(lo,hi+1) if matches(order[i],n-1)]
        if len(eligible) == 1:
            i, = eligible
            return [*order[:i],*order[i+1:],order[i]]

    def raised_grave(self, p, visible, exits=()):
        pile = self.field.pile(p,GRAVE)
        order = self.observed_order(p,GRAVE)
        if len(order) != len(pile) or set(order) != set(pile):
            return
        remaining = order
        if exits:
            left = dict(exits)
            if (len(left) != len(exits) or len({x.arrival for x in order}) != len(order)
                    or any(x.arrival in left and (not x.position & OPEN or self.code(left[x.arrival]) != x.code)
                           for x in order)):
                return
            remaining = [x for x in order if x.arrival not in left]
            if len(remaining)+len(left) != len(order):
                return
        raised = self.highlight_order(remaining,visible)
        if raised and (not exits or raised != remaining):
            # The removed cards still exist here. Lift exactly one proved
            # survivor and let the subsequent callbacks remove the others.
            target = raised[-1]
            self.field.promoted[self.player(p),wire.GRAVE] = [x for x in order if x is not target]+[target]

    def selected_after_hand(self, k, owner, hand):
        """An open hand card is followed by a deck selection and
        the face-down banishment of that very hand slot. The two
        confirmations have different audiences and are not a group.
        """
        if (not hand or owner not in (0,1) or k+1 >= len(self.rows)
                or not self.resolving or self.applied_link != self.resolving
                or not self.running_link or self.running_link[0] != owner
                or self.resolving in self.negated or self.resolving in self.disabled):
            return False
        shown,paid = self.rows[k:k+2]
        index = hand[2] >> 8
        return (hand == ["CardLockon",owner,HAND | index<<8,2,hand[4]]
                and 0 <= index < len(self.field.pile(owner,HAND)) and self.code(hand[4])
                and shown[:4] == ["CardLockon",owner,DECK,2] and self.code(shown[4])
                and not getattr(shown,"selected_display",None) and not getattr(shown,"blind_display",None)
                and len(self.field.pile(owner,DECK)) >= 2
                and paid == ["CardMove",0,owner | HAND<<1 | index<<6 | 1<<14,
                             owner | BANISHED<<1 | len(self.field.pile(owner,BANISHED))<<6,
                             hand[4] if owner == self.me else 0])

    def search_disclosure(self,k,p):
        """Coalesce public moves and confirmations of a single fixed search.

        MD moves and reveals each addition separately. The native script
        transfers the group, reveals it once, shuffles hand then deck,
        and ends the link. Only a complete interval can prove that group.
        """
        link = self.resolving
        if (self.conversion_version<5 or p not in (0,1) or not link or link!=self.applied_link
                or link in self.disabled or link in self.negated or k+2>=len(self.rows)
                or self.rows[k]!=["DeckShuffle",p,0,0,0] or self.rows[k+2]!=["HandShuffle",p,0,0,0]):
            return False
        actor = self.chain_cards.get(link)
        if not actor or len(actor)!=4 or actor[:3]!=self.running_link or actor[0]!=p:
            return False
        _,zone,code,effect = actor
        close = self.rows[k+1]
        if (type(effect) is not int or not 0<=zone<7 or not code
                or close[:4]!=["ChainEnd",257*p,zone,link] or self.code(close[4])!=code):
            return False
        index = lookup()[0]["cards"].get(str(code),{}).get(str(effect))
        groups = scripts().get("resolution_groups",{}).get(str(code),())
        size = next((count for text,hint,count in groups if text==index and hint==506),0)
        offset = len(self.field.pile(p,HAND))-size
        if not size or k<2*size or len(self.out)<2*size or offset<0 or offset+size>255:
            return False
        if self.before_search!=(link,actor,offset,len(self.field.pile(p,DECK))+size):
            return False
        # The converter inserts an Idle tuple at a client question
        # boundary. Only that exact synthetic boundary can join pairs.
        end, pairs = k,[]
        for _ in range(size):
            if end<2:
                return False
            pairs.append(self.rows[end-2:end])
            end -= 2
            if end and self.rows[end-1]==("Idle",0,0,0,0):
                end -= 1
        # A larger sequence cannot prove the literal group by its tail.
        # In an uninterrupted interval this search follows detachment.
        if end:
            prev,reason,src,dst,_ = self.rows[end-1]
            if (prev!="CardMove" or reason or place(src)[0]!=p or place(src)[1]>=7 or not place(src)[2]
                    or place(dst)[1] not in (GRAVE,BANISHED)):
                return False
        player = self.player(p)
        moves, reveals, names = [], [], set()
        for i,(add,shown) in enumerate(reversed(pairs)):
            slot = offset+i
            mid = shown[4]
            name = self.code(mid)
            if (not name or name in names or shown!=["CardLockon",p,HAND | slot<<8,2,mid]
                    or add!=["CardMove",ADDED<<16,p | DECK<<1,p | HAND<<1 | slot<<6,mid if p==self.me else 0]):
                return False
            move = self.out[2*(i-size)]
            reveal = self.out[2*(i-size)+1]
            if (len(move)!=17 or move[0]!=wire.MOVE or move[5:7]!=bytes([player,wire.DECK])
                    or move[9:12]!=bytes([player,wire.HAND,slot])
                    or int.from_bytes(move[1:5],"little")!=(name if p==self.me else 0)
                    or reveal!=wire.say(wire.CONFIRM_CARDS,"3BI3B",1-player,0,1,name,player,wire.HAND,slot)):
                return False
            names.add(name)
            moves.append(move)
            reveals.append(reveal[4:])
        # Public slots stay paired with names. A grouped display cannot
        # supply the engine's unobserved card creation order.
        group = bytes([wire.CONFIRM_CARDS,1-player,0,size])+b"".join(reveals)
        self.out[-2*size:] = [*moves,group]
        return True

    def public_grave_return(self,k):
        """A single public grave stay returned by the resolving link.
        A first disclosure, a group, or a shuffle across a question
        cannot be folded into this transfer.
        """
        link = self.resolving
        if (self.conversion_version < 14 or k < 2 or k+3 >= len(self.rows)
                or not link or self.applied_link != link or link in self.disabled | self.negated
                or not self.running_link or self.running_link != self.chain_cards.get(link,())[:3]
                or self.shown_selection or self.deferred_decks or self.pending_shuffle):
            return None
        p,z,actor = self.running_link
        # The generated "target" class has exactly one activation and
        # no explicit ConfirmCards or unknown operations. A matching
        # to-hand target hint and an empty operation menu distinguish
        # this from an effect that reveals a new selection on resolution.
        key = str(actor)
        source = self.chain_cards[link]
        if (len(source) != 4 or type(source[3]) is not int or not 7 <= z < HAND
                or scripts().get("deck_order",{}).get(key) != "target"):
            return None
        effects = lookup()[0]
        names = effects.get("cards",{}).get(key,{})
        if list(names) != [str(source[3])]:
            return None
        description = names[str(source[3])]
        label = "-" if description is None else str(description)
        hints = effects.get("purposes",{}).get(key,{})
        if (set(hints) != {label} or not hints[label][0] or hints[label][0][-1] != 506
                or hints[label][1]):
            return None
        run,step,move,shown,close,shuffle = self.rows[k-2:k+4]
        entry = getattr(move,"entry",0)
        mid, code = move[4], self.code(move[4])
        if (not actor or not code or not entry or move[:2] != ["CardMove",0]
                or move[2] >> 14 != 1 or place(move[2])[:2] != (p,GRAVE)
                or run != ["ChainRun",257*p,z,link,run[4]] or self.code(run[4]) != actor
                or step != ["ChainStep",257*p,z,0,run[4]]
                or close != ["ChainEnd",257*p,z,link,run[4]]
                or shuffle != ["HandShuffle",p,0,0,0]):
            return None
        index = len(self.field.pile(p,HAND))
        if (move[3] != p | HAND<<1 | index<<6
                or shown != ["CardLockon",p,HAND | index<<8,2,mid]):
            return None
        grave = self.field.pile(p,GRAVE)
        if (place(move[2])[2] >= len(grave) or (p,GRAVE,code,entry) in self.staying
                or sum(x.arrival == entry for x in grave) != 1):
            return None
        return next((x for x in grave if x.arrival == entry and x.code == code and x.position & OPEN),None)

    def selection_shuffles(self,k,p):
        """YGOPro shuffles hand, then deck, then marks this link solved.
        Do not move a shuffle over a choice or an intervening action."""
        proof,self.shown_selection = self.shown_selection,None
        if (not proof or k < 3 or k+2 >= len(self.rows) or not self.running_link
                or (proof.owner,proof.link,proof.source) != (p,self.resolving,self.running_link)
                or self.applied_link != self.resolving or self.resolving in self.disabled | self.negated):
            return False
        # The owner can be asked which card to add between the two
        # moves. Only a synthetic Idle at the interval boundary is inert.
        start = self.told-len(self.rows)
        if proof.following != start+k-3 and (proof.following != start or any(
                row[0] != "Idle" for row in self.rows[:k-3])):
            return False
        add,shown,remove,shuffle,close,hand = self.rows[k-3:k+3]
        index = len(self.field.pile(p,HAND))-1
        return (index >= 0 and add == ["CardMove",ADDED<<16,p | DECK<<1,
                    p | HAND<<1 | index<<6,shown[4] if p == self.me else 0]
                and shown == ["CardLockon",p,HAND | index<<8,2,shown[4]] and self.code(shown[4])
                and remove == ["CardMove",0,p | DECK<<1,proof.move[3]+64,proof.deck_card if p == self.me else 0]
                and shuffle == ["DeckShuffle",p,0,0,0] and hand == ["HandShuffle",p,0,0,0]
                and close == ["ChainEnd",257*p,self.running_link[1],self.resolving,close[4]]
                and self.code(close[4]) == self.running_link[2])

    def compared_decks(self,k,receipt):
        """Each player selected and showed a deck card. One is added
        and the other destroyed. Neither selection establishes a top."""
        link,source,own = receipt
        if (not link or not self.resolving==link==self.applied_link or self.running_link!=source
                or not source or source[0] not in (0,1) or not source[2]
                or self.chain_cards.get(link,())[:3]!=source or link in self.disabled|self.negated
                or k+4>len(self.rows)):
            return False
        first,second,add,destroy = self.rows[k:k+4]
        p = source[0]
        names = {}
        for r,owner in ((first,p),(second,1-p)):
            if (r != ["CardLockon",owner,DECK,2,r[4]] or not self.code(r[4])
                    or getattr(r,"blind_display",None) or getattr(r,"selected_display",None)
                    or not self.field.pile(owner,DECK)):
                return False
            names[owner] = r[4]
        winner = add[2]&1
        loser = 1-winner
        hand = len(self.field.pile(winner,HAND))
        grave = len(self.field.pile(loser,GRAVE))
        if (names[self.me]!=own or add!=["CardMove",ADDED<<16,1<<14 | DECK<<1 | winner,
                hand<<6 | HAND<<1 | winner,names[winner] if winner==self.me else 0]
                or destroy!=["CardMove",DESTROYED<<16,1<<14 | DECK<<1 | loser,
                    1<<14 | grave<<6 | GRAVE<<1 | loser,names[loser]]):
            return False
        candidates = {q:self.field.find(q,DECK,0,self.code(mid)) for q,mid in names.items()}
        if any(not obj or obj.code not in (0,self.code(names[q])) for q,obj in candidates.items()):
            return False
        other = 1-self.me
        code = self.code(names[other])
        self.top_menu = self.top_choice = None
        if self.deferred_decks:
            self.flush_decks()
        self.say(wire.CONFIRM_CARDS,"3BI3B",self.player(self.me),0,1,code,self.player(other),wire.DECK,0)
        self.skip = k+4
        self.CardMove(k+2,*add[1:],top=candidates[winner])
        if winner==other:
            obj = self.field.pile(winner,HAND)[-1]
            obj.code = code
            self.hand_order.setdefault(winner,{})[hand] = obj
            self.say(wire.CONFIRM_CARDS,"3BI3B",self.player(self.me),0,1,code,self.player(other),wire.HAND,hand)
        self.CardMove(k+3,*destroy[1:],top=candidates[loser])
        return True

    def CardLockon(self, k, a, b, c, card):
        """c: 0 a card that is aimed at, or chosen by an effect, 2 one both players are shown."""
        display = getattr(self.rows[k],"blind_display",None)
        selected = getattr(self.rows[k],"selected_display",None)
        prior,self.shown_hand = self.shown_hand,None
        self.extra_group = self.extra_choice = None
        if (receipt:=getattr(self.rows[k],"deck_reveal",None)) and self.compared_decks(k,receipt):
            return
        if selected and getattr(self.rows[k],"grave_display",False):
            self.top_menu = self.top_choice = None
            return self.confirm_grave_group(selected,k)
        if not display and not selected and c == 2 and self.selected_after_hand(k+1,a,self.rows[k]):
            rows = [self.rows[k]]
            self.skip = k+1
        else:
            rows = self.run(k, lambda row: row[3] == c and (c != 2 or row[1] == a)
                            and getattr(row,"blind_display",None) == display
                            and getattr(row,"selected_display",None) == selected)
        if self.deferred_decks and any(row[2] & 255 == DECK for row in rows):
            self.flush_decks()
        if c == 2 and len(rows) == 1 and prior and self.selected_after_hand(k,a,prior[0]):
            self.top_menu = self.top_choice = None
            hand,obj = prior
            if (obj.code != self.code(hand[4]) or obj not in self.field.pile(a,HAND)
                    or self.hand_order.get(a,{}).get(hand[2]>>8) is not obj):
                raise ValueError("the shown hand instance changed before the payment")
            self.shown_selection = HandPayment(a,self.resolving,self.running_link,card,self.rows[k+1],obj,
                                               self.told-len(self.rows)+k+2)
            if a != self.me:
                # The selected card's reveal ordinal cannot mark a real deck position.
                self.say(wire.CONFIRM_CARDS,"3BI3B",self.player(self.me),0,1,self.code(card),self.player(a),wire.DECK,0)
            return
        if c == 1 and not selected and not display:
            for item in rows:
                order = getattr(item,"grave_order",())
                exits = getattr(item,"grave_exits",())
                if order and item == ["CardLockon",item[1],GRAVE | (len(order)+len(exits)-1)<<8,1,0]:
                    self.raised_grave(item[1],order,exits)
        if (c != 2 or b & 255 != DECK or selected or display
                or self.top_menu is not None and self.top_menu.owner != a):
            self.top_menu = self.top_choice = None
        if selected:
            if display:
                raise ValueError("overlapping public disclosures")
            return self.confirm_selected(selected,rows)
        if display:
            _,owner,link,n = display
            if (a != owner or c != 2 or len(rows) != n
                    or self.resolving != link or not self.running_link or self.running_link[0] != owner
                    or link in self.disabled or link in self.negated
                    or len(self.field.pile(owner,DECK)) < n):
                raise ValueError("blind display does not belong to this resolving link")
            if owner == self.me:
                # YGOPro sends a main-deck confirmation to the viewer
                # alone. The owner has already selected the group.
                return
            # ConfirmCards presents an unordered group to one viewer.
            # Distinct display ordinals preserve multiplicity but must
            # never label actual slots in the simulated main deck.
            codes = [self.code(r[4]) for r in rows]
            if not all(codes):
                raise ValueError("unknown displayed card")
            body = [v for i,code in enumerate(codes) for v in (code,self.player(owner),wire.DECK,i)]
            self.say(wire.CONFIRM_CARDS,"3B"+"I3B"*n,self.player(self.me),0,n,*body)
            return
        if c == 2 and b & 255 == DECK and (top := TopMenu.departure(self,k,rows)):
            move = self.skip
            self.skip += 1
            self.top_menu = self.top_choice = None
            return self.CardMove(move,*self.rows[move][1:],top=top)
        bound = self.repeated_targets(k, rows) if c == 0 and len(rows) > 1 else {}
        if c == 2 and any(slot & 255 == EXTRA_DECK for _,_,slot,_,_ in rows):
            self.extra_placing = None
            bound = self.bind_extra_display(a & 1, rows)
            if (len(rows) == 1 and bound and self.inspection(a & 1) and k+1 < len(self.rows)
                    and self.inspected_exit(a & 1, bound[0], rows[0], self.rows[k+1])):
                return
        if c==2 and len(rows)>1 and self.conversion_version>=6 and any(r[2]&255==HAND for r in rows):
            bound.update(self.displayed_hand(a & 1,rows))
        cards, promoted = [], {}
        for n, (_, p, slot, _, mid) in enumerate(rows):
            p, z, code = p & 1, slot & 255, self.code(mid)
            if (c == 2 and z == HAND and code and len(rows) == 1 and self.resolving
                    and self.applied_link == self.resolving and self.running_link and self.running_link[0] == p):
                pile,index = self.field.pile(p,HAND),slot >> 8
                places = self.hand_places(p,[code if i == index else 0 for i in range(len(pile))])
                if places is None or not 0 <= index < len(places):
                    raise ValueError("conflicting single hand confirmation")
                obj = pile[places[index]]
                self.hand_order.setdefault(p,{})[index] = obj
                self.shown_hand = rows[0],obj
            elif n in bound:
                obj = bound[n]
            elif c == 0 and (stamp := getattr(rows[n], "extra_entry", 0)):
                obj = self.extra_copy(p,z,slot >> 8,code,stamp)
            elif c == 0 and (back := getattr(rows[n], "back", 0)):
                if z != BANISHED or mid or getattr(rows[n],"target_entry",0):
                    raise ValueError("invalid banished back target")
                obj = self.banished_back(p, slot >> 8, back)
            elif c == 0 and (entry := getattr(rows[n], "target_entry", 0)):
                obj = self.public_promotion(p, z, slot >> 8, code, entry)
            else:
                obj = self.field.find(p, z, slot >> 8, code)
                if (c == 0 and obj and obj.position & OPEN and z in (GRAVE, BANISHED)
                        and (p, z, obj.code, obj.arrival) in self.staying):
                    move = self.targeted_move(p, z, slot >> 8)
                    if move and obj.code == move[1] and code in (0, obj.code):
                        other = self.leaving(*move)
                        # If both copies are targeted, their SDK slots
                        # exchange places. Never emit one object twice.
                        promoted[obj], promoted[other] = other, obj
            cards.append((obj, code))
        if promoted:
            cards = [(promoted.get(obj, obj), code) for obj, code in cards]
        if c == 0 and len(rows) > 1:
            targets = [obj for row,(obj,_) in zip(rows,cards)
                       if row[2] & 255 in (GRAVE, BANISHED) or getattr(row,"extra_entry",0)]
            if None in targets or len(set(targets)) != len(targets):
                raise ValueError("ambiguous repeated public target")
        for x, code in cards:
            if x and code:
                x.code = code
        if (c == 2 and b & 255 == EXTRA_DECK and len(cards) == 1 and a & 1 != self.me and self.resolving
                and self.resolving == self.applied_link and cards[0][0] and cards[0][1]
                and not cards[0][0].position & OPEN):
            self.extra_placing = (a & 1, self.resolving, None, cards[0][0])
        places = [(code, *self.field.place(x)) for x, code in cards if x]
        if c == 0 and places:
            # YGOPro's SelectTarget emits one message per chosen card,
            # including several cards selected in a single response.
            for _, *at in places:
                self.say(wire.BECOME_TARGET, "5B", 1, *at)
        elif c == 2 and places:
            deck = all(at[2] == wire.DECK for at in places)
            player = self.player(a & 1)
            what = [n for code, p, location, sequence, _ in places for n in (code, p, location, sequence)]
            if deck:
                self.say(wire.CONFIRM_DECKTOP, "2B" + "I3B" * len(places), player, len(places), *what)
            else:  # whether the client opens no panel for it comes first
                self.say(wire.CONFIRM_CARDS, "3B" + "I3B" * len(places), 1 - player, 0, len(places), *what)

    def BattleAttack(self, k, a, b, c, card):
        """c: the target's zone, 7 for none, -1 where it is still to be chosen."""
        self.attack_announced = False
        attacker = self.field.on(a & 1, a >> 8)
        if c == -1 or not attacker:
            return
        self.stop()
        target = self.field.on(b, c) if c < 7 else None
        self.fight = attacker, target
        self.attack_announced = (0 <= a >> 8 < 7 and b == 1-(a & 1)
                                 and (c == 7 or 0 <= c < 7 and target is not None)
                                 and target is not attacker)
        self.say(wire.ATTACK, "8B", *self.field.place(attacker), *(self.field.place(target) if target else (0, 0, 0, 0)))

    def strike(self):
        self.attack_announced = False
        if not self.struck:
            self.say(wire.DAMAGE_STEP_START)
        self.struck = True

    def BattleRun(self, k, a, b, c, card):
        self.strike()
        sides = [(*(x and self.field.place(x) or (0, 0, 0, 0)), *(x.now if x else (0, 0)), 0) for x in self.fight or (None, None)]
        self.say(wire.BATTLE, "4B2iB4B2iB", *sides[0], *sides[1])

    def stop(self):
        if self.struck:
            self.say(wire.DAMAGE_STEP_END)
        self.struck = False

    def LifeDamage(self, k, a, b, c, card):
        """b: below 0 what is lost; c >> 8: 0, 1 damage, 2 a cost, 3 a loss, 4 a gain, 5 what a card has one pay."""
        if c & 255 == 1:
            kind, p = c >> 8, a & 1
            self.lp[p] = max(0, self.lp[p] + b)
            if kind == 3:
                self.say(wire.LPUPDATE, "Bi", self.player(p), self.lp[p])
            else:
                self.say({2: wire.PAY_LPCOST, 4: wire.RECOVER, 5: wire.PAY_LPCOST}.get(kind, wire.DAMAGE), "Bi", self.player(p), abs(b))

    def HandShuffle(self, k, a, b, c, card):
        """The seat's own cards stay in the order they have here: Master Duel does not say which one its hand takes."""
        self.hand_order.pop(a,None)
        self.display_slots.pop(a,None)
        pile = self.field.pile(a, HAND)
        for x in pile:
            x.enabled_at = 0  # no individual registration order across a concealed shuffle
            if a != self.me:
                x.code = 0
        self.say(wire.SHUFFLE_HAND, f"2B{len(pile)}I", self.player(a), len(pile), *(x.code for x in pile))

    def before_shuffle_boundary(self, view, source, dest):
        """Only the remainder of this resolution may precede its automatic shuffle."""
        if view == "CardMove":
            return all(place(at)[1] != DECK for at in (source, dest))
        if view == "CardLockon":
            return source & 255 != DECK
        return view in ("Idle", "RunDialog", "RunSpSummon", "CutinSuccess", "HandShuffle",
                        "ChainEnd", "Ended")

    def take_deck_shuffles(self):
        # The core drains the two shuffle flags in engine seat order.
        pending, self.deferred_decks = self.deferred_decks, ()
        return [wire.say(wire.SHUFFLE_DECK, "B", seat) for seat in sorted(pending)]

    def flush_decks(self):
        if self.deferred_decks:
            self.out.extend(self.take_deck_shuffles())

    def implicit_deck_shuffle(self, k):
        """A script's deck removal sets a flag in ocgcore. It is not
        drained until the operation returns, even across a yes/no prompt.
        Require both the script evidence and the observed face-down exits.
        """
        link = self.resolving
        if (self.conversion_version < 9 or not link or link != self.applied_link
                or link in self.disabled or link in self.negated or not self.running_link
                or self.deferred_decks or not 0 < k < len(self.rows)
                or self.rows[k-1][0] != "CardMove" or place(self.rows[k-1][2])[1] != DECK):
            return ()
        actor = self.chain_cards.get(link)
        if not actor or len(actor) != 4 or actor[:3] != self.running_link or type(actor[3]) is not int:
            return ()
        code = str(actor[2])
        allowed = scripts().get("implicit_shuffle", {}).get(code, ())
        if not allowed or lookup()[0]["cards"].get(code, {}).get(str(actor[3])) not in allowed:
            return ()
        end = k
        while end < len(self.rows) and self.rows[end][0] == "DeckShuffle":
            end += 1
        owners = [row[1] for row in self.rows[k:end]]
        if (not owners or len(owners) != len(set(owners)) or any(p not in (0,1) for p in owners)
                or any(row[2:] != [0,0,0] for row in self.rows[k:end])
                or any(x.code or x.position & OPEN for p in owners for x in self.field.pile(p, DECK))):
            return ()
        moved = set()
        for kind, reason, src, dst, _ in reversed(self.rows[:k]):
            if kind != "CardMove" or place(src)[1] != DECK:
                break
            p = src & 1
            if reason or src != p | DECK << 1 or place(dst)[:2] != (p,BANISHED) or dst >> 14:
                return ()
            moved.add(p)
        return owners if moved == set(owners) else ()

    def DeckShuffle(self, k, a, b, c, card):
        # Validate both seats before changing either pile. A known
        # top card makes this entire batch ineligible for deferral.
        if owners := self.implicit_deck_shuffle(k):
            self.skip = k + len(owners)
            self.deferred_decks = tuple(map(self.player, owners))
            return
        for x in self.field.pile(a, DECK):
            x.code = 0
        self.say(wire.SHUFFLE_DECK, "B", self.player(a))

    def CardEquip(self, k, a, b, c, card):
        x, host = (self.field.on(v & 255, v >> 8) for v in (a, b))
        if x and host:
            self.say(wire.EQUIP, "8B", *self.field.place(x), *self.field.place(host))

    def forced_battle_option(self, k, owner, option, value):
        """An attack response with no possible third monster has no
        SelectOption in the native script. Keep the hint if uncertain."""
        if (self.conversion_version < 10 or not self.attack_announced or not self.fight or self.struck or self.resolving
                or self.phase != wire.PHASES[3]
                or not self.pending_link or not 0 < k < len(self.rows)-1):
            return False
        p, zone, code, effect = self.pending_link
        index = scripts().get("other_target", {}).get(str(code))
        mid = option & 0xffff
        if (index is None or value != code * 16 + index or p != owner or self.code(mid) != code
                or not 7 <= zone < HAND):
            return False
        if (self.rows[k-1] != ["CardHappen", 1<<14 | zone<<1 | p, mid, effect<<16, mid]
                or self.rows[k+1] != ["ChainSet", p*257, zone, 1, mid]):
            return False
        attacker, defender = self.fight
        present = {x for (_, location, _), x in self.field.zones.items() if location == wire.MZONE}
        return bool(attacker and present == ({attacker, defender} if defender else {attacker}))

    def RunDialog(self, k, a, b, c, card):
        """b: 4 an option was chosen, 5 a card declared, 6 a Type, 7 an Attribute. YGOPro tells it the other player alone."""
        if b == 5 and self.declaring and self.declaring[0] == a:
            self.declaring = (*self.declaring[:4], self.code(card))
        if a == self.me:
            return
        kind, value = {4: (wire.CHOSEN, self.text(self.made[k])), 5: (wire.NAME, self.code(card)), 6: (wire.RACE, RACES.get(c, 0)),
                       7: (wire.ATTRIBUTE, ATTRIBUTES.get(c, 0))}.get(b, (0, 0))
        if value:
            if b == 4 and self.forced_battle_option(k, a, c, value):
                return
            self.say(wire.HINT, "2BI", kind, self.player(a), value)

    # The cards as they are ---------------------------------------------------------------------------------------------
    def refresh(self):
        """What the request shows: YGOPro sends the cards on the field and in the hands again after what happened. A pile that is
        not what was told of it is sent as it is now."""
        there, facts, board = {}, self.facts, self.board
        if self.turn != board["turn_player"]:
            self.TurnChange(0, board["turn_player"], 0, 0, 0)
        if self.phase != wire.PHASES[board["phase"]]:
            self.PhaseChange(0, 0, board["phase"], 0, 0)
        for x in board["cards"]:
            there.setdefault((x["player"], x["locate"]), []).append(x)
        opened = {(1 - self.me, i): self.code(card) for i, card in facts["hand"]}
        lying = {(p, i): self.code(card) for p, i, card in facts["extra"]}
        state = {tuple(x["at"]): x for x in facts["field"]}
        self.slots = {}  # YGOPro's place of each card the request shows, by Master Duel's
        for p in (0, 1):
            for zone in range(HAND):
                self.stands(p, zone, there.get((p, zone), (None,))[0], state.get((p, zone), {}))
            for zone in (HAND, EXTRA_DECK, GRAVE, BANISHED):
                shown = {x["index"]: self.code(x["card_id"]) for x in there.get((p, zone), ())}
                shown.update({i: code for (q, i), code in (opened if zone == HAND else lying).items() if q == p} if zone < DECK else {})
                down = {x["index"] for x in there.get((p, zone), ()) if not x["face_up"]} if zone == BANISHED else ()
                if zone == EXTRA_DECK:
                    down = {i for i in range(board["counts"][p][zone]) if (p,i) not in lying}
                self.lie(p, zone, [shown.get(i, 0) for i in range(board["counts"][p][zone])], down)
            for zone in (0, 7, HAND):
                self.zone(p, zone)
            if self.lp[p] != board["lp"][p]:
                self.lp[p] = board["lp"][p]
                self.say(wire.LPUPDATE, "Bi", self.player(p), self.lp[p])

    def stands(self, p, zone, shown, state):
        """A zone on the field, by the request's card there."""
        x, key = self.field.on(p, zone), (self.player(p), *spot(zone))
        if not shown:
            if x:
                self.amended.append(f"player {p}, zone {zone}: {x.code} is not there any more")
            self.field.zones.pop(key, None)
            return
        code = self.code(shown["card_id"])
        if not x or code and x.code not in (0, code):
            self.amended.append(f"player {p}, zone {zone}: {code}, not {x.code if x else 'an empty zone'}")
            x = self.field.zones[key] = Card(code)
        if (not shown["face_up"] or not x.position & OPEN or not code or code != x.code
                or bool(x.status & DISABLED) != bool(state.get("negated"))):
            x.enabled_at = 0  # a snapshot alone cannot date a newly enabled effect
        x.code = code or x.code
        x.position = self.lies(zone, shown["face_up"], shown.get("turned"), code)
        if zone < 7:
            x.now = shown.get("atk") or 0, shown.get("def") or 0
            # Turning an Xyz Monster face-down hides its material list.
            # The public stack size still includes the monster itself.
            # Keep the existing objects and their order until they move.
            count = shown.get("overlay")
            if count is None and not shown["face_up"]:
                count = max(0, self.board["counts"][p][zone] - 1)
            under = [self.code(card) for card in state.get("under", ())] or [0] * (count or 0)
            if x.md_under is not None and len(under)==len(x.under):
                # A masked title does not remove a material or reveal a
                # new name. Keep the transferred objects in both orders.
                materials = x.materials()
                if any(name and item.code not in (0,name) for name,item in zip(under,materials)):
                    raise ValueError("snapshot disagrees with transferred material")
                for name,material in zip(under,materials):
                    if name:
                        material.code = name
            elif len(under) != len(x.under) or sorted(under) != sorted(y.code for y in x.under) and any(under):
                self.amended.append(f"player {p}, zone {zone}: the materials are {under}, not {[y.code for y in x.under]}")
                x.under = [Card(name, OPEN, UNDER) for name in under]
                x.md_under = None
        x.status = x.status & PROPER | DISABLED * bool(state.get("negated"))
        x.state = shown, state
        at = self.slots[p, zone, 0] = self.field.place(x)
        counters = state.get("counters") or {}
        for kind in {**x.counters, **counters}:
            more = counters.get(kind, 0) - x.counters.get(kind, 0)
            if more:
                number = x.kinds.setdefault(kind, self.counter(int(kind), x.code))
                self.say(wire.ADD_COUNTER if more > 0 else wire.REMOVE_COUNTER, "H3BH", number, *at[:3], abs(more))
        x.counters = dict(counters)

    def counter(self, kind, code):
        """YGOPro's number of a kind of counter: that of the card it lies on, if it has a place for one, or of the card that put it there."""
        cards = scripts()["counters"]
        return COUNTERS.get(kind) or cards.get(str(code), (0, 0))[0] or cards.get(str(self.acting), (0, 0))[1] or 1

    def placing_slot(self, p, codes, down, places):
        """A single disclosed card can appear face-up during placement.
        Its MD display index can change between the confirmation and
        the summon. Keep the same closed SDK object until the move.
        """
        owner, link, _, shown = self.extra_placing
        self.extra_placing = None
        pile = self.field.pile(p, EXTRA_DECK)
        placing = self.facts.get("placing") or {}
        if (p != owner or link != self.resolving or link != self.applied_link
                or link in self.disabled | self.negated or shown not in pile or shown.position & OPEN or not shown.code
                or self.code(placing.get("card", 0)) != shown.code
                or sum(not x.position & OPEN for x in pile) != len(down)+1):
            return
        matches = [i for i,j in enumerate(places) if i not in down and codes[i] == shown.code
                   and not pile[j].position & OPEN]
        if len(matches) != 1:
            return
        i = matches[0]
        at = placing.get("at")
        if (placing.get("seen") is not (at is not None) or at is not None and
                (not isinstance(at, (list, tuple)) or any(type(x) is not int for x in at)
                 or tuple(at) != (p, EXTRA_DECK, i))):
            return
        old = places.index(pile.index(shown))
        if i != old:
            if old not in down or codes[old] or pile[places[i]].code not in (0, shown.code):
                return
            places[old], places[i] = places[i], places[old]
        self.extra_placing = p, link, i, shown

    def lie(self, p, zone, codes, down=()):
        """A hand or pile in Master Duel order. Keep closed and public
        copies separate in both the Extra Deck and banished pile."""
        field, pile = self.field, self.field.pile(p, zone)
        places = (self.hand_places(p,codes) if zone == HAND else
                  field.slots(p, zone, codes, down=down if self.moved is not None or zone == EXTRA_DECK else None))
        if zone == EXTRA_DECK and self.extra_placing and self.extra_placing[0] == p:
            if places is None:
                self.extra_placing = None
            else:
                self.placing_slot(p, codes, down, places)
        if places is None:
            if zone == HAND:
                self.hand_order.pop(p,None)
                self.display_slots.pop(p,None)
            if zone in (HAND, EXTRA_DECK):
                for x in pile:
                    x.enabled_at = 0
            self.amended.append(f"player {p}, zone {zone}: the cards are {codes}, not {[x.code for x in pile]}")
            old, pile[:] = list(pile), []
            for i, code in enumerate(codes):
                lies = self.lies(zone, i not in down, 0, code)
                x = min((x for x in old if x.code == code), key=lambda x: zone == BANISHED and x.position != lies, default=None) or Card(code, lies)
                if x in old:
                    old.remove(x)
                if zone == BANISHED:
                    x.position = lies
                pile.append(x)
            places = range(len(codes))
            if zone != HAND and (zone != EXTRA_DECK or p == self.me):
                self.zone(p, zone)
        turned = False
        for i, (code, k) in enumerate(zip(codes, places)):
            x = pile[k]
            if zone in (HAND, EXTRA_DECK) and (not code or code != x.code):
                x.enabled_at = 0
            if zone == EXTRA_DECK and (i in down) == bool(x.position & OPEN):
                # A name-only match cannot prove that this is still an original
                # face-down Extra Deck card after a change in the face-up tail.
                x.enabled_at = 0
            x.code = code or x.code
            if zone == BANISHED and x.position != (lies := self.lies(zone, i not in down, 0, code)):  # two of one name, one of them face-down
                x.position, turned = lies, True
            if not self.attached:
                x.under = []
                x.md_under = None
            self.slots[p, zone, i] = *(self.player(p), spot(zone)[0], k), x.position
        if zone == HAND:
            self.hand_order.setdefault(p,{}).update({i:pile[k] for i,k in enumerate(places) if codes[i]})
        if self.moved is None and zone in (GRAVE, BANISHED):
            # Without arrival numbers, the permutation helps identify
            # the unchanged prefix. It cannot prove a particular copy
            # was promoted merely because its name fits the top slot.
            key = self.player(p), spot(zone)[0]
            self.last_piles[key] = [pile[self.slots[p, zone, i][2]] for i in range(len(pile))]
            self.field.promoted.pop(key, None)
        if turned:
            self.zone(p, zone)

    def zone(self, p, zone):
        """The cards of a zone in one message: the monsters' zones by any of them, those of Spells and Traps by any of theirs."""
        location, player = spot(zone)[0], self.player(p)
        if location in (wire.MZONE, wire.SZONE):
            cards = [self.field.zones.get((player, location, k)) for k in range(7 if location == wire.MZONE else 8)]
        else:
            cards = self.field.piles[player, location]
        more = {wire.MZONE: wire.LINKS, wire.EXTRA: wire.SCALES | wire.LINKS}.get(location, wire.SCALES)
        out = [wire.pack("<I", 4) if x is None else self.query(x, (player, location, k, x.position), more) for k, x in enumerate(cards)]
        self.out.append(wire.say(wire.UPDATE_DATA, "2B", player, location) + b"".join(out))

    def pile_identities(self):
        """Bind different effective names of same-print copies by the
        public order of entry, even when MD promotes a targeted copy."""
        visible = {(c["player"], c["locate"], c["index"]): c["card_id"] for c in self.board["cards"]
                   if c["locate"] in (GRAVE, BANISHED) and c["face_up"] and c["card_id"]}
        names, groups = {}, {}
        for item in self.facts["pile_names"]:
            if len(item) not in (5, 6) or any(type(v) is not int for v in item):
                raise ValueError("invalid pile name")
            p, z, i, printed, name, *serial = item
            key = p, z, i
            if visible.get(key) != printed or not printed:
                raise ValueError("unexpected pile name for a concealed or missing card")
            alias = self.code(name)
            if key in names or not alias or serial and serial[0] <= 0:
                raise ValueError("ambiguous public pile identity")
            names[key] = alias, serial[0] if serial else 0
        for key, mid in visible.items():
            # A modern snapshot can have no BasicVal for a visible
            # card. The only supported identity then is its printing.
            names.setdefault(key, (self.code(mid), 0))
            groups.setdefault((key[:2], self.code(mid)), []).append(key)
        current = {}
        previous, self.field.promoted = self.field.promoted, {}
        mapped = {(p, z) for (p, z, i), at in self.slots.items()
                  if at[2] != i and (z == BANISHED and at[3] == CLOSED or z == EXTRA_DECK and at[3] & OPEN)}
        for ((p, z), code), keys in groups.items():
            pile = self.field.pile(p, z)
            slots = {k: self.slots[k] for k in keys}
            by_entry = {pile[at[2]].arrival: at for at in slots.values() if pile[at[2]].arrival}
            free, bound = list(slots.values()), {}
            for key in keys:
                _, entry = names[key]
                if entry:
                    if entry not in by_entry:
                        raise ValueError("unmatched public pile entry")
                    at = by_entry[entry]
                    if at not in free:
                        raise ValueError("repeated public pile entry")
                    bound[key] = at
                    free.remove(at)
            remaining = [key for key in keys if key not in bound]
            if len({names[k][0] for k in remaining}) > 1:
                raise ValueError("different names on indistinguishable copies")
            # Once a promoted copy is identified, changing its name
            # back is not a shuffle. Keep its last known public place.
            order = previous.get((self.player(p), spot(z)[0]), ())
            for key in remaining[:]:
                i = key[2]
                if i < len(order):
                    at = self.field.place(order[i])
                    if at in free:
                        bound[key] = at
                        free.remove(at)
                        remaining.remove(key)
            bound.update(zip(remaining, free))
            for key, at in bound.items():
                card = pile[at[2]]
                if card in current or card.code != code or not card.position & OPEN:
                    raise ValueError("unexpected public pile instance")
                self.slots[key] = at
                if at[2] != key[2]:
                    mapped.add((p, z))
                current[card] = at, names[key][0]
        for p, z in mapped:
            pile = self.field.pile(p, z)
            self.field.promoted[self.player(p), spot(z)[0]] = [
                pile[self.slots[p, z, i][2]] for i in range(len(pile))]
        return current

    def refresh_moved(self):
        """After a move, use its then-current address. Subsequent
        name-only changes use the final public slot."""
        current = self.pile_identities()
        seen = set()
        supplied = set()
        for index, card, at, snapshot in reversed(self.moved):
            p, loc, pos, stance = at
            alias = current.get(card) if card not in seen else None
            seen.add(card)
            if p != self.player(self.me) and not stance & OPEN:
                # A known card can become hidden again. Never send its
                # old name, stats or the contents of the other pile.
                segment = wire.pack("<3I4B", 16, 3, 0, *at)
            elif snapshot.code in self.cards.stats:
                use = alias and alias[0][:2] == at[:2] and snapshot.code == card.code and stance & OPEN
                segment = self.query(snapshot, at, wire.SCALES | wire.LINKS, single=True,
                                     pile_alias=alias[1] if use else None)
                if use:
                    supplied.add(card)
            else:
                continue
            self.out.insert(index, wire.say(wire.UPDATE_CARD, "3B", p, loc, pos) + segment)
        full = {tuple(m[1:3]) for m in self.out if m[0] == wire.UPDATE_DATA}
        for card, (at, alias) in current.items():
            changed = alias != (card.pile_name or card.code)
            card.pile_name = alias
            if changed and (card not in supplied or at[:2] in full):
                data = self.query(card, at, wire.SCALES | wire.LINKS, single=True)
                self.out.append(wire.say(wire.UPDATE_CARD, "3B", *at[:3]) + data)

    def query(self, x, at, more, *, single=False, pile_alias=None):
        """What YGOPro's server tells of a card: nothing of one the seat may not see."""
        if at[0] != self.player(self.me) and not x.position & OPEN or x.code not in self.cards.stats:
            return wire.hidden(more)
        kind, attribute, race, level, attack, defense = self.cards.stats[x.code]
        alias = pile_alias or x.code
        if not pile_alias and at[1] in (wire.GRAVE, wire.REMOVED) and x.position & OPEN and x.pile_name:
            alias = x.pile_name
        if at[1] in (wire.MZONE, wire.SZONE) and x.position & OPEN:
            shown, state = x.state
            if "current_id" in state:
                current = state["current_id"]
                if type(current) is not int or current <= 0 or not self.code(current):
                    raise ValueError("unmapped face-up card name")
                alias = self.code(current)
        printed = max(attack, 0), 0 if kind & LINK else max(defense, 0)
        rating, xyz, link, now, base = level & 255, bool(kind & XYZ), bool(kind & LINK), printed, printed
        if at[1] == wire.MZONE and x.position & OPEN:
            now = x.now
            rating = (shown.get("rank") if xyz else shown.get("level")) or rating
            form = state.get("trap_form")
            if form is not None:
                # YGOPro adds the trap's printed types only when it is
                # still treated as a trap after becoming a monster.
                if (not isinstance(form, dict) or any(type(form.get(k)) is not bool for k in ("trap", "normal", "tuner"))
                        or any(type(form.get(k)) is not int for k in ("base_attack", "base_defense"))):
                    raise ValueError("incomplete trap monster traits")
                kind = kind | TRAP_MONSTER if form["trap"] else 0
                kind |= MONSTER_TYPE | (NORMAL_TYPE if form["normal"] else EFFECT_TYPE)
                if form["tuner"]:
                    kind |= TUNER_TYPE
                base = form["base_attack"], form["base_defense"]
            if "race" in state:
                attribute = sum(bit for k, bit in ATTRIBUTES.items() if state["race"] >> k & 1) or attribute
                race = RACES.get(state["type"], race)
        place = int.from_bytes(bytes(at), "little")
        return wire.query(more, (x.code, place, alias, kind, 0 if xyz or link else rating, rating * xyz, attribute, race, *now, *base, x.reason, x.status),
                          (level >> 24 & 255, level >> 16 & 255), (rating * link, defense * link), single=single)
