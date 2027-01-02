"""An engine of our own that is led along a duel one seat sees, so that it makes the very log the seat was told.

What the seat did is known; what the other player did the log tells, and rules.py says for each question of the engine's what that means. Which of
that player's cards is which the ledger works out of the log. Where the engine disagrees, mend.py reconciles object identities.
Unobserved alternatives can remain until a later event rules them out. A mismatch is reported to the caller.
"""

import collections
import ctypes as C
import itertools
import pickle

from ..cards import matches_listing, same_declared_name
from ..md_prompts import order_menu, order_size

from . import engine as d
from . import eligibility, extra, pending, piles, reciprocal, display, targets, registration
from .base import (
    BATTLE_DESTINATION,
    BATTLE_EXIT_FLAG,
    DECK,
    EXTRA,
    FACES,
    FIELD_SPELL,
    FIRST,
    GRAVE,
    HAND,
    HIGH,
    IDS,
    LARGE,
    LEVELS,
    LOTS,
    LOW,
    MONSTER,
    OUT,
    PENDING_PHASE,
    PHASE_DESTINATION,
    PHASE_REQUEST,
    PHASE_TIMING,
    PLACEMENT,
    RAISED,
    SLOTS,
    SPELL,
    SYSTEM,
    Lost,
    Mine,
    Off,
    PLUS,
    Point,
    TIMES,
    card_slots,
    plain,
)
from .course import ASKED, Course
from .force import Force
from .land import Land
from .ledger import Ledger, place
from .mend import Mend
from .piles import Arrivals, align_revival
from .rules import Rules
from .whose import Whose

BACKWARDS = pow(TIMES, -1, 1 << 32)


def hand_state(n, i):
    """One published hand position specifies a single interval.
    Use its centre for this step alone, including the clock's draw."""
    if not 0 <= i < n <= 0x8000:
        return None
    lo = (i * 0x8000 + n - 1) // n
    hi = ((i + 1) * 0x8000 - 1) // n
    state = ((lo + hi) // 2) << 16
    for _ in range(2):
        state = (state - PLUS) * BACKWARDS & 0xFFFFFFFF
    return state


class Shadow(Course, Rules, Whose, Mend, Land):
    def __init__(self, root, deck, me, first, counts, room=True, seed=987654321):
        """root: the game's directory; deck: the seat's own, by Master Duel's numbers; me: the seat; first: whether player 0 goes first; counts: the
        other player's cards in deck and hand, and in the Extra Deck; room: the duel is told by a room's server, which leaves out some notices."""
        filler = dict(m=dict(ids=[MONSTER] * counts[0]), e=dict(ids=[LARGE] * counts[1]), s=dict(ids=[]))
        decks = [filler, filler]
        decks[me] = deck
        self.me, self.him = me, 1 - me
        self.e = e = d.Engine(root, *decks, seed, first)
        self.own = collections.Counter(deck["m"]["ids"])
        self.kinds, self.room, self.say = {}, room, None  # say: a function that is told each step, to look for a fault
        self.size = C.sizeof(e.work)
        self.at = C.addressof(e.work)
        self.public = d.Public(e)
        self.seat = Mine(e, self.public, me, "s")
        self.want, self.cursor, self.waiting = [], 0, None
        self.stats = collections.Counter()
        self.early, self.sure = None, False
        self.middle = C.string_at(self.at + LOW, HIGH - LOW)
        self.trail = []
        self.throws = collections.defaultdict(list)
        self.battle_steps = {}
        self.arrivals = Arrivals()
        self.inspections = {}
        self.seat.verified_inspections = set()
        self.seat.deck_orders = {}
        self.seat.order_pins = set()
        self.seat.bottom_order = None
        self.seat.public_bottoms = {}
        self.seat.known_hand_entries = {}
        self.book, self.uids, self.binds, self.told, self.waive = (
            Ledger(self.fits, self.suits),
            [],
            collections.defaultdict(set),
            set(),
            set(),
        )  # the ledger; by row the unique id of its card here; the rows a card came with; cards that have their name by the log
        self.forms = {}  # by card how the memory has it
        self.released = {}  # UID -> last assignment before it left a hidden pile as an indistinguishable copy
        self.prior_exits = {}  # earlier exits consumed by a UID that was returned again
        self.reinspected = set()
        self.turned, self.stay = [], {}  # decks that were shuffled just now; cards that stay in his deck up to a row
        self.pushed = set()  # the rows of the log at which he is let use a card although the engine says no
        self.widened = set()  # those that tell of a card nobody knows, where the engine finds none: it may be any
        self.force = Force.made or Force(e.d)  # the library is there once
        self.force.open(self.at)
        self.force.him = self.him
        self.pairs = {}
        self.ordered_locks = set()
        self.absent_nominations = set()
        self.registrations = {}
        self.lots = {}  # the unique remaining coin result in older recordings that omitted it
        self.serial = itertools.count()  # each state kept has a number of its own: the address of one that is gone is used again
        self.known = 0  # counts what was learned: ways that led nowhere may lead on after that
        self.show = 0
        self.shown, self.held, self.bad = (
            {},
            set(),
            [],
            # his cards that a list has shown me; cards of his deck named for rows to come; where requests differ and nothing was found that makes
            # them equal
        )
        self.held_by_row = {}
        self.here = {}  # by way the unique id of its card, as they lay at my last question
        self.adrift = False  # the duel could not be followed: on from the next question the cards can be put for
        self.reconstruct = False  # diagnostic sessions may examine a replacement board
        self.laid = {}  # cards of mine that were put on the field, of which it is not known whether they can be used, or not in that turn
        self.made = (
            {}
        )  # by monster that was put there in its first turn, where it keeps how many of its materials are what it asks for, and how many it had
        self.gap = -1, set()  # a turn, and those of my cards whose effects were used in it while the duel was not followed
        self.landing = (
            None  # the question at which the cards were put as the seat saw them, as the duel could not be followed to it, and the state there
        )
        self.blind = None  # what else my answer may have been, where I picked among cards that look the same
        self.missing, self.due, self.habit = (
            None,
            None,
            {},
        )  # what he does next and is not offered; a shuffle whose order is to be made; the ways gone before
        self.excluded = {}  # by search row and UID, the identities ruled out by an empty selection
        self.stack, self.names, self.asked, self.next = [], [], [], 0  # ways not gone yet; every card named; my questions, the next one to come
        base = self.keep("start")
        base.ways = [[]]
        self.stack.append(base)

    # What kind of card it is ------------------------------------------------------------------------------------------
    def kind(self, card):
        """Its kind, icon and Level by the engine."""
        if card not in self.kinds:
            self.kinds[card] = tuple(getattr(self.e.d, "DLL_CardGet" + x)(card) for x in ("Kind", "Icon", "Level")) if card else (0, 0, 0)
        return self.kinds[card]

    def back_row(self, card):
        return self.kind(card)[0] in (SPELL, SPELL + 1)

    def fits(self, card, kind):
        """Whether a card may be what the ledger knows of it by the place it went to."""
        what, icon, _ = self.kind(card)
        if kind[0] in "msn":
            return what not in (SPELL, SPELL + 1) and (kind == "s" or what not in RAISED)
        if kind == "b" and PLACEMENT.get(card, {}).get("set_in_back_row"):
            return True
        return what in (SPELL, SPELL + 1) and (kind == "f") == (what == SPELL and icon == FIELD_SPELL)

    def suits(self, card, kind):
        """The same by its Level too, which some cards get around."""
        return self.fits(card, kind) and (kind not in LEVELS or LEVELS[kind][0] <= self.kind(card)[2] <= LEVELS[kind][1])

    def plain(self, said):
        return plain(said, self.room)

    # States ------------------------------------------------------------------------------------------------------------
    def keep(self, why=""):
        p = Point()
        p.low, p.high = bytearray(C.string_at(self.at, LOW)), C.string_at(self.at + HIGH, self.size - HIGH)
        p.mind = pickle.dumps([{k: v for k, v in x.__dict__.items() if k not in ("e", "public")} for x in (self.public, self.seat)], -1)
        p.cursor, p.waiting, p.ways, p.n, p.why, p.names, p.next, p.here = (
            self.cursor,
            self.waiting,
            [],
            0,
            why,
            len(self.names),
            self.next,
            self.here,
        )
        p.mark, p.fails, p.first, p.cost, p.done, p.offer, p.rigged, p.no = 0, {}, None, 0, {}, [], None, next(self.serial)
        p.came = self.uids[: self.cursor]
        if (self.waiting and self.waiting[0]=="RunList" and self.waiting[2]==9
                and self.public.resolving and (self.public.said or {}).get("text")==754
                and self.waiting==self.e.waiting):
            # Our reply and a reconstructed reply use different offer
            # formats. Keep only the local handles and zones at the time
            # the menu was read. Neither names nor indices go on the wire.
            menu = self.e.list()
            if menu["multi"]:
                p.disclosure = (self.public.resolving,menu["min"],menu["max"],
                                tuple((x[1],x[2]) for x in menu["items"]))
        return p

    def back(self, p):
        for uid, card, since in self.names[p.names :]:
            if p.cursor >= since:
                self.rename(p.low, uid, card)
        p.names = len(self.names)
        C.memmove(self.at, bytes(p.low), LOW)
        C.memmove(self.at + HIGH, p.high, len(p.high))
        self.e.waiting, self.e.events = p.waiting, []
        for x, kept in zip((self.public, self.seat), pickle.loads(p.mind)):
            x.__dict__.update(kept)
        self.cursor, self.waiting, self.next, self.here = p.cursor, p.waiting, p.next, p.here
        self.uids[: p.cursor] = p.came  # the cards of the rows on the way there, not of one gone since
        # Inspection names follow the same effective row as the engine
        # assignment. A later release may have retired the name entirely.
        for uid in getattr(self,"reinspected",()):
            if uid in self.shown:
                self.shown[uid] = self.card(uid)

    def announced_phase(self):
        """An opponent's phase exit can open our timing dialog
        before the destination is public. Resolve that outstanding
        request once a phase is announced at the very same log row.
        """
        if len(self.stack) < 2 or self.cursor >= len(self.want):
            return
        view, player, to, _, _ = self.want[self.cursor]
        command, point = self.stack[-2:]
        # A chain in the End Step may resolve straight into Main 2.
        # There need not be a final prompt at the phase-change row.
        if (view in ("CardHappen", "CardMove", "CardFlipTurn") and point.why == "mine"
                and point.low[BATTLE_EXIT_FLAG] and d.battle_step(self.e) == (4, 0)):
            exit_at = next((i for i in range(self.cursor, len(self.want))
                            if self.want[i][0] in ("BattleAttack", "TurnChange", "PhaseChange")), None)
            if exit_at is not None and self.want[exit_at][:3] == ["PhaseChange", self.him, 4]:
                self.phase_after_chain(4, point, exit_at)
        if view != "PhaseChange" or player != self.him:
            return
        # Our timing window can open before the opponent's phase
        # destination is published. A consumed Battle skip identifies
        # the requested phase even though the first visible row is End.
        if to == 5 and self.e("DuelGetCurrentPhase") == 2 and self.battle_skipped():
            to = 3
        if command.why not in ("WaitInput 2 0", "WaitInput 3 0"):
            self.phase_after_chain(to, point)
            return
        battle = command.why == "WaitInput 3 0"
        if battle:
            # Moving straight to End can also show Main 2 briefly.
            # Require an actual action there before binding the exit.
            if (to != 4 or self.cursor+1 >= len(self.want)
                    or self.want[self.cursor+1][0] not in ("CardMove", "CardFlipTurn", "CardHappen")):
                return
        elif command.why != "WaitInput 2 0" or to not in (3, 5):
            return
        move = [("DuelComMovePhase", to)]
        if (point.why != "mine" or not command.n
                or command.cursor != self.cursor or point.cursor != self.cursor
                or not point.waiting or point.waiting[:3] != ("RunDialog", 4, 1)
                or move not in command.ways):
            return
        previous = point.low[BATTLE_DESTINATION if battle else PHASE_DESTINATION]
        if (previous not in ((4, 5) if battle else (3, 5)) or previous == to
                or command.ways[command.n - 1] != [("DuelComMovePhase", previous)]):
            return
        if self.change_phase(command, point, to, initial=True):
            command.ways, command.n = [move], 1
            self.back(point)
            self.stats["phase bound to announcement"] += 1

    def phase_after_chain(self, to, point, exit_at=None):
        """A response chain can separate a pending exit from its announcement.
        Bind the still-open transition without undoing the resolved effects."""
        if (to not in (3, 4) or point.why != "mine" or point.cursor != self.cursor or not point.waiting
                or exit_at is None and point.waiting[:3] != ("RunDialog", 4, 1)):
            return
        battle = to == 4
        end = self.cursor if exit_at is None else exit_at
        if battle and (end+1 >= len(self.want) or self.want[end+1][0] not in ("CardMove", "CardFlipTurn", "CardHappen")):
            return
        move = [("DuelComMovePhase", to)]
        source = "WaitInput 3 0" if battle else "WaitInput 2 0"
        for i in range(len(self.stack) - 2, -1, -1):
            command = self.stack[i]
            if command.why.startswith(("WaitInput 2 ", "WaitInput 3 ")) or command.why == "RunDialog 3 66":
                break
        else:
            return
        if (command.why != source or not command.n or move not in command.ways
                or command.ways[command.n-1] != [("DuelComMovePhase", 5)]):
            return
        rows = self.want[command.cursor:end]
        if (not any(r[0] == "ChainEnd" and r[3] == 1 for r in rows)
                or any(r[0] in ("TurnChange", "PhaseChange") for r in rows)):
            return
        first = self.stack[i+1]
        destination = BATTLE_DESTINATION if battle else PHASE_DESTINATION
        if (first.cursor != command.cursor or not first.waiting or first.waiting[:3] != ("RunDialog", 4, 1)
                or first.low[destination] != 5):
            return
        # Verify the alternate transition against every byte of the first
        # checkpoint. The current checkpoint holds the effects of the chain.
        changed = self.twig(first)
        if not self.change_phase(command, changed, to, initial=True):
            return
        if battle:
            if not first.low[BATTLE_EXIT_FLAG] or point.low[BATTLE_EXIT_FLAG] != first.low[BATTLE_EXIT_FLAG]:
                return
            point.low[BATTLE_EXIT_FLAG] = changed.low[BATTLE_EXIT_FLAG]
        else:
            if point.low[PENDING_PHASE:PENDING_PHASE+2] != b"\x05\x00":
                return
            # The timing cursor advances once for every completed window.
            # Preserve its progress relative to the confirmed destination.
            pos, mode = PHASE_TIMING
            word = lambda p, k: int.from_bytes(p.low[k:k+4], "little")
            progress = word(point, pos) - word(first, pos)
            updated = word(changed, pos) + progress
            if progress < 0 or updated >= 1 << 32 or word(point, mode) != word(first, mode):
                return
            point.low[pos:pos+4] = updated.to_bytes(4, "little")
            point.low[mode:mode+4] = changed.low[mode:mode+4]
            point.low[PENDING_PHASE] = to
        command.ways, command.n = [move], 1
        self.back(point)
        self.stats["phase bound after a response chain"] += 1

    def change_phase(self, command, point, target, initial=False):
        """Use the private engine to obtain the timing flags for a pending
        transition, preserving the effects and positions changed since."""
        e = self.e
        with d.aside(e):
            C.memmove(self.at, bytes(command.low), LOW)
            C.memmove(self.at + HIGH, command.high, len(command.high))
            e.waiting = command.waiting
            if not e("DuelComGetMovablePhase") & (1 << target):
                return False
            ask = d.after(e, [("DuelComMovePhase", target)])
            if not ask or ask[:2] != ("RunDialog", 4):
                return False
            if initial:
                # Same caller and prompt. Only the phase request and
                # timing fields may differ in this private checkpoint.
                low = bytearray(point.low)
                dest, flags = ((BATTLE_DESTINATION, (BATTLE_EXIT_FLAG,)) if command.why == "WaitInput 3 0"
                               else (PHASE_DESTINATION, PHASE_TIMING))
                for k in (*flags, PHASE_REQUEST, dest):
                    low[k:k+4] = C.string_at(self.at + k, 4)
                if (e.waiting != point.waiting or low[dest] != target
                        or low != C.string_at(self.at, LOW) or point.high != C.string_at(self.at + HIGH, len(point.high))):
                    return False
                point.low = low
                return True
            flags = {k: C.string_at(self.at + k, 4) for k in PHASE_TIMING}
        point.low[PENDING_PHASE] = target
        for k, val in flags.items():
            point.low[k:k+4] = val
        return True

    def card(self, uid):
        return self.e.card(uid)

    def first(self, card):
        """The number of a card's first picture: a list, and what the log says of an effect's giver, has it whichever picture the card has."""
        if card not in self.forms:
            self.forms[card] = self.e.d.DLL_CardGetOriginalID(card).to_bytes(2, "little"), self.e.d.DLL_CardGetAlterID(card)
        return int.from_bytes(self.forms[card][0], "little") or card

    def items(self):
        """The open list's cards, each by the number of its own picture."""
        return [[c if x[0] > 0 < x[1] and matches_listing(c := self.card(x[1]),x[0]) else x[0], *x[1:]]
                for x in self.e.list()["items"]]

    def uid(self, p, z, i):
        return self.e("DuelGetCardUniqueID", p, z, i) if i < self.e("DuelGetCardNum", p, z) else 0

    def pile(self, p, z):
        return [self.e("DuelGetCardUniqueID", p, z, i) for i in range(self.e("DuelGetCardNum", p, z))]

    def rename(self, low, uid, card):
        """The card of a unique id is another one from now on: in the table and wherever it lies. A card with another picture is there under the
        number of the first one; which picture it is, the table alone says."""
        self.first(card)
        (new, art), t = self.forms[card], IDS + 8 * uid
        old = bytes(low[t : t + 2])
        low[t : t + 2] = new
        low[t + 4] = art
        for p in card_slots(low, uid, old):
            low[p : p + 2] = new

    def name(self, uid, card, *, since=0):
        """Names a card in the engine, and in the states kept as they are gone back to."""
        temporary = getattr(self, "temporary", None)
        original = temporary.pop(uid) if temporary and uid in temporary else None
        if original is None and self.card(uid) == card:
            return
        self.stats["cards named"] += 1
        # A UID reassigned after a hidden exit must still have its old
        # identity in earlier snapshots, including public graveyard slots.
        self.names.append((uid,card,max(since,self.cutoff(uid,self.cursor))))
        low = bytearray(C.string_at(self.at, LOW))
        self.rename(low, uid, card)
        C.memmove(self.at, bytes(low), LOW)
        if self.say:
            self.say("      names", uid, "->", card)

    def exchange(self, p, z, i, j, point=None):
        """Two cards of a pile the other way round, here and in a state kept."""
        x, y = (SLOTS[z][p] + 4 * k for k in (i, j))
        one, two = C.string_at(self.at + x, 4), C.string_at(self.at + y, 4)
        C.memmove(self.at + x, two, 4)
        C.memmove(self.at + y, one, 4)
        self.stats["cards exchanged"] += 1
        if point:
            point.low[x : x + 4], point.low[y : y + 4] = two, one
        if z == OUT:  # how a banished card lies stands beside the pile
            x, y = (FACES[p] + 2 * k for k in (i, j))
            one, two = C.string_at(self.at + x, 2), C.string_at(self.at + y, 2)
            C.memmove(self.at + x, two, 2)
            C.memmove(self.at + y, one, 2)
            if point:
                point.low[x : x + 2], point.low[y : y + 2] = two, one

    def hand_swap(self, m, stays, want, i, j):
        """Commit a swap only if the identities before and after this
        shuffle agree with both histories."""
        x, y = self.book.of[stays[i]], self.book.of[stays[j]]
        if not x or not y or x == y:
            return False
        a,b = self.book.ways[x],self.book.ways[y]
        left,right = self.book.cut(x,m),self.book.cut(y,m)
        if not self.book.sound(a[:left]+b[right:]) or not self.book.sound(b[:right]+a[left:]):
            return False
        self.book.trade(m, x, y)
        want[i], want[j] = want[j], want[i]
        return True

    def transferred_set(self, calls):
        """A Set does not disclose the name. The success flag can
        establish original ownership. Bind a unique card transferred
        from our own deck, without renaming any of their hand cards."""
        p,at = self.him,self.cursor
        if (self.waiting != ("WaitInput",2,0,2,p) or self.e.waiting != self.waiting
                or not 0 < self.next < len(self.asked) or self.asked[self.next-1]["end"] != at
                or self.public.chain or self.public.activating or self.public.resolving or self.public.locked):
            return False
        q = self.asked[self.next]
        if q["end"] != at+3 or at+3 > len(self.want) or not q.get("said"):
            return False
        move,placed,success = self.want[at:at+3]
        i,zone = place(move[2])[2],place(move[3])[1]
        if (zone >= 5 or calls != [("DuelComDoCommand",p,HAND,i,6)] or self.uid(p,zone,0)
                or move != ["CardMove",5<<16,p|HAND<<1|i<<6,p|zone<<1|1<<15,0]
                or placed != ["CardSet",p,zone,1,0] or success != ["CutinSuccess",p,0,0x1000,0]):
            return False
        packet = q["said"][0]
        facts,board = packet["facts"],packet["frame"]["board"]
        hand,book = self.pile(p,HAND),self.book
        if (not i < len(hand) or not all(hand) or len(set(hand)) != len(hand)
                or hand[i]&1 != p or not self.loose(hand[i])
                or facts.get("log_at") != at or facts.get("log") != [move,placed,success]
                or facts.get("hand") != [] or facts.get("chain") != [] or facts.get("locked") != []
                or facts.get("resolving") or facts.get("activating") or board["my_player"] != self.me
                or board["turn_player"] != self.e("DuelWhichTurnNow") or board["turn_player"] != p
                or board["turn"] != self.e("DuelGetTurnNum") or board["phase"] != self.e("DuelGetCurrentPhase")
                or board["phase"] not in (2,4) or board["counts"][p][HAND] != len(hand)-1
                or any(x["player"]==p and x["locate"]==HAND and x["card_id"] for x in board["cards"])
                or board["counts"][p][zone] != 1
                or [(x["index"],x["face_up"],x["card_id"]) for x in board["cards"]
                    if (x["player"],x["locate"]) == (p,zone)] != [(0,False,0)]):
            return False
        own = [k for k,u in enumerate(hand) if u&1 == self.me]
        if len(own) != 1:
            return False
        j, = own
        before = [(k,t) for side,z,k,t in self.asked[self.next-1]["lies"] if (side,z)==(p,HAND)]
        stays = [t for k,t in sorted(before)]
        if (sorted(k for k,t in before) != list(range(len(hand))) or len(set(stays)) != len(hand)
                or book.about[at] != stays[i] or not stays[i] or not stays[j]):
            return False
        m = book.mixed[stays[i]]
        if (m is None or m != book.mixed[stays[j]] or not {stays[i],stays[j]} <= set(book.shuffles[m][1])
                or any(book.name[stays[k]] or self.owner(book.of[stays[k]]) != hand[k] or (at,hand[k]) in self.excluded
                       or self.e("DuelGetHandCardOpen",p,k)&255 or self.e("DuelGetCardFace",p,HAND,k)&255
                       for k in (i,j))):
            return False
        way = book.of[stays[j]]
        start = book.first[way]
        if piles.shown_after_shuffle(self,m,(stays[i],stays[j])):
            return False
        if (start is None or not 0 <= start < book.shuffles[m][0] < at
                or self.want[book.shuffles[m][0]] != ["HandShuffle",p,0,0,0]
                or any(t in (stays[i],stays[j]) for t in book.about[book.shuffles[m][0]+1:at])
                or self.uids[start] != hand[j] or self.want[start][:3] != ["CardMove",11<<16,self.me|DECK<<1]
                or place(self.want[start][3])[:2] != (p,HAND) or self.want[start][4]
                or any(self.uids[n] == hand[j] and self.want[n][0] == "CardMove" for n in range(start+1,at))
                or not book.name[book.about[start]] or book.name[book.about[start]] != self.card(hand[j])
                or not self.hand_swap(m,stays,hand,i,j)):
            return False
        self.exchange(p,HAND,i,j)
        return True

    def shuffled_hand_exit(self, at):
        """Bind the local object, before the engine moves it, to the
        public exit of one of our identically printed hand copies.
        Never infer an object from an opponent's private hand.
        """
        p = self.me
        if (at != self.cursor or self.next >= len(self.asked) or self.e.waiting
                or not self.public.resolving or self.public.activating or self.public.locked
                or at < 5 or at+2 > len(self.want)):
            return False
        q = self.asked[self.next]
        lower = self.asked[self.next-1]["end"] if self.next else 0
        if q["end"] != at+2 or lower > at-5 or not q.get("said"):
            return False
        old,dest,mid = self.want[at][2:]
        owner,z,i = place(old)
        if ((owner,z) != (p,HAND) or old>>14 or not mid
                or self.want[at][:2] != ["CardMove",6<<16] or dest>>14 != 1
                or not (uid := pending.hand_destruction(self.e.work,p))):
            return False
        link = piles.resolving_link(self.public,self.him)
        activation = self.want[at-4]
        if (not link or link[2] != 1 or len(self.public.chain) != 1 or not 0 <= link[1] < HAND
                or self.public.chain[0]["targets"] or self.want[at+1] != ["ChainEnd",*link]
                or self.want[at-5] != ["HandShuffle",p,0,0,0]
                or activation[1]>>14 not in (1,3)
                or activation != ["CardHappen", self.him | link[1]<<1 | (activation[1]>>14)<<14,
                                  link[3], self.public.chain[0]["effect"]<<16, link[3]]
                or self.want[at-3:at] != [["ChainSet",*link],["ChainRun",*link],
                                            ["ChainStep",link[0],link[1],0,link[3]]]
                or not self.public.chain[0]["uid"]
                or self.uids[at-4:at-1] != [self.public.chain[0]["uid"]]*3):
            return False
        hand,grave = self.pile(p,HAND),self.pile(p,GRAVE)
        if (uid not in hand or i >= len(hand) or hand[i] == uid or hand[i]&1 != p
                or not all(hand+grave) or len(set(hand+grave)) != len(hand)+len(grave)
                or self.card(uid) != mid or self.card(hand[i]) != mid
                or place(dest) != (p,GRAVE,len(grave))):
            return False
        j = hand.index(uid)
        if any(self.e("DuelGetCardFace",p,HAND,k)&255 or self.e("DuelGetHandCardOpen",p,k)&255 for k in (i,j)):
            return False
        book = self.book
        stay = book.about[at]
        m = book.mixed[stay] if stay else None
        if m is None:
            return False
        row,stays = book.shuffles[m]
        if (row != at-5 or len(stays) != len(hand) or stays[i] != stay or not all(stays)
                or len(set(stays)) != len(stays)
                or [self.owner(book.of[t]) for t in stays] != hand
                or any(book.label(book.of[stays[k]]) != mid for k in (i,j))):
            return False
        packet = q["said"][0]
        board,facts = packet["frame"]["board"],packet["facts"]
        source = self.public.chain[0]["uid"]
        if (board["my_player"] != p or board["turn"] != self.e("DuelGetTurnNum")
                or board["turn_player"] != self.e("DuelWhichTurnNow")
                or board["phase"] != self.e("DuelGetCurrentPhase")
                or facts.get("chain") != [] or facts.get("locked") != []
                or facts.get("activating") is not None or facts.get("resolving") is not None
                or source in hand+grave or source & 1 != self.him
                or not eligibility.visible_source(self,board,(self.him,link[1],0),source,link[3])):
            return False
        for zone,expected in ((HAND,hand[:i]+hand[i+1:]),(GRAVE,grave+[uid])):
            cards = sorted((x["index"],x["card_id"],x["face_up"]) for x in board["cards"]
                           if (x["player"],x["locate"]) == (p,zone))
            if (board["counts"][p][zone] != len(expected)
                    or cards != [(k,self.card(u),zone==GRAVE) for k,u in enumerate(expected)]):
                return False
        if not self.hand_swap(m,stays,hand,i,j):
            return False
        self.exchange(p,HAND,i,j)
        self.stats["own hand exit bound to queued instance"] += 1
        return True

    def hand_disclosures(self, m, p, have, want):
        """The visible copy is known as soon as the post-shuffle hand
        is displayed, even before that copy leaves the hand."""
        row, stays = self.book.shuffles[m]
        if self.next >= len(self.asked) or len(have) != len(stays) or sorted(have) != sorted(want):
            return
        question = self.asked[self.next]
        if question["end"] != row + 1:
            self.discarded_copies(m,p,have,want,question)
            return
        seen = dict(question["said"][0]["facts"]["hand"])
        if not seen:
            return
        exposed = {u for i, u in enumerate(have) if self.e("DuelGetHandCardOpen", p, i) & 255}
        if len(seen) == len(exposed) == 1:
            i,mid = next(iter(seen.items()))
            opened, = exposed
            if self.open_draw(m,p,have,want,i,mid,opened):
                return
        for i, card in seen.items():
            if not 0 <= i < len(want) or want[i] in exposed or self.card(want[i]) != card:
                continue
            matches = [j for j, u in enumerate(want) if j not in seen and u in exposed and self.card(u) == card]
            if len(matches) == 1 and self.hand_swap(m, stays, want, i, matches[0]):
                self.stats["hand copies identified by open slot"] += 1

    def discarded_copies(self,m,p,have,want,question):
        """Between the shuffle and the next window, each discard removes
        a slot. Put the surviving open cards back at their pre-exit
        indices. Only a unique open/closed pair of the same name can trade."""
        start,stays = self.book.shuffles[m]
        end = question["end"]
        if (p != self.him or self.cursor != start+1 or not self.cursor < end <= len(self.want)
                or not question.get("said") or not all(have) or len(set(have)) != len(have)):
            return
        packet = question["said"][0]
        board = packet.get("frame",{}).get("board",{})
        revealed = packet.get("facts",{}).get("hand")
        if board.get("my_player") != self.me or not isinstance(revealed,list):
            return
        left = list(range(len(have)))
        expected,discards = {},{}
        grave = self.e("DuelGetCardNum",p,GRAVE)
        for n in range(self.cursor,end):
            view,a,b,c,mid = self.want[n]
            if (view == "HandShuffle" and a&1 == p
                    or view in ("CardHappen","CardFlipTurn") and place(a)[:2] == (p,HAND)
                    or view == "CardLockon" and (a&1,b&255) == (p,HAND)):
                return
            if view != "CardMove":
                continue
            old,new = place(b),place(c)
            if new[:2] == (p,HAND) or old[:2] == (p,GRAVE):
                return
            if old[:2] != (p,HAND):
                if new[:2] == (p,GRAVE):
                    return
                continue
            if (a != 10<<16 or old[2] >= len(left) or b>>14 not in (0,1)
                    or new != (p,GRAVE,grave+len(discards)) or c>>14 != 1 or not mid):
                return
            i = left.pop(old[2])
            if self.book.about[n] != stays[i] or self.real(want[i]) != mid or self.card(want[i]) != mid:
                return
            discards[new[2]] = mid
            if b>>14:
                expected[i] = mid
        if (not discards or board["counts"][p][HAND] != len(left)
                or board["counts"][p][GRAVE] != grave+len(discards)):
            return
        arrivals = [x for x in board["cards"] if (x["player"],x["locate"]) == (p,GRAVE)]
        prefix = {i:self.card(self.uid(p,GRAVE,i)) for i in range(grave)}
        if (len(arrivals) != grave+len(discards) or any(x["face_up"] is not True for x in arrivals)
                or {x["index"]:x["card_id"] for x in arrivals} != {**prefix,**discards}):
            return
        for j,mid in revealed:
            if (type(j) is not int or not 0<=j<len(left) or left[j] in expected or not mid
                    or self.real(want[left[j]]) != mid or self.card(want[left[j]]) != mid):
                return
            expected[left[j]] = mid
        opened = {u for i,u in enumerate(have) if self.e("DuelGetHandCardOpen",p,i)&255}
        actual = {i for i,u in enumerate(want) if u in opened}
        missing,extra = expected.keys()-actual,actual-expected.keys()
        if len(missing) != 1 or len(extra) != 1:
            return
        i,j = next(iter(missing)),next(iter(extra))
        if (self.real(want[j]) == expected[i] == self.card(want[j])
                and self.hand_swap(m,stays,want,i,j)):
            self.stats["hand copies identified by discards"] += 1

    def open_draw(self,m,p,have,want,i,mid,opened):
        """A face-up draw was mixed into an otherwise concealed hand.
        Bind the only public name to the instance still exposed by the
        simulator. Neither history may lose a previously known identity."""
        if (not 0 <= i < len(want) or not mid or not opened or opened not in want
                or self.card(opened) != MONSTER or opened == want[i] or not self.free(opened)):
            return False
        book = self.book
        row,stays = book.shuffles[m]
        question = self.asked[self.next]
        if (p != self.him or row < 2 or row+1 != self.cursor or question["end"] != row+1
                or self.next and self.asked[self.next-1]["end"] > row-2
                or self.want[row] != ["HandShuffle",p,0,0,0] or self.want[row-1][0] != "ChainEnd"
                or self.want[row-1][3] != 1 or self.public.chain or self.public.resolving
                or self.public.activating or self.public.locked
                or self.want[row-2] != ["CardMove",9<<16,p | DECK<<1,1<<14 | (len(have)-1)<<6 | HAND<<1 | p,0]
                or self.uids[row-2] != opened or not book.about[row-2]):
            return False
        packet = question["said"][0]
        board, facts = packet["frame"]["board"],packet["facts"]
        if (facts.get("hand") != [[i,mid]] or facts.get("chain") != [] or facts.get("locked") != []
                or facts.get("activating") is not None or facts.get("resolving") is not None
                or board["my_player"] != self.me or board["counts"][p][HAND] != len(have)
                or not all(have) or len(have) != self.e("DuelGetCardNum",p,HAND) or len(have) != len(set(have))
                or any(self.uid(p,HAND,k) != u for k,u in enumerate(have))
                or len(stays) != len(set(stays)) or not all(stays)):
            return False
        old, j = want[i], want.index(opened)
        x,y = book.of[stays[i]],book.of[stays[j]]
        if (not x or not y or x == y or book.of[book.about[row-2]] != y
                or self.card(old) != mid or old in self.shown or book.name[stays[i]] != mid
                or any(u in self.held or self.stay.get(u,-1) >= self.cursor or u & 1 != p
                       or self.owner(w) != u or self.way(u) != w
                       or book.mixed[t] != m or (row,u) in self.excluded or book.must(w)
                       or any(book.never.get(v) or v != stays[i] and book.name[v] for v in book.ways[w])
                       for u,w,t in ((old,x,stays[i]),(opened,y,stays[j])))):
            return False
        if not self.hand_swap(m,stays,want,i,j):
            return False
        self.name(old,MONSTER)
        self.name(opened,mid)
        self.stats["revealed draw bound by open hand instance"] += 1
        return True

    def cleanup_window(self, q, at, chain=None):
        """A completed cleanup belongs to this timing prompt, or to its
        immediately preceding yes/no dialog on the same public board."""
        facts = q["facts"]
        if facts.get("log_at") == self.cursor and facts.get("log") == []:
            if self.next < 2 or not self.stack:
                return False
            previous = self.asked[self.next-2]
            point = self.stack[-1]
            if (previous["end"] != self.cursor or previous["ask"][:3] != ["RunDialog",4,1]
                    or len(previous["said"]) != 1 or point.why != "mine" or point.next != self.next-1
                    or point.cursor != self.cursor or point.waiting != (*previous["ask"],self.me)
                    or not 1 <= point.n <= len(point.ways) or point.ways[point.n-1] != [("DuelDlgSetResult",1)]):
                return False
            dialog = previous["said"][0]
            facts = dialog["facts"]
            if (facts.get("ask") != previous["ask"] or dialog["frame"]["board"] != q["frame"]["board"]
                    or (facts.get("chain") or []) != (chain or []) or facts.get("activating") or facts.get("locked")
                    or chain and (facts.get("resolving") or previous["ask"] != ["RunDialog",4,1,3])):
                return False
        start = facts.get("log_at")
        return type(start) is int and 0 <= start <= at and facts.get("log") == self.want[start:self.cursor]

    def first_hand_response(self, q, at):
        """The other player's face-up effect can start the chain before
        our newly added copy gets its first response window. Neither
        a cost nor a target nor any later link can cross the shuffle.
        """
        facts,board = q["facts"],q["frame"]["board"]
        chain = facts.get("chain")
        if (at < 0 or self.cursor != at+3 or self.want[at] != ["HandShuffle",self.me,0,0,0]
                or self.waiting != ("WaitInput",5,0,2,self.me) or self.e.waiting != self.waiting
                or len(self.public.chain)!=1 or not chain or len(chain)!=1
                or facts.get("resolving") or self.public.resolving or facts.get("locked") != [] or self.public.locked):
            return False
        visible,live = chain[0],self.public.chain[0]
        z,mid,effect,uid = (live.get(k) for k in ("zone","card","effect","uid"))
        p = 1-self.me
        if (not mid or not effect or not uid or type(z) is not int or not 0 <= z < HAND
                or self.uids[at+1:at+3] != [uid,uid] or self.uid(p,z,0)!=uid or self.card(uid)!=mid
                or not self.e("DuelGetCardFace",p,z,0)&255 or board["counts"][p][z]!=self.e("DuelGetCardNum",p,z)
                or board["counts"][self.me][HAND]!=self.e("DuelGetCardNum",self.me,HAND)
                or self.want[at+1:at+3] != [["CardHappen",p|z<<1|1<<14,mid,effect<<16,mid],
                                           ["ChainSet",257*p,z,1,mid]]
                or visible.get("now") != [p,z,0]
                or [(c["index"],c["card_id"],c["face_up"]) for c in board["cards"]
                    if (c["player"],c["locate"])==(p,z)] != [(0,mid,True)]):
            return False
        expected = dict(player=p,zone=z,card=mid,number=1,effect=effect,targets=[],state=0)
        return (all(live.get(k)==v==visible.get(k) for k,v in expected.items())
                and self.cleanup_window(q,at,chain))

    def own_hand_commands(self, q):
        """A newly added copy can trigger while the older copy cannot.
        A timing menu right after a shuffle tells us which slot it is in.
        Exchange only when the full missing and surplus commands correspond."""
        frame = q["frame"]
        if frame.get("window") != "WaitInput" or frame["subtype"] not in (4, 5) or not self.cursor:
            return
        # Resolved spells and traps can go to the grave between the
        # shuffle and the first response window. Only skip their public
        # cleanup moves. A new link requires its own proof below.
        at = self.cursor-1
        while at > 0 and self.want[at][:2] == ["CardMove",12<<16]:
            _,_,src,dst,mid = self.want[at]
            p,z,i = place(src)
            if (not mid or i or not 7 <= z < HAND or src >> 14 != 1 or dst >> 14 != 1
                    or place(dst)[:2] != (p,GRAVE)):
                return
            at -= 1
        facts, board = q["facts"], frame["board"]
        if (board["my_player"] != self.me or facts["ask"][:2] != ["WaitInput", frame["subtype"]]
                or self.waiting != (*facts["ask"], self.me)
                or self.public.activating or facts.get("activating")):
            return
        if self.public.chain or facts["chain"]:
            at = self.cursor-3
            if not self.first_hand_response(q,at):
                return
        elif (self.want[at] != ["HandShuffle",self.me,0,0,0]
                or at != self.cursor-1 and not self.cleanup_window(q,at)):
            return
        m = next((k for k in range(len(self.book.shuffles)-1, -1, -1)
                  if self.book.shuffles[k][0] == at), None)
        if m is None:
            return
        stays = self.book.shuffles[m][1]
        hand = self.pile(self.me, HAND)
        names = [self.card(u) for u in hand]
        if len(hand) != len(stays) or len(set(names)) == len(hand):
            return
        seen = sorted((c["index"], c["card_id"], c["face_up"]) for c in board["cards"]
                      if c["player"] == self.me and c["locate"] == HAND)
        if ([item[:2] for item in seen] != list(enumerate(names))
                or any(bool(self.e("DuelGetCardFace", self.me, HAND, i) & 255) != up for i, _, up in seen)):
            return
        masks = [0] * len(hand)
        for row in frame["choices"]:
            if row["api"] != "command" or row["args"][:2] != [self.me, HAND]:
                continue
            _, _, slot, action = row["args"]
            if not 0 <= slot < len(hand) or row["card_id"] != self.card(hand[slot]) or not 0 <= action <= 10:
                return
            masks[slot] |= 1 << action
        offered = [self.e("DuelComGetCommandMask", self.me, HAND, i) & ((1 << 11) - 1) & ~2 for i in range(len(hand))]
        changed = [i for i, (a, b) in enumerate(zip(offered, masks)) if a != b]
        if len(changed) != 2:
            return
        i, j = changed
        if (offered[i] != masks[j] or offered[j] != masks[i] or not names[i] or names[i] != names[j]
                or names.count(names[i]) != 2 or seen[i][2] or seen[j][2]
                or not hand[i] or not hand[j] or hand[i] == hand[j]
                or any(self.owner(self.book.of[stays[k]]) != hand[k] for k in changed)):
            return
        if self.hand_swap(m, stays, hand, i, j):
            self.exchange(self.me, HAND, i, j)
            self.stats["hand copies identified by timing commands"] += 1

    def hand_faces(self, m, p, have, want):
        """An activated copy remains exposed while another copy can
        enter the shuffled hand face-down. The public source flags of
        an exit during that chain distinguish them even without a prompt."""
        row, stays = self.book.shuffles[m]
        sources = {link["uid"] for link in self.public.chain if link["player"] == p and link["zone"] == HAND}
        if not sources.intersection(have) or len(have) != len(stays) or sorted(have) != sorted(want):
            return
        up = {u: bool(self.e("DuelGetCardFace", p, HAND, i) & 255) for i, u in enumerate(have)}
        slots = {s: i for i, s in enumerate(stays)}
        for n in range(row + 1, len(self.want)):
            view, a, b, c, card = self.want[n]
            if (view in ("TurnChange", "PhaseChange") or view == "ChainEnd" and c == 1
                    or view == "HandShuffle" and a & 1 == p
                    or view in ("CardHappen", "CardFlipTurn") and place(a)[:2] == (p, HAND)):
                break
            if view != "CardMove" or place(b)[:2] != (p, HAND):
                continue
            i = slots.pop(self.book.about[n], None)
            face = bool(b >> 14 & 1)
            if i is None or not card or self.card(want[i]) != card or up[want[i]] == face:
                continue
            matches = [j for j in slots.values() if self.card(want[j]) == card and up[want[j]] == face]
            if not face and want[i] in sources and a == 3<<16 and p == self.him:
                # A guessed name on an anonymous object does not make it
                # an already known copy. Only the pre-shuffle history
                # can identify a namesake without a new disclosure.
                if self.next >= len(self.asked) or n >= self.asked[self.next]["end"]:
                    return
                proven = []
                for j in matches:
                    way = self.book.of[stays[j]]
                    before = self.book.ways[way][:self.book.cut(way,m)]
                    if any(self.book.name[t] == card for t in before):
                        proven.append(j)
                if not proven:
                    self.closed_hand_summon(m,have,want,i,n)
                    return
                matches = proven
                if len(matches) != 1:
                    return
                u = want[matches[0]]
                if ((n,u) in self.excluded or any(link["uid"] == u or
                        any(t["uid"] == u for t in link["targets"]) for link in self.public.chain)):
                    return
            if len(matches) != 1 or not sources.intersection((want[i],want[matches[0]])):
                continue
            j, = matches
            if self.hand_swap(m, stays, want, i, j):
                self.stats["hand copies identified by exit face"] += 1

    def closed_hand_summon(self, m, have, want, i, at):
        """A hand effect is still open. A face-down copy summoned from
        the shuffled hand must be a different instance. Only that exit
        acquires a name. Keep every other known card and target fixed."""
        p = self.him
        start,stays = self.book.shuffles[m]
        if (self.cursor != start+1 or self.next >= len(self.asked)
                or len(want) != len(stays) or sorted(have) != sorted(want)
                or len(set(have)) != len(have) or any(not u or u&1 != p for u in have)
                or self.want[start] != ["HandShuffle",p,0,0,0]):
            return False
        q = self.asked[self.next]
        if (not start+2 < at or not at+4 <= q["end"] <= len(self.want) or not q.get("said")
                or self.next and self.asked[self.next-1]["end"] > start):
            return False
        packet = q["said"][0]
        facts,board = packet["facts"],packet["frame"]["board"]
        base = facts.get("log_at")
        if (type(base) is not int or not 0 <= base <= start or facts.get("log") != self.want[base:q["end"]]
                or board["my_player"] != self.me or facts.get("hand")):
            return False
        caller = want[i]
        active = [x for x in self.public.chain if x["uid"] == caller]
        if len(active) != 1:
            return False
        link, = active
        mid,num = link["card"],link["number"]
        if (link["player"] != p or link["zone"] != HAND or link["state"] != 0
                or not mid or not num or self.card(caller) != mid or self.real(caller) != mid
                or self.public.resolving or self.public.activating
                or any(x["number"] != k or x["state"] != (2 if k > num else 0)
                       for k,x in enumerate(self.public.chain,1))
                or not self.e("DuelGetCardFace",p,HAND,have.index(caller)) & 255):
            return False
        # The first hand departure must resolve this link. Cleanup of
        # another hand or a move involving neither hand cannot reorder it.
        rows = self.want[start+1:at]
        runs = [k for k,r in enumerate(rows) if r == ["ChainRun",257*p,HAND,num,mid]]
        if len(runs) != 1:
            return False
        run, = runs
        if (any(r != ["HandShuffle",1-p,0,0,0] for r in rows[:run])
                or rows[run+1:run+2] != [["ChainStep",257*p,HAND,0,mid]]
                or any(r[0] != "CardMove" or (p,HAND) in (place(r[2])[:2],place(r[3])[:2])
                       for r in rows[run+2:])):
            return False
        move,summon,success,finish = self.want[at:at+4]
        dst = move[3]
        side,zone,index = place(dst)
        if (move != ["CardMove",3<<16,p|HAND<<1|i<<6,dst,mid]
                or side != p or zone >= 7 or index or dst>>14 not in (1,3)
                or summon != ["RunSpSummon",dst,0,0,mid] or success != ["CutinSuccess",p,0,0x84,mid]
                or finish != ["ChainEnd",257*p,HAND,num,mid]
                or self.book.about[at] != stays[i] or self.book.name[stays[i]] != mid):
            return False
        if (board["counts"][p][HAND] != len(have)-1 or board["counts"][p][zone] < 1
                or not self.same_monster(self.want[at+4:q["end"]],(p,zone))
                or any(c["player"] == p and c["locate"] == HAND and c["card_id"] for c in board["cards"])
                or [c["card_id"] for c in board["cards"] if c["player"] == p and c["locate"] == zone
                    and not c["index"] and c["face_up"]] != [mid]):
            return False
        ways = [self.book.of[t] for t in stays]
        if len(set(ways)) != len(ways) or [self.owner(w) for w in ways] != want:
            return False
        linked = {x["uid"] for x in self.public.chain}
        linked.update(t["uid"] for x in self.public.chain for t in x["targets"])
        anonymous = {j for j,u in enumerate(want) if u not in linked and self.loose(u)
                     and not self.book.label(ways[j]) and not self.book.must(ways[j])
                     and (at,u) not in self.excluded and not self.e("DuelGetCardFace",p,HAND,have.index(u)) & 255
                     and not self.e("DuelGetHandCardOpen",p,have.index(u)) & 255}
        fixed = {stay for j,stay in enumerate(stays) if j != i and j not in anonymous}
        if not anonymous or not self.book.retain_targets(m,{stays[i]:{ways[i]}},fixed=fixed):
            return False
        want[:] = [self.owner(self.book.of[t]) for t in stays]
        self.name(want[i],mid)
        self.stats["anonymous summon separated from open hand effect"] += 1
        return True

    def shuffled_targets(self, m, player, zones, stays, want):
        """A chain target remains in the public frame exactly when the
        original card is still in that slot. Use only links that survived
        the shuffle and slots untouched until the current observation."""
        if not self.public.chain or self.next >= len(self.asked):
            return want
        q = self.asked[self.next]
        row = self.book.shuffles[m][0]
        changed = set()
        for view, a, b, c, _ in self.want[row + 1:q["end"]]:
            if view == "ChainEnd" and c == 1 or view == "MonstShuffle" and a & 1 == player:
                return want
            if view in ("CardMove", "CardSwap"):
                changed.update(place(x)[1] for x in (b, c) if place(x)[0] == player and not place(x)[2])
        def key(link):
            return link["number"], link["card"], link["player"], link["zone"]

        visible = {key(link): {tuple(s) for s in link["targets"]} for link in q["said"][0]["facts"]["chain"]}
        blocked = collections.defaultdict(set)
        for link in self.public.chain:
            if key(link) not in visible:
                continue
            for target in link["targets"]:
                slot, uid = target["slot"], target["uid"]
                p, z, i = slot
                if p != player or i or z in changed or z not in zones or uid not in want:
                    continue
                stays_here = tuple(slot) in visible[key(link)]
                s = stays[zones.index(z)]
                blocked[s].update(self.book.of[t] for t, u in zip(stays, want) if (u == uid) != stays_here)
        if blocked and self.book.retain_targets(m, blocked):
            self.stats["monster shuffle bound by public targets"] += 1
            return [self.owner(self.book.of[s]) for s in stays]
        return want

    def hidden_chain_source(self, m, p, have, want):
        """A public source returned to hand remains there when its link
        has no visible position. A namesake revealed as material cannot
        be that source. Bind only the already disclosed hand exit."""
        if p != self.him or self.next >= len(self.asked) or not self.public.chain:
            return
        q = self.asked[self.next]
        start, stays = self.book.shuffles[m]
        if (not 0 <= start < q["end"] <= len(self.want)
                or self.want[start][:2] != ["HandShuffle", p] or not q.get("said")
                or len(stays) != len(want) or len(set(have)) != len(have) or sorted(have) != sorted(want)):
            return
        packet = q["said"][0]
        reported = packet["facts"].get("chain", ())
        if (len(reported) != len(self.public.chain) or not reported
                or [x.get("number") for x in reported] != list(range(1, len(reported)+1))
                or any(any(x[key] != y.get(key) for key in ("number", "player", "zone", "effect", "card"))
                       for x, y in zip(self.public.chain, reported))):
            return
        hidden = {x["uid"]: x["card"] for x, y in zip(self.public.chain, reported)
                  if x["player"] == p and x["zone"] < 7 and x["uid"] in have and x["card"]
                  and y.get("state") == 2 and "now" in y and y["now"] is None}
        if not hidden:
            return
        slots = {stay: i for i, stay in enumerate(stays)}
        exits, grave, exit_at = {}, {}, {}
        for n in range(start+1, q["end"]):
            view, a, b, c, card = self.want[n]
            if (view in ("PhaseChange", "TurnChange") or view == "HandShuffle" and a == p
                    or view == "ChainEnd" and c == 1 or view == "ChainSet"
                    or view == "CardHappen" and place(a)[:2] == (p, GRAVE)
                    or view == "CardLockon" and not c and (a & 1, b & 255) == (p, GRAVE)
                    or view == "CardMove" and place(b)[:2] == (p, GRAVE)):
                return
            if view != "CardMove" or place(b)[:2] != (p, HAND):
                continue
            stay = self.book.about[n]
            if (stay not in slots or stay in exits or not card or b >> 14 & 1
                    or place(c)[:2] != (p, GRAVE) or not c >> 14 & 1
                    or self.book.name[stay] != card or place(c)[2] in grave):
                return
            exits[stay] = card
            exit_at[stay] = n
            grave[place(c)[2]] = card
        # Only a single contradicted source. Other public materials and
        # known links must keep their places. Unknown copies are anonymous
        # until a public exit supplies their identity.
        collisions = [slots[t] for t, code in exits.items() if hidden.get(want[slots[t]]) == code]
        if len(collisions) != 1:
            return
        i = collisions[0]
        uid = want[i]
        name = hidden[uid]
        arrivals = [x for x in packet["frame"]["board"]["cards"]
                    if x["player"] == p and x["locate"] == GRAVE and x["index"] in grave]
        if (self.card(uid) != name or sum(v == name for v in exits.values()) != 1
                or len(arrivals) != len(grave) or not all(x["face_up"] for x in arrivals)
                or {x["index"]: x["card_id"] for x in arrivals} != grave):
            return
        ways = [self.book.of[stay] for stay in stays]
        if len(set(ways)) != len(ways) or [self.owner(w) for w in ways] != want:
            return
        # Trace this exact source back to its last move in the same chain.
        # A missing position alone does not identify its destination.
        source = next(x for x in self.public.chain if x["uid"] == uid)
        if (packet["facts"].get("hand") or self.e("DuelGetHandCardOpen", p, have.index(uid)) & 255
                or any(x["player"] == p and x["locate"] == HAND and x["card_id"]
                       for x in packet["frame"]["board"]["cards"])):
            return
        for n in range(start - 1, -1, -1):
            view, a, b, c, card = self.want[n]
            if (view in ("PhaseChange", "TurnChange", "ChainSet", "CardSwap")
                    or view == "ChainEnd" and c == 1 or view == "HandShuffle" and a == p):
                return
            if view == "CardMove" and self.uids[n] == uid:
                if (place(b) != (p, source["zone"], 0) or not b >> 14 & 1
                        or place(c)[:2] != (p, HAND) or c >> 14 & 1 or card != name
                        or self.book.of[self.book.about[n]] != ways[i]):
                    return
                break
        else:
            return
        attached = {x["uid"] for x in self.public.chain}
        attached.update(t["uid"] for x in self.public.chain for t in x["targets"])
        at = exit_at[stays[i]]
        available = [j for j, u in enumerate(want) if u not in attached and stays[j] not in exits
                     and (at, u) not in self.excluded
                     and self.loose(u) and not self.book.label(ways[j]) and not self.book.must(ways[j])
                     and not self.e("DuelGetHandCardOpen", p, have.index(u)) & 255]
        if not available:
            return
        # Keep the remaining positions fixed. Settle the excluded edge
        # through the ledger's deterministic one-to-one assignment.
        fixed = {stays[j] for j in range(len(stays)) if j != i and j not in available}
        if self.book.retain_targets(m, {stays[i]: {ways[i]}}, fixed=fixed):
            want[:] = [self.owner(self.book.of[stay]) for stay in stays]
            self.name(want[i], name)
            self.stats["material distinguished from a hidden chain source"] += 1

    def arrange(self, m):
        """A hand in the order it had in the real duel after it was shuffled."""
        row, stays = self.book.shuffles[m]
        p = self.want[row][1] & 1
        if self.want[row][0] == "MonstShuffle":
            zones = [z for z in range(HAND) if self.want[row][2] >> z & 1 and self.uid(p, z, 0)]
            have, want = [self.uid(p, z, 0) for z in zones], [self.owner(self.book.of[s]) for s in stays]
            if sorted(have) == sorted(want):
                want = self.shuffled_targets(m, p, zones, stays, want)
            if have != want and sorted(have) == sorted(want):
                lay = {u: C.string_at(self.at + self.zone(p, z), 28) for u, z in zip(have, zones)}
                [C.memmove(self.at + self.zone(p, z), lay[u], 28) for u, z in zip(want, zones)]
                self.stats["monsters laid as they were shuffled"] += 1
            elif have != want:
                self.stats["other monsters were shuffled"] += 1
            return
        have, want = self.pile(p, HAND), [self.owner(self.book.of[s]) for s in stays]
        for i, s in enumerate(stays):  # another copy of the card may lie there
            if want[i] not in have or want[i] in want[:i]:
                want[i] = next((u for u in have if u not in want and self.card(u) == self.book.label(self.book.of[s])), 0)
        spare = [u for u in have if u not in want]
        want = [u or spare.pop() for u in want] if want.count(0) == len(spare) else want
        if p == self.him:
            self.hand_disclosures(m, p, have, want)
        if self.public.chain:
            # We know our own names, but only the exit face distinguishes
            # the activated copy from a namesake after a shuffle.
            self.hand_faces(m, p, have, want)
            if p == self.him:
                self.hidden_chain_source(m, p, have, want)
        if self.say and have != want:
            self.say(
                "       arrange",
                p,
                "have",
                [(u, self.card(u), "known" if self.real(u) else "") for u in have],
                "want",
                [(u, self.card(u) if u else 0) for u in want],
                "stays",
                [(self.book.of[s], self.book.label(self.book.of[s]), self.owner(self.book.of[s])) for s in stays],
            )
        if sorted(have) != sorted(want):
            self.stats["another hand was shuffled"] += 1
            return
        for i, uid in enumerate(want):
            if have[i] != uid:
                j = have.index(uid)
                self.exchange(p, HAND, i, j)
                have[i], have[j] = have[j], have[i]

    def rig(self, p, point=None):
        """Nobody knows in which order a deck lies: what the rows to come take off it, or show of it, lies on top in that order, as far as it is
        not shuffled before that. A card that comes off unseen is one of which nothing is known, if there is one."""
        deck, at, lies, gone, book, chosen = (
            self.pile(p, DECK),
            0,
            {},
            set(),
            self.book,
            None,
        )  # lies: by place the cards that are shown, gone: the places of those that left since, chosen: the place shown once more

        # An index in a deck reveal identifies the instance across reveals
        # until the pile changes. It isn't the physical depth in this batch.
        exposed = self.public.shown[DECK][p]
        by_index = {index: uid for uid, index in exposed.items()}
        offsets = {}
        # An anonymous draw must keep a known prefix intact until
        # each observed instance leaves the deck or the deck shuffles.
        pinned = self.reserved_order() if p == self.him else ()

        def put(k, card, kind=None, original=False, display=None):
            if k >= len(deck) or deck[k] in pinned:
                return

            def available(uid):
                return uid not in pinned and (display is None or (
                    uid == by_index[display] if display in by_index else uid not in exposed))

            def good(uid):
                if original:
                    return self.first(self.card(uid)) == self.first(card)
                return available(uid) and (self.card(uid) == card if card else self.loose(uid))

            if good(deck[k]) and (not card or self.stay.get(deck[k], -1) < self.cursor):
                return
            js = [j for j in range(k + 1, len(deck)) if good(deck[j])]
            j = next((j for j in js if self.stay.get(deck[j], -1) < self.cursor), None if good(deck[k]) else next(iter(js), None))
            if j is None and good(deck[k]):
                return
            if j is None and p == self.me and card and not original:
                # YDK has no MD artwork field. A public draw resolves the
                # illustration of an otherwise identical remaining copy.
                j = next((i for i in range(k, len(deck)) if available(deck[i]) and self.first(self.card(deck[i])) == self.first(card)), None)
                if j is not None:
                    self.name(deck[j], card)
                    self.stats["own artwork identified"] += 1
            if j is None and p == self.him:
                j = next(
                    (
                        j
                        for j in range(k, len(deck))
                        if (
                            available(deck[j]) and self.loose(deck[j])
                            if card
                            else deck[j] not in pinned and deck[j] not in self.held
                            and self.stay.get(deck[j], -1) < self.cursor
                            and (not kind or self.fits(self.card(deck[j]), kind))
                        )
                    ),
                    None,
                )
            if j not in (None, k):
                self.exchange(p, DECK, k, j, point)
                deck[k], deck[j] = deck[j], deck[k]

        # A mandatory ordering of the player's own top cards shows all of
        # them, even if the public log never contains a reveal. Put them
        # in the shadow deck before the engine builds the list. The frame
        # does not carry the order that the player will choose.
        top = {}
        if p == self.me:
            # While our own sort is waiting to be submitted, the next
            # reveal already describes the deck *after* that sort.
            if (self.next and getattr(self,"waiting",None) and self.waiting[:2]==("RunList",self.me)
                    and self.e.waiting==self.waiting and (pending:=self.asked[self.next-1])["end"]==self.cursor
                    and pending["ask"]==list(self.waiting[:4]) and self.ordered_deck(pending,p,remainder=True)):
                return
            for request in self.asked[self.next:]:
                if request["ask"][0] != "RunList":
                    continue
                kind = request["ask"][2]
                data = request["said"][0]
                # Other ordering dialogs (top or bottom) share the
                # "return these cards in order" instruction. Never
                # treat an unrestricted deck search as this reveal.
                frame = data["frame"]
                group, rows = frame.get("selection"), frame["choices"]
                # Fixed-size selections start at kind 7 for a single
                # card. The same ordering instruction can return a
                # smaller group after removing a revealed card.
                if not order_menu(kind,data["facts"].get("said")) or not order_size(kind,len(rows),remainder=True):
                    continue
                if (request["ask"][1] != self.me or not group or group.get("picked") != []
                        or group.get("multi") is not True
                        or any(type(group.get(key)) is not int or group[key] != len(rows) for key in ("count","min","max"))
                        or any(r.get("args") != [n] or r.get("api") != "pick" or r.get("own_deck_candidate") is not True
                               or type(r.get("card_id")) is not int or not 0 < r["card_id"] <= 65535
                               for n, r in enumerate(rows))):
                    continue
                # A public excavation can precede the order of the
                # cards left over. That order must not overwrite the
                # excavated card that has already left the deck.
                end = request["end"]
                part = itertools.takewhile(lambda r: r[0] not in ("ChainRun", "ChainEnd", "DeckShuffle", "TurnChange"),
                                            reversed(self.want[:end]))
                if not any(r[0] == "CardLockon" and r[3] == 2 and r[1] & 1 == p and r[2] & 255 == DECK for r in part):
                    top.setdefault(end, [r["card_id"] for r in rows])
        stop = len(self.want)+1
        if p==self.him:
            # A later search or draw cannot place a card above a group
            # this seat has already inspected. The actual permutation
            # takes effect only after replaying the ordered menu.
            requests,idx = getattr(self,"asked",()),getattr(self,"next",0)
            # The comparison has consumed the current request before a
            # saved "mine" checkpoint submits its reply. That open menu
            # is still the first boundary, even without a direction dialog.
            if (0<idx<=len(requests) and getattr(self,"waiting",None)
                    and self.waiting[:2]==("RunList",self.me) and self.e.waiting==self.waiting
                    and requests[idx-1].get("end")==self.cursor
                    and requests[idx-1].get("ask")==list(self.waiting[:4])):
                idx -= 1
            for request in requests[idx:]:
                if (self.cursor<=request["end"]<stop and self.ordered_deck(request,p)):
                    stop = request["end"]
                    break
        for n in range(self.cursor,stop):
            if n in top:
                if gone or lies or len(deck)-at < len(top[n]):
                    break
                available = collections.Counter(self.first(self.card(uid)) for uid in deck[at:])
                if collections.Counter(map(self.first, top[n])) - available:
                    break
                for k, card in enumerate(top[n], at):
                    put(k, card, original=True)
                break
            if n == len(self.want):
                break
            view, a, b, c, cid = self.want[n]
            if view == "DeckShuffle" and a & 1 == p or view == "CardMove" and place(c)[:2] == (p, DECK):
                break
            while at in gone:
                at += 1
            if view == "CardLockon" and c == 2 and a & 1 == p and b & 255 == DECK:
                display = b >> 8
                k = offsets.setdefault(display, at + len(offsets))
                chosen = k if lies.get(k) == cid else None
                if not gone:
                    put(k, cid, display=display)
                    lies[k] = cid
                continue
            if view != "CardMove" or place(b)[:2] != (p, DECK):
                continue
            w = book.of[book.about[n]] if p == self.him and book.about[n] else 0
            card = cid or w and book.label(w)
            k = (
                next((k for k in sorted(lies) if k not in gone and lies[k] == card), None)
                if card
                else chosen if chosen is not None and chosen not in gone else at if at in lies else None
            )
            if k is not None:
                gone.add(k)
                continue
            if at in lies:
                break  # those that were shown did not stay on top: nobody can say from here where this one lies
            if card or w:
                put(at, card, w and book.must(w))
            at += 1

    def rigs(self, p):
        """Both decks at a state gone back to, by all the rows known by now."""
        if p.rigged != (now := (len(self.want), self.known)):
            p.rigged = now
            for x in (0, 1):
                self.rig(x, p)

    def owner(self, w):
        """The unique id of the card on a way of the ledger: 0 for one that has not come yet."""
        row = self.book.first[w]
        return self.here.get(w) or (self.uids[row] if row is not None and row < self.cursor else 0)

    def lay(self, q, lies):
        """The piles both players look into in the order the seat sees them; which card is on which way of the ledger."""
        if (self.public.activating and not self.public.activating["effect"] and
                "activating" in q["facts"] and q["facts"]["activating"] is None and
                not self.public.resolving and not self.public.chain):
            # An opponent's invisible response window clears the transient
            # activation of a card placed by a resolved effect. The owner
            # can receive two dialogs at the very same log offset.
            self.public.activating = None
            self.stats["closed activation windows"] += 1
        if q["frame"].get("window") == "RunList":
            self.seat.material_disclosure(q["frame"])
        piles, open_ = collections.defaultdict(dict), collections.defaultdict(dict)
        for c in q["frame"]["board"]["cards"]:
            if c["locate"] in (OUT, HAND, EXTRA):
                open_[c["player"], c["locate"]][c["index"]] = int(c["face_up"])
            if c["locate"] in (GRAVE, OUT) or c["locate"] in (HAND, EXTRA) and c["player"] == self.me or c["locate"] == EXTRA and c["card_id"]:
                piles[c["player"], c["locate"]][c["index"]] = c["card_id"]
        for p, i, card in q["facts"]["extra"]:
            piles[p, EXTRA][i] = card
        for key in open_:
            piles[key]
        for (p, z), cards in piles.items():
            have = [self.card(u) for u in self.pile(p, z)]
            want = [cards.get(i, 0) for i in range(len(have))]
            if z == OUT and len(open_[p, z]) == len(have):  # a card lies there face-up or face-down: a name counts with that, and so does having none
                have, want = [(n if (up := self.up(p, i)) or p == self.me else 0, up) for i, n in enumerate(have)], [
                    (n, open_[p, z][i]) for i, n in enumerate(want)
                ]
            elif z in (HAND, EXTRA) and p == self.me and len(open_[p, z]) == len(have):
                # An activated copy remains face-up through a shuffle. A
                # second, still hidden copy can be selected independently.
                have = [(n, int(bool(self.e("DuelGetCardFace", p, z, i) & 255))) for i, n in enumerate(have)]
                want = [(n, open_[p, z][i]) for i, n in enumerate(want)]
            if have == want or len(cards) > len(have):
                continue
            for i, card in enumerate(want):
                if not card or have[i] == card:
                    continue
                j = next((j for j in range(len(have)) if have[j] == card and (j > i or want[j] != card)), None)
                if j is None:
                    self.stats["not in the pile"] += 1
                    continue
                self.exchange(p, z, i, j)
                have[i], have[j] = have[j], have[i]
                self.stats["places in piles put right"] += 1
        # Two otherwise identical copies in a shuffled hand can still be
        # distinguished by the public location of an open link.
        for link, shown in zip(self.public.chain, q["facts"]["chain"]):
            now = shown.get("now")
            if not now or now[:2] != [self.me, HAND] or (link["number"], link["card"]) != (shown["number"], shown["card"]):
                continue
            i, uid = now[2], link["uid"]
            hand = self.pile(self.me, HAND)
            if i < len(hand) and uid in hand and uid != hand[i] and self.card(uid) == self.card(hand[i]):
                j = hand.index(uid)
                if not (self.e("DuelGetCardFace", self.me, HAND, i) ^ self.e("DuelGetCardFace", self.me, HAND, j)) & 255:
                    self.exchange(self.me, HAND, i, j)
                    self.stats["hand copies identified by an open link"] += 1
        # The display hides a target while its UID is absent from the
        # recorded slot. Keep that binding through the chain, since
        # the same object can return before a lower link has resolved.
        for link, shown in zip(self.public.chain, q["facts"]["chain"]):
            if link["state"] == shown["state"] == 2 and link["number"] == shown["number"] and link["card"] == shown["card"]:
                spots = {tuple(t) for t in shown["targets"]}
                kept = [t for t in link["targets"] if tuple(t["slot"]) in spots or self.uid(*t["slot"]) != t["uid"]]
                if len(kept) != len(link["targets"]):
                    link["targets"] = kept
                    self.stats["resolved targets no longer visible"] += 1
        self.own_hand_commands(q)
        self.here = {
            self.book.of[s]: u
            for p, z, i, s in lies
            if (u := self.uid(p, z, i))
            and self.card(u) in (0, self.book.label(self.book.of[s]) or self.card(u))
            and (z != OUT or self.up(p, i) == self.book.face.get(s, self.up(p, i)))
        }

    def up(self, p, i):
        return int(self.e("DuelGetCardFace", p, OUT, i) & 255 > 0)  # whether a banished card lies face-up

    def check(self, row, raw, entry=None):
        if self.cursor >= (self.asked[self.next]["end"] if self.next < len(self.asked) else len(self.want)):
            raise Off(None, row, raw)  # I am asked before that
        want = self.want[self.cursor]
        if (row == want and (history := getattr(self, "arrivals", None))
                and (proof := history.by_row.get(self.cursor))):
            if not self.seat.pile_refs or self.seat.pile_refs[-1] != [self.cursor, proof[0]]:
                raise Lost(f"different public pile arrival at {self.cursor}")
        if (row == want and (history := getattr(self, "arrivals", None))
                and (mark := getattr(history,"raised",{}).get(self.cursor))):
            if not self.seat.grave_marks or self.seat.grave_marks[-1] != [self.cursor, mark[0]]:
                raise Lost(f"different public grave promotion at {self.cursor}")
        if (row == want and (history := getattr(self, "arrivals", None))
                and (back := getattr(history, "back_by_row", {}).get(self.cursor))):
            if not self.seat.back_refs or self.seat.back_refs[-1] != [self.cursor, back[0]]:
                raise Lost(f"different banished back at {self.cursor}")
        if (row[0] == "CardHappen" and row == want and self.cursor in self.battle_steps
                and d.battle_step(self.e) != self.battle_steps[self.cursor]):
            raise Lost(f"activation outside the public battle timing at {self.cursor}")
        if (
            want != row
            and not (
                row[:4] == want[:4]
                and (
                    row[0] == "CutinSuccess"
                    and (self.hidden(*place(row[1])) or self.room and 0 in (row[4], want[4]))
                    or row[0] == "CardEquip"
                    and 0 in (row[4], want[4])
                    or row[0] == "RunDialog" and row[2:4] == [5,0]
                    and row[1] in (0,1) and same_declared_name(row[4],want[4])
                )
                or row[0] == "ManaSet"
                and row[:3] == want[:3]
                and not want[3]
            )
            and not (self.room and row[:3] == want[:3] and row[0] == "RunDialog" and row[2] == 4 and want[3] < SYSTEM <= row[3])
        ):
            raise Off(want, row, raw)  # a room says "Monster Cards" where this engine still says the effect's line
        n = self.cursor
        uid = self.about(raw) or (self.uid(raw[1] & 1, raw[2] & 255, raw[2] >> 8) if raw[0] == row[0] == "CardLockon" else 0)
        if entry and n == entry[0]:
            # Anonymous hand movements have identical public bytes for
            # different copies. Require the actual selected instance.
            if raw[0] != "CardMove" or not uid or uid != entry[1]:
                raise Lost("selected card changed instance at row %d" % n)
            self.seat.known_hand_entries[n] = entry[1:]
            self.stats["hand entry bound by the disclosed menu"] += 1
        self.uids[n] = uid
        if (row[0] == "CardMove" and uid and not row[4] and place(row[2])[:2] == (self.him, OUT)
                and not row[2] >> 14 & 1 and self.book.leaving(n, self.way(uid))):
            self.stats["face-down exits identified"] += 1
        if row[0] == "DeckShuffle":
            self.turned.append(row[1] & 1)
            if row[1] & 1 == self.him:
                self.seat.deck_orders = {}
                self.seat.order_pins = set()
        elif (row[0] == "CardMove" and place(row[2])[:2] == (self.him,DECK)
              and uid in getattr(self.seat,"order_pins",())):
            if (row[1] == 9<<16 and row[2] == self.him | DECK<<1
                    and place(row[3])[:2] == (self.him,HAND)):
                # This proof belongs to the draw, even if the remaining
                # deck shuffles before the next hand disclosure.
                known = next(mid for _,prefix,_,_ in reversed(self.seat.deck_orders.values())
                             for u,mid in prefix if u == uid)
                self.seat.known_hand_entries[n] = uid,known
            self.seat.order_pins.remove(uid)
        if row[0] in ("HandShuffle", "MonstShuffle"):
            self.due = next(m for m in range(len(self.book.shuffles) - 1, -1, -1) if self.book.shuffles[m][0] == n)
        elif uid & 1 == self.him and self.book.about[n] and self.book.first[w := self.book.of[self.book.about[n]]] == n:
            self.enter(n, w, uid)
        self.cursor += 1

    def hidden(self, p, z, i):
        return p != self.me and z < HAND and not self.e("DuelGetCardFace", p, z, i) & 255

    def public_decline(self, a, b, c):
        """At resolution a private option may be absent in our copy.
        Declining it changes only the public notice. Require the exact
        same link to finish immediately, before any question of mine."""
        here = self.cursor
        stop = self.asked[self.next]["end"] if self.next < len(self.asked) else len(self.want)
        if (here + 2 > stop or a & 1 != self.him or self.public.resolving != c & 0xffff
                or self.want[here] != ["RunDialog", self.him, 4, d.DECLINED, 0]
                or self.want[here + 1] != ["ChainEnd", a, b, c & 0xffff, self.card(c >> 16)]):
            return
        raw = "RunDialog", 1, 1, self.him
        self.public.said = dict(text=1, mix=[[1, d.CHOSEN], [4, d.DECLINED]])
        self.public.notice = None
        self.seat.log.append(["RunDialog", self.him, 4, d.DECLINED, 0])
        self.trail.append(raw)
        self.check(self.seat.log[-1], raw)
        self.stats["private effects declined"] += 1

    def go(self, calls):
        """Apply an answer and follow the public events up to the next prompt."""
        if calls is None:
            return self.run(None)
        if calls == ASKED:
            self.sure = True
            return self.waiting
        key = self.cursor, self.waiting, tuple(map(tuple, calls))
        self.scripted_rolls = self.lots.get(key, {})
        # A legacy journal can omit the outcome of a coin toss. A
        # contradiction rules out the recorded local face of a single
        # binary toss. Modern journals carry the result at its own row.
        if not any(r[0] == "ChainStep" for r in self.want[max(0, self.cursor - 1):self.cursor + 12]):
            return self.run(calls)

        def verified(asked):
            if (self.rolls and not self.public_throw and asked and asked[:2] == ("WaitInput", 7)
                    and self.cursor + 1 < len(self.want) and self.want[self.cursor][0] == "CardFlipTurn"
                    and self.want[self.cursor + 1][0] == "ChainEnd" and self.public.resolving == self.want[self.cursor + 1][3]):
                # A public change of position right before this link
                # ends cannot require a new zone, on either side.
                raise Off(self.want[self.cursor], list(asked), None)
            if (self.rolls and asked and asked[-1] == self.me and self.next < len(self.asked)
                    and self.cursor < self.asked[self.next]["end"] and self.cursor < len(self.want)
                    and asked[0] == "WaitInput" and asked[1] >= 7 and not self.seat.placed):
                # A branch can ask for a zone instead of changing a
                # position. A missing mandatory prompt is itself evidence,
                # even when there is no conflicting log row yet.
                raise Off(self.want[self.cursor], list(asked), None)
            return asked

        start = self.keep()
        try:
            return verified(self.run(calls))
        except Off:
            rolls = self.rolls
            if len(rolls) != 1 or rolls[0][1] != 2 or self.public_throw or self.scripted_rolls:
                raise
            row, _, value = rolls[0]
            failed = self.keep()
            self.back(start)
            self.scripted_rolls = {row: [("RunCoin", 1 - value)]}
            try:
                found = verified(self.run(calls))
            except Off:
                self.back(failed)
                raise
            self.lots[key] = self.scripted_rolls
            self.stats["coins determined by public events"] += 1
            return found

    def act_(self):
        """The engine's next step. A state it was not made for may be more than it can bear: then this way is none."""
        try:
            return self.e.step()
        except OSError as error:
            self.stats["the engine failed"] += 1
            raise Lost("the engine failed: %r" % error)

    def begun(self, row):
        """The first row of the use of a card of his that is going on at a row, None if there is none: which of its effects, what is paid for it and
        what it is aimed at he says after that row, and then its link is there."""
        for n in range(row - 1, max(-1, row - 24), -1):
            view, a, _, c, cid = self.want[n]
            if view in ("ChainSet", "ChainRun", "ChainEnd", "PhaseChange", "TurnChange", "RunSummon", "RunSpSummon"):
                return None
            if view == "CardHappen" and a & 1 == self.him:
                while n and self.want[n - 1][0] in ("CardFlipTurn", "CardMove") and self.want[n - 1][4] == cid:
                    n -= 1
                return n
        return None

    def pending_flip(self, at):
        """A rewind may have marked the first permission. It never
        authorizes the giver itself, even between two announcements."""
        if not self.pushed or not 0 <= at < len(self.want) or self.next >= len(self.asked):
            return None
        lower = self.asked[self.next-1]["end"] if self.next else 0
        flipped = at > lower and self.want[at-1][0] == "CardFlipTurn"
        start = pos = at - int(flipped)
        end = min(len(self.want),self.asked[self.next]["end"])
        while start > lower and self.want[start-1][0] == "CardHappen" and not self.want[start-1][3]:
            start -= 1
        while pos < end and self.want[pos][0] == "CardHappen" and not self.want[pos][3]:
            pos += 1
        if start == pos or not any(i in self.pushed for i in range(start,pos)):
            return None
        if pos >= end:
            # Replaying an earlier prompt can leave the later flip in
            # want. A batch ending here has no public link in this interval.
            if pos-start > 1 and all(
                    place(a)[0] == self.him and place(a)[1] < HAND and not place(a)[2]
                    and not a >> 14 and mid and b == mid for _,a,b,_,mid in self.want[start:pos]):
                return 0
            return None
        if self.want[pos][0] != "CardFlipTurn" or self.want[pos][2:4] != [1,0]:
            return None
        # A missing link or conflicting slot cannot turn a permission
        # into a separate activation on the generic begun() path.
        grant = self.permitted_flip(start,flipped=flipped)
        if not grant:
            return 0
        uid = self.uid(*grant[0])
        return uid if self.card(uid) == grant[2] else 0

    def next_used(self, able):
        """The unique ids of the cards he uses next by the log although the engine says no: what an event sets off is told apart when it happens, rows
        before it is used, and there may be several. First the one that is used next, then those that are let. able: the card the engine lets him use
        needs none until it is used: the first of its effects would be taken for it."""
        out, now, first = [], self.cursor, 0
        if group:=targets.pending_sources(self):
            return 0,[uid for uid in group if uid!=able]
        if group:=registration.replay(self):
            return 0,[uid for uid in group if uid!=able]
        if (source := piles.just_banished(self)) is not None:
            # Only this link is observed. Even when revisiting a pushed
            # row, its published post-activation slot can still be occupied
            # by a different card in the pre-activation pile.
            return (source if now in self.pushed else 0), ([source] if source and source != able else [])
        if (source := self.pending_flip(now)) is not None:
            return source, [source] if source and source != able else []
        if (n := self.begun(now)) is not None and n in self.pushed:
            k = next(k for k in range(n, now) if self.want[k][0] == "CardHappen")
            out.append(self.uids[k])
            first = self.uids[k]
        # A replay may contain later permissions for the same UID.
        # They cannot authorize an earlier chain or cross a seat prompt.
        end = self.asked[self.next]["end"] if self.next < len(self.asked) else now
        for row in range(now, min(len(self.want),end)):
            if row > now and (self.want[row][0] in ("PhaseChange", "TurnChange")
                              or self.want[row][0] == "ChainEnd" and self.want[row][3] == 1):
                break
            if row not in self.pushed:
                continue
            self.cursor = row
            act = self.deed(True)
            self.cursor = now
            if not act or 3 not in act[1] or act[0][1] > OUT or not row <= row+act[3] < end:
                continue
            pile, u = self.pile(*act[0][:2]), self.whose(row + act[3])
            if row > now or act[0][1] in d.PILES:  # once it lies where it is used from; its place in a pile is the one it has once it is used
                u = u if u in pile else next((x for x in reversed(pile) if self.card(x) == act[2] and x not in out), 0)
            else:
                u = self.uid(*act[0])
            first = first or max(0, u)
            out += [u] * (u > 0 and u != able)
        source = (self.first_link_source(now) or self.paid_response_source(now)
                  or eligibility.field_response(self,now,paid=False))
        if source and source != able and source not in out:
            out.append(source)
        if not first and (source := self.disclosed_activation(now)) and source != able and source not in out:
            out.append(source)
        return first, out

    def aims_at(self):
        """The places on the field the card he uses is aimed at, by the log up to its link: a bit each, 16 for the player and one for the zone."""
        some = 0
        for view, a, b, c, _ in self.want[self.cursor : self.cursor + 24]:
            if view in ("ChainSet", "PhaseChange", "TurnChange"):
                break
            if view == "CardLockon" and c == 0 and b & 255 < HAND:
                some |= 1 << (16 * (a & 1) + (b & 255))
        return some

    def activation_at(self, at):
        """The public CardHappen for a command, including the preceding
        flip or move from hand. Never read past the next seat prompt."""
        if self.next >= len(self.asked):
            return None
        end = self.asked[self.next]["end"]
        if at >= end or at >= len(self.want):
            return None
        row = self.want[at]
        if row[0] == "CardFlipTurn":
            at += 1
            if (row[2:4] != [1, 0] or at >= end or at >= len(self.want)
                    or self.want[at][1] != row[1] or self.want[at][4] != row[4]):
                return None
            row = self.want[at]
        elif row[0] == "CardMove":
            at += 1
            if (row[1] >> 16 & 255 != 4 or place(row[2])[:2] != (self.him, HAND)
                    or at >= end or at >= len(self.want) or not row[4]
                    or place(self.want[at][1]) != place(row[3]) or self.want[at][4] != row[4]):
                return None
            row = self.want[at]
        return at if row[0] == "CardHappen" and row[1] & 1 == self.him else None

    def visible_activation(self, at, number=None, *, same_zone=False):
        """A link already announced before our next question proves
        that a hidden eligibility check for this activation succeeded.
        Nothing about a later link or its resolution follows from it.
        """
        at = self.activation_at(at)
        if at is None:
            return False
        end, row = self.asked[self.next]["end"], self.want[at]
        if not row[3] >> 16 or not row[4]:
            return False
        for i in range(at + 1, min(len(self.want), end)):
            view, player, zone, link, card = self.want[i]
            if view == "ChainSet":
                return (player & 1 == self.him and card == row[4] and (number is None or link == number)
                        and (not same_zone or zone == place(row[1])[1]))
            if view in ("CardHappen", "TurnChange", "PhaseChange", "ChainRun", "ChainEnd"):
                break
        return False

    def immediate_response(self, at):
        """An opponent opens link one before the turn player acts again.

        On our Draw or Main Phase the opponent has no free command.
        A new command, draw or phase transition would be visible before
        their activation. Standby, End and battle have additional timing
        windows with no intervening public event.
        """
        source = self.activation_at(at)
        return (source is not None and source not in self.battle_steps and not self.public.chain
                and self.visible_activation(source, 1, same_zone=True)
                and self.e("DuelGetCurrentPhase") in (0, 2, 4)
                and self.e("DuelWhichTurnNow") == self.me and not self.public.resolving)

    def paid_response_source(self, at):
        """A public payment confirms eligibility of this face-up instance.
        Stop at the link itself. A later cost is not evidence about it."""
        if at >= len(self.want) or self.want[at][0] != "CardHappen":
            return 0
        _, place_id, effect, _, card = self.want[at]
        slot = place(place_id)
        if (slot[1] >= 7 or slot[2] or not place_id >> 14 & 1 or effect != card
                or not self.immediate_response(at)):
            return 0
        paid = False
        for i in range(at + 1, self.asked[self.next]["end"]):
            view, a, b, c, _ = self.want[i]
            if view == "ChainSet":
                if not paid or b != slot[1]:
                    return 0
                uid = self.uid(*slot)
                return uid if uid and self.card(uid) == card else 0
            if ((view == "LifeDamage" and a == self.him and b < 0 and c == 513)
                    or (view == "CardMove" and a >> 24 & 1 and place(b)[0] == self.him)):
                paid = True
        return 0

    def visible_cost(self, at):
        """A publicly paid cost can require a second eligibility
        check against the hidden deck between CardHappen and ChainSet."""
        active = self.public.activating
        if not active or active["player"] != self.him or not active["effect"] or self.next >= len(self.asked):
            return False
        paid = False
        for i in range(at, min(len(self.want), self.asked[self.next]["end"])):
            view, a, b, c, card = self.want[i]
            if view == "ChainSet":
                return paid and a & 1 == self.him and b == active["zone"] and card == active["card"]
            if view in ("CardHappen", "TurnChange", "PhaseChange", "ChainRun", "ChainEnd"):
                break
            if view == "CardMove" and a >> 24 & 1 and (
                    place(b)[:2] == (self.him, HAND) or
                    place(b)[0] == self.him and place(b)[1] < HAND and not place(b)[2]
                    and b >> 14 & 1 and place(c)[:2] == (self.him, DECK) or
                    place(b)[:2] == (self.him, GRAVE) and place(c)[:2] == (self.him, OUT)):
                paid = True
        return False

    def summoned_trigger(self, at):
        """A summoned monster already opened the first link. Its cost
        can appear between the effect and the link announcement, and a
        shuffle or the previous link ending can precede the trigger."""
        if not 0 < at < len(self.want) or self.next >= len(self.asked):
            return None
        mark = at if self.want[at][0] == "CutinSuccess" else at - 1
        success = self.want[mark]
        if success[0] != "CutinSuccess" or not success[4] or success[1] & 1 != self.him:
            return None
        if self.next and self.asked[self.next - 1]["end"] >= mark + 1:
            return None
        k = mark + 1
        while k < self.asked[self.next]["end"]:
            row = self.want[k]
            if row[0] == "CardHappen":
                if (mark and self.want[mark - 1][0] in ("RunSummon", "RunSpSummon")
                        and place(self.want[mark - 1][1]) != place(row[1])):
                    return None
                return k if row[4] == success[4] and self.visible_activation(k, 1) else None
            if row[0] not in ("DeckShuffle", "HandShuffle") and not (row[0] == "ChainEnd" and row[3] == 1):
                return None
            k += 1
        return None

    def paid_trigger_source(self, at):
        """The announced monster's hand cost proves that this specific
        instance could use its effect. No hand identity is inferred."""
        row, cost = self.want[at:at+2]
        slot = place(row[1])
        if (slot[0] != self.him or slot[1] >= 7 or slot[2] or cost[0] != "CardMove"
                or not cost[1] >> 24 & 1 or place(cost[2])[:2] != (self.him, HAND)):
            return 0
        uid = self.uid(*slot)
        return uid if uid and self.card(uid) == row[4] else 0

    def paid_after_resolution(self, mark, pos):
        """Only after the previous link has closed can its successful
        summon and a recorded hand cost establish an immediate trigger.
        The same name on a different object is insufficient.
        """
        if self.public.resolving or self.public.chain:
            return 0
        cut = mark-1
        while cut > 0 and self.want[cut][0] in ("DeckShuffle","HandShuffle"):
            cut -= 1
        if cut < 1 or self.want[cut][0] != "CutinSuccess" or self.summoned_trigger(cut) != pos:
            return 0
        summon = self.want[cut-1]
        event = self.want[pos]
        if (summon[0] not in ("RunSummon","RunSpSummon") or summon[4] != event[4]
                or not summon[1]>>14&1 or place(summon[1]) != place(event[1])
                or self.next and self.asked[self.next-1]["end"] > cut-1
                or not self.visible_activation(pos,1,same_zone=True)):
            return 0
        uid = self.paid_trigger_source(pos)
        return uid if uid and self.uids[cut-1:cut+1] == [uid,uid] else 0

    def public_field_resolution(self, start, end, source):
        """A new link without a cost or target can already be fully
        determined by visible field departures. Let the engine check
        each triggering event. Permission for an entire UID would
        also enable other pending events on that same copy."""
        _,where,card,_,_ = self.want[start]
        p,z,_ = place(where)
        link = [257*p,z,1,card]
        if (start+6 > end or end > len(self.want) or self.want[start+1:start+4] != [
                ["ChainSet",*link],["ChainRun",*link],["ChainStep",257*p,z,0,card]]):
            return False
        departed,arrivals = set(),collections.Counter()
        for row in self.want[start+4:end]:
            if row[0] == "ChainEnd":
                return bool(departed) and row == ["ChainEnd",*link]
            _,reason,old,new,mid = row
            slot = place(old)
            owner,zone,index = place(new)
            if (row[0] != "CardMove" or reason>>24&1 or not mid or not old>>14&1 or slot[1]>=HAND or slot[2]
                    or zone not in (GRAVE,OUT) or new>>14 != 1
                    or not (uid := self.uid(*slot)) or uid == source or uid in departed
                    or uid&1 != owner or self.card(uid) != mid or not self.e("DuelGetCardFace",*slot)&255
                    or index != self.e("DuelGetCardNum",owner,zone)+arrivals[owner,zone]):
                return False
            departed.add(uid)
            arrivals[owner,zone] += 1
        return False

    def first_link_source(self, at):
        """A completed chain can enable a new trigger before the next
        prompt is built. The public first link identifies its face-up
        source, even when the local engine lacks a private target.
        A response to our summon requires the source's own Tribute."""
        if not 0 < at < len(self.want) or self.next >= len(self.asked):
            return 0
        mark = at if self.want[at][0] in ("ChainEnd", "CutinSuccess") else at - 1
        event = self.want[mark]
        summoned = event[0] == "CutinSuccess"
        if summoned:
            if not event[4] or event[1] & 1 != self.me:
                return 0
        elif event[0] != "ChainEnd" or event[3] != 1:
            return 0
        end = self.asked[self.next]["end"]
        pos = mark + 1
        while pos < end and self.want[pos][0] in ("DeckShuffle", "HandShuffle"):
            pos += 1
        if pos >= end or self.want[pos][0] != "CardHappen" or not self.visible_activation(pos, 1):
            return 0
        row = self.want[pos]
        slot = place(row[1])
        phase = self.e("DuelGetCurrentPhase")
        if slot[1] >= 7 or slot[2] or not row[1] >> 14 & 1 or phase == 3:
            return 0  # Battle Phase requires its own exact substep.
        if (not summoned and self.e("DuelWhichTurnNow") == self.him
                and (phase in (2,4) or any(self.want[i][0] == "ChainRun" for i in range(pos + 1, end)))):
            # In a Main Phase this can be the next free command even
            # when we get a response window for it. Giving the source
            # permission while the previous link closes also enables
            # its unrelated continuous effects. Let the engine open the
            # command or trigger window first.
            if (phase in (2,4) and at > mark and mark > 1
                    and not any(self.want[i][0] == "ChainRun" for i in range(pos+1,end))):
                return self.paid_after_resolution(mark,pos)
            return 0
        if summoned:
            cost = self.want[pos + 1]
            if (cost[0] != "CardMove" or cost[1] >> 16 & 255 != 8 or not cost[1] >> 24 & 1
                    or place(cost[2]) != slot or cost[4] != row[4]):
                return 0
        uid = self.uid(*slot)
        if (uid and not summoned and self.public_field_resolution(pos,end,uid)):
            return 0
        return uid if uid and self.card(uid) == row[4] else 0

    def disclosed_activation(self, at):
        """A public flip or move from hand, effect announcement and
        matching link identify a previously hidden source. Confine the
        permission to that instance before building the response menu."""
        if (at < len(self.want) and self.want[at][0] == "CardHappen" and not self.want[at][3]
                and (grant := self.permitted_flip(at))):
            at += grant[3]
        if at >= len(self.want) or self.want[at][0] not in ("CardFlipTurn", "CardMove"):
            return 0
        if not self.visible_activation(at) or self.e("DuelGetCurrentPhase") == 3:
            return 0
        row = self.want[at]
        slot = place(row[1] if row[0] == "CardFlipTurn" else row[2])
        if slot[0] != self.him or not 7 <= slot[1] <= HAND:
            return 0
        uid = self.uid(*slot)
        return uid if uid and self.card(uid) == row[4] else 0

    def announced_option(self, calls):
        """A public option and the matching chain link establish that
        this effect was available even if a different effect of the same
        card already made the activation command visible."""
        at = self.cursor
        if (not calls or calls[0][0] != "DuelComDoCommand" or calls[0][4] != 3
                or calls[0][1] != self.him or not 0 <= calls[0][2] < HAND
                or at+1 >= len(self.want) or self.want[at][0] != "CardHappen"
                or place(self.want[at][1]) != calls[0][1:4] or not self.visible_activation(at)):
            return 0
        effect = self.want[at]
        option = self.want[at+1]
        if (option[:3] != ["RunDialog", self.him, 4] or not option[3] & 0xFFFF
                or (option[3] >> 16) + 1 != effect[3] >> 16 or option[3] & 0xFFFF != effect[2]):
            return 0
        uid = self.uid(*calls[0][1:4])
        return uid if uid and self.card(uid) == effect[4] else 0

    def announced_release(self, at):
        """An opponent's monster paid for its own activation. Its
        availability can depend on a still-anonymous Extra Deck card."""
        if (at + 2 >= len(self.want) or self.want[at][0] != "CardHappen"
                or self.want[at+1][0] != "CardMove" or self.want[at+2][0] != "ChainSet"
                or self.battle_steps.get(at, (2, 0)) != (2, 0)
                or not self.visible_activation(at, 1)):
            return 0
        effect, move = self.want[at:at+2]
        source = place(effect[1])
        if (source[1] >= 7 or source[2] or source != place(move[2]) or move[4] != effect[4]
                or not move[1] >> 24 & 1 or move[1] >> 16 & 255 != 8
                or self.e("DuelGetCurrentPhase") != 3
                or self.e("DuelWhichTurnNow") != self.him and self.battle_steps.get(at) != (2, 0)):
            return 0
        uid = self.uid(*source)
        return uid if uid and self.card(uid) == effect[4] else 0

    def anonymous_materials(self, at):
        if (at != self.cursor or not 0 <= at < len(self.want) or self.want[at][0] != "CardLockon"
                or self.want[at][3] != 1 or not (proof := piles.material_group(self,opening=True))
                or not proof[1]):
            return None
        allowed = []
        submitted = ()
        if getattr(self,"stack",None):
            cut = piles.paid_prefix(self,proof[0],waiting=("RunList",self.him,39,0,self.him))
            if cut is None:
                return ()
            submitted = proof[0][:cut]
        if not submitted and (gap := piles.shuffled_material_gap(self,proof)):
            old,new = gap[:2]
            return tuple(new if u==old else u for u in proof[1])
        for uid, index in proof[1].items():
            if (uid in submitted or (at,uid) in self.excluded
                    or self.e("DuelGetHandCardOpen",self.him,index) & 255
                    or not (self.loose(uid) or piles.drawn_material(self,proof,uid,index))):
                continue
            way = self.way(uid)
            if way and (any(self.book.never.get(s) for s in self.book.ways[way])
                        or self.book.must(way) and not (self.book.must(way)=="b"
                        and piles.anonymous_hand_return(self,proof,uid))):
                continue
            allowed.append(uid)
        return tuple(allowed)

    def anonymous_hand_cost(self, at):
        """An unnamed card that is highlighted and leaves that exact
        hand slot has been accepted by the effect's eligibility check.
        Keep the identity unknown and all other cards in place."""
        if (self.next >= len(self.asked) or not 0 <= at < self.asked[self.next]["end"]-1
                or self.asked[self.next]["end"] > len(self.want)):
            return 0
        mark, move = self.want[at:at + 2]
        if (mark[0] != "CardLockon" or mark[1] & 1 != self.him or mark[2] & 255 != HAND or mark[3] != 1
                or move[0] != "CardMove" or move[4] or place(move[2]) != (self.him, HAND, mark[2] >> 8)):
            return 0
        uid = self.uid(*place(move[2]))
        return uid if self.free(uid) and (at, uid) not in self.excluded else 0

    def hand_position(self, size, slot):
        choice = hand_state(size, slot)
        if choice is None:
            return
        # Observe whether this step draws a slot as well as advancing
        # the clock. No other draws are coupled to this choice.
        state = C.c_uint32.from_address(self.at + LOTS)
        expected = (state.value * TIMES + PLUS) & 0xFFFFFFFF
        with d.aside(self.e):
            self.e.events = []
            self.act_()
            after = state.value
        if after == (expected * TIMES + PLUS) & 0xFFFFFFFF:
            state.value = choice
            self.stats["hand positions from the log"] += 1

    def blind_summon(self, calls):
        """Replay a blind selection only once the three exits are
        public. The player's recorded answer and SDK input never change."""
        at, q = self.cursor, self.waiting
        if (at < 4 or self.next >= len(self.asked) or at+7 > self.asked[self.next]["end"]
                or at+7 > len(self.want) or not self.public.resolving):
            return calls
        move, summon, success, first, second, shuffle, end = self.want[at:at+7]
        p, z, index = place(move[3])
        src = DECK << 1 | p
        if (move[:3] != ["CardMove", 3 << 16, src] or z >= 7 or index or move[3] >> 14 not in (1,3)
                or summon != ["RunSpSummon",move[3],0,0,move[4]]
                or not piles.revival_success(success,p,move[4])
                or shuffle != ["DeckShuffle", p, 0, 0, 0] or end[0] != "ChainEnd"
                or end[1] != p*257 or end[3] != self.public.resolving
                or self.want[at-4] != ["ChainStep", end[1], end[2], 0, end[4]]):
            return calls
        active = [x for x in self.public.chain if x["number"] == self.public.resolving]
        if (len(active) != 1 or not end[4] or
                (active[0]["state"], active[0]["player"], active[0]["zone"], active[0]["card"])
                != (1, p, end[2], end[4])):
            return calls
        # A replacement can redirect the surviving group. The public
        # moves must append to the same pile, face up and in order.
        destination = place(first[3])[1]
        if destination not in (GRAVE,OUT):
            return calls
        size = self.e("DuelGetCardNum", p, destination)
        if any(r[:3] != ["CardMove", 0, src] or r[3] >> 14 != 1 or place(r[3]) != (p, destination, size+i)
               for i, r in enumerate((first, second))):
            return calls
        shown = self.public.shown[DECK][p]
        if (len(shown) != 3 or set(shown.values()) != {0, 1, 2}
                or not set(shown).issubset(self.pile(p, DECK))):
            return calls
        disclosed = {u: self.card(u) for u in shown}
        if any(self.want[at-3+i] != ["CardLockon", p, DECK | i << 8, 2, disclosed[u]] for u, i in shown.items()):
            return calls
        names = move[4], first[4], second[4]
        if q[:3] == ("RunList", 1-p, 138) and q[-1] == self.me:
            # The same blind button can denote different instances in
            # independently shuffled copies of the game.
            if (len(calls) == 2 and calls[0] == ("DuelDlgSetResult", 1)
                    and calls[1][0] == "DuelListSetIndex" and 0 <= calls[1][1] < 3
                    and [x[:3] for x in self.items()] == [[0, 0, DECK]] * 3):
                pick = pending.blind_summon(self.e.work, disclosed, names)
                if pick is not None:
                    self.stats["blind index from published summon"] += 1
                    return [calls[0], ("DuelListSetIndex", pick)]
        elif q[:2] == ("RunDialog", 10) and q[-1] == p:
            stances = d.STANCES.get(q[3] >> 16, ())
            # The (0, 2) dialog uses its second option for Defense
            # even when the observed monster is summoned face-up.
            position = 0 if move[3] >> 14 & 3 == 1 else 1 if 1 in stances else 2
            if position not in stances or calls != [("DuelDlgSetResult", stances.index(position))]:
                return calls
            if pending.blind_summon(self.e.work, disclosed, names, q[3] & 0xffff) is not None:
                self.stats["blind survivors in public grave order" if destination==GRAVE
                           else "blind survivors in public banishment order"] += 1
        return calls

    def shown_draw_slot(self):
        """The public hand shows the copy just drawn, even after a
        shuffle. Require the reveal question about the drawn instance
        as well as the matching public event and next hand snapshot."""
        at, p = self.cursor, self.him
        if (at < 2 or at >= len(self.want) or self.next >= len(self.asked)
                or self.next and self.asked[self.next-1]["end"] > at-2
                or self.want[at-1] != ["HandShuffle",p,0,0,0] or self.public.chain
                or self.public.activating or self.public.resolving):
            return None
        q = self.asked[self.next]
        if (q["end"] != at+1 or not q.get("said") or q["ask"] != ["RunDialog",4,1,1]):
            return None
        packet = q["said"][0]
        board, facts = packet["frame"]["board"], packet["facts"]
        count = board["counts"][p][HAND]
        event = self.want[at]
        mid, slot, uid = event[4], place(event[1])[2], self.uids[at-2]
        if (packet["frame"].get("window") != "RunDialog" or packet["frame"].get("subtype") != 4
                or not uid or uid & 1 != p or not mid or not 0 <= slot < count
                or self.waiting != ("RunDialog",3,1,uid,p)
                or self.e.dialog()["mix"] != [[1,371],[5,mid],[5,mid]]
                or self.want[at-2] != ["CardMove",9<<16,2*DECK+p,2*HAND+p+64*(count-1),0]
                or event != ["CardHappen",2*HAND+p+64*slot,mid,0,mid]
                or facts.get("ask") != q["ask"] or facts.get("hand") != [[slot,mid]]
                or facts.get("chain") != [] or facts.get("locked") != []
                or facts.get("activating") is not None or facts.get("resolving") is not None
                or facts.get("happened") != [dict(turn=board["turn"],player=p,zone=HAND,card=mid,effect=0)]
                or board["my_player"] != self.me or board["turn_player"] != p or board["phase"] != 0
                or self.e("DuelWhichTurnNow") != p or self.e("DuelGetCurrentPhase") != 0
                or self.e("DuelGetTurnNum") != board["turn"]):
            return None
        hand = self.pile(p,HAND)
        if (len(hand) != count or not all(hand) or len(set(hand)) != count or uid not in hand
                or hand[slot] & 1 != p
                or self.card(uid) != mid or self.card(hand[slot]) != mid):
            return None
        book, i, j = self.book, slot, hand.index(uid)
        m = next((k for k in range(len(book.shuffles)-1,-1,-1) if book.shuffles[k][0] == at-1), None)
        if m is None:
            return None
        stays = book.shuffles[m][1]
        if (len(stays) != len(hand) or len(set(stays)) != len(stays) or not book.about[at-2]
                or book.about[at] != stays[i] or book.name[stays[i]] != mid
                or book.of[book.about[at-2]] != book.of[stays[j]]
                or any(book.mixed[stays[k]] != m or self.owner(book.of[stays[k]]) != hand[k]
                       or not book.sound(book.ways[book.of[stays[k]]])
                       or self.e("DuelGetHandCardOpen",p,k) & 255 for k in {i,j})):
            return None
        return hand, i, j, m, stays

    def align_shown_draw(self):
        proof = self.shown_draw_slot()
        if not proof:
            return
        hand, i, j, m, stays = proof
        if i != j and self.hand_swap(m,stays,hand,i,j):
            self.exchange(self.him,HAND,i,j)
            self.stats["drawn copy bound by public reveal"] += 1

    def disclose_draw(self):
        """An effect shown on the freshly drawn card can register during
        the draw itself. The public name has to be in place before that
        callback, even when the move into the hand has no name."""
        i, p = self.cursor, self.him
        if (self.next >= len(self.asked) or i + 2 > self.asked[self.next]["end"]
                or i + 2 > len(self.want)):
            return
        move, effect = self.want[i:i+2]
        dest = move[3]
        if (move[:3] != ["CardMove", 9 << 16, 2 * DECK + p] or move[4]
                or place(dest)[:2] != (p, HAND) or not effect[4]
                or effect != ["CardHappen", dest, effect[4], 0, effect[4]]
                or place(dest)[2] != self.e("DuelGetCardNum", p, HAND)):
            return
        uid = self.uid(p, DECK, 0)
        if (uid and self.loose(uid) and uid not in self.public.shown[DECK][p]
                and (i, uid) not in self.excluded and self.card(uid) != effect[4]):
            self.name(uid, effect[4])
            self.stats["public effect identified the draw"] += 1

    def unreported_draw_order(self, saved, event):
        """After the opposite player's normal draw the private engine
        may shuffle though the observed hand did not. Preserve the old
        local handles and the new draw. Do not look up a single name."""
        start,before = saved
        p,i = self.him,self.cursor
        if (event!=("HandShuffle",p,0,0) or i!=start+1 or i<3
                or self.next>=len(self.asked) or self.due is not None
                or self.public.chain or self.public.activating or self.public.resolving):
            return False
        question = self.asked[self.next]
        dest = p | HAND<<1 | len(before)<<6
        if (question["end"]!=i or question["ask"]!=["RunDialog",4,1,1] or not question.get("said")
                or self.next and self.asked[self.next-1]["end"]>i-3
                or self.public.placed!=dest
                or self.want[i-3:i]!=[["TurnChange",p,0,0,0],["PhaseChange",p,0,0,0],
                                      ["CardMove",9<<16,p|DECK<<1,dest,0]]):
            return False
        packet = question["said"][0]
        facts,frame = packet["facts"],packet["frame"]
        board = frame["board"]
        if (facts.get("ask")!=question["ask"] or facts.get("hand")!=[] or facts.get("chain")!=[]
                or facts.get("locked")!=[] or facts.get("activating") is not None or facts.get("resolving") is not None
                or (frame.get("window"),frame.get("subtype"))!=("RunDialog",4)
                or (board["my_player"],board["turn_player"],board["phase"])!=(self.me,p,0)
                or board["turn"]!=self.e("DuelGetTurnNum") or self.e("DuelGetCurrentPhase")!=0
                or self.e("DuelWhichTurnNow")!=p or board["counts"][p][HAND]!=len(before)+1
                or board["counts"][p][DECK]!=self.e("DuelGetCardNum",p,DECK)
                or any((x["player"],x["locate"])==(p,HAND) for x in board["cards"])):
            return False
        wanted = (*before,self.uids[start])
        actual = self.pile(p,HAND)
        if (not all(wanted) or len(set(wanted))!=len(wanted) or sorted(wanted)!=sorted(actual)
                or any(u&1!=p for u in wanted)
                or any(self.e("DuelGetHandCardOpen",p,j)&255 or self.e("DuelGetCardFace",p,HAND,j)&255
                       for j in range(len(actual)))):
            return False
        for j,u in enumerate(wanted):
            if actual[j]!=u:
                k = actual.index(u)
                self.exchange(p,HAND,j,k)
                actual[j],actual[k] = actual[k],actual[j]
        self.stats["normal draw kept unshuffled hand"] += 1
        return True

    def drawn_hand(self, callback, asked):
        """The draw can be followed by a visible shuffle absent from
        the local engine. Reconcile it only at the observed question
        following that draw. The other seat sees no private hand order."""
        i = self.cursor
        if (not i or i >= len(self.want) or self.next >= len(self.asked) or self.due is not None
                or not asked or callback != asked or asked[-1] != self.me
                or asked[0] not in ("RunDialog", "WaitInput") or self.public.chain):
            return
        question = self.asked[self.next]
        closing = self.want[i-1][0] == "ChainEnd"
        if closing and i<4:
            return
        draw = i-1-int(closing)
        p = self.want[draw][3] & 1
        if (i + 1 != question["end"] or tuple(question["ask"]) != asked[:4]
                or self.want[i] != ["HandShuffle", p, 0, 0, 0]):
            return
        view, reason, src, dest, card = self.want[draw]
        if (view != "CardMove" or reason != 9 << 16 or not closing and self.public.placed != dest
                or place(src)[:2] != (p, DECK) or place(dest)[:2] != (p, HAND)):
            return
        packet = question["said"][0]
        board = packet["frame"]["board"]
        if (board["my_player"] != self.me or board["turn_player"] != p or not closing and board["phase"] != 0
                or self.e("DuelWhichTurnNow") != p or self.e("DuelGetCurrentPhase") != board["phase"]
                or self.e("DuelGetTurnNum") != board["turn"]):
            return
        if closing:
            # An effect draw may defer the shuffle to the end of
            # resolution. Match the link and the drawn object first.
            _,owner,z,n,mid = self.want[i-1]
            f = packet["facts"]
            if p!=self.me or self.next and self.asked[self.next-1]["end"]>draw-2:
                return
            handles = self.pile(p,HAND)
            if (n!=1 or owner!=257*p or not mid or not self.uids[i-1]
                    or not handles or not all(handles) or len(set(handles))!=len(handles)
                    or self.uids[i-1] in handles or handles[-1]!=self.uids[draw] or self.card(self.uids[i-1])!=mid
                    or any(self.uid(p,HAND,j)!=u for j,u in enumerate(handles))
                    or self.uids[draw-2]!=self.uids[i-1] or self.public.placed is not None
                    or self.want[draw-2:draw]!=[["ChainRun",owner,z,n,mid],["ChainStep",owner,z,0,mid]]
                    or src!=p | DECK<<1 or dest>>14 or f.get("ask")!=question["ask"]
                    or (packet["frame"].get("window"),packet["frame"].get("subtype"))!=asked[:2]
                    or f.get("chain")!=[] or f.get("locked")!=[] or f.get("activating") is not None
                    or f.get("resolving") is not None or self.uid(*place(dest))!=self.uids[draw]
                    or not self.uids[draw] or self.card(self.uids[draw])!=card
                    or self.e("DuelGetCardNum",p,DECK)!=board["counts"][p][DECK]):
                return
        count = board["counts"][p][HAND]
        if self.e("DuelGetCardNum", p, HAND) != count or place(dest)[2] + 1 != count:
            return
        if p == self.me:
            hand = [self.card(u) for u in self.pile(p, HAND)]
            seen = sorted((x["index"], x["card_id"]) for x in board["cards"] if (x["player"], x["locate"]) == (p, HAND))
            if (not all(hand) or card not in hand or [j for j, _ in seen] != list(range(count))
                    or sorted(hand) != sorted(c for _, c in seen)):
                return
            if closing and (any(x["face_up"] is not False for x in board["cards"]
                                if (x["player"],x["locate"]) == (p,HAND))
                            or any(self.e("DuelGetHandCardOpen",p,j)&255 for j in range(count))):
                return
        elif card or question["said"][0]["facts"]["hand"]:
            return
        raw = "HandShuffle", p, 0, 0
        self.public.event(*raw)
        self.seat.event(*raw, None)
        self.trail.append(raw)
        self.check(self.seat.log[-1], raw)
        self.stats["public shuffle after draw"] += 1

    def public_forfeit(self, at):
        """A network duel can end independently of the current phase and
        response window. Match only a terminal observation of this seat,
        after all the preceding questions and log entries were consumed.
        """
        if (not self.room or self.next != len(self.asked) - 1 or len(self.want) - at != 2
                or self.want[at][0] != "LifeSet"):
            return False
        final = self.asked[self.next]
        ask = final["ask"]
        if ask[0] != "DuelEnd" or final["end"] != len(self.want):
            return False
        board = final["said"][0]["frame"]["board"]
        if self.e("DuelGetTurnNum") != board["turn"]:
            return False
        before = [self.e("DuelGetLP", p) for p in (0, 1)]
        return pending.forfeit(self.e.work, self.want[at:], ask[1], ask[2], before, board["lp"])

    def eligibility_at(self, at, near):
        """A specific public payment takes precedence over broader
        eligibility from other activations in the same interval."""
        public = self.public
        self.force.wild.value = 0
        if (not public.resolving and self.next < len(self.asked)
              and eligibility.tribute_on_flip(self,at,self.asked[self.next]["end"])):
            self.force.unknown = frozenset(eligibility.unobserved_monsters(self))
            self.force.wild.value = bool(self.force.unknown)
        elif (not public.resolving and self.next < len(self.asked)
              and (eligibility.paid_grave(self, at, self.asked[self.next]["end"])
                   or eligibility.field_response(self,at,paid=True))):
            self.force.unknown = frozenset(eligibility.available(self,DECK,MONSTER))
            self.force.wild.value = bool(self.force.unknown)
        elif (at < len(self.want) and self.want[at][0] == "CardLockon"
              and (payment := piles.pending_material(self,at) or piles.deferred_hand_payment(self,at))):
            self.force.unknown = frozenset((payment[0],))
            self.force.wild.value = 1
        elif (members := self.anonymous_materials(at)) is not None:
            self.force.unknown = frozenset(members)
            self.force.wild.value = bool(members)
        elif (paid := eligibility.disclosed_hand_cost(self,at)) is not None:
            self.force.unknown = frozenset((paid,)) if paid else frozenset()
            self.force.wild.value = bool(paid)
        elif near:
            if public.resolving and eligibility.complete_recruits(self,at):
                self.force.unknown = frozenset()
                return
            self.force.wild.value = 1
            taken = {self.whose(n) for n in range(at, min(len(self.want), at + 24)) if self.want[n][0] in ("CardLockon", "CardMove")}
            self.force.unknown = frozenset(
                u for z in (HAND, DECK) for u in self.pile(self.him, z)
                if u in taken or self.free(u) and (at, u) not in self.excluded
            )
            if unresolved:=piles.ambiguous_last_hand(self,at):
                self.force.unknown |= {unresolved}
        elif cost := self.anonymous_hand_cost(at):
            self.force.wild.value = 1
            self.force.unknown = frozenset((cost,))
        elif not public.resolving and (self.visible_activation(at) or self.visible_cost(at)
                                       or self.next < len(self.asked)
                                       and eligibility.paid_flip(self, at, self.asked[self.next]["end"])):
            # Only anonymous objects can fill this role. A card
            # paid to a different link may already have a name.
            self.force.unknown = frozenset(
                u for z in (HAND, DECK) for u in self.pile(self.him, z)
                if self.free(u) and (at, u) not in self.excluded
            )
            self.force.wild.value = bool(self.force.unknown)

    def legacy_hand_display(self, reveal):
        """Older observers omitted the first display before selecting a
        card from the deck. Never put our simulator's substitute on the
        wire. An explicit hand reveal must always match in full.
        """
        at = self.cursor
        if self.next >= len(self.asked) or not self.public.resolving:
            return False
        q = self.asked[self.next]
        p,index = reveal[1],reveal[2]>>8
        link = piles.resolving_link(self.public,p)
        if (not link or at < 2 or self.want[at-2:at] != [
                ["ChainRun",*link],["ChainStep",257*p,link[1],0,link[3]]]):
            return False
        if p == self.me:
            return q["end"] == at and q["ask"] == ["RunList",p,6,0]
        if at+2 > q["end"]:
            return False
        shown,paid = self.want[at:at+2]
        return (shown[:4] == ["CardLockon",p,DECK,2] and shown[4] > 0
                and paid == ["CardMove",0,p | HAND<<1 | index<<6 | 1<<14,paid[3],0]
                and place(paid[3])[:2] == (p,OUT) and not paid[3]>>14)

    def run(self, calls):
        e, seat, public = self.e, self.seat, self.public
        self.stats["runs"] += 1
        self.trail, self.rolls, able = [], [], 0
        self.public_throw = False
        delivered, queued = collections.Counter(), collections.Counter()
        option = self.announced_option(calls)
        if (
            calls and calls[0][0] == "DuelComDoCommand" and calls[0][4] == 3 and calls[0][2] <= OUT
        ):  # what the engine lets him use needs no force: that would
            (p, z, i), _ = calls[0][1:4], self.force.let()  # take the first of the card's effects for it
            if self.cursor not in self.pushed and e("DuelComGetCommandMask", p, z, i) >> 3 & 1:
                able = self.uid(p, z, i - (z in d.PILES))
        ended_externally = False
        prior_draw = None
        payment_at,comparison = self.cursor,{}
        pair = None
        entry = display.selected_entry(self,calls)
        sorted_prefix = public_prefix = None
        if calls is None:
            # Our SDK may have picked a zone before a position or one
            # card of a multi-pick. No complete command left that panel.
            if e.waiting is None or not self.public_forfeit(self.cursor):
                raise Lost("the unfinished selection has no matching external end")
            e.waiting = None
            ended_externally = True
            self.stats["public forfeits"] += 1
        else:
            if (self.waiting and self.waiting[:2]==("WaitInput",7)
                    and (paid:=self.tribute_placement()) is not None
                    and (not paid or calls!=[("DuelComDoCommand",*paid,12)])):
                raise Lost("placement contradicts the pending summon command")
            if self.waiting and self.waiting[:3] == ("RunList", self.him, d.FUSION_DISPLAY):
                extra.inspected(self)
            if self.waiting and self.waiting[:2] == ("RunList", self.him):
                extra.paired_selection(self, calls)
                if self.room:
                    from . import deck_order
                    public_prefix = deck_order.public_submission(self, calls)
            if align_revival(self, calls):
                self.stats["revival position bound by public departure"] += 1
            if calls and calls[0][0] == "DuelComDoCommand" and calls[0][-1] == 6 and self.transferred_set(calls):
                self.stats["sets bound by original ownership"] += 1
            if self.waiting and self.waiting[:2] == ("RunList",self.me):
                self.remember_order(calls)
                if self.room:
                    from . import deck_order
                    sorted_prefix = deck_order.submission(self, calls)
                local = (piles.target_receipt(self,calls) if self.waiting[2] == 6
                         else piles.target_group(self,calls))
                if local != calls:
                    self.stats["own target bound by public receipt"] += 1
                    calls = local
            if self.waiting and (self.waiting[0] == "RunList" and self.waiting[2] == 138
                                 or self.waiting[:2] == ("RunDialog", 10)):
                calls = self.blind_summon(calls)
                if self.waiting[0] == "RunList" and not any(public.shown[DECK]):
                    menu = e.list()
                    if menu["min"] == menu["max"] == 1 and not menu["multi"]:
                        pair = reciprocal.paired(self,menu["items"],submitting=True)
            if pending.empty_cost(self):
                if not pending.observed_payment(self,calls):
                    raise Lost("unconfirmed numeric cost")
                self.stats["numeric size bound to confirmed public payment"] += 1
            elif pending.equipment_prompt(self):
                if not pending.equipment_count(self,calls):
                    raise Lost("unconfirmed equipment payment")
                self.stats["equipment quantity bound to public exits"] += 1
            elif (self.waiting and self.waiting[:2] == ("RunDialog", 13) and self.waiting[4] == self.him
                    and (paid := self.paid_count())):
                exact = calls == [("DuelDlgSetResult", paid)]
                sparse = pending.sparse_cost(self)
                if sparse and not exact:
                    raise Lost("unconfirmed sparse payment")
                if exact and pending.restore_payment(self,paid):
                    self.stats["numeric choice bound by public cost"] += 1
                elif sparse and paid not in pending.sparse_amounts(self):
                    raise Lost("unconfirmed sparse payment")
            if (self.waiting and self.waiting[:2] == ("WaitInput", 1) and self.waiting[-1] == self.him
                    and calls == [("DuelComDoCommand", self.him, DECK, 0, 13)]):
                self.disclose_draw()
                prior_draw = self.cursor,tuple(self.pile(self.him,HAND))
            # The simulator marks the chosen hand slot open between
            # two private checks. Bind its anonymous class before that
            # transition, then discard it before the first disclosure.
            comparison = eligibility.comparison_payment(self,calls)
            if (self.waiting and self.waiting[:3] == ("RunDialog",3,351)
                    and calls == [("DuelDlgSetResult",1)]):
                comparison = eligibility.anonymous_before_disclosure(self)
                if comparison:
                    self.stats["hand names deferred across public disclosure"] += len(comparison)
            eligibility.evaluate(self,comparison,lambda:e.respond(self.waiting,calls))
        self.waiting = None
        self.due = None
        self.turned.clear()
        at = -1
        hidden_dice = None
        notices = set()
        while True:
            if at != self.cursor:
                at = self.cursor
                if at < len(self.want) and self.want[at][:3] == ["CardMove", 0, 2*EXTRA+self.him]:
                    extra.align(self, at)
                uid, uids = self.next_used(able)
                release = self.announced_release(at) if not public.chain else 0
                if option:
                    uid = option
                    if option not in uids:
                        uids.append(option)
                    option = 0
                near = any(n in self.pushed or n in self.widened for n in range(at - 12, at + 24))
                # An activation immediately following the summon proves
                # that its private eligibility test succeeded. Let an
                # unknown card qualify while the engine builds the trigger
                # list. Its identity is still unknown to the ledger.
                if not public.resolving and (trigger := self.summoned_trigger(at)):
                    near = True
                    if (source := self.paid_trigger_source(trigger)) and source not in uids:
                        uids.append(source)
                self.force.let(*uids)
                # A revealed replacement just before damage calculation
                # proves its private cost is payable, even when the duel
                # ends before that card would have to be shown.
                if (at + 1 < len(self.want) and self.want[at][0] == "CardHappen"
                        and place(self.want[at][1])[0] == self.him and not self.want[at][1] >> 14 & 1
                        and not self.want[at][3] >> 16 and self.want[at + 1][0] == "BattleRun"):
                    near = True
                if near and public.resolving:
                    # Eligibility for a later activation does not imply
                    # a legal search in the link currently resolving.
                    stop = next((n for n in range(at, len(self.want))
                                 if self.want[n][0] == "ChainEnd" and self.want[n][3] == public.resolving), len(self.want))
                    # Activation and resolution are separate checks. A
                    # later link can make the original search impossible.
                    empty = stop < len(self.want) and all(row[0] == "ChainStep" for row in self.want[at:stop])
                    near = not empty and any(self.begin(at) <= n < stop for n in self.pushed | self.widened)
                self.eligibility_at(at, near)
                self.force.aim(uid, self.first(self.card(uid)) if uid else 0, self.aims_at() if uid else 0)
                if self.say and uids:
                    self.say("       let use", [(u, self.card(u)) for u in uids], "at", at, "hits", self.force.hits.value, "able", able)
            results = self.throws.get(at) or self.scripted_rolls.get(at)
            if pair and at == payment_at and reciprocal.settle(self,pair):
                self.stats["paired exits bound by public confirmations"] += 1
                pair = None
            if results and queued[at] < len(results) and delivered[at] == queued[at]:
                count = pending.rolls(e.work, results[queued[at]:])
                if count:
                    queued[at] += count
                    self.stats["queued roll results"] += count
            elif (at < len(self.want) and (row := self.want[at])[0] == "CardLockon"
                  and row[3] == 2 and row[2] & 255 == EXTRA):
                # The effect has already published the random group to
                # this seat. Use those public instances in display order,
                # without changing a deck or generating a different roll.
                if extra.displays(self, at):
                    self.stats["reveals bound to published instances"] += 1
            elif (at < len(self.want) and (row := self.want[at])[0] == "CardLockon"
                  and row[3] == 1 and row[2] & 255 == HAND):
                # A series of random hand choices has a different hand
                # size at every step. Apply each observed slot at the
                # exact draw, before any CardLockon or movement callback.
                self.hand_position(e("DuelGetCardNum", row[1] & 1, HAND), row[2] >> 8)
            if hidden_dice == at and public.resolving and self.next < len(self.asked) and self.asked[self.next]["end"] >= at + 2:
                source = next((x["card"] for x in public.chain if x["number"] == public.resolving), 0)
                if pending.damage(e.work, self.want[at:at + 2], source):
                    self.stats["queued dice damage from public events"] += 1
            if release and d.battle_step(e) == (2, 0):
                # A Damage Step can finish without a log row. Apply
                # eligibility only as the ordinary Battle Step resumes.
                if release not in uids:
                    self.force.let(*uids, release)
                self.force.aim(release, self.first(self.card(release)), 0)
                release = 0
            if not ended_externally and len(self.want) == self.cursor + 2 and self.public_forfeit(self.cursor):
                self.stats["public forfeits"] += 1
                ended_externally = True
            if (at < len(self.want) and self.want[at][:2] == ["CardMove",6<<16]
                    and place(self.want[at][2])[:2] == (self.me,HAND)):
                self.shuffled_hand_exit(at)
            classes = comparison if comparison and at == payment_at else eligibility.constraints(self)
            over = eligibility.evaluate(self, classes, self.act_) > 0
            new, e.events = e.events, []
            asked = None
            for k, a, b, c, commander, speaker in new:
                view = d.VIEWS[k]
                if view in ("RunCoin", "RunDice") and (results := self.throws.get(self.cursor) or self.scripted_rolls.get(self.cursor)):
                    index = delivered[self.cursor]
                    if index >= len(results) or results[index] != (view, c):
                        raise Lost(f"roll contradicts the public result at {self.cursor}")
                    delivered[self.cursor] += 1
                    if self.cursor in self.throws:
                        self.public_throw = True
                        self.stats["public rolls applied"] += 1
                elif view == "RunDice":
                    hidden_dice = self.cursor
                if view in ("RunCoin", "RunDice"):
                    binary = view == "RunCoin" and a >> 6 & 63 == 1 and c in (0, 1)
                    self.rolls.append((self.cursor, 2 if binary else None, c))
                who = a if view == "RunList" else speaker if view == "RunDialog" else commander
                if view == "HandShuffle" and prior_draw is not None:
                    saved,prior_draw = prior_draw,None
                    if self.unreported_draw_order(saved,(view,a,b,c)):
                        continue
                if view == "ChainEnd":
                    self.public_decline(a, b, c)
                if view == "RunDialog" and (a,b,who) == (2,590,0):
                    eligibility.align_shown_cost(self,c)
                public.event(view, a, b, c)
                if view == "HandOpen" and b == 3 and c and public.told:
                    if self.legacy_hand_display(public.told[0]):
                        public.told.clear()
                n = len(seat.log)
                seat.event(view, a, b, c, who)
                self.trail.append((view, a, b, c))
                if public_prefix and view == "ChainEnd":
                    deck_order.observe_public(self, public_prefix)
                    public_prefix = None
                if sorted_prefix and len(self.trail) == len(sorted_prefix[-1]):
                    deck_order.observe(self, sorted_prefix)
                    sorted_prefix = None
                for row in seat.log[n:]:
                    self.check(row, (view, a, b, c), entry)
                if view in d.ASKING.values():
                    asked = e.waiting
                    callback = view, a, b, c, who
            # Consume all real events first. The engine stores just the
            # last waiting input, even in a batch with several callbacks.
            if asked and self.cursor < len(self.want) and self.want[self.cursor][0] == "HandShuffle":
                self.drawn_hand(callback, asked)
            if self.due is not None:
                self.arrange(self.due)
                self.due = None
            while self.turned:
                self.rig(self.turned.pop())
            if over:
                return None
            if asked:
                view, a, b, c, who = asked
                if view == "RunDialog" and a in d.NOTICES and not (self.room and a == 5):
                    key = self.cursor, asked, d.question_state(e)
                    if key in notices:
                        raise Lost("the engine repeated a notice without advancing")
                    notices.add(key)
                    e.respond(asked, d.unoffered(e, view, a, b, c, FIRST))
                    continue
                self.waiting = asked
                if who == self.me:  # what I am offered goes by what is so
                    self.force.rest()
                elif view == "RunDialog" and a == 3 and b == 1:
                    self.align_shown_draw()
                elif view == "RunList" and b == 6 and pending.grave_target(self):
                    self.stats["opponent target confirmed by completed link"] += 1
                return asked
