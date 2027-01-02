"""Which of the engine's cards is which: the names the ledger has are put on them, and what the log takes out of a pile lies there."""

import collections
import itertools

from ..cards import matches_listing
from ..md_prompts import CHOOSE_DECK_END, COUNTED_LIST_BASE, DECK_BOTTOM, DECK_TOP, ORDER, order_menu, order_size
from .base import CARD_TYPES, DECK, EXTRA, EXTRA_MONSTERS, FILLER, FILLERS, GRAVE, HAND, MONSTER, OUT, SLOTS, Drawn, Lost, Off
from .ledger import place
from .piles import current


class Whose:
    def cutoff(self, uid, n):
        """The most recent hidden departure at or before this checkpoint."""
        last = self.released.get(uid,0)
        previous = getattr(self,"prior_exits",{}).get(uid,())
        boundary = last if last <= n else 0
        for row in previous:
            if boundary < row <= n:
                boundary = row
        return boundary

    def used_exits(self):
        used = set(getattr(self,"released",{}).values())
        for exits in getattr(self,"prior_exits",{}).values():
            used.update(exits)
        return used

    def way(self, uid, n=None):
        """The ledger's way that this card is on by the walk here, before row n: 0 if none."""
        n = self.cursor if n is None else n
        cutoff = self.cutoff(uid,n)
        row = max((r for r in self.binds[uid] if cutoff <= r < n and self.uids[r] == uid), default=None)
        return 0 if row is None else self.book.of[self.book.about[row]]

    def real(self, uid, n=None):
        w = self.way(uid, n)
        if not w:
            return 0
        label = self.book.label(w)
        entries = getattr(getattr(self,"seat",None),"known_hand_entries",{})
        if entries and (entry := entries.get(self.book.first[w])) and entry[0] == uid:
            return entry[1]
        return label

    def free(self, uid):
        return (uid > 0 and uid & 1 == self.him and uid not in self.shown and not self.real(uid)
                and uid not in getattr(getattr(self,"seat",None),"order_pins",()))

    def enter(self, n, w, uid):
        """A card of his comes into the log: it is the one the ledger says."""
        if evidence := getattr(getattr(self,"seat",None),"known_hand_entries",{}).get(n):
            if evidence[0] != uid:
                raise Lost("known hand entry changed instance at row %d" % n)
            crossed = self.book.confirm_hand_entry(n,evidence[1],exact=self.want[n][1] == 11<<16)
            if crossed is False:
                raise Lost("known hand entry contradicts hand history at row %d" % n)
            if crossed and self.binding() is not None:
                raise Lost("known hand entry cannot bind the prior hand at row %d" % n)
        card, was = self.book.label(w), self.real(uid, n)
        if self.bind_hand_entry(n,w,uid,was):
            return
        if (
            was
            and (was != card and card or not card and (kind := self.book.must(w)) and not self.suits(was, kind))
            and (n, uid) not in self.waive
            or was
            and not card
            and (n, uid) not in self.waive
            and (
                any(
                    r[0] == "DeckShuffle" and r[1] & 1 == self.him
                    for r in self.want[max((r for r in range(n) if self.uids[r] == uid), default=0) : n]
                )
            )
        ):
            raise Drawn(uid, card, n)
        if not was and self.fourth(uid, card, n):
            raise Drawn(uid, card, n)
        self.binds[uid].add(n)
        self.bind(w, uid, was)

    def bind_hand_entry(self,n,w,uid,was):
        """A revealed selection or ordered draw is still known on entry.
        A later disclosure can refine the printing, never the card name.
        Keep this evidence in the shadow only, outside the public log.
        """
        evidence = getattr(getattr(self,"seat",None),"known_hand_entries",{}).get(n)
        if not evidence:
            return 0
        original,known = evidence
        if original != uid:
            raise Lost("known hand entry changed instance at row %d" % n)
        exact = self.want[n][1] == 11<<16
        label = self.book.label(w)
        if exact and label and label != known:
            raise Lost("revealed hand entry changed its printing at row %d" % n)
        for candidate in (was,self.shown.get(uid),label):
            if not candidate or matches_listing(known,candidate):
                continue
            if exact or not matches_listing(candidate,known):
                raise Lost("known hand entry changed name at row %d" % n)
            known = candidate
        kind = self.book.must(w)
        if kind and not self.suits(known,kind):
            raise Lost("known hand entry has a conflicting class at row %d" % n)
        self.binds[uid].add(n)
        if self.card(uid) != known:
            self.name(uid,known)
        self.seat.known_hand_entries[n] = uid,known
        self.shown[uid] = known
        return known

    def fourth(self, uid, card, n, on=None):
        """Whether a card that comes out of his deck can only be one that went back there: of no card has he more than three. on: the names so far."""
        if not card or self.want[n][0] != "CardMove" or place(self.want[n][2])[:2] != (self.him, DECK) or (n, uid) in self.waive:
            return False
        same = [u for u in self.binds if u != uid and u & 1 == self.him and (self.real(u, n) if on is None else on.get(u)) == card]
        if len(same) < 3:
            return False
        last = lambda u: next((self.want[r] for r in range(n - 1, -1, -1) if self.uids[r] == u and self.want[r][0] == "CardMove"), None)
        returned = [u for u in same if (r := last(u)) and place(r[3])[:2] == (self.him, DECK)]
        if returned and on is not None:
            # A known copy still in the pile can be exchanged with the
            # anonymous draw directly. Retain its public identity.
            deck = self.pile(self.him, DECK)
            if any(u in deck and u not in self.uids[n:self.cursor] for u in returned):
                return True
            # A later reveal of a draw can prove that an earlier returned
            # copy has already left the deck. The log up to that draw
            # does not change, nor does any choice made with it.
            self.release(returned[0], n + 1)
            on.pop(returned[0], None)
            return False
        return bool(returned)

    def loose(self, uid):
        """A card of his of which nothing is known and that no row to come has taken."""
        return self.free(uid) and uid not in self.held and self.stay.get(uid, -1) < self.cursor

    def consumed_copies(self, candidates):
        """Match every stale name to a different public exit after
        its last return. A draw may have acquired its name much later.
        No exit that led back into the deck is evidence of absence.
        """
        cards = {u: self.real(u) for u in candidates}
        if (not cards or not all(cards.values()) or any(u in self.held or u in self.public.shown[DECK][self.him]
                or self.stay.get(u, -1) >= self.cursor
                or self.card(u) != c for u, c in cards.items())):
            return {}
        place_deck = self.him, DECK
        deck = set(self.pile(*place_deck))
        if not deck.issuperset(cards):
            return {}
        used = self.used_exits()
        exits, returned, shuffled = {}, {}, -1
        for n in range(self.cursor):
            view, a, b, c, name = self.want[n]
            if view == "DeckShuffle" and a & 1 == self.him:
                shuffled = n
            if view != "CardMove" or not (u := self.uids[n]):
                continue
            if place(c)[:2] == place_deck:
                returned[u] = n
                exits.pop(u, None)
            elif (place(b)[:2] == place_deck and u not in deck and n + 1 not in used
                    and (cid := name or self.book.card(n)[0]) in cards.values()):
                exits[u] = (cid, n, shuffled)
        if not cards.keys() <= returned.keys():
            return {}
        # For a given name the latest return has the fewest possible
        # exits. Its eligible exits are a subset of every earlier one's.
        pairs = {}
        for u in sorted(cards, key=returned.get, reverse=True):
            match = next((x for x, (cid, n, shuffle) in exits.items()
                          if cid == cards[u] and returned[u] < shuffle < n), None)
            if match is None:
                return {}
            pairs[u] = exits.pop(match)[1]
        return pairs

    def release(self, uid, row):
        """End an old assignment in a hidden pile. The visible history up
        to the exit is immutable. Later observations name a new stay."""
        old = self.released.get(uid)
        if old and old != row:
            self.prior_exits.setdefault(uid,set()).add(min(row,old))
            row = max(row,old)
        self.released[uid] = row
        self.shown.pop(uid, None)
        self.told.discard(uid)
        self.held.discard(uid)
        if getattr(self,"held_by_row",None):
            self.held_by_row = {n:u for n,u in self.held_by_row.items() if u != uid}
        self.stats["copies already taken out of a hidden pile"] += 1

    def exhausted_deck(self, deck, n, end):
        """All remaining cards leave for the public graveyard together.

        Reserve distinct exits for stale returns before allocating any
        displayed row. The last return has the fewest possible later exits,
        so retain it first. Never move an existing graveyard instance.
        """
        p = self.him
        if len(deck)<2 or n+len(deck)>end:
            return
        rows = self.want[n:n+len(deck)]
        start = place(rows[0][3])[2]
        if any(r[:3]!=["CardMove",0,p | DECK<<1] or not r[4]
               or r[3] != p | GRAVE<<1 | (start+i)<<6 | 1<<14 for i,r in enumerate(rows)):
            return
        if (len(set(deck))!=len(deck) or self.reserved_order() or self.public.shown[DECK][p]
                or any(not u or u&1!=p or u in self.held or self.stay.get(u,-1)>=self.cursor
                       or u in self.shown or not self.real(u) or self.real(u)!=self.card(u) for u in deck)
                or any((r[0]=="CardMove" and any(place(a)[:2]==(p,DECK) for a in r[2:4]))
                       or (r[0]=="DeckShuffle" and r[1]&1==p) for r in self.want[self.cursor:n])):
            return
        surplus = collections.Counter(map(self.card,deck))-collections.Counter(r[4] for r in rows)
        if not surplus:
            return
        returns = {self.uids[i]:i for i in range(self.cursor) if self.want[i][0]=="CardMove"
                   and place(self.want[i][3])[:2]==(p,DECK)}
        stale = []
        for name,count in surplus.items():
            candidates = [u for u in deck if self.card(u)==name and u in returns
                          and returns[u]>=self.released.get(u,0)]
            if len(candidates)<count:
                return
            stale.extend(sorted(candidates,key=returns.get)[:count])
        pairs = self.consumed_copies(stale)
        for uid,exit_row in pairs.items():
            self.release(uid,exit_row+1)
            self.name(uid,MONSTER)

    def available(self, xs, zone, unseen=False):
        """When a required card is missing from a full pile, look for
        a returned copy that has since left under another UID. A card
        shown by a list can leave the same way. Public, face-up Extra
        Deck cards are never interchangeable with those copies."""
        pile = self.him, zone
        possible = None
        used = self.used_exits()
        for uid in xs:
            if uid in self.held or self.stay.get(uid, -1) >= self.cursor:
                continue
            card = self.card(uid)
            back = next((i for i in range(self.cursor - 1, -1, -1)
                         if self.uids[i] == uid and self.want[i][0] == "CardMove" and place(self.want[i][3])[:2] == pile), -1)
            if back < 0 and uid not in self.shown:
                continue
            for i in range(self.cursor - 1, back, -1):
                view, _, src, _, cid = self.want[i]
                if view != "CardMove" or place(src)[:2] != pile or self.uids[i] == uid or zone == EXTRA and src >> 14 & 1:
                    continue
                if i + 1 in used:
                    continue
                observed, w = self.book.card(i)
                if (cid or observed) == card:
                    self.release(uid, i + 1)
                    return uid
                if unseen and possible is None and not (cid or observed) and w and (not self.book.must(w) or self.suits(card, self.book.must(w))):
                    possible = uid, i + 1
        if possible:
            self.release(*possible)
            return possible[0]
        return 0

    def bind(self, w, uid, was=0):
        card, kind, now = self.book.label(w), self.book.must(w), self.card(uid)
        if card:
            self.told.add(uid)
            if now != card:
                self.name(uid, card)
                if (n := self.tributes(uid)) is not None:
                    self.tributed.append((n, uid))
        elif kind and not self.suits(now, kind) or not was and (uid in self.told or kind and now != FILLER[kind]):
            self.told.discard(uid)
            self.name(uid, FILLER[kind or "m"])

    def tributes(self, uid):
        """The first row of the Tributes for a monster of his that was Set with some and lies so still: what they were, its card takes down then, if
        it is of those that do (taken_down)."""
        n = next((n for n in range(self.cursor - 1, -1, -1) if self.uids[n] == uid and self.want[n][0] == "CardMove"), None)
        if n is None or self.want[n][1] >> 16 & 255 != 5 or place(self.want[n][3])[1] > 6:
            return None
        k = n
        while k and self.want[k - 1][0] == "CardMove" and self.want[k - 1][1] >> 16 & 255 in (0, 8):
            k -= 1
        return k if k < n else None

    def bindall(self):
        """Every card of his that has come so far gets the name the ledger has for it now. The row of one that cannot, as it was known as another
        before: from there it is to be gone again."""
        self.tributed, self.cause = [], "bound otherwise"
        n = self.binding()
        if n is None:
            for k, uid in tuple(self.tributed):
                self.taken_down(k, uid)
        return n

    def tribute_route(self, k, n):
        """The recorded Set command and replies up to the public placement.

        A saved material selector already contains the UID that initiated
        the action. A later hand disclosure can change that UID. Always
        begin at the hand command so the engine produces its own new prompt.
        """
        route = []
        for point in reversed(self.stack):
            if point.cursor > n:
                continue
            if point.cursor < k or not point.waiting or len(point.waiting) != 5 or not 1 <= point.n <= len(point.ways):
                break
            calls = point.ways[point.n - 1]
            if not calls or point.waiting[-1] != self.him:
                break
            route.append((point, calls))
            if point.waiting[:2] == ("WaitInput", 2):
                if (point.cursor == k and len(calls) == 1 and len(calls[0]) == 5
                        and calls[0][:3] == ("DuelComDoCommand", self.him, HAND)
                        and calls[0][4] == 6 and calls[0][3] == place(self.want[n][2])[2]):
                    return route[::-1]
                break
        return []

    def tribute_count(self, route, n, uid):
        move = self.want[n]
        old, dest = place(move[2]), place(move[3])
        if (not route or old[:2] != (self.him, HAND) or dest[0] != self.him or dest[1] >= 7
                or dest[2] or move[1] >> 16 & 255 != 5):
            return None
        if self.uid(*old) != uid:
            return None
        # A selector keeps the same callback as each Tribute is picked.
        # Require the current command bit AND the original paid instance.
        first = route[0][0].cursor
        released = {place(self.want[i][2]): self.uids[i] for i in range(first, n)
                    if self.want[i][0] == "CardMove" and self.want[i][1] >> 16 & 255 == 8}
        for point, calls in route:
            if point.cursor != self.cursor or not self.waiting or len(calls) != 1:
                return None
            call = calls[0]
            kind = point.waiting[:2]
            if kind == ("WaitInput", 7):
                if (self.waiting != ("WaitInput", 7, uid, point.waiting[3], self.him)
                        or calls != [("DuelComDoCommand", *dest, 12)]):
                    return None
            elif self.waiting != point.waiting:
                return None
            elif kind == ("WaitInput", 8):
                if len(call) != 5 or call[0] != "DuelComDoCommand" or call[4] != 12:
                    return None
                slot = call[1:4]
                paid = released.pop(slot, 0)
                if not paid or slot[1] >= 7 or slot[2] or self.uid(*slot) != paid:
                    return None
            elif kind == ("RunDialog", 3):
                if call not in (("DuelDlgSetResult", 0), ("DuelDlgSetResult", 1)):
                    return None
            elif kind != ("WaitInput", 2):
                return None
            if kind[0] == "WaitInput" and not self.e("DuelComGetCommandMask", *call[1:4]) & (1 << call[4]):
                return None
            self.go(calls)
            if self.cursor > n:
                if self.uids[n] != uid or self.uid(*dest) != uid:
                    return None
                return self.word(self.zone(*dest[:2]) + 12).value
        return None

    def taken_down(self, k, uid):
        """A monster of his that was Set with Tributes is known now: that step is done again aside, and how many of them are what it asks for, which
        is all its card takes down then, is written where it lies."""
        stack = self.stack
        n = next(n for n in range(self.cursor - 1, -1, -1) if self.uids[n] == uid and self.want[n][0] == "CardMove")
        route, count = self.tribute_route(k, n), None
        try:
            if route:
                with self.replay_from(route[0][0]):
                    count = self.tribute_count(route, n, uid)
        except (Lost, Drawn, Off) as error:
            if self.say:
                self.say("Tribute Set no longer matches", str(error))
        if count is None:
            self.stats["Tributes not known any more"] += 1
            return
        self.stats["Tributes counted afterwards"] += 1
        previous = None
        for p in stack:
            for at in [self.zone(self.him, z) for z in range(7)] if p.cursor > n else ():
                if p.low[at + 3] == uid >> 1 and p.low[at + 2] & 1 == uid & 1 and p.low[at : at + 2] != bytes(2):
                    # A later, independent counter change supersedes the
                    # initial value, even if the count eventually returns.
                    value = p.low[at + 12 : at + 14]
                    if previous is not None and previous != value:
                        return
                    previous = value
                    p.low[at + 12 : at + 14] = count.to_bytes(2, "little")
                    break
        self.back(stack[-1])

    def instead(self, n, uid, card):
        """The card that came out of a pile of his at row n was not the one that came here: another one of that pile, of which nothing is known or
        which has that name. Nobody could tell them apart, so the two change places in the states kept. Its unique id, 0 if there is none."""
        z = place(self.want[n][2])[1] if self.want[n][0] == "CardMove" else None
        if z not in (DECK, EXTRA) or self.cursor != self.stack[-1].cursor:
            return 0
        gone = set(self.uids[n : self.cursor])
        if z == DECK:
            # An exit from a witnessed prefix cannot be reassigned
            # to another copy. Keep a still-reserved copy in its place.
            shown = self.reserved_order()
            if uid in shown or any(k <= n and any(u == uid for u,_ in prefix)
                                  for k,(_,prefix,_,_) in getattr(getattr(self,"seat",None),"deck_orders",{}).items()):
                return 0
            gone.update(shown)
        some = [u for u in self.pile(self.him, z) if u not in gone]
        two = (next((u for u in some if self.card(u) == card), 0) if card else 0) or next((u for u in some if self.loose(u)), 0)
        if not two:
            return 0
        for p in self.stack:
            if p.cursor > n:
                self.exchange_history(p, uid, two, n)
        self.binds[uid] = {r for r in self.binds[uid] if r < n}
        self.stats["another card of the pile had come"] += 1
        self.back(self.stack[-1])
        return two

    def binding(self):
        on = {}
        first, uids = self.book.first, self.uids
        for w in range(1, len(first)):
            n = first[w]
            if n >= self.cursor or not (uid := uids[n]) or uid & 1 != self.him:
                continue
            if n < self.cutoff(uid,self.cursor):
                continue
            # A hidden exit may re-use a physical slot that once held a
            # known card. The old name ends at that exit, even if the new
            # card has only a class and is returned face down a second time.
            was = 0 if (n, uid) in self.waive else on.get(uid, 0)
            card, kind = self.book.label(w), self.book.must(w)
            if known := self.bind_hand_entry(n,w,uid,was):
                on[uid] = known
                continue
            if (
                was
                and (card and was != card or not card and kind and not self.suits(was, kind))
                or card
                and not was
                and self.fourth(uid, card, n, on)
            ):
                if not (two := self.instead(n, uid, card)):
                    return n
                entry = self.rebound_monster(n, uid, two, self.uids[:self.cursor])
                if any(link["uid"] in (uid, two) for link in self.public.chain):
                    # Slots have already been rebound. An activation in
                    # progress still refers to the old UID until the chain
                    # is rebuilt from its own first public event.
                    start = self.begin(self.cursor)
                    if n < start < self.cursor:
                        return start if entry is None else min(start, entry)
                if entry is not None:
                    return entry
                uid, was = two, on.get(two, 0)
            self.binds[uid].add(n)
            self.bind(w, uid, was)
            on[uid] = card or was
        return None

    def ready(self, end):
        """What the cards he uses up to that row need to be used lies where nobody sees it, before it is come to: the log names what was fetched only
        later."""
        piles = {z: self.pile(self.him, z) for z in (DECK, EXTRA, HAND)}
        here = {
            z: collections.Counter(
                self.first(self.card(u)) for i, u in enumerate(piles[z]) if z == DECK or not self.e("DuelGetCardFace", self.him, z, i) & 255
            )
            for z in (DECK, EXTRA)
        }  # a Pendulum Monster that lies there face-up is no other copy
        for n in range(self.cursor, end):
            view, a, b, c, card = self.want[n]
            if view != "CardMove" or not card:
                continue
            (p, z, _), (q, y, _) = place(b), place(c)
            card = self.first(card)
            if p == self.him and z in here and not (z == EXTRA and b >> 14 & 1):
                if here[z][card]:
                    here[z][card] -= 1
                elif uid := next((u for u in piles[z] if self.loose(u) and self.card(u) in FILLERS), 0):
                    self.name(uid, card)
                    piles[z].remove(uid)
                    self.stats["laid out as the log has it"] += 1
            if q == self.him and y in here and not (y == EXTRA and c >> 14 & 1):
                here[y][card] += 1

    def deep(self, deck, since, row):
        """The cards of his deck that no draw between two rows of the log takes, the lowest first."""
        taken = (r[0] == "CardMove" and r[1] >> 16 & 255 == 9 and place(r[2])[:2] == (self.him, DECK) for r in self.want[since:row])
        return deck[sum(taken) :][::-1]

    def reserve(self,n,uid):
        """One disclosure reserves one local instance. Re-evaluating
        the same row after a shuffle must not reserve an additional
        copy. A different disclosure can still require the old one."""
        if not hasattr(self,"held_by_row"):
            self.held_by_row = {}
        old = self.held_by_row.get(n)
        self.held_by_row[n] = uid
        if old and old != uid and old not in self.held_by_row.values():
            self.held.discard(old)
        self.held.add(uid)

    def stock(self, end):
        """What the log takes out of his deck and his Extra Deck, or shows there, up to that row lies there: cards nobody knows are named so."""
        # A short check can revisit the first of several outstanding
        # exits after a shuffle. Reassign the already observed suffix
        # together, so two departures cannot reserve the same copy.
        plan = getattr(self,"held_by_row",None)
        if plan and max(plan) >= self.cursor:
            end = min(len(self.want),max(end,max(plan)+1))
            self.held_by_row = {n:u for n,u in plan.items() if n < self.cursor}
            self.held.difference_update(set(plan.values()) - set(self.held_by_row.values()))
        wide = False
        piles, him, back, series = (
            {},
            self.him,
            collections.Counter(),
            set(),
        )  # back: the cards that will have gone back there by then; series: those shown one after another are several
        exposed = {z: {i: u for u, i in self.public.shown[z][him].items()} for z in (DECK, EXTRA)}
        extra_disclosures = set(exposed[EXTRA].values())
        pinned = self.reserved_order()
        for n in range(self.cursor, end):
            view, a, b, c, card = self.want[n]
            if view == "DeckShuffle" and a & 1 == him:
                exposed[DECK].clear()
            if view == "CardMove":
                if place(c)[:2]==(him,EXTRA):
                    extra_disclosures.clear()
                for player, zone, _ in (place(b), place(c)):
                    if player == him and zone in exposed:
                        exposed[zone].clear()
            if view != "CardLockon" or c != 2 or n and self.want[n - 1][:4] == [view, a, b, c]:
                series.clear()
            if n in self.widened:
                back.clear()  # the engine finds none there: what goes back in this link is not what it takes out
                wide = True
            wide = wide and view != "ChainEnd"
            if view == "CardMove":
                p, z, i = place(b)
                if card and not wide and place(c)[0] == him and (place(c)[1] == DECK or place(c)[1] == EXTRA and not c >> 14 & 1):
                    back[place(c)[1], card] += 1
                if p != him or z not in (DECK, EXTRA) or b >> 14 & 1 or a >> 16 & 255 == 9:
                    continue  # which card is drawn is not chosen
                w = self.book.of[self.book.about[n]]
                card = self.book.label(w) or FILLER.get(self.book.must(w), 0)
                if back[z, card]:
                    back[z, card] -= 1
                    continue
            elif view == "CardLockon" and c == 2 and a & 1 == him:
                p, z = him, b & 255
                if z == EXTRA and card not in EXTRA_MONSTERS:
                    continue
            elif view == "RunDialog" and b == 5 and a & 1 == him:
                p, z = him, DECK  # a name he declares is one the engine lists, as he has such a card there
            else:
                continue
            if back[z, card]:
                continue
            if not card or z not in (DECK, EXTRA):
                continue
            if (p, z) not in piles:
                piles[p, z] = [u for i, u in enumerate(self.pile(p, z)) if z != EXTRA or not self.e("DuelGetCardFace", p, z, i) & 255]
                if z == DECK and view == "CardMove" and place(c)[:2] == (him,GRAVE):
                    self.exhausted_deck(piles[p,z],n,end)
            # Both hidden piles assign an ordinal to each disclosure.
            # Another ordinal always needs a distinct instance, even
            # when an older copy of this name is in the same group.
            revealed = exposed[z]
            used = set(revealed.values()) if view == "CardLockon" else set()
            if used and b >> 8 in revealed:
                continue
            xs = [u for u in (self.deep(piles[p, z], self.cursor, n) if z == DECK else piles[p, z]) if u not in series and u not in used]
            if z == EXTRA and view == "CardMove":
                # Reserve a publicly identified return before a same-name
                # provisional slot. The latter can still cover a later
                # disclosure when the entire hidden pile leaves together.
                xs.sort(key=self.free)
            uid = next((u for u in xs if self.card(u) == card), 0)
            if uid and z==EXTRA and view=="CardMove" and self.free(uid):
                # Prefer an earlier disclosure only among anonymous
                # exact matches. Never reorder other fallback candidates.
                uid = next((u for u in xs if u in extra_disclosures and self.free(u)
                            and self.card(u)==card),uid)
            if not uid and z == EXTRA and view in ("CardMove", "CardLockon") and self.first(card) != card:
                # A displayed list may use the common name for every
                # illustration. A reveal or exit fixes the artwork of
                # a remaining copy before the engine builds the menu.
                uid = next((u for u in xs if self.shown.get(u) == self.card(u) == self.first(card)), 0)
                if uid:
                    self.name(uid, card)
                    self.shown[uid] = card
                    self.stats["extra artwork identified"] += 1
            if not uid:
                if z == DECK and pinned:
                    # Equality above may reuse this exact printing.
                    # Nothing below may rename or release it.
                    xs = [u for u in xs if u not in pinned]
                uid = next((u for u in xs if self.loose(u) and self.card(u) in FILLERS), 0) or next((u for u in xs if self.loose(u)), 0)
                if not uid and z==EXTRA and view=="CardMove" and self.restored_extra(n):
                    uid = next((u for u in xs if u not in self.held and self.card(u)==card),0)
                if not uid:
                    uid = self.available(xs, z, unseen=True)
                if not uid and z == DECK:  # one that a list once showed there may have left it unseen since
                    wants = {r[4] for r in self.want[n:end]}
                    gone = [u for u in xs if u in self.shown and u not in self.held]
                    uid = next((u for u in gone if self.shown[u] not in wants), 0) or next(iter(gone), 0)
                    if uid:
                        del self.shown[uid]
                        self.stats["cards shown before that are gone"] += 1
                if not uid and z == EXTRA:  # a list showed it there, and by the shadow it was banished face-down since, unseen: it was another one
                    was = next((u for i, u in enumerate(self.pile(him, OUT)) if self.card(u) == card and u in self.shown and not self.up(him, i)), 0)
                    wants = {r[4] for r in self.want[n:end]}
                    near = [u for u in xs if u in self.shown and u not in self.held] if was else []
                    uid = next((u for u in near if self.shown[u] not in wants), 0) or next(iter(near), 0)
                    if uid:
                        self.name(was, self.shown[uid])
                        self.shown[was], self.shown[uid] = self.shown[uid], card
                        self.stats["another card was banished unseen"] += 1
                if not uid:
                    self.stats["no card left to name"] += 1
                    continue
                self.name(uid, card)
            self.reserve(n,uid)
            series.add(uid)
            if view == "CardLockon":
                revealed[b >> 8] = uid
                if z == EXTRA:
                    if len(revealed)==1:
                        extra_disclosures.clear()
                    extra_disclosures.add(uid)
            if view == "CardMove":
                piles[p, z].remove(uid)
                if z==EXTRA:
                    extra_disclosures.discard(uid)

    def repeated_display_order(self, items):
        """Two adjacent links can show the same prefix, with an order
        choice between them. Display ordinals survive that choice. Map
        those public ordinals back to the offered instances exactly once."""
        from .piles import resolving_link

        p,at,n = self.him,self.cursor,len(items)
        if (self.waiting[:2] != ("RunList",p) or self.waiting[3:] != (0,p)
                or not order_menu(self.waiting[2],self.public.said)
                or not order_size(self.waiting[2],n) or n < 2 or self.next >= len(self.asked)
                or self.e.waiting != self.waiting
                or any(len(x)!=6 or x[2]!=DECK or type(x[1]) is not int or x[1]<=0 or x[1]&1!=p
                       or type(x[4]) is not int or x[4]&0x803F!=4 for x in items)
                or not (link := resolving_link(self.public,p)) or link[2] < 2):
            return None
        cards = [x[:3] for x in items]
        first,second = at-n-2,at+3
        end = self.asked[self.next]["end"]
        if (first < 0 or self.next and self.asked[self.next-1]["end"] > first
                or not second+n < end <= len(self.want)):
            return None
        lower,active = self.public.chain[link[2]-2:link[2]]
        player,z,number,mid = link
        below = [player,z,number-1,mid]
        step = ["ChainStep",player,z,0,mid]
        if (not active.get("effect") or any(active.get(k) != lower.get(k) for k in ("player","zone","card","effect"))
                or not active.get("uid") or not lower.get("uid") or self.uids[first] != active["uid"]
                or self.want[first:first+2] != [["ChainRun",*link],step]
                or self.want[at:second] != [["ChainEnd",*link],["ChainRun",*below],step]
                or self.want[second+n] != ["ChainEnd",*below]):
            return None
        shown = self.public.shown[DECK][p]
        prefix = self.uids[first+2:at]
        menu = {u:i for i,(_,u,_) in enumerate(cards)}
        if (len(menu) != n or len(shown) != n or set(menu) != set(prefix) or set(menu) != set(shown)
                or set(shown.values()) != set(range(n)) or self.pile(p,DECK)[:n] != prefix
                or any(not u or u&1!=p or zone!=DECK or not name or not matches_listing(self.card(u),name)
                       for name,u,zone in cards)):
            return None
        indices = {}
        for row,u in zip(self.want[first+2:at],prefix):
            if row != ["CardLockon",p,DECK | shown[u]<<8,2,self.card(u)]:
                return None
            indices[shown[u]] = u
        order = []
        for row in self.want[second:second+n]:
            index = row[2] >> 8
            if (not (u := indices.pop(index,None))
                    or row != ["CardLockon",p,DECK | index<<8,2,self.card(u)]):
                return None
            order.append(menu[u])
        return order

    def displayed_prefix(self,begin,end,p):
        """Certify one new display, its chain and the entire disposition
        of that group before using any ordinal. A search is not a sort."""
        if begin<4:
            return None
        action,opened,run,step = self.want[begin-4:begin]
        key = run[1:]
        if (run[0]!="ChainRun" or run[1]!=257*p or run[3]!=1 or not run[4]
                or opened!=["ChainSet",*key] or step!=["ChainStep",run[1],run[2],0,run[4]]
                or action[0]!="CardHappen" or place(action[1])[:2]!=(p,run[2])
                or action[4]!=run[4] or not action[3]>>16):
            return None
        group = []
        i = begin
        while i<end and self.want[i][0]=="CardLockon":
            row = self.want[i]
            if row[1]!=p or row[2]&255!=DECK or row[3]!=2 or not row[4]:
                return None
            group.append(row)
            i += 1
        if (i>=end or not group or len({r[2] for r in group})!=len(group)):
            return None
        closing = ["ChainEnd",*key]
        if self.want[i] in (["RunDialog",p,4,DECK_TOP,0],["RunDialog",p,4,DECK_BOTTOM,0]):
            if i+1<end and self.want[i+1]==closing:
                return group,i+2,self.want[i][3]==DECK_BOTTOM
            return None
        # A complete excavation can instead summon members and banish
        # the remainder face down. Those backs reveal only their count.
        remaining = collections.Counter(r[4] for r in group)
        destinations = set()
        while i+2<end and self.want[i][:3]==["CardMove",3<<16,p | DECK<<1]:
            move,summon,success = self.want[i:i+3]
            dst,mid = move[3:]
            who,z,index = place(dst)
            if (who!=p or z>=7 or index or dst>>14 not in (1,3) or z in destinations
                    or not remaining[mid] or summon!=["RunSpSummon",dst,0,0,mid]
                    or success!=["CutinSuccess",p,0,132,mid]):
                return None
            destinations.add(z)
            remaining[mid]-=1
            i+=3
        unseen = sum(remaining.values())
        if not destinations or i+unseen>=end:
            return None
        if not unseen:
            # All shown cards became monsters in this same link. The
            # second display still binds only their public prefix.
            if len(destinations)>=2 and self.want[i]==closing:
                return group,i+1,False
            return None
        first = place(self.want[i][3])[2]
        for offset in range(unseen):
            row = self.want[i]
            if (row[:3]!=["CardMove",0,p | DECK<<1] or place(row[3])!=(p,OUT,first+offset)
                    or row[3]>>14 or row[4]):
                return None
            i+=1
        if i+2<end and self.want[i][0]=="LifeDamage":
            hit = self.want[i]
            if (hit[1]!=p or hit[2]>=0 or hit[3:]!=[769,0]
                    or self.want[i+1]!=["LifeDamage",p,hit[2],768,0]):
                return None
            i+=2
        if self.want[i]==closing:
            return group,i+1,False

    def disclosed_order(self,items):
        """One uninterrupted deck can be displayed again by a later
        link. Bind only the prefix revealed again by the same ordinals.
        Keep the unknown suffix in its original relative order."""
        from .piles import resolving_link
        p,at,n = self.him,self.cursor,len(items)
        if (self.waiting!=self.e.waiting or self.waiting!=("RunList",p,n+COUNTED_LIST_BASE,0,p)
                or not order_size(self.waiting[2],n) or n<2 or self.next>=len(self.asked)
                or not order_menu(self.waiting[2],self.public.said)
                or not (link:=resolving_link(self.public,p)) or link[2]!=1):
            return None
        q = self.asked[self.next]
        end = q["end"]
        if not q.get("said") or not n+2<=at<end<=len(self.want) or self.want[at]!=["ChainEnd",*link]:
            return None
        packet = q["said"][0]
        facts = packet["facts"]
        base = facts.get("log_at")
        direction = self.want[at-1]==["RunDialog",p,4,DECK_TOP,0]
        start = at-n-int(direction)-2
        if (type(base) is not int or not 0<=base<=start or facts.get("log")!=self.want[base:end]
                or facts.get("ask")!=q["ask"] or packet["frame"]["board"].get("my_player")!=self.me
                or self.next and self.asked[self.next-1]["end"]>start
                or self.want[start:start+2]!=[["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]
                or not self.uids[start] or self.uids[start]!=self.public.chain[0].get("uid")):
            return None
        shown = self.public.shown[DECK][p]
        group = self.uids[start+2:start+n+2]
        if (not all(group) or len(set(group))!=n or self.pile(p,DECK)[:n]!=group
                or set(group)!=set(shown) or set(shown.values())!=set(range(n))
                or any(len(x)!=6 or x[2]!=DECK or type(x[1]) is not int or x[1]<=0 or x[1]&1!=p
                       or type(x[4]) is not int or x[4]&0x803f!=4 for x in items)):
            return None
        menu = {x[1]:i for i,x in enumerate(items)}
        if len(menu)!=n or set(menu)!=set(group):
            return None
        by_number = {}
        for j,u in enumerate(group,start+2):
            number = shown[u]
            if (self.want[j]!=["CardLockon",p,DECK | number<<8,2,self.card(u)]
                    or not matches_listing(self.card(u),items[menu[u]][0])):
                return None
            by_number[number] = u
        ordered = []
        i = at+1
        while i<end:
            event,a,b,c,mid = self.want[i]
            if (event in ("TurnChange","DuelEnd") or event=="DeckShuffle" and a&1==p
                    or event=="CardMove" and (p,DECK) in (place(b)[:2],place(c)[:2])):
                break
            if event!="CardLockon" or (a&1,b&255)!=(p,DECK):
                i += 1
                continue
            reveal = self.displayed_prefix(i,end,p)
            if not reveal:
                return None
            group_rows,i,below = reveal
            for row in group_rows:
                number = row[2]>>8
                u = by_number.pop(number,None)
                if u is None or row[4]!=self.card(u):
                    return None
                ordered.append(u)
                if len(ordered)==n:
                    break
            if len(ordered)==n or not below:
                break
        if ordered:
            return [menu[u] for u in ordered+[u for u in group if u not in ordered]]

    def ordered_own_deck(self, request):
        """An earlier sort of our own main deck cannot invalidate the
        other deck's order. Use only its first, still-unanswered menu."""
        return self.ordered_deck(request,self.me)

    def ordered_deck(self,request,owner,*,remainder=False):
        """Recognize an observed ordering boundary without reading any
        answer. Assignment of actual slots requires the live menu too."""
        if (not request.get("said") or request.get("ask",[])[:2]!=["RunList",self.me]
                or owner not in (self.me,self.him)):
            return False
        packet = request["said"][0]
        facts,frame = packet["facts"],packet["frame"]
        choices = frame.get("choices") or ()
        n = len(choices)
        kind = frame.get("subtype")
        return bool(request["ask"] == ["RunList",self.me,kind,0]
                    and order_size(kind,n,remainder=remainder and owner==self.me)
                    and facts.get("ask") == request["ask"] and facts.get("said") == dict(text=ORDER,mix=[])
                    and frame.get("window") == "RunList" and frame.get("subtype") == kind
                    and frame.get("board",{}).get("my_player") == self.me and n <= frame["board"]["counts"][owner][DECK]
                    and frame.get("selection") == dict(min=n,max=n,count=n,multi=True,picked=[])
                    and all(r.get("api") == "pick" and r.get("args") == [i]
                            and r.get("own_deck_candidate") is (owner==self.me)
                            and type(r.get("card_id")) is int and r["card_id"] in CARD_TYPES
                            and r["card_id"] not in EXTRA_MONSTERS
                            and (r.get("candidate_pile") is None or owner==self.me and r.get("candidate_pile")==[owner,DECK])
                            and r.get("candidate_slot") is None and r.get("origin") is None
                            for i,r in enumerate(choices)))

    def opposing_order_link(self, q, items, menu):
        """Identify the same own-side order of the other deck in both views."""
        from .piles import resolving_link

        link = resolving_link(self.public,self.me)
        frame,facts = q["frame"],q["facts"]
        rows,n = frame["choices"],len(items)
        chain = facts.get("chain",())
        if (not link or not order_size(self.waiting[2],n) or self.waiting[3:] != (0,self.me)
                or not order_menu(self.waiting[2],facts.get("said")) or self.public.said != facts["said"]
                or frame.get("window") != "RunList" or frame.get("subtype") != self.waiting[2]
                or frame["board"].get("my_player") != self.me
                or len(chain) != len(self.public.chain)
                or any(a.get(k) != b.get(k) for a,b in zip(chain,self.public.chain)
                       for k in ("number","player","zone","card","effect","state"))
                or facts.get("resolving") != link[2] or facts.get("ask") != list(self.waiting[:4])
                or (menu["multi"],menu["min"],menu["max"]) != (1,n,n) or len(rows) != n
                or frame.get("selection") != dict(min=n,max=n,count=n,multi=True,picked=[])
                or any(len(x)!=6 or x[2]!=DECK or type(x[1]) is not int or x[1]<=0 or x[1]&1!=self.him
                       or type(x[4]) is not int or x[4]&0x803F!=0x8004 for x in items)
                or any(r.get("api")!="pick" or r.get("args")!=[i] or r.get("own_deck_candidate") is not False
                       or type(r.get("card_id")) is not int or r["card_id"] not in CARD_TYPES
                       or r["card_id"] in EXTRA_MONSTERS
                       or any(r.get(k) is not None for k in ("candidate_slot","candidate_pile","origin"))
                       for i,r in enumerate(rows))):
            return
        return link

    def pending_order(self):
        """Our verified view of the other deck, before the order takes effect."""
        if (not getattr(self,"waiting",None) or self.waiting[:2] != ("RunList",self.me)
                or not order_menu(self.waiting[2],self.public.said) or not self.next or not self.cursor
                or self.waiting != self.e.waiting or self.want[self.cursor-1][:3] != ["RunDialog",self.me,4]
                or self.want[self.cursor-1][3:] not in ([DECK_TOP,0],[DECK_BOTTOM,0])):
            return
        request = self.asked[self.next-1]
        q = request["said"][0]
        menu = self.e.list()
        items = menu["items"]
        if (request["end"] != self.cursor or request["ask"] != list(self.waiting[:4])
                or q["facts"].get("log_at") != self.cursor-1
                or q["facts"].get("log") != [self.want[self.cursor-1]]
                or not self.opposing_order_link(q,items,menu)
                or any(row["card_id"] != x[0] or not matches_listing(self.card(x[1]),x[0])
                       for x,row in zip(items,q["frame"]["choices"]))):
            return
        prefix = tuple((x[1],self.card(x[1])) for x in items)
        deck = self.pile(self.him,DECK)
        if (len({u for u,_ in prefix}) == len(prefix) and [u for u,_ in prefix] == deck[:len(prefix)]
                and q["frame"]["board"]["counts"][self.him][DECK] == len(deck)):
            return prefix

    def remember_order(self, calls):
        """Only our submitted permutation can pin the next top or bottom."""
        if not calls or not (prefix := self.pending_order()):
            return
        n = len(prefix)
        last = self.asked[self.next-1]["said"][-1]
        row = last.get("row")
        choices = last["frame"]["choices"]
        if (type(row) is not int or not 0 <= row < len(choices) or choices[row]["api"] != "multi"
                or len(calls) != n+1 or calls[-1] != ("DuelListSetIndex",n)):
            return
        order = [c[1] for c in calls[:-1] if len(c) == 3]
        if (any(type(i) is not int for i in order) or sorted(order) != list(range(n))
                or choices[row]["args"] != order
                or calls[:-1] != [("DuelListSetCardExData",i,j) for j,i in enumerate(order,1)]):
            return
        below = self.want[self.cursor-1][3] == DECK_BOTTOM
        self.seat.deck_orders[self.cursor] = (self.next-1, prefix, below, tuple(order))
        self.seat.order_pins.update(u for u,_ in prefix)

    def reserved_order(self):
        """Only displayed instances still in this deck on this branch."""
        active = getattr(getattr(self,"seat",None),"order_pins",())
        pending = self.pending_order()
        return set(active).union(u for u,_ in pending) if pending else active

    def display_only(self, request):
        """A read-only panel may inherit the preceding sort's wording.
        No ordering is submitted when the panel is acknowledged."""
        view = ["RunList",self.me,5,0]
        if request.get("ask")!=view or len(request.get("said",()))!=1:
            return False
        packet, = request["said"]
        frame,calls = packet["frame"],packet.get("calls")
        return (packet["facts"].get("ask")==view and packet.get("unoffered")==view
                and frame.get("window")=="RunList" and frame.get("subtype")==5
                and frame.get("selection") is None and frame.get("choices")==[]
                and "row" not in packet and "copies" not in packet
                and (calls==[] or getattr(self,"room",False) and calls==[["DuelDlgSetResult",0]]
                     and type(calls[0][1]) is int))

    def retained_deck_order(self,p,deck,names,point):
        """Separate the pinned ends of a deck from its unknown middle.
        The initial deal is a boundary just like a later shuffle. An
        observed draw removes a known top, never a known bottom."""
        start = next((i for i in range(self.cursor-1,-1,-1)
                      if self.want[i] in (["DeckShuffle",p,0,0,0],["DuelStart",0,0,0,0])),None)
        if start is None or start > point.cursor or (start == point.cursor and
                self.want[start] != ["DeckShuffle",p,0,0,0]):
            return None
        witnessed = getattr(getattr(self,"seat",None),"deck_orders",{})
        orders = {}
        for j,r in enumerate(self.asked):
            k = r["end"]
            if (start < k < self.cursor and r["ask"][0]=="RunList"
                    and (r["said"][0]["facts"].get("said") or {}).get("text")==ORDER):
                if p == self.him and (self.display_only(r) or self.ordered_own_deck(r)):
                    continue
                if p != self.him or k not in witnessed or witnessed[k][0] != j or k >= point.cursor:
                    return None
                orders[k] = witnessed[k][1:]
        # An ordinal identifies a displayed object until the next
        # movement. It is not a deck index. Keep confirmed names by
        # instance across movements, independently of that ordinal.
        zone = p,DECK
        size = len(deck) + sum(int(place(b)[:2]==zone)-int(place(c)[:2]==zone)
                               for view,_,b,c,_ in self.want[start+1:self.cursor] if view=="CardMove")
        if size < 0:
            return None
        top,bottom,retained,departed,display = [],[],{},{},{}
        entries = getattr(getattr(self,"seat",None),"known_hand_entries",{})
        for k in range(start+1,self.cursor):
            if k in orders:
                prefix,below,order = orders[k]
                group = [u for u,_ in prefix]
                if (len(prefix)+len(bottom)>size or group[:len(top)]!=top[:len(group)]
                        or any(u in departed or u in bottom or retained.get(u,mid)!=mid for u,mid in prefix)):
                    return None
                retained.update(prefix)
                top = top[len(prefix):]
                placed = [group[i] for i in order]
                if below:
                    bottom.extend(placed)
                else:
                    top[:0] = placed
            view,a,b,c,mid = self.want[k]
            reveal = view=="CardLockon" and (a&1,b&255)==(p,DECK)
            if not reveal and (view!="CardMove" or (p,DECK) not in (place(b)[:2],place(c)[:2])):
                continue
            u = self.uids[k]
            if k>=point.cursor or not u or u&1 != p:
                return None
            if reveal:
                slot = b>>8
                if (a!=p or c!=2 or not mid or not 0<=slot<size or u in bottom or u in departed
                        or display.get(u,len(display))!=slot or retained.get(u,mid)!=mid):
                    return None
                display[u],retained[u] = slot,mid
                continue
            display.clear()
            if place(c)[:2] == zone:
                if a & 1<<25:
                    # A publicly identified card returned to the top must
                    # stay above the unknown middle until displaced. An
                    # ordinary return to a shuffled deck has no such pin.
                    owner,source,_ = place(b)
                    visible = owner == self.me or source == GRAVE or source != HAND and b >> 14 & 1
                    # Returning a concealed hand card does not name it.
                    # A subsequent public display of that very instance
                    # can do so before the next ordered inspection.
                    if (not visible and not mid and owner==p and source==HAND and not b>>14
                            and a==1<<25 and k+1<point.cursor and k+1<self.cursor
                            and self.uids[k+1]==u and self.want[k+1]==["CardLockon",p,DECK,2,self.card(u)]):
                        mid,visible = self.want[k+1][4],True
                    if (a & 1<<26 or not mid or c != p | DECK<<1 or not visible or source == DECK or source > OUT
                            or u in bottom or u in retained or u in top or mid != self.card(u)
                            or departed.get(u) and departed[u] != mid):
                        return None
                    departed.pop(u,None)
                    retained[u] = mid
                    top.insert(0,u)
                    size += 1
                    continue
                if (not a&1<<26 or place(b)[:2]==zone or u in bottom or u not in deck
                        or u in retained
                        or mid and mid!=self.card(u) or departed.get(u) and departed[u]!=self.card(u)):
                    return None
                departed.pop(u,None)
                size += 1
                bottom.append(u)
            else:
                if b != p | DECK<<1 or u in bottom or u in departed or size <= len(bottom):
                    return None
                if u in top:
                    if a>>16&255 == 9 and top[0] != u:
                        return None
                    top.remove(u)
                elif top and a>>16&255 == 9:
                    return None
                size -= 1
                known = retained.pop(u,0)
                if k in entries:
                    instance,printing = entries[k]
                    if instance != u or not matches_listing(printing,known):
                        return None
                    known = printing
                if (mid and known and mid!=known or a>>16&255==9 and place(c)[:2]!=(p,HAND)):
                    return None
                departed[u] = mid or known
        if (size != len(deck) or departed.keys() & set(deck) or top != deck[:len(top)]
                or len(names)+len(bottom)>len(deck) or bottom and bottom!=deck[-len(bottom):]
                or any(u not in deck or self.card(u)!=mid for u,mid in retained.items())
                or any(u in retained and not matches_listing(retained[u],mid) for u,mid in zip(deck,names))
                or display != self.public.shown[DECK][p]):
            return None
        return len(bottom),set(retained)

    def order_start(self,q,link,point):
        """Bind the ordering window to the active link. It can follow
        a confirmed choice between putting the cards on top or below."""
        at = self.cursor
        pair = [["ChainRun",*link],["ChainStep",link[0],link[1],0,link[3]]]
        if self.want[at-2:at] == pair and 0 <= point.cursor <= at-2:
            return at-2
        dialog = ["RunDialog",6,CHOOSE_DECK_END,0]
        if (point.cursor != at-1 or point.waiting != (*dialog,self.me) or point.why != "mine"
                or self.next < 2 or point.next != self.next-1 or not 1 <= point.n <= len(point.ways)):
            return None
        previous = self.asked[self.next-2]
        if previous["ask"] != dialog or previous["end"] != at-1 or len(previous["said"]) != 1:
            return None
        p = previous["said"][0]
        facts = q["facts"]
        result = p.get("row")
        if (type(result) is not int or result not in (0,1)
                or p["frame"].get("window") != "RunDialog" or p["frame"].get("subtype") != 6
                or p["facts"]["ask"] != dialog or p["facts"]["chain"] != facts["chain"]
                or p["facts"].get("resolving") != link[2] or p["frame"]["board"] != q["frame"]["board"]
                or [(r["api"],r["args"],r["text_id"]) for r in p["frame"]["choices"]]
                    != [("dialog",[0],DECK_TOP),("dialog",[1],DECK_BOTTOM)]
                or point.ways[point.n-1] != [("DuelDlgSetResult",result)]
                or self.want[at-1] != ["RunDialog",self.me,4,(DECK_TOP,DECK_BOTTOM)[result],0]
                or facts.get("log_at") != at-1 or facts.get("log") != [self.want[at-1]]):
            return None
        # A draw and its confirmation on our side may precede the
        # inspection. They do not grant access to another deck.
        before = at-1
        if at >= 5:
            draw,shown = self.want[at-3:at-1]
            if (draw[:3] == ["CardMove",9<<16,self.me|DECK<<1] and place(draw[3])[:2] == (self.me,HAND)
                    and draw[4] and shown == ["CardLockon",self.me,HAND|place(draw[3])[2]<<8,2,draw[4]]
                    and self.uids[at-3] and self.uids[at-3] == self.uids[at-2]):
                board = q["frame"]["board"]
                uid,slot = self.uids[at-3],place(draw[3])[2]
                hand = self.pile(self.me,HAND)
                if (uid&1 != self.me or draw[3]>>14 or len(hand) != board["counts"][self.me][HAND]
                        or not 0 <= slot < len(hand) or hand[slot] != uid or self.card(uid) != draw[4]
                        or [x["card_id"] for x in board["cards"] if
                            (x["player"],x["locate"],x["index"]) == (self.me,HAND,slot)] != [draw[4]]):
                    return None
                before -= 2
        # The read-only display, if separate, is the only allowed
        # intervening prompt. Neither prompt may contain a later reply.
        witness = p["facts"]
        if witness.get("log_at") == at-1 and witness.get("log") == [] and self.next >= 3:
            earlier = self.asked[self.next-3]
            if earlier["end"] != at-1 or not self.display_only(earlier):
                return None
            display = earlier["said"][0]
            witness = display["facts"]
            if (witness["chain"] != facts["chain"] or witness.get("resolving") != link[2]
                    or display["frame"]["board"] != q["frame"]["board"]):
                return None
        start = witness.get("log_at")
        if (type(start) is int and 0 <= start <= before-2 and witness.get("log") == self.want[start:at-1]
                and self.want[before-2:before] == pair):
            return before-2

    def ordered_top(self, q, items):
        """An ordered view of the other deck identifies each shown
        position. A known card outside the display must retain its name.
        The ordering the player will choose is not evidence here."""
        from .eligibility import available
        p = self.him
        if (self.waiting[:2] != ("RunList",self.me)
                or not order_menu(self.waiting[2],q.get("facts",{}).get("said"))):
            return None
        frame = q["frame"]
        rows,n = frame["choices"],len(items)
        if (not items or not any(x[2]==DECK for x in items)
                or all(x[2]==DECK and x[1] and x[1]&1==self.me for x in items)):
            return None
        board = frame["board"]
        link = self.opposing_order_link(q,items,self.e.list())
        if (not link or self.cursor<2 or not self.stack
                or (start := self.order_start(q,link,self.stack[-1])) is None
                or not self.uids[start] or self.public.chain[link[2]-1]["uid"]!=self.uids[start]):
            return False
        deck = self.pile(p,DECK)
        point = self.stack[-1]
        if (not point.ways
                or board["counts"][p][DECK]!=len(deck) or not all(deck) or len(set(deck))!=len(deck)
                or len(deck)!=self.e("DuelGetCardNum",p,DECK) or any(u&1!=p for u in deck)
                or [x[1] for x in items]!=deck[:n] or any(x[0]!=self.card(x[1]) for x in items)):
            return False
        retained = self.retained_deck_order(p,deck,[r["card_id"] for r in rows],point)
        if retained is None:
            return False
        bottom,pinned = retained
        # A higher link can shuffle immediately before a lower link
        # exposes the top. In that case the saved order may differ,
        # but the same instances must survive and none can be swapped
        # by its pre-shuffle index.
        shuffled = self.want[point.cursor] == ["DeckShuffle",p,0,0,0]
        start = SLOTS[DECK][p]
        low = point.low
        saved = [low[k+3]*2+(low[k+2]&1) if any(low[k:k+2]) else 0
                 for k in range(start,start+4*len(deck),4)]
        if saved != deck and (not shuffled or set(saved)!=set(deck)):
            return False
        # A public menu exposes the common card number. Resolve only
        # the name, without replacing the physical instance or its art.
        names = [self.card(u) if matches_listing(self.card(u),r["card_id"]) else r["card_id"]
                 for u,r in zip(deck,rows)]
        # The two sources of earlier disclosures can be populated at
        # different times. One must never silently overwrite the other.
        proven = set()
        for u in deck:
            evidence = {mid for mid in (self.real(u),self.shown.get(u)) if mid}
            if evidence:
                if evidence != {self.card(u)}:
                    return False
                proven.add(u)
        if [x[0] for x in items]==names:
            return None
        pool = deck[:len(deck)-bottom]
        free = set(available(self,DECK,MONSTER))-proven-pinned
        if shuffled:
            if any(u not in free or u in self.held or self.stay.get(u,-1)>=self.cursor
                   for u,mid in zip(deck,names) if self.card(u)!=mid):
                return False
            for u,mid in zip(deck,names):
                if self.card(u)!=mid:
                    self.name(u,mid)
                self.shown[u] = mid
            self.stats["ordered prefix after a higher shuffle"] += 1
            return True
        movable = {u for u in pool if u not in self.held and self.stay.get(u,-1)<self.cursor
                   and (self.cursor,u) not in self.excluded}
        fixed = (movable & proven) - pinned
        pinned.update(u for u,mid in zip(deck,names) if u in movable and self.card(u)==mid and u not in free)
        # A temporary role or reservation is not a known depth. Move it
        # out of this prefix intact. Never rename it to fill a display,
        # consume a proven bottom, or break an earlier order.
        later = {u for k,u in getattr(self,"held_by_row",{}).items() if self.cursor<=k<len(self.want)}
        displaced = {u for u in deck[:n] if u not in proven|pinned|free
                     and (u in movable or u in self.held and u in later)
                     and self.stay.get(u,-1)<self.cursor and (self.cursor,u) not in self.excluded}
        if not set(deck[:n]) <= fixed|free|pinned|displaced:
            return False
        # Reserve existing matches first, then use unbound slots for
        # missing names. Commit only after the whole group is feasible.
        plan = [None]*n
        used = set()
        for i,mid in enumerate(names):
            if self.card(deck[i])==mid and deck[i] not in free and deck[i] not in displaced:
                plan[i]=deck[i]
                used.add(deck[i])
        for i,mid in enumerate(names):
            if plan[i] is not None:
                continue
            matches = [u for u in pool if u in fixed and u not in used and matches_listing(self.card(u),mid)]
            if len(matches)>1:
                return False
            if matches:
                plan[i] = matches[0]
                names[i] = self.card(matches[0])
                used.add(matches[0])
        spare = iter(u for u in pool if u in free and u not in used)
        plan = [u or next(spare,None) for u in plan]
        if not all(plan):
            return False
        for i,u in enumerate(plan):
            j = deck.index(u)
            if i!=j:
                self.exchange(p,DECK,i,j,point)
                deck[i],deck[j] = deck[j],deck[i]
            if u in free:
                self.name(u,names[i])
            self.shown[u] = names[i]
        self.stats["opposing deck prefix bound by ordered display"] += 1
        return True

    def complete_extra(self, frame, size, kind):
        """All rows of one Extra Deck must be explicitly disclosed."""
        board, menu = frame["board"],frame.get("selection") or {}
        offers = [a for a in frame["choices"] if a["api"] in ("pick","list")]
        if (board["my_player"]!=self.me or board["counts"][self.him][EXTRA]!=size
                or frame.get("window")!="RunList" or frame.get("subtype")!=kind
                or menu.get("count")!=size or menu.get("picked")!=[] or len(offers)!=size
                or any(type(a["card_id"]) is not int or a["card_id"]<=0 or a.get("own_deck_candidate")
                       or a.get("args")!=[i] or a.get("candidate_slot") is not None or "material_slot" in a
                       or a.get("candidate_pile") not in (None,[self.him,EXTRA])
                       for i,a in enumerate(offers))):
            return None
        return collections.Counter(a["card_id"] for a in offers)

    def prior_extra(self, pile, backs, start, end):
        """The previous public list minus observed named exits must
        account for every card just before the anonymous removal."""
        expected = collections.Counter(self.card(u) for u in pile+backs)
        p = self.him
        for q in reversed(self.asked[:self.next]):
            if q["end"]>start or not q.get("said") or q["ask"][:2]!=["RunList",self.me]:
                continue
            frame = q["said"][0]["frame"]
            size = frame["board"]["counts"][p][EXTRA]
            names = self.complete_extra(frame,size,q["ask"][2])
            if not names:
                continue
            for i in range(q["end"],self.cursor):
                if start<=i<end:
                    continue
                view,_,src,dst,mid = self.want[i]
                if view!="CardMove":
                    continue
                if place(dst)[:2]==(p,EXTRA):
                    if not mid or not dst>>14 & 1 or self.uids[i] not in pile or self.real(self.uids[i])!=mid:
                        return False
                    names[mid] += 1
                if place(src)[:2]==(p,EXTRA):
                    if not mid or names[mid]<=0:
                        return False
                    names[mid] -= 1
            # Public Pendulum arrivals may have enlarged the Extra Deck
            # since the previous inspection. Compare only after replaying them.
            return +names == expected
        return False

    def restored_extra(self, n):
        """Resolve an already recorded complete menu before reserving
        its confirmed selections. No other Extra Deck change may intervene."""
        if not getattr(self,"stack",None) or not getattr(self,"asked",None):
            return False
        p = self.him
        if any(r[0]=="CardMove" and any(place(v)[:2]==(p,EXTRA) for v in r[2:4])
               or r[0]=="CardLockon" and r[1]&1==p and r[2]&255==EXTRA for r in self.want[self.cursor:n]):
            return False
        for q in self.asked[self.next:]:
            if q["end"]>n:
                break
            if q["end"]!=n or not q.get("said") or q["ask"][:2]!=["RunList",self.me]:
                continue
            pile = self.pile(p,EXTRA)
            frame = q["said"][0]["frame"]
            names = self.complete_extra(frame,len(pile),q["ask"][2])
            move = self.want[n]
            if (names and move[0]=="CardMove" and move[2]==p | EXTRA<<1 and names[move[4]]
                    and all(u and u&1==p for u in pile)
                    and all(a["api"] in ("pick","list","multi","pass") for a in frame["choices"])):
                fixed = {u for i,u in enumerate(pile) if self.e("DuelGetCardFace",p,EXTRA,i)&255}
                return self.remaining_extra(pile,names,fixed)
        return False

    def remaining_extra(self, pile, left, fixed):
        """A second complete inspection can establish which names left
        in an anonymous batch. It cannot establish which back is which.
        Keep the public slots, arrival numbers and earlier snapshots intact.
        """
        p = self.him
        if (not getattr(self,"stack",None)
                or not all(self.shown.get(u,self.real(u))==self.card(u) for u in pile)
                or any(self.real(u) not in (0,self.card(u)) for u in pile)):
            return False
        def hidden(row):
            return (row[0]=="CardMove" and row[1] in (0,1<<24) and row[2]==p | EXTRA<<1 and row[4]==0
                    and row[3] >> 14==0 and place(row[3])[:2]==(p,OUT))
        end = next((i+1 for i in range(self.cursor-1,-1,-1) if hidden(self.want[i])),0)
        if not end or self.stack[-1].cursor<end:
            return False
        start = end
        while start and hidden(self.want[start-1]):
            start -= 1
        if start==end:
            return False
        first = place(self.want[start][3])[2]
        out = self.pile(p,OUT)
        backs = self.uids[start:end]
        if (len(set(backs+pile))!=len(backs)+len(pile) or not all(backs)
                or any(u&1!=p or self.shown.get(u)!=self.card(u) for u in backs)
                or not self.prior_extra(pile,backs,start,end)):
            return False
        for offset,u in enumerate(backs):
            n = start+offset
            if (place(self.want[n][3])[2]!=first+offset or self.seat.backs.get(u)!=(n+1,p)
                    or out.count(u)!=1 or self.up(p,out.index(u))):
                return False

        def movable(u):
            return (not self.real(u) and u not in self.told and u not in self.held
                    and u not in self.seat.stays and u not in self.seat.visible
                    and u not in self.public.shown[EXTRA][p] and self.stay.get(u,-1)<self.cursor
                    and (self.cursor,u) not in self.excluded and u not in self.uids[end:self.cursor])

        known = [u for u in pile if u in fixed or not movable(u)]
        needed, surplus = left.copy(),[]
        for u in sorted(pile,key=lambda uid:uid not in known):
            mid = self.card(u)
            if needed[mid]:
                needed[mid] -= 1
            elif u in known:
                return False
            else:
                surplus.append(u)
        if not surplus:
            return False
        available = [u for u in backs if movable(u)]
        pairs = []
        for u,mid in zip(surplus,needed.elements()):
            v = next((x for x in available if self.shown[x]==mid),None)
            if not v:
                return False
            available.remove(v)
            pairs.append((u,v))
        if len(pairs)!=len(surplus):
            return False
        for u,v in pairs:
            self.reinspected.update((u,v))
            self.shown[u],self.shown[v] = self.shown[v],self.shown[u]
            self.name(u,self.shown[u],since=end)
            self.name(v,self.shown[v],since=end)
        self.stats["extra membership derived from consecutive inspections"] += 1
        return True

    def pending_extra(self, uid, pile):
        """A tentative departure is no longer evidence for a remaining
        anonymous slot once the engine actually moved a different copy."""
        if uid not in self.held:
            return False
        planned = [n for n,u in getattr(self,"held_by_row",{}).items() if u==uid]
        # Building this very menu already adds every provisional UID to
        # seat.met. Only the earlier journal can establish a prior stay.
        if (not planned or uid in self.told or uid in self.seat.stays or uid in self.shown
                or uid in self.uids[:self.cursor] or self.way(uid)):
            return True
        for n in planned:
            if n>=self.cursor or n>=len(self.uids):
                return True
            moved = self.uids[n]
            event,_,src,_,mid = self.want[n]
            if (event!="CardMove" or src!=self.him | EXTRA<<1 or not mid or mid!=self.card(uid)
                    or not moved or moved&1!=self.him or moved in pile or self.card(moved)!=mid):
                return True
        return False

    def listed(self, q, tried):
        """The names of his cards that a list shows me: whether one was not known so."""
        if self.waiting[0] != "RunList":
            return False
        left, new = collections.Counter(r["card_id"] for r in q["frame"]["choices"] if r["card_id"] and r["api"] in ("list", "pick")), []
        items = self.items()
        key = "shown", q["seq"], tuple((x[0], x[1]) for x in items)
        if tried[key]:
            return False
        if (ordered := self.ordered_top(q,items)) is not None:
            if ordered:
                tried[key] += 1
            return ordered
        full_extra = (items and len(items) == self.e("DuelGetCardNum", self.him, EXTRA)
                      and all(x[2] == EXTRA and x[1] > 0 and x[1] & 1 == self.him for x in items))
        if full_extra:
            # A full list proves multiplicities, not the identities of its
            # hidden slots. Account for confirmed returns before a filler
            # with the same name can consume their only matching entry.
            frame, size = q["frame"],len(items)
            if self.complete_extra(frame,size,self.waiting[2])!=left:
                return False
            pile = self.pile(self.him,EXTRA)
            if len(set(pile))!=len(items) or {x[1] for x in items}!=set(pile):
                return False
            fixed = {u for i,u in enumerate(pile)
                     if self.real(u) or self.pending_extra(u,pile)
                     or u in self.public.shown[EXTRA][self.him]
                     or self.e("DuelGetCardFace",self.him,EXTRA,i)&255}
            if (all(u in self.shown or self.real(u) for u in pile) and collections.Counter(map(self.card,pile))!=left
                    and self.remaining_extra(pile,left,fixed)):
                tried[key] += 1
                return True
            fixed.update(u for u in pile if u in self.shown)
            for uid in pile:
                if uid not in fixed:
                    continue
                mid = self.card(uid)
                if (self.real(uid) not in (0,mid) or self.shown.get(uid,mid)!=mid
                        or not (left[mid] or left[self.first(mid)])):
                    return False
                left[mid if left[mid] else self.first(mid)] -= 1
            items = [x for x in items if x[1] not in fixed]
        for card, uid, *_ in items:
            if not left[card] and left[self.first(card)]:
                card = self.first(card)
            if left[card]:
                left[card] -= 1
                self.shown.update({uid: self.card(uid)} if uid & 1 == self.him and uid else {})
            elif uid > 0 and uid & 1 == self.him and (full_extra or self.free(uid) or uid in self.shown and not self.real(uid)):
                new.append(uid)
        for uid, card in zip(new, left.elements()):
            self.shown[uid] = card
            self.name(uid, card)
        if full_extra:
            self.shown.update((u,self.card(u)) for u in fixed)
        if not new or not +left:
            return False
        tried[key] += 1
        return True

    def whose(self, n):
        """The unique id of the card a row to come is about: 0 for one still in a deck."""
        if uid := current(self, n):
            return uid
        s = self.book.about[self.paired(n) or n]
        return self.owner(self.book.of[s]) if s else 0

    def paired(self, n):
        """Pair locks on unnamed cards in piles with moves of the same link or summon.

        An activated card can move itself first. It is not one of its own
        targets. Only use a complete group, with the right owner and pile
        for each lock. Do not cache a negative result before resolution.
        """
        if n in self.pairs:
            return self.pairs[n]
        want = self.want
        c = want[n][3]
        aims = lambda k: want[k][0] == "CardLockon" and want[k][3] == c
        if want[n][0] != "CardLockon" or c not in (0, 1) or want[n][2] & 255 not in (GRAVE, OUT):
            return None
        first = n
        while first and aims(first - 1):
            first -= 1
        run = list(itertools.takewhile(aims, range(first, len(want))))
        over = None
        if c:
            if n + 1 < len(want) and want[n + 1][0] == "CardMove" and place(want[n + 1][2])[:2] == (want[n][1] & 1, want[n][2] & 255):
                return n + 1
            by = next((k for k in range(run[-1] + 1, min(len(want), run[-1] + 16)) if want[k][0] == "CardMove" and want[k][1] >> 16 & 255 == 3), None)
            if by is not None and all(want[j][0] not in ("ChainEnd", "ChainRun", "ChainSet", "PhaseChange", "TurnChange") for j in range(run[-1] + 1, by)):
                begun = run[-1] + 1
                if place(want[by][2])[:2] == (want[n][1] & 1, want[n][2] & 255) and n == run[-1]:
                    # A single summoned monster can be picked, cancelled,
                    # then picked again before the Tributes are paid.
                    return by
                over = by
        elif first:
            # Payment for an activation precedes target selection. A
            # banished cost need not be next to the following ChainSet.
            activation = first - 1
            while activation >= 0 and (
                want[activation][0] in ("LifeDamage", "CardMove", "HandShuffle", "DeckShuffle")
                or want[activation][0] == "RunDialog" and want[activation][2] == 4
            ):
                activation -= 1
            if activation < 0 or want[activation][0] != "CardHappen":
                return None
            link = next((want[k][3] for k in range(run[-1] + 1, min(len(want), run[-1] + 40)) if want[k][0] == "ChainSet"), 0)
            begun = next((k for k in range(run[-1] + 1, len(want)) if want[k][0] == "ChainRun" and want[k][3] == link), None) if link else None
            over = next((k for k in range(begun, len(want)) if want[k][0] == "ChainEnd"), None) if begun else None
        if over is None:
            return None
        piled = [k for k in run if want[k][2] & 255 in (GRAVE, OUT)]
        places = [(want[k][1] & 1, want[k][2] & 255) for k in piled]
        moved = [k for k in range(begun, over) if want[k][0] == "CardMove" and place(want[k][2])[1] in (GRAVE, OUT) and want[k][4]]
        # The link source can carry the only bottom-of-Deck flag. Other
        # selected cards can all return to the Extra Deck in that order.
        bottom = any(want[k][1] & (1 << 26) for k in moved)
        if not c and len(run) > len(piled) > 1 and len(moved) == len(piled):
            # A field target fixes the direction of consecutive single
            # selections. A multi-selection still emits the pile in
            # reverse order and must apply its own ordering in ways().
            exits = [r for r in want[begun:over] if r[0] == "CardMove"]
            if len(exits) == len(run) and all(place(r[3])[1] in (DECK, EXTRA) for r in exits):
                targets = [(want[k][1] & 1, want[k][2] & 255) for k in run]
                actual = [place(r[2])[:2] for r in exits]
                if (targets == actual and targets != actual[::-1] and
                        all(z in (GRAVE, OUT) or z < HAND and not want[k][2] >> 8
                            and not place(r[2])[2] for k, (_, z), r in zip(run, targets, exits))):
                    self.pairs.update(zip(piled, moved))
                    return self.pairs[n]
        if not c and len(moved) > len(piled):
            source = self.book.about[activation]
            origin, last = want[activation], want[moved[-1]]
            if (bottom and len(moved) == len(piled) + 1 and last[1] >> 16 & 255 == 3
                    and place(last[2])[:2] == place(origin[1])[:2] and last[4] == origin[4]
                    and all(place(want[k][3])[1] in (DECK, EXTRA) for k in moved[:-1])
                    and [place(want[k][2])[:2] for k in moved[:-1]] == places):
                # The source was summoned after exactly the announced
                # returns. A same-name target may have acquired its
                # former pile position while the targets were promoted.
                moved.pop()
            elif source:
                moved = [k for k in moved if self.book.about[k] != source]
        # A summon of the source after moving the entire target group
        # does not change the order used to return those targets.
        ordered_return = not c and bottom and all(place(want[k][3])[1] in (DECK, EXTRA) for k in moved)
        # Locks can be placed in both graveyards. A grouped selection
        # promotes cards in choice order and moves them in reverse order.
        # Require a complete, unambiguous match across both piles.
        sources = [place(want[k][2])[:2] for k in moved]
        if not c and moved and len(moved) < len(piled):
            # A higher link can take one or more of the same targets.
            # Count objects in each pile. The remaining objects in that
            # pile must still resolve in reverse order.
            need, exits = collections.Counter(places), collections.Counter(sources)
            missing = need - exits
            if (not exits - need and len(missing) == 1
                    and len({place(want[k][3])[1] for k in moved}) == 1):
                destination = place(want[moved[0]][3])[1]
                candidates, targeted, targets = [], {}, []
                resolving = 0
                for k in range(run[-1]+1, begun):
                    row = want[k]
                    if row[0] == "CardLockon" and not row[3]:
                        targets.append((row[1] & 1, row[2] & 255))
                    elif row[0] == "ChainSet":
                        targeted[row[3]], targets = set(targets), []
                    elif row[0] == "ChainRun":
                        resolving = row[3]
                    elif row[0] == "ChainEnd":
                        resolving = 0
                    elif (resolving > link and row[0] == "CardMove" and row[4]
                          and place(row[2])[:2] in missing and place(row[2])[:2] in targeted.get(resolving, ())
                          and place(row[3])[1] == destination):
                        candidates.append(k)
                if len(candidates) >= len(piled) - len(moved):
                    # Preserve unambiguous names first. The public
                    # outcome does not distinguish equivalent targets
                    # that a higher link already removed.
                    names = {want[k][4] for k in moved}
                    candidates.sort(key=lambda k: want[k][4] not in names)
                    own, pairs = list(moved), {}
                    for k, z in zip(piled, places):
                        if own and place(want[own[-1]][2])[:2] == z:
                            pairs[k] = own.pop()
                        elif z in missing and candidates:
                            pairs[k] = candidates.pop()
                        else:
                            break
                    if not own and len(pairs) == len(piled):
                        self.pairs.update(pairs)
                        self.ordered_locks.update(piled)
                        return pairs[n]
        if not c and sources[::-1] == places and (
            sources != places or len(set(places)) > 1 and self.interleaved_targets(piled, moved)
        ):
            self.pairs.update(zip(piled, reversed(moved)))
            self.ordered_locks.update(piled)
            return self.pairs[n]
        if not c and sources == places and len(piled) > 1 and (
            ordered_return or all(want[k][1] >> 16 & 255 == 3 for k in moved)
        ):
            # Targeted summons and explicitly ordered returns are
            # processed in selection order.
            self.pairs.update(zip(piled, moved))
            self.ordered_locks.update(piled)
            return self.pairs[n]
        if not c and len(set(places)) < len(places) and not ordered_return:
            # Repeated anonymous locks promote their targets to the top
            # of a pile. Another link can consume a different card between
            # targeting and resolution. Verify the whole group first.
            between = [r for r in want[run[-1]+1:begun] if r[0] == "CardMove"]
            removed = [r for r in between if place(r[2])[:2] == places[0]]
            arrivals = [r for r in between if place(r[3])[:2] == places[0]]
            # A higher link may add cards to the top before this group
            # moves. Their arrival increases the reported indices but
            # cannot make them targets of the earlier link.
            base = (want[piled[0]][2] >> 8) - len(removed)
            top = place(want[moved[0]][2])[2] if moved else None
            if not (len(set(places)) == 1 and len(moved) == len(piled) and top in (base, base + len(arrivals))
                    and all(place(want[k][2])[2] == top - i for i, k in enumerate(moved))):
                return None
            # Successive single selections leave in selection order.
            # A multi-selection applies its own ordering in Rules.ways.
            ordered = self.promoted(run, moved, places[0])
            if ordered:
                moved = ordered
                self.ordered_locks.update(piled)
            elif arrivals and top > base and (
                    all(r[1] >> 24 & 1 for r in arrivals) and all(place(want[k][3])[1] in (DECK, EXTRA) for k in moved)
                    or all(place(want[k][3])[1] == HAND and k + 1 < over and want[k+1][0] == "CardLockon"
                           and want[k+1][3:] == [2, want[k][4]] for k in moved)):
                # An intervening cost shifted the pile. A group returned
                # to the decks, or revealed one by one on entry to the
                # hand, still leaves from the top, last target first.
                # Explicit bottom-of-Deck order was handled above.
                moved.reverse()
                self.ordered_locks.update(piled)
            elif (len(moved) > 1 and all(place(r[3])[:2] != places[0] for r in between)
                  and all(r[4] and r[4] not in {want[k][4] for k in moved} for r in removed)):
                # A cost before targeting, or summoning one and
                # returning the rest. A higher link removing unrelated
                # objects preserves the order within the promoted group.
                moved.reverse()
                self.ordered_locks.update(piled)
        if [place(want[k][2])[:2] for k in moved] != places:
            return None
        self.pairs.update(zip(piled, moved))
        return self.pairs[n]

    def interleaved_targets(self, locks, moves):
        """When the two piles alternate, the same player can be first
        and last. Check each outgoing slot against its promoted stack,
        accounting for any intervening removal by another chain link.
        """
        top = {}
        for i in locks:
            _, a, b, *_ = self.want[i]
            if top.setdefault((a & 1, b & 255), b >> 8) != b >> 8:
                return False
        exits = set(moves)
        for i in range(locks[-1] + 1, moves[-1] + 1):
            view, a, b, c, _ = self.want[i]
            if view != "CardMove":
                continue
            # A separately ordered return to the bottom of the Deck,
            # like consecutive summons, uses its own selection order.
            if place(c)[:2] in top or i in exits and (a >> 16 & 255 == 3 or a & 1 << 26):
                return False
            p, z, slot = place(b)
            if (p, z) in top:
                if i in exits and slot != top[p, z]:
                    return False
                top[p, z] -= 1
        return True

    def targeted_activation(self, first, end, shown, question):
        """Verify that the higher source is an actual target of the lower
        link. A second copy with the same name can also rise to the top."""
        rows = self.want
        if (end <= first or question["end"] != end + 3 or end + 2 >= len(rows)
                or [r[0] for r in rows[end:end+3]] != ["ChainSet", "CardHappen", "ChainSet"]):
            return None
        _, owner, spot, kind, _ = rows[first]
        slot = (owner & 1, spot & 255, spot >> 8)
        link, active, higher = rows[end:end+3]
        if (kind or any(row[:4] != rows[first][:4] for row in rows[first:end])
                or place(active[1]) != slot or not active[4] or active[4] != higher[4]
                or higher[3] != link[3] + 1 or shown.get(slot[2]) != active[4]
                or len(shown) != slot[2]+1 or not all(shown.get(i) for i in range(len(shown)))
                or list(shown.values()).count(active[4]) != 1):
            return None
        now = {item["number"]: item for item in question["said"][0].get("facts", {}).get("chain", ())}
        lower, upper = now.get(link[3], {}), now.get(higher[3], {})
        if (lower.get("card") != link[4] or list(slot) not in lower.get("targets", ())
                or upper.get("card") != higher[4] or upper.get("now") != list(slot)):
            return None
        return now

    def reactivated_targets(self, first, end, shown):
        """Match individually revealed returns to the pile before resolution.

        A higher activation can put *any* of the targets back on top.
        Its location at that point does not tell us which was chosen last.
        Use the lower link's actual returns only after it has resolved, and
        require the complete visible order after this one promotion.
        """
        rows = self.want
        if end - first < 2:
            return None
        _, owner, spot, _, _ = rows[first]
        pile, top = (owner & 1, spot & 255), spot >> 8
        link, active = rows[end:end+2]
        moves, resolving = [], False
        for i in range(end + 3, len(rows)):
            view, a, b, c, card = rows[i]
            if view in ("TurnChange", "PhaseChange", "DuelEnd"):
                return None
            if view == "ChainRun" and c == link[3]:
                if resolving or rows[i][1:] != link[1:]:
                    return None
                resolving = True
            elif view == "ChainEnd" and c == link[3]:
                if not resolving or rows[i][1:] != link[1:]:
                    return None
                break
            elif view == "CardMove" and pile in (place(b)[:2], place(c)[:2]):
                player, zone, index = place(c)
                if (not resolving or not card or place(b) != (*pile, top - len(moves))
                        or zone != HAND or i + 1 >= len(rows)
                        or rows[i+1] != ["CardLockon", player, index << 8 | HAND, 2, card]):
                    return None
                moves.append(i)
            elif ((view == "CardHappen" and place(a)[:2] == pile)
                  or (view == "CardLockon" and (a & 1, b & 255) == pile)):
                return None
        else:
            return None
        if len(moves) != end - first:
            return None
        names = [rows[i][4] for i in moves]
        if names.count(active[4]) != 1:
            return None
        indices = list(range(top + 1 - len(moves), top))
        indices.insert(names.index(active[4]), top)
        if [shown.get(j) for j in indices] != names:
            return None
        return moves, indices

    def promoted(self, locks, moved, pile):
        """A board visible after targeting can identify the exact order
        before resolution. An activation from this pile also moves its
        source to the top. Remove that suffix before locating the group."""
        end = locks[-1] + 1
        question = next((q for q in self.asked if q["end"] >= end), None)
        if not question or question["end"] > moved[0]:
            return None
        promoted = []
        for view, a, b, c, card in self.want[end:question["end"]]:
            if (view == "CardMove" and pile in (place(b)[:2], place(c)[:2])
                    or view == "CardLockon" and (a & 1, b & 255) == pile):
                return None
            if view == "CardHappen" and place(a)[:2] == pile:
                if not card or card in promoted:
                    return None
                promoted.append(card)
        board = question["said"][0]["frame"]["board"]
        index = self.want[locks[0]][2] >> 8
        names = {c["index"]: c["card_id"] for c in board["cards"] if (c["player"], c["locate"]) == pile}
        if any(self.want[m][4] in promoted for m in moved):
            if not self.targeted_activation(locks[0], end, names, question):
                return None
            resolved = self.reactivated_targets(locks[0], end, names)
            return moved if resolved and resolved[0] == moved else None
        if promoted:
            if [names.get(i) for i in range(index + 1 - len(promoted), index + 1)] != promoted:
                return None
            index -= len(promoted)
        left, out = list(moved), []
        for i in range(index + 1 - len(moved), index + 1):
            match = next((k for k in left if self.want[k][4] == names.get(i)), None)
            if match is None:
                return None
            out.append(match)
            left.remove(match)
        return out
