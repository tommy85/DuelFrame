"""What the log of a duel tells of the cards nobody sees. Each card is followed from place to place; where cards were shuffled, so that
their places are lost, it is worked out from what is told later which of them came to lie where: the card that shows itself was the same one
before."""

import collections

from ..cards import matches_listing

HAND, EXTRA, DECK, GRAVE, OUT = 13, 14, 15, 16, 17
place = lambda v: (v & 1, v >> 1 & 31, v >> 6 & 255)


def paid_hand_action(row,player,following=(),*,question=None,history=None):
    """The original command and both addresses after Tributing.
    The hand owner and receiving field can differ on a Normal Summon
    too. Require a matching success or an intervening summon response.
    None is an unrelated event, False contradicts the hand command."""
    event,flags,old,new,name = row
    action = {2<<16:4,3<<16:2,5<<16:6}.get(flags)
    src,dst = place(old),place(new)
    if event!="CardMove" or not action or src[1]!=HAND or dst[1]>=7:
        return None
    if (src[0]!=player or dst[2] or dst[0]!=player and action==6
            or action!=6 and (not name or new>>14 not in (1,3))
            or action==6 and new>>14!=2):
        return False
    if action==4 and dst[0]!=player:
        if not following or following[0]!=["RunSummon",new,0,0,name]:
            return False
        if len(following)==1:
            if not pending_normal(question,history,player,row,following[0]):
                return False
        elif len(following)!=2 or following[1]!=["CutinSuccess",player,0,16,name]:
            return False
    return src,dst,action


def pending_normal(q,history,player,move,summon):
    """A response to the opponent's attempted Normal Summon can precede
    its success or negation. Check only this seat's received interval."""
    if (not q or not q.get("said") or q.get("ask")!=["RunDialog",4,1,3] or not history):
        return False
    packet = q["said"][0]
    f,frame = packet["facts"],packet["frame"]
    board = frame["board"]
    me,z,_ = place(move[3])
    start,end = f.get("log_at"),q["end"]
    if type(start) is not int or not 0<=start<=end-3 or end>len(history):
        return False
    first = end-2
    while first and history[first-1][:2]==["CardMove",8<<16]:
        first -= 1
    return (start<=first<end-2 and history[end-2:end]==[move,summon]
            and f.get("log")==history[start:end] and f.get("ask")==q["ask"]
            and (frame.get("window"),frame.get("subtype"))==("RunDialog",4)
            and (f.get("asking") or {}).get("mix")==[[1,170],[2,0],[1,269]]
            and (f.get("asking") or {}).get("text")==1 and not f.get("activating")
            and not f.get("resolving") and f.get("chain")==[] and f.get("locked")==[]
            and board.get("my_player")==me==1-player and board.get("turn_player")==player
            and board.get("phase") in (2,4) and board["counts"][me][z]==1
            and [(x["index"],x["card_id"],x["face_up"]) for x in board["cards"]
                 if (x["player"],x["locate"])==(me,z)]==[(0,move[4],True)])


def returned_top(rows):
    """A hand card put on top immediately after a shuffle and shown
    there. The preceding shuffle distinguishes it from an excavation."""
    if len(rows) < 4:
        return None
    shuffle, move, show, end = rows[:4]
    p = shuffle[1]
    if (p in (0, 1) and shuffle == ["DeckShuffle", p, 0, 0, 0]
            and move[:2] == ["CardMove", 1 << 25] and place(move[2])[:2] == (p, HAND)
            and move[3:] == [2*DECK+p, 0] and show[:4] == ["CardLockon", p, DECK, 2] and show[4]
            and end[0] == "ChainEnd" and end[1] & 1 == p):
        return place(move[2]), show[4]


class Ledger:
    """A card's way is a row of stays, a new one after each time it was shuffled among others. A stay has the name the log gave the card in it."""

    def __init__(self, fits, suits=None):
        self.judge(fits, suits)
        self.at = collections.defaultdict(list)  # by player and place: the stays there, 0 where a monster has left its materials
        self.name, self.kind, self.of, self.mixed = [0], [None], [0], [None]  # by stay: the card, what it must be, its way, the shuffle it came of
        self.ways, self.first = [[]], [None]  # by way: its stays, the row that brought the card
        self.shuffles, self.about, self.odd, self.changed, self.swaps = [], [], [], None, 0  # (row, stays) each; by row the stay it is about
        self.forgotten = 0
        self.crossed = []  # (the row of a shuffle, two ways): the two cards came to lie the other way round there, which the engine is not told yet
        self.rows, self.never = [], collections.defaultdict(set)  # by stay the cards it cannot be
        self.excluded = {}  # a post-shuffle stay and preceding stays ruled out by a public target
        self.meant = set()  # the stays of cards in a pile that were used or aimed at in this chain
        self.confirmed_names = {}  # names already disclosed before entry into the hand
        self.confirmed_prints = set()  # a public reveal carried the actual illustration
        self.highlight = None  # last unnamed payment target and only the marks it added
        self.face = {}  # by stay whether a banished card lies face-up
        self.entries = {}  # stay -> one-based row of the latest grave or banishment arrival
        self.picked = {}  # by pile the cards I picked from it by their places, as all of them looked the same

    def judge(self, fits, suits=None):
        """fits: whether a card may be what a place asks for: "m" a monster he Sets, "m1", "m2" with one or two Tributes, "s" any monster, "n" one
        that an effect can Special Summon, "b" a spell or trap, "f" a Field Spell. suits: the same by the card's Level too, which some cards get
        around."""
        self.fits = self.may = fits
        self.suits = suits or fits

    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if k not in ("fits", "may", "suits")}

    def pick(self, p, z, ks, n):
        """Of the n cards of a pile that lie face-down and look the same the ks-th were picked."""
        down = [s for s in self.at[p, z] if not self.face.get(s, 1)]
        if len(down) == n:
            self.picked[p, z] = [down[k] for k in ks]

    # Ways ----------------------------------------------------------------------------------------------------------------
    def label(self, w):
        for s in self.ways[w]:
            if self.name[s]:
                return self.name[s]
        return 0

    def must(self, w):
        return next((self.kind[s] for s in self.ways[w] if self.kind[s]), None)

    def card(self, n):
        """The card a row is about, as far as it is known by now; its way."""
        w = self.of[self.about[n]]
        return self.label(w), w

    def sound(self, stays):
        if self.excluded and any(previous in self.excluded.get(current, ()) for previous, current in zip(stays, stays[1:])):
            return False
        names = {self.name[s] for s in stays} - {0}
        if self.confirmed_names:
            for s in stays:
                if s not in self.confirmed_names:
                    continue
                known = self.confirmed_names[s]
                if s in self.confirmed_prints and names and names != {known}:
                    return False
                if any(not matches_listing(mid,known) and not matches_listing(known,mid) for mid in names):
                    return False
                if not names:
                    names.add(known)
        if not names:
            kinds = {self.kind[s] for s in stays} - {None, 0}
            return len(kinds - {"s", "n"}) < 2 and not (
                kinds & {"s", "n"} and kinds & {"b", "f"}
            )  # no card is Set as a monster and as a spell, nor once with Tributes and once without
        return (
            len(names) == 1
            and all(self.fits(*names, self.kind[s]) for s in stays if self.kind[s] and not self.name[s])
            and not any(names & self.never[s] for s in stays if s in self.never)
        )

    def confirm_hand_entry(self, row, printing, *, exact=False):
        """Constrain the original hand stay, before any hand shuffle.

        A newly arrived packet can cover the entry, a shuffle and a
        disclosure. Resolve the identities across those later shuffles
        before the shadow executes them. No saved position has crossed
        them yet, so there is no historical exchange to apply.
        """
        stay = self.about[row]
        way = self.of[stay]
        if not stay or self.first[way] != row or self.ways[way][0] != stay:
            return False
        prior = self.confirmed_names.get(stay)
        previous = stay in self.confirmed_prints
        if previous and prior != printing:
            return False
        if prior and not matches_listing(printing,prior):
            if not matches_listing(prior,printing):
                return False
            printing = prior
        self.confirmed_names[stay] = printing
        if exact:
            self.confirmed_prints.add(stay)
        if self.sound(self.ways[way]):
            return ()
        at = len(self.crossed)
        if not self.settle(way,after=row):
            if not previous:
                self.confirmed_prints.discard(stay)
            if prior:
                self.confirmed_names[stay] = prior
            else:
                del self.confirmed_names[stay]
            return False
        ahead = self.crossed[at:]
        del self.crossed[at:]
        return tuple(ahead)

    def new(self, row):
        self.ways.append([])
        self.first.append(row)
        return self.stay(len(self.ways) - 1, None)

    def stay(self, w, shuffle):
        self.name.append(0)
        self.kind.append(None)
        self.of.append(w)
        self.mixed.append(shuffle)
        self.ways[w].append(len(self.name) - 1)
        return len(self.name) - 1

    def cut(self, w, shuffle):
        return next(k for k, s in enumerate(self.ways[w]) if self.mixed[s] == shuffle)

    def swap(self, shuffle, x, y):
        """The two cards came to lie the other way round when they were shuffled there."""
        i, j, p, q = self.cut(x, shuffle), self.cut(y, shuffle), self.ways[x], self.ways[y]
        self.ways[x], self.ways[y] = p[:i] + q[j:], q[:j] + p[i:]
        self.swaps += 1
        for w in (x, y):
            for s in self.ways[w]:
                self.of[s] = w
        self.crossed.append((self.shuffles[shuffle][0], x, y))

    def trade(self, shuffle, x, y):
        """The same where the engine's cards change places by themselves."""
        self.swap(shuffle, x, y)
        self.crossed.pop()

    def aim(self, n, w):
        """A row that only names the last place of a pile is about the card on that way."""
        self.about[n] = next((s for s in reversed(self.ways[w]) if self.mixed[s] is None or self.shuffles[self.mixed[s]][0] < n), self.ways[w][0])
        self.changed = n if self.changed is None else min(self.changed, n)

    def learn(self, s, card):
        if not s or not card or self.name[s] == card:
            return
        if self.name[s]:
            self.odd.append((len(self.about), "is two cards", self.name[s], card))
            return
        w = self.of[s]
        before = self.label(w)
        self.name[s] = card
        if before == card:
            return
        if not before:  # rather the one that is known to be that card, if both were shuffled together
            stays = self.ways[w]
            for i in range(stays.index(s), 0, -1):
                m = self.mixed[stays[i]]
                for x in dict.fromkeys(self.of[y] for y in self.shuffles[m][1]):
                    if x == w or self.label(x) != card:
                        continue
                    j = self.cut(x, m)
                    if (
                        any(self.name[y] for y in self.ways[x][:j])
                        and not any(self.name[y] for y in self.ways[x][j:])
                        and self.sound(stays[:i] + self.ways[x][j:])
                        and (not self.excluded or self.sound(self.ways[x][:j] + stays[i:]))
                    ):
                        return self.swap(m, w, x)
        if not self.right(w):
            self.odd.append((len(self.about), "cannot be", card, [self.name[x] for x in self.ways[w]], [self.kind[x] for x in self.ways[w]]))

    def need(self, s, kind):
        """What the card of a stay must be for where it went to."""
        if not self.kind[s]:
            self.kind[s] = kind
            w = self.of[s]
            if not self.right(w):
                self.odd.append((len(self.about), "cannot be", kind, [self.name[x] for x in self.ways[w]], [self.kind[x] for x in self.ways[w]]))

    def refuse(self, s, card):
        """The card of a stay cannot be that one: whether another way was found."""
        self.never[s].add(card)
        return self.right(self.of[s])

    def right(self, w):
        """Whether what is said of the card on a way goes together, or another card can have come to lie there when they were shuffled; by the Levels,
        if that can be."""
        for self.fits in dict.fromkeys((self.suits, self.may)):
            if self.sound(self.ways[w]) or self.settle(w):
                self.fits = self.may
                return True
        self.fits = self.may
        return self.forget(w)

    def forget(self, w):
        """What a card shows itself to be holds, whatever was thought of it: what was said of it before it was last shuffled was said of another
        one, and which one that was nobody needs to know."""
        stays = self.ways[w]
        i = next((i for i in range(len(stays) - 1, 0, -1) if self.mixed[stays[i]] is not None and self.sound(stays[i:])), 0)
        for s in stays[:i]:
            self.name[s], self.kind[s] = 0, None
            self.never.pop(s, None)
        self.forgotten += i > 0
        return i > 0

    def settle(self, w, *, after=None):
        """Once cards are shuffled nobody knows which is which. Where two things are said of the card on a way it was another one from the last
        shuffle on that allows it: one that is known to be that card, else one of which nothing is known. That is said once and not gone back on;
        where no such card is there, the cards are put as they lie at the next free choice (land.py)."""
        stays = self.ways[w]
        # The shadow may receive the choice after the ledger has already
        # processed multiple shuffles. Prefer the matching public exit to
        # an anonymous continuation at a more recent shuffle. Both sides
        # must remain consistent with all disclosures and exclusions.
        exact = self.confirmed_names.get(stays[0]) if after is not None and stays[0] in self.confirmed_prints else None
        fallback = None
        for i in range(len(stays) - 1, 0, -1):
            m = self.mixed[stays[i]]
            if after is not None and m is not None and self.shuffles[m][0] <= after:
                continue
            best = None
            for x in dict.fromkeys(self.of[y] for y in self.shuffles[m][1]) if m is not None else ():
                if x == w:
                    continue
                j = self.cut(x, m)
                other = self.ways[x]
                if self.sound(stays[:i] + other[j:]) and self.sound(other[:j] + stays[i:]):
                    past, now = {self.name[y] for y in other[:j]} - {0}, {self.name[y] for y in stays[i:]} - {0}
                    if exact and not past and any(self.name[y] == exact for y in other[j:]):
                        self.swap(m, w, x)
                        return True
                    rank = 0 if past and past == now else 1 if not past else 2
                    if best is None or rank < best[0]:
                        best = rank, x
            if best:
                fallback = fallback or (m, w, best[1])
                if not exact:
                    break
        if fallback:
            self.swap(*fallback)
            return True
        plan = self.assignment(w)
        if after is not None and any(self.shuffles[m][0] <= after for m,_,_ in plan):
            return False
        for m, source, target in plan:
            self.swap(m, source, target)
        return bool(plan)

    def shuffle_edges(self, m):
        """Every legal history needs a matching across this boundary.

        Other shuffles can change the identities preceding and following
        these stays, but not which stays meet here. Use only necessary
        conditions: two unnamed stays might gain a compatible name later.
        """
        stays = self.shuffles[m][1]
        edges = {}
        for s in stays:
            way = self.ways[self.of[s]]
            cut = way.index(s)
            if not cut:
                return None
            prefix = way[cut-1]
            edges[prefix] = [t for t in stays if prefix not in self.excluded.get(t, ())
                             and (not (self.name[prefix] or self.name[t]) or self.sound([prefix,t]))]
        if len(edges) != len(stays):
            return None
        return edges

    @staticmethod
    def covers(edges):
        """An alternating path adds one distinct successor per prefix."""
        taken = {}
        def match(previous, seen):
            for current in sorted(edges[previous], key=taken.__contains__):
                if current in seen:
                    continue
                seen.add(current)
                if current not in taken or match(taken[current], seen):
                    taken[current] = previous
                    return True
            return False
        return all(match(k,set()) for k in sorted(edges, key=lambda v: len(edges[v])))

    def local_cycle(self, m, source, edges):
        """A shortest cycle at one shuffle changes only its participants.
        A fixed prefix receives a complete, already compatible suffix.
        Build the plan without swapping any ledger or simulator object."""
        cuts = {self.of[s]: self.cut(self.of[s], m) for s in self.shuffles[m][1]}
        parent, pending = {source: None}, collections.deque([source])
        while pending:
            w = pending.popleft()
            head = self.ways[w][:cuts[w]]
            for stay in edges[head[-1]]:
                other = self.of[stay]
                if other == w or other in parent and other != source:
                    continue
                if not self.sound(head + self.ways[other][cuts[other]:]):
                    continue
                if other == source:
                    plan = []
                    while w != source:
                        plan.append((m, parent[w], w))
                        w = parent[w]
                    return tuple(reversed(plan))
                parent[other] = w
                pending.append(other)
        return ()

    def assignment(self, w):
        """Resolve one-shuffle cycles directly before connecting shuffles.

        Each edge leaves at most one unresolved history. A participant
        may occur again at an earlier shuffle, with its current suffix
        already assigned. The actual ledger is untouched until the path
        satisfies every disclosed name, type and exclusion.
        """
        candidates = []
        for stay in reversed(self.ways[w]):
            m = self.mixed[stay]
            if m is None:
                continue
            edges = self.shuffle_edges(m)
            if edges is None:
                continue
            if not self.covers(edges):
                return ()
            if cycle := self.local_cycle(m, w, edges):
                candidates.append(cycle)
        if candidates:
            return min(candidates, key=len)
        # First find a complete path through the conflicting boundaries.
        # Equivalent unresolved suffixes can share a representative here.
        # If none proves the assignment, retain the full original graph,
        # including paths that cross a newly acquired shuffle.
        return self.exchange_path(w,conflicts=True) or self.exchange_path(w,conflicts=False)

    def exchange_path(self, w, *, conflicts):
        todo = collections.deque([(w, {}, {}, ())])
        reached = collections.defaultdict(list)
        while todo:
            source, paths, cuts, plan = todo.popleft()
            history = paths.get(source, self.ways[source])
            for i in range(len(history) - 1, 0, -1):
                m = self.mixed[history[i]]
                if m is None:
                    continue
                # Prefer a boundary that separates the two conflicting
                # observations. Other boundaries can still participate
                # in a valid multi-shuffle exchange, including a later
                # shuffle acquired with a new suffix.
                if conflicts and (source in cuts and m>cuts[source]
                                  or not self.sound(history[i:]) or not self.sound(history[:i])):
                    continue
                for target in dict.fromkeys(self.of[s] for s in self.shuffles[m][1]):
                    if target == source or target in cuts and m >= cuts[target]:
                        continue
                    other, j = paths.get(target, self.ways[target]), self.cut(target, m)
                    first, second = history[:i] + other[j:], other[:j] + history[i:]
                    left, right = self.sound(first), self.sound(second)
                    if not left and not right:
                        continue
                    route = (*plan, (m, source, target))
                    if left and right:
                        return route
                    owner, rest = (target, second) if left else (source, first)
                    boundaries = {**cuts, source: min(m, cuts.get(source, m)), target: m}
                    taken = frozenset(boundaries.items())
                    if conflicts:
                        obligations = tuple(t for t in rest if self.name[t] or self.kind[t] or t in self.never
                                            or t in self.confirmed_names or t in self.excluded)
                        prior = reached[owner,m,obligations]
                        if prior:
                            continue
                    else:
                        prior = reached[owner,tuple(rest)]
                        if any(previous <= taken for previous in prior):
                            continue
                    prior.append(taken)
                    todo.append((owner, {**paths, source: first, target: second}, boundaries, route))
        return ()

    # Rows ----------------------------------------------------------------------------------------------------------------
    def mix(self, row, stays, names=()):
        """Cards change places, nobody knows how; names: which card lies where, as far as it is known."""
        old = [self.of[s] for s in stays]
        order, m = [0] * len(old), len(self.shuffles)
        for i, card in enumerate(names):
            if card and i < len(order):
                x = next((x for x in old[i : i + 1] + old if x and x not in order and self.label(x) == card), 0)
                order[i] = x
        rest = [x for x in old if x not in order]
        for i, x in enumerate(order):
            if not x:
                k = old[i] if old[i] in rest else rest[0]
                rest.remove(k)
                order[i] = k
        self.shuffles.append((row, []))
        new = [self.stay(x, m) for x in order]
        self.shuffles[m][1].extend(new)
        for s, card in zip(new, names):
            self.learn(s, card)
        return new

    def retain_targets(self, shuffle, blocked, *, fixed=()):
        """Constrain a shuffle by surviving and lost chain references.
        Match the revealed constraints once, before touching the engine.
        Exclusions concern individual stays, even for identical names.
        A fixed slot is kept for this assignment only. It is not new evidence.
        """
        _, stays = self.shuffles[shuffle]
        ways = [self.of[s] for s in stays]
        if len(set(ways)) != len(stays):
            return False
        cut = {w: self.cut(w, shuffle) for w in ways}
        head = {w: self.ways[w][:cut[w]] for w in ways}
        tail = {s: self.ways[w][cut[w]:] for s, w in zip(stays, ways)}
        options = {s: [w for w in sorted(ways, key=lambda w: w != self.of[s])
                       if (s not in fixed or w == self.of[s]) and w not in blocked.get(s, ())
                       and self.sound(head[w] + tail[s])]
                   for s in stays}
        assigned = {}

        def match(s, seen):
            for w in sorted(options[s], key=assigned.__contains__):
                if w in seen:
                    continue
                seen.add(w)
                if w not in assigned or match(assigned[w], seen):
                    assigned[w] = s
                    return True
            return False

        if not all(match(s, set()) for s in sorted(stays, key=lambda s: len(options[s]))):
            return False
        for w, s in assigned.items():
            if self.of[s] != w:
                self.trade(shuffle, w, self.of[s])
        for s, choices in blocked.items():
            self.excluded.setdefault(s, set()).update(head[w][-1] for w in choices if head[w])
        return True

    def take(self, p, z, i, card, move, up=None):
        """The stay at a place. One of a grave or a banished pile that is used is put on the pile's end first: there it is looked for by its name, and
        by whether it lies face-up (up), as far as that is told."""
        xs = self.at[p, z]
        s = xs[i] if i < len(xs) else 0
        if z in (GRAVE, OUT):
            mine = next((x for x in self.picked.get((p, z), ()) if x in xs and (not card or self.label(self.of[x]) in (0, card))), 0)
            if mine:
                self.picked[p, z].remove(mine)
                s = mine
            for lies in (lambda x: up is None or self.face.get(x, up) == up, lambda x: True) if not mine else ():
                if s and lies(s) and (not card or self.label(self.of[s]) == card):
                    break
                if x := next((x for x in reversed(xs) if x in self.meant and lies(x) and self.label(self.of[x]) == card), 0) if card and move else 0:
                    s = x
                    break  # what was aimed at
                if x := next((x for x in reversed(xs) if lies(x) and self.label(self.of[x]) == card), 0) if card else 0:
                    s = x
                    break
                if x := next((x for x in reversed(xs) if lies(x) and (not card or not self.label(self.of[x]))), 0):
                    s = x
                    break
            if s:
                xs.remove(s)
                None if move else xs.append(s)
        elif move and s:
            if z < 7 and i == 0 and len(xs) > 1:
                xs[0] = 0
            else:
                xs.pop(i)
            if xs == [0]:
                xs.clear()
        return s

    def apart(self, n, p, z, s, named=True):
        """The card of a grave or a banished pile that is used, aimed at (named) or taken may be any copy of it that lies there: which one is as open
        as after a shuffle. One that was aimed at is the one that is taken."""
        if not named and s in self.meant:
            return s
        name = self.label(self.of[s]) if s and z in (GRAVE, OUT) else 0
        xs = self.at[p, z]
        # A face-down banished card moves to the end of the pile before
        # it leaves. Its reported index need not be its earlier index.
        hidden = not named and z == OUT and s and self.face.get(s) == 0
        old = [x for x in xs if x != s and (name or hidden) and self.label(self.of[x]) == name and self.face.get(x) == self.face.get(s)]
        if named and s:
            self.meant.add(s)
        if not old:
            return s
        old.append(s)
        now = dict(zip(old, self.mix(n, old, [name] * len(old))))
        for x, y in now.items():
            self.face.update({y: self.face[x]} if x in self.face else {})
            if x in self.entries:
                self.entries[y] = self.entries.pop(x)
        for some in (xs, self.picked.get((p, z), [])):
            some[:] = [now.get(x, x) for x in some]
        self.meant.update(now[x] for x in old if x in self.meant)
        return now[s]

    def leaving(self, n, actual):
        """Reconcile an anonymous banished exit with the local object's
        history. The two earlier stays are not interchangeable elsewhere."""
        s = self.about[n]
        reported, m = self.of[s], self.mixed[s]
        if not actual or reported == actual or m is None or self.shuffles[m][0] != n:
            return False
        if not any(self.of[other] == actual for other in self.shuffles[m][1]):
            return False
        self.trade(m, reported, actual)
        if self.sound(self.ways[reported]) and self.sound(self.ways[actual]):
            return True
        self.trade(m, reported, actual)
        return False

    def put(self, p, z, i, s):
        xs = self.at[p, z]
        if z in (EXTRA, DECK) or z > OUT:
            return
        if z >= 7:
            xs.append(s)
        elif i == 0 and xs and xs[0] == 0:
            xs[0] = s
        else:
            xs.extend([0] * (i - len(xs)))
            xs.insert(i, s)

    def lie(self, board, hand):
        """What the board of a question shows: the order of the piles both players look into, monsters that changed places, a card not named so
        far."""
        lies = collections.defaultdict(dict)
        open_ = {(c["player"], c["index"]): int(c["face_up"]) for c in board["cards"] if c["locate"] == OUT}
        for c in board["cards"]:
            if c["card_id"] and c["locate"] != EXTRA:
                lies[c["player"], c["locate"]][c["index"]] = c["card_id"]
        for i, card in hand:
            lies[1 - board["my_player"], HAND][i] = card
        name = lambda s: self.label(self.of[s]) if s else 0
        for p in (0, 1):  # an exchange of places has no row of its own in older logs
            away = [z for z in range(7) if (p, z) in lies and self.at[p, z] and name(self.at[p, z][0]) not in (0, lies[p, z][0])]
            for z in away:
                y = next((y for y in away if y != z and name(self.at[p, y][0]) == lies[p, z][0]), None)
                if y is not None and name(self.at[p, z][0]) != lies[p, z][0]:
                    self.at[p, z], self.at[p, y] = self.at[p, y], self.at[p, z]
            for z in (GRAVE, OUT):
                xs, cards = self.at[p, z], lies[p, z]
                same = lambda s, i: z == GRAVE or self.face.get(s) in (None, open_.get((p, i)))
                fits = lambda s, i: same(s, i) and (
                    name(s) == cards[i] if i in cards else z == OUT and not open_.get((p, i), 1) or not name(s)
                )  # one that lies face down does not say what it is, also if that is known
                if all(fits(s, i) for i, s in enumerate(xs)):
                    continue
                left, out = list(xs), []
                for i in range(len(xs)):
                    s = next((x for x in left if fits(x, i)), 0) or (next((x for x in left if name(x) == cards[i]), 0) if i in cards else 0)
                    if s:
                        left.remove(s)
                    out.append(s)
                left.sort(key=lambda x: name(x) > 0)
                self.at[p, z] = [s or left.pop(0) for s in out]
        for (p, z), cards in lies.items():
            for i, card in cards.items():
                s = self.at[p, z][i] if i < len(self.at[p, z]) else 0
                if s and name(s) != card:
                    self.odd.append((len(self.about), "lies there", p, z, i, name(s), card)) if name(s) else self.learn(s, card)

    def piles(self):
        return {(p, z): [self.label(self.of[s]) if s else 0 for s in self.at[p, z]] for p in (0, 1) for z in (GRAVE, OUT)}

    def read(self, rows, order={}, aimed={}, same=(), *, arrivals=None):
        """The next rows of the log. `changed` becomes the first row from which on cards lay otherwise than was thought so far."""
        self.same = same
        start = len(self.rows)
        for row in rows:
            n = len(self.about)
            self.rows.append(row)
            self.about.append(0)
            source = arrivals.origin(n) if arrivals is not None else None
            if (not source and row[0] == "CardLockon" and row[2] & 255 == GRAVE and row[3] == 1
                    and n+1 in getattr(arrivals,"raised",{}) and self.retained_grave_top(rows,n-start,arrivals)):
                # Several identities may fit the unnumbered highlight.
                # Preserve the last proven order and leave about[n] unset.
                self.highlight = None
                continue
            stay = self.row(n, *row, order, aimed, source) or 0
            self.about[n] = stay
            flipped = row[0] == "CardFlipTurn" and place(row[1])[1] == OUT and row[3] != 4
            if stay and (row[0] == "CardMove" or flipped):
                self.entries.pop(stay, None)
                if flipped or place(row[3])[1] in (GRAVE, OUT):
                    self.entries[stay] = n + 1
                if flipped:
                    self.face[stay] = row[1] >> 14 & 1
            if row[0] == "ChainEnd" and n >= start + 3 and (top := returned_top(self.rows[n-3:n+1])):
                self.learn(self.about[n-2], top[1])
        self.picked = {}

    def retained_grave_top(self, rows, i, arrivals):
        """Can the existing order explain the next numbered promotion
        and the later exit of the original top without relabelling a
        card? This never identifies what the first highlight pointed at.

        The original top must itself leave from the projected interior
        slot. A top exit alone would allow another unreported promotion.
        """
        n = len(self.rows)-1
        _,p,slot,_,mid = rows[i]
        if (p not in (0,1) or mid or i+1 >= len(rows) or rows[i+1] != rows[i]
                or rows[i] != ["CardLockon",p,slot,1,0] or slot & 255 != GRAVE
                or n+1 not in arrivals.raised or arrivals.origin(n)):
            return None
        pile = self.at[p,GRAVE]
        order = [self.entries.get(t) for t in pile]
        if (len(order) < 2 or slot >> 8 != len(order)-1 or not all(order)
                or len(set(order)) != len(order)):
            return None
        top = order[-1]
        names = {entry:self.label(self.of[t]) for entry,t in zip(order,pile)}
        if not names[top]:
            return None
        for j in range(i+1,len(rows)):
            view,a,b,c,card = rows[j]
            if view == "CardMove" and place(c)[:2] == (p,GRAVE):
                return None
            if view == "CardLockon":
                location = a & 1,b & 255,b >> 8
            elif view in ("CardMove","CardHappen"):
                location = place(b if view=="CardMove" else a)
            else:
                continue
            if location[:2] != (p,GRAVE):
                continue
            source = arrivals.origin(n+j-i)
            pos = location[2]
            if (not source or source[1:] != (p,GRAVE) or source[0] not in order
                    or view == "CardHappen" and (b != card or not card or a >> 14 != 1)
                    or view == "CardMove" and (not card or b >> 14 != 1)
                    or card and card != names[source[0]] or pos >= len(order)
                    or pos != len(order)-1 and order[pos] != source[0]):
                return None
            entry = source[0]
            if entry == top:
                if view == "CardMove" and pos < len(order)-1:
                    return True
                return None
            if view == "CardMove" or pos == len(order)-1:
                order.remove(entry)
                if view != "CardMove":
                    order.append(entry)
        return None

    def tributes(self, n):
        """How many cards were Tributed right before a row."""
        k = 0
        for view, a, b, *_ in reversed(self.rows[:n]):
            if view != "CardMove" or a >> 16 & 255 not in (0, 6, 8):
                break
            k += a >> 16 & 255 == 8
        return k

    def covered_target(self, p, z, index, entry):
        """A target promoted to the top can be covered by cost payments.

        Follow the visible arrivals back to the highlight of that same
        slot. A departure, another choice or a chain boundary ends the proof.
        """
        pile = self.at[p, z]
        top = len(pile) - 1
        for n in range(len(self.rows) - 2, entry - 1, -1):
            view, a, b, c, name = self.rows[n]
            if view == "CardLockon":
                if (self.highlight and self.highlight[0] == n and top == index
                        and (a, b, c, name) == (p, index << 8 | z, 1, 0)):
                    # The last mark of a group is not an independent
                    # single target. Its siblings may already be numbered.
                    if n and self.rows[n-1] == self.rows[n]:
                        return None
                    return self.highlight
                return None
            if view == "CardHappen" and not c and not name and place(a)[:2] != (p, z):
                continue
            if view != "CardMove" or place(b)[:2] == (p, z):
                return False
            if place(c)[:2] == (p, z):
                if top <= index or place(c)[2] != top or self.entries.get(pile[top]) != n + 1:
                    return False
                top -= 1
        return False

    def promoted_exit(self, p, index, stay):
        """A numbered interior exit can settle an older, unnumbered group.

        Some recordings show the same top slot once per promoted card.
        Only the assignment *within* that run is unknown. Each anonymous
        mark made a new set of stays; a numbered or repeated mark did not.
        Keep the ways up to the first mark and the positions after it.
        """
        pile = self.at[p, GRAVE]
        slot = pile[index]
        last = self.mixed[stay]
        if last is None or last != self.mixed[slot]:
            return None
        end, members = self.shuffles[last]
        mark = self.rows[end]
        if (mark != ["CardLockon", p, mark[2], 1, 0] or mark[2] & 255 != GRAVE
                or self.rows[end + 1] == mark):
            return None
        start = end
        while start and self.rows[start-1] == mark:
            start -= 1
        first = last - (end - start)
        if first < 0 or first == last or len(members) != end-start+1:
            return None
        ways = [self.of[s] for s in self.about[start:end+1]]
        group = set(ways)
        if 0 in group or len(group) != len(members):
            return None
        for n, (row, batch) in enumerate(self.shuffles[first:last+1], start):
            if n != row or {self.of[s] for s in batch} != group:
                return None
        # Later payments may cover these cards, even across chains.
        # Do not reinterpret any later grave selection or activation.
        base = (mark[2] >> 8) + 1 - len(ways)
        if base < 0:
            return None
        covers = []
        for n in range(end+1, len(self.rows)-1):
            view, a, b, c, _ = self.rows[n]
            if (view == "CardLockon" and (a & 1, b & 255) == (p, GRAVE)
                    or view == "CardHappen" and place(a)[:2] == (p, GRAVE)):
                return None
            if view == "CardMove" and place(b)[:2] == (p, GRAVE):
                i = place(b)[2] - base
                if not 0 <= i < len(ways) or ways[i] != self.of[self.about[n]]:
                    return None
                ways.pop(i)
            if view == "CardMove" and place(c)[:2] == (p, GRAVE):
                if place(c)[2] != base+len(ways)+len(covers):
                    return None
                covers.append(n+1)
        if ([self.of[s] for s in pile[base:base+len(ways)]] != ways
                or [self.entries.get(s) for s in pile[base+len(ways):]] != covers
                or not base <= index < base+len(ways) or self.of[stay] not in ways):
            return None
        # Every surviving member must still lead back to its own arrival.
        for s in pile[base:base+len(ways)]:
            entry = self.entries.get(s)
            if (not entry or not 0 < entry <= start or self.of[self.about[entry-1]] != self.of[s]
                    or self.rows[entry-1][0] != "CardMove" or place(self.rows[entry-1][3])[:2] != (p, GRAVE)):
                return None
        x, y = self.of[stay], self.of[slot]
        left, right = self.ways[x], self.ways[y]
        i, j = self.cut(x, first), self.cut(y, first)
        if not self.sound(left[:i] + right[j:]) or not self.sound(right[:j] + left[i:]):
            return None
        self.trade(first, x, y)
        self.entries[stay], self.entries[slot] = self.entries[slot], self.entries[stay]
        self.changed = start if self.changed is None else min(self.changed, start)
        return slot

    def referenced(self, source, view, a, b):
        """An observed copy keeps its identity when promoted above a namesake."""
        entry, p, z = source
        pile = self.at[p, z]
        found = [s for s in pile if self.entries.get(s) == entry]
        if len(found) != 1:
            raise ValueError("missing or ambiguous public ledger arrival")
        s = found[0]
        index = b >> 8 if view == "CardLockon" else place(b if view == "CardMove" else a)[2]
        if not 0 <= index < len(pile):
            raise ValueError("public ledger slot out of range")
        if view == "CardMove" and z == GRAVE and pile[index] != s and index != len(pile) - 1:
            s = self.promoted_exit(p, index, s) or s
        if pile[index] != s and index != len(pile) - 1:
            mark = (view == "CardMove" and pile.index(s) < index
                    and self.covered_target(p, z, index, entry))
            if not mark:
                raise ValueError("public ledger slot disagrees with its arrival")
            # The departure identifies the earlier anonymous highlight.
            # Preserve activations and targets that preceded this mark.
            n, added = mark
            self.meant.difference_update(added)
            self.meant.add(s)
            self.about[n] = s
            self.changed = n if self.changed is None else min(self.changed, n)
            self.highlight = None
        picked = self.picked.get((p, z), ())
        if s in picked:
            picked.remove(s)
        if view == "CardMove":
            pile.remove(s)
        elif view != "CardFlipTurn":
            self.meant.add(s)
            if index == len(pile) - 1:
                pile.remove(s)
                pile.append(s)
        return s

    def row(self, n, view, a, b, c, card, order, aimed, source=None):
        at = self.at
        if view == "PhaseChange" or view == "ChainEnd" and c == 1:
            self.meant.clear()
            self.highlight = None
        if view == "CardMove":
            (p, z, i), (q, y, j) = place(b), place(c)
            under = at[p, z][1:] if a >> 16 & 255 == 1 and i == 0 and z < 7 and y < 7 else []
            if under:
                del at[p, z][1:]  # it takes its materials along
            if source:
                s = self.referenced(source, view, a, b)
            elif z not in (EXTRA, DECK) and z <= OUT:
                s = self.take(p, z, i, card, True, b >> 14 & 1 if z == OUT else None)
                s = self.apart(n, p, z, s, False)
            else:
                s = 0
            if not s:
                s = self.new(n)
            if y == OUT:
                self.face[s] = c >> 14 & 1
            self.about[n] = s
            self.learn(s, card)
            if not card and z in (HAND, DECK) and y < HAND:
                self.need(s, ("m" + ("", "1", "2")[min(2, self.tributes(n))] if a >> 16 & 255 == 5 else "n") if y < 7 else "f" if y == 12 else "b")
            self.put(q, y, j, s)
            for k, x in enumerate(under, 1):
                self.put(q, y, j + k, x)
            return s
        if view in ("CardHappen", "CardFlipTurn", "RunSummon", "RunSpSummon", "CutinSuccess"):
            p, z, i = place(a)
            if z in (EXTRA, DECK):
                return 0
            if source:
                s = self.referenced(source, view, a, b)
            elif view == "CardFlipTurn" and z == OUT and i < len(at[p, z]):
                # A reveal names the back in this slot. Looking it up by
                # its newly visible name would take an already open copy.
                s = at[p, z][i]
            else:
                s = self.apart(n, p, z, self.take(p, z, i, card if view != "CutinSuccess" else 0, False))
            if not s and view == "RunSpSummon":
                s = self.new(n)
                self.put(p, z, i, s)  # a Token
            if view != "CutinSuccess":
                self.learn(s, card)
            return s
        if view == "CardLockon":
            p, z, i = a & 1, b & 255, b >> 8
            if z in (EXTRA, DECK) or z > OUT:
                return 0
            if source:
                return self.referenced(source, view, a, b)
            if n in self.same and self.about[n - 1]:
                return self.about[n - 1]
            known, up = aimed.get(n, (0, None))
            s = self.take(p, z, i, card or known, False, up if z == OUT else None)
            # Distinct highlights exclude the entire preceding selection,
            # even when every card was displayed in the same top slot.
            m = n
            while z in (GRAVE, OUT) and m and self.rows[m-1][0] == view and self.rows[m-1][3] == c:
                m -= 1
            chosen = {self.of[x] for x in self.about[m:n]}
            if s and self.of[s] in chosen:
                xs = at[p, z]
                name = self.label(self.of[s])
                s = next((x for x in reversed(xs) if self.of[x] not in chosen and self.label(self.of[x]) == name
                          and (up is None or self.face.get(x, up) == up)), s)
                xs.remove(s)
                xs.append(s)
            if z in (GRAVE, OUT) and c == 1 and not card:
                previous = self.meant.copy()
                seen = s in previous
                s = self.apart(n, p, z, s)
                self.highlight = n, set() if seen else {x for x in self.meant - previous if self.of[x] == self.of[s]}
            else:
                s = self.apart(n, p, z, s)
            self.learn(s, card)
            return s
        if view == "BattleAttack":
            xs = at[b, c] if b >= 0 and 0 <= c < 7 else at[a & 1, a >> 8]
            return xs[0] if xs else 0
        if view == "CardSwap":
            x, y = place(b)[:2], place(c)[:2]
            at[x], at[y] = at[y], at[x]
        elif view == "HandShuffle":
            p = a & 1
            at[p, HAND] = self.mix(n, at[p, HAND], order[n][1] if n in order else ())
        elif view == "MonstShuffle":
            zones = [z for z in range(HAND) if b >> z & 1 and at[a & 1, z]]
            for z, s in zip(zones, self.mix(n, [at[a & 1, z][0] for z in zones], [order[n][1].get(z, 0) for z in zones] if n in order else ())):
                at[a & 1, z][0] = s
        return 0


def target_links(rows, links):
    """Associate lock events with the visible targets of their own chain link."""
    links = links or ()
    records = {x["number"]:x for x in links}
    unique = collections.Counter(x["number"] for x in links)
    chain = {n:x["targets"] for n,x in records.items() if unique[n] == 1}
    attached,link,shown = set(),None,{}
    for n in range(len(rows) - 1, -1, -1):
        if rows[n][0] == "ChainEnd" and rows[n][3] == 1:
            break
        if rows[n][0] == "ChainSet":
            _,owner,zone,link,mid = rows[n]
            # A layer number by itself cannot identify a target if a
            # duplicate snapshot or another activation claims that number.
            record = records.get(link,{})
            if (link in attached or any(record.get(k,v) != v
                    for k,v in (("player",owner&1),("zone",zone),("card",mid)))):
                chain.pop(link,None)
            attached.add(link)
        elif rows[n][0] == "CardLockon" and not rows[n][3] and link in chain:
            shown[n] = link
    return {n:link for n,link in shown.items() if link in chain}, chain


def orders(q, start, me, before=None):
    """What order each hand had after each time it was shuffled, and which card of a grave or a banished pile each row is about that does not
    name it, by the board the seat sees at the question and the moves before: ({row: (player, cards)}, {row: card}, the rows about the same
    card as the row before them). before: the piles as they lay before the rows, by the names."""
    rows, b = q["facts"]["log"], q["frame"]["board"]
    end = {(p, z): [0] * b["counts"][p][z] for p in (0, 1) for z in (GRAVE, OUT)}
    order, faces = {}, {}
    for c in b["cards"]:
        if c["locate"] in (GRAVE, OUT) and c["index"] < len(end[c["player"], c["locate"]]):
            end[c["player"], c["locate"]][c["index"]] = c["card_id"]
            faces[c["player"], c["locate"], c["index"]] = int(bool(c["face_up"]))
    shown, chain = target_links(rows, q["facts"].get("chain"))
    same = repeated_marks(rows, before, end)
    aimed = aims(rows, end, same, faces, shown, chain)
    aimed, same = {start + n: card for n, card in aimed.items()}, {start + n for n in same}
    for p in (0, 1):
        hand = [0] * b["counts"][p][HAND]
        for c in b["cards"]:
            if (c["player"], c["locate"]) == (p, HAND):
                hand[c["index"]] = c["card_id"]
        for i, card in q["facts"]["hand"] if p != me else ():
            if i < len(hand):
                hand[i] = card
        for n in range(len(rows) - 1, -1, -1):
            view, x, y, z, cid = rows[n]
            if view == "HandShuffle" and x & 1 == p:
                order[start + n] = p, hand
                hand = [0] * len(hand)
            elif view == "CardMove":
                frm, to = place(y), place(z)
                if to[:2] == (p, HAND) and to[2] < len(hand):
                    del hand[to[2]]
                if frm[:2] == (p, HAND):
                    hand.insert(frm[2], cid)
    field = {c["locate"]: c["card_id"] for c in b["cards"] if c["player"] == me and c["locate"] < HAND and c["index"] == 0}
    for n in range(len(rows) - 1, -1, -1):  # my own monsters that were shuffled lie as I see them
        view, x, y, z, cid = rows[n]
        if view == "MonstShuffle" and x & 1 == me:
            order[start + n] = me, field
            field = {}
        elif view == "CardMove":
            frm, to = place(y), place(z)
            if to[0] == me and to[1] < HAND and not to[2]:
                field.pop(to[1], None)
            if frm[0] == me and frm[1] < HAND and not frm[2]:
                field[frm[1]] = cid
        elif view == "CardSwap" and place(y)[0] == place(z)[0] == me:
            i, j = place(y)[1], place(z)[1]
            field = {{i: j, j: i}.get(k, k): card for k, card in field.items()}
    return order, aimed, same


def aims(rows, end, same, faces={}, shown={}, chain={}, *, final_slots=None, departures=None, final_entries=None):
    """Back from the piles at the end over the rows: the card each row that names a place of a pile is about, and whether it lay face-up. faces: which
    do at the end, shown: by row the link it was aimed at for, chain: where what the links aim at lies at the end.
    final_slots, if supplied, records only the cells still in that pile at the snapshot.
    Only piles included in end participate. A cross-pile movement still affects each included end."""
    aimed, piles = {}, {z: [(card, faces.get((*z, i))) for i, card in enumerate(xs)] for z, xs in end.items()}
    if final_slots is not None:
        original = {z: tuple(xs) for z, xs in piles.items()}
    removed, restored = [], set()
    identified, serials, displaced = {}, {}, {}

    def identify(cell, serial):
        if serial in identified or id(cell) in serials:
            raise ValueError("duplicate public pile arrival")
        identified[serial] = cell
        serials[id(cell)] = serial

    def still_on_top(n, spot, xs, cell):
        # A resolution highlight may point at the last target again.
        # Undoing it as another promotion would rotate the original
        # target group twice. Require the earlier public reference and
        # either the same arrival or a unique, still open printing.
        p,z,i = spot
        if i != len(xs)-1 or not cell[0] or z == OUT and not cell[1]:
            return False
        for j in range(n-1,-1,-1):
            v,a,b,c,mid = rows[j]
            if (v in ("PhaseChange","TurnChange","Ended") or v == "ChainEnd" and c == 1
                    or v == "CardMove" and (p,z) in (place(b)[:2],place(c)[:2])
                    or v in ("CardHappen","CardFlipTurn") and place(a)[:2] == (p,z)):
                return False
            if v != "CardLockon" or (a & 1,b & 255) != (p,z):
                continue
            entry = getattr(rows[j],"target_entry",0)
            if (c != 0 or b >> 8 != i or not entry or mid not in (0,cell[0])
                    or getattr(rows[j],"prior_card",0) != cell[0]):
                return False
            if entry in identified or id(cell) in serials:
                return identified.get(entry) is cell
            if z == OUT and any(up is None for _,up in xs):
                return False
            names = [code for code,up in xs if z == GRAVE or up]
            return all(names) and names.count(cell[0]) == 1
        return False

    for (p, zone, index), entry in (final_entries or {}).items():
        if entry and (p,zone) in piles and 0 <= index < len(piles[p,zone]):
            identify(piles[p,zone][index], entry)
    left = {
        link: {pile: [piles[pile][i] for p, z, i in spots if (p, z) == pile and i < len(piles[pile])] for pile in piles}
        for link, spots in chain.items()
    }
    at = lambda xs, cell: next((k for k, x in enumerate(xs) if x is cell), -1)
    for n in range(len(rows) - 1, -1, -1):
        view, x, y, z, cid = rows[n]
        if view == "CardMove":
            frm, to = place(y), place(z)
            if to[:2] in piles and (xs := piles[to[:2]]):
                i = min(to[2], len(xs) - 1)
                if departures is not None and (getattr(rows[n], "arrival", 0) or to[1] == OUT):
                    # A later promotion changes the slot, not the recorded
                    # arrival. Never consume another numbered object, or a
                    # public copy to undo a face-down arrival of that name.
                    arrival = getattr(rows[n], "arrival", 0)
                    up = to[1] == GRAVE or bool(z >> 14 & 1)
                    if arrival and arrival in identified:
                        i = at(xs, identified[arrival])
                        if i < 0 or cid and xs[i][0] != cid or not up or to[1] == OUT and not xs[i][1]:
                            raise ValueError("inconsistent public arrival and departure")
                    else:
                        possible = [k for k, cell in enumerate(xs)
                                    if (not arrival and up or id(cell) not in serials)
                                    and (to[1] == GRAVE or cell[1] is None or bool(cell[1]) == up)
                                    and (not cid or cell[0] == cid or not cell[0])]
                        if not possible:
                            raise ValueError("inconsistent public arrival and departure")
                        if i not in possible:
                            i = possible[-1]
                elif cid and xs[i][0] != cid:
                    i = next((k for k in range(len(xs) - 1, -1, -1) if xs[k][0] == cid), i)  # one that was used since lies behind it
                xs.pop(i)
            if frm[:2] in piles:
                cell = (cid, y >> 14 & 1)
                piles[frm[:2]].insert(frm[2], cell)
                if departures is not None and getattr(rows[n], "entry", None):
                    identify(cell, rows[n].entry)
                    removed.append((cell, rows[n].entry))
                    restored.add(id(cell))
        elif view == "CardFlipTurn" and departures is not None and place(x)[1] == OUT and place(x)[:2] in piles:
            p, zone, index = place(x)
            xs = piles[p,zone]
            up = bool(x >> 14 & 1)
            if index >= len(xs):
                raise ValueError("inconsistent banished flip")
            # A subsequent promotion can displace this slot. Only a
            # single unbound object of the recorded face can replace it.
            possible = [j for j, item in enumerate(xs) if id(item) not in serials
                        and item[1] is not None and bool(item[1]) == up
                        and (not cid or not item[0] or item[0] == cid)]
            if index not in possible:
                if (len(possible) != 1 or id(xs[index]) not in displaced
                        or id(xs[possible[0]]) not in displaced):
                    raise ValueError("inconsistent banished flip")
                index, = possible
            # A flip begins a different public stay. Only an earlier
            # public observation may supply the former printing.
            previous = getattr(rows[n], "prior_card", 0) if not up else 0
            xs[index] = cell = (previous, not up)
            if not up and (entry := getattr(rows[n], "entry", 0)):
                identify(cell, entry)
                removed.append((cell, entry))
        elif view in ("CardLockon", "CardHappen"):
            spot = (x & 1, y & 255, y >> 8) if view == "CardLockon" else place(x)
            if spot[:2] in piles and spot[2] < len(piles[spot[:2]]):  # it was put on the end when it was chosen: it lay further in before
                xs = piles[spot[:2]]
                original_slot = cell = xs[spot[2]]
                if n in same or (departures is not None and view == "CardLockon" and z == 1
                                 and not getattr(rows[n],"target_entry",0) and cid in (0,cell[0])
                                 and still_on_top(n,spot,xs,cell)):
                    aimed[n] = cell
                    continue
                if view == "CardHappen" and cid and cell[0] != cid:
                    cell = next((c for c in reversed(xs) if c[0] == cid), cell)
                # Several previously promoted targets can leave in
                # either order, and the resolving link may move its own
                # source first. The last reported slot then refers to a
                # different object. Bind only a departure still present
                # in this pile at this exact point in the reverse walk.
                entry = getattr(rows[n], "target_entry" if view == "CardLockon" else "source_entry", 0)
                mine = left.get(shown.get(n), {}).get(spot[:2], [])
                if entry and entry in identified:
                    cell = identified[entry]
                    if at(xs,cell) < 0 or cid and cid != cell[0] or spot[1] == OUT and not cell[1]:
                        raise ValueError("inconsistent public target departure")
                elif (entry and (prior := cid if view == "CardHappen" else getattr(rows[n], "prior_card", 0))
                      and (view != "CardHappen" or id(original_slot) in restored)
                      and any(c is original_slot and serial != entry for c, serial in removed)):
                    # Only one of a group may have left. Restoring it
                    # at the promoted slot can cover a different target
                    # or the source of a previous activation.
                    # Use the survivor's own public printing and reject
                    # any slot already tied to a different public stay.
                    options = [c for c in xs if c[0] == prior and id(c) not in serials
                               and (spot[1] == GRAVE or c[1])]
                    if len(options) != 1 or cid and cid != prior:
                        raise ValueError("ambiguous surviving public target")
                    cell, = options
                    identify(cell, entry)
                elif view == "CardHappen" and entry:
                    if not cid or cell[0] != cid or spot[1] == OUT and not cell[1]:
                        raise ValueError("inconsistent public activation")
                    identify(cell, entry)
                elif (known := [c for c in mine if at(xs,c) >= 0 and (not entry or id(c) not in serials)]):
                    if not any(c is cell for c in known):
                        cell = max(known, key=lambda c: at(xs, c))
                if view == "CardLockon" and entry and (prior := getattr(rows[n], "prior_card", 0)):
                    if cell[0] != prior or cid and cid != prior:
                        raise ValueError("inconsistent public target printing")
                    # Two links may point to the same final slot. A
                    # later promotion can put a target of the *previous*
                    # prompt there. Retain that identified arrival so
                    # it cannot replace another member of this interval.
                    if entry not in identified:
                        options = [c for c in xs if c[0] == prior and id(c) not in serials
                                   and (spot[1] == GRAVE or c[1])]
                        if id(cell) in serials:
                            raise ValueError("conflicting public target entry")
                        # A later link can raise one member of an
                        # earlier group again. Its only lock and only
                        # surviving target identify the instance even
                        # when another copy has the same printing.
                        link = shown.get(n)
                        sole = (link is not None and z == 0 and spot[1] == GRAVE
                                and len(mine) == 1 and mine[0] is cell and cell is original_slot
                                and chain.get(link) == [list(spot)]
                                and sum(number == link for number in shown.values()) == 1)
                        if (len(options) == 1 and options[0] is cell) or sole:
                            identify(cell,entry)
                if (j := at(mine, cell)) >= 0:
                    del mine[j]
                index = at(xs, cell)
                if departures is not None and spot[1] == OUT and index > 0:
                    displaced.update((id(c), c) for c in xs[:index+1])
                xs.pop(index)
                xs.insert(0, cell)
                aimed[n] = cell
    if final_slots is not None:
        for n, cell in aimed.items():
            view, x, y, _, _ = rows[n]
            pile = (x & 1, y & 255) if view == "CardLockon" else place(x)[:2]
            index = at(original[pile], cell)
            if index >= 0:
                final_slots[n] = (*pile, index)
    if departures is not None and removed:
        by_cell = {id(cell): entry for cell, entry in removed}
        departures.update((n, by_cell[id(cell)]) for n, cell in aimed.items() if id(cell) in by_cell)
    return aimed


def repeated_marks(rows, before, end):
    """A target (kind 0) is a distinct object. A resolution highlight
    (kind 1) can be repeated on one object. The engine promotes each
    selected card to the top, so several objects can have the same
    displayed index. Count the objects separately in each pile."""
    same = set()
    i = 0
    while i < len(rows):
        view, player, slot, kind, _ = rows[i]
        pile = player & 1, slot & 255
        j = i + 1
        if view == "CardLockon" and kind == 1 and pile[1] in (GRAVE, OUT):
            while j < len(rows) and rows[j][:4] == rows[i][:4]:
                j += 1
        if j > i + 1:
            # Each successive exit from the top is a separate object,
            # even if all their names match or remain hidden.
            k, top, exits = j, slot >> 8, 0
            while k < len(rows) and rows[k][0] == "CardLockon":
                k += 1
            while k < len(rows) and rows[k][0] == "CardMove" and exits < j - i:
                frm, to = place(rows[k][2]), place(rows[k][3])
                if frm[:2] == pile:
                    if frm[2] != top - exits:
                        break
                    exits += 1
                if to[:2] == pile:
                    break
                k += 1
            count = max(1, exits)
            if not exits and before:
                # If they stayed in the pile, unselected cards retain
                # their relative order. Match that prefix once. The
                # remaining suffix had to be promoted by these marks.
                old, new = before.get(pile, ()), end[pile][:top + 1]
                if len(old) == top + 1 and 0 not in old and collections.Counter(old) == collections.Counter(new):
                    prefix = 0
                    for name in old:
                        if name == new[prefix]:
                            prefix += 1
                    # Repeated copies across the boundary include one
                    # that could already have occupied the top position.
                    while 0 < prefix < len(new) and new[prefix - 1] == new[prefix]:
                        prefix -= 1
                    count = max(1, len(old) - prefix)
            same.update(range(i + count, j))
        i = j
    return same
