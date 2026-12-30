"""Where a duel could not be followed: at the seat's next free choice the cards are put as it sees them, and it goes on from there."""

import collections
import ctypes as C

from . import engine as d
from .base import (
    ATTACK,
    DECK,
    DEFENSE,
    EXTRA,
    FACES,
    FILLER,
    FIRST,
    GRAVE,
    HAND,
    LARGE,
    LEVEL,
    MONSTER,
    NEGATED,
    NODES,
    OUT,
    SEVERAL,
    TRAP,
    Lost,
)
from .ledger import place
from .pending import LINKED, LINKS, LINK_CAPACITY, LINK_SIZE

ASKED = [("asked",)]  # no call: the question that is open is looked at
# by the record that names what a monster was made of, the client's kinds of card (CardKind): Fusion, Synchro, Ritual, Link
FUSION, RITUAL, CONTACT = 1014, 1013, 1015  # the last: a Fusion Monster that came by its own condition, no effect made it
MADE = {FUSION: {2, 3, 39, 41, 48, 50, 51}, 1017: {17, 18, 19, 21, 36}, RITUAL: {4, 5, 38, 47, 52, 53}, 1052: {42, 43}}
UNION = 8, 37
TURN, PHASE, WHOSE = 15380, 15388, (15368, 15372)
ASKS = 15520, 15524, 15528, 15530  # why it asks whether I chain: the way, the kind of the last link and whose, its card, flags
SPARE = 9  # a temporary slot in a private copy of the engine


class Land:
    # What hangs on a zone, a card or a player: a list of records in the engine's memory, 16 bytes each -------------------------------------------
    def word(self, at):
        return C.c_uint16.from_address(self.at + at)

    def zone(self, p, z):
        """Where the engine keeps a zone: its card, at 8 the list of what lasts on it, at 10 of its materials, at 12 its counters, at 16 its flags."""
        return 3548 * p + 92 + 28 * z

    def players(self, p):
        """Where the list of what lasts on a player begins."""
        return 3548 * p + 464

    def records(self, head):
        """Validate the private engine's linked list before mutating it."""
        n, seen, addresses = self.word(head).value, set(), []
        while n:
            if n >= 256 or n in seen:
                raise Lost("invalid or cyclic effect list")
            seen.add(n)
            at = NODES + 16 * n
            addresses.append(at)
            n = self.word(at + 12).value
        return addresses

    def hung(self, head):
        """The records of a list: number, flags, value, card, when."""
        out = []
        for at in self.records(head):
            out.append(
                (
                    self.word(at).value,
                    self.word(at + 2).value,
                    C.c_uint32.from_address(self.at + at + 4).value,
                    self.word(at + 8).value,
                    self.word(at + 10).value,
                )
            )
        return out

    def hang(self, head, t, flags, value=0, card=0):
        n = next((n for n in range(1, 256) if not self.word(NODES + 16 * n + 2).value & 15), 0)
        if not n:
            raise Lost("the engine has no room for another record")
        chain = self.records(head)
        at, last = NODES + 16 * n, chain[-1] + 12 if chain else head
        if at in chain:
            raise Lost("a free effect record is still linked")
        C.memset(self.at + at, 0, 16)
        for k, x in ((0, t), (2, flags), (8, card), (10, self.word(0x3C00).value)):
            self.word(at + k).value = x
        C.c_uint32.from_address(self.at + at + 4).value = value
        self.word(last).value = n

    def unhang(self, head, which):
        """Takes the records out for which that is true of number, flags, value and card."""
        last = head
        for at in self.records(head):
            if which(self.word(at).value, self.word(at + 2).value, C.c_uint32.from_address(self.at + at + 4).value, self.word(at + 8).value):
                self.word(last).value = self.word(at + 12).value
                C.memset(self.at + at, 0, 16)
            else:
                last = at + 12

    def drift(self, calls, use=0xFFFF, then=None):
        """On to the next question whatever happens on the way: the log is not asked. use: the card that may be used whatever it needs; then: what is
        done as soon as a link of a chain is set."""
        e, seat = self.e, self.seat
        self.force.let(*[use] * (use != 0xFFFF))
        if calls:
            e.respond(self.waiting, calls)
        else:
            e.waiting = None  # a changed board is presented anew
        self.waiting = None
        while True:
            over = self.act_() > 0
            new, e.events = e.events, []
            asked = None
            for k, a, b, c, commander, speaker in new:
                view = d.VIEWS[k]
                who = a if view == "RunList" else speaker if view == "RunDialog" else commander
                self.public.event(view, a, b, c)
                seat.event(view, a, b, c, who)
                if view in d.ASKING.values():
                    asked = e.waiting
            if then and any(d.VIEWS[k] == "ChainSet" for k, *_ in new):
                then()
                then = None
            if self.say:
                self.say("     act", [(d.VIEWS[k], a, b, c, x, y) for k, a, b, c, x, y in new])
            if over:
                raise Lost("the duel is over there")
            if asked:
                self.waiting = asked
                return asked

    def land(self, q):
        """The duel could not be followed to this question. If it is a free choice of mine, the engine is led on to that turn and phase, where nobody
        does anything, and the cards are put as the seat sees them; what the ledger knows of each goes on from there."""
        f, b = q["frame"], q["frame"]["board"]
        if f["window"] != "WaitInput" or f["subtype"] not in (2, 3) or b["turn_player"] != self.me:
            raise Lost("no free choice of mine")
        self.put(q, len(self.want), self.asked[-1]["lies"], len(self.asked) - 1)
        self.apart(q)
        self.landing = len(self.asked) - 1, self.keep("landing")
        self.stack = [self.landing[1]]

    def stand(self, q):
        """A question of mine where a card of mine can be used in answer to something, none of which was followed: the cards are put as the seat sees
        them now. In a chain, a card that needs nothing is used, so that the engine asks whether anybody chains to it, and what it has of that link is
        written over with what the server told of the real ones. Without one it is the first time I am asked in that phase."""
        f, b, links, me, e = q["frame"], q["frame"]["board"], q["facts"]["chain"], self.me, self.e
        kind = 5 if links else 4
        if (f["window"], f["subtype"]) != ("WaitInput", kind) or any(x["state"] for x in links):
            raise Lost("no question of that kind")
        now, here = (b["turn"], b["phase"]), (len(self.want), self.asked[-1]["lies"], len(self.asked) - 1, bool(links))
        self.back(self.stack[self.mine()])
        if links or b["phase"] not in (1, 5) or (e("DuelGetTurnNum"), e("DuelGetCurrentPhase")) >= now:
            self.put(q, *here)
        else:  # what that phase sets off is asked as it begins: the cards have to lie there by then
            before = next((r[2] for r in reversed(self.want) if r[0] == "PhaseChange" and r[2] < b["phase"]), 0)
            before = max(before, e("DuelGetCurrentPhase") * (e("DuelGetTurnNum") == b["turn"]))
            try:
                self.put(dict(q, frame=dict(f, board=dict(b, phase=before))), *here)
            except Lost:  # the engine does not stop there again
                self.put(q, *here)
        self.request()
        self.settle(q)
        lent, done = None, not links  # whose place the card is used in, and whether its link is set

        def back():
            nonlocal lent
            if lent:
                C.memmove(self.at + self.zone(lent[0], SPARE), lent[1], 28)
                lent = None

        def told():
            nonlocal done
            done = True
            back()
            for at, x in (TURN, b["turn"]), (PHASE, b["phase"]), *((at, b["turn_player"]) for at in WHOSE):
                C.c_uint32.from_address(self.at + at).value = x
            self.chain(links)

        visited = set()
        while True:
            view, a, x, c, who = self.waiting
            calls, use = [], self.uid(lent[0], SPARE, 0) if lent and not done else 0xFFFF
            at = e("DuelGetTurnNum"), e("DuelGetCurrentPhase")
            if not links and at > now:
                break
            state = self.waiting, done, lent and lent[0], d.question_state(e)
            if state in visited:
                raise Lost("repeated question while restoring a response window")
            visited.add(state)
            if view == "RunDialog" and a == 4:
                calls = [("DuelDlgSetResult", int((links or at == now) and c != 4 and who == (me if done else lent and lent[0])))]
            elif view != "WaitInput" or not 1 < a < 6:
                calls = d.unoffered(e, view, a, x, c, FIRST)
            elif done and (a, who) == (kind, me) and (links or at == now):
                if links:
                    self.first_asked(links[-1])
                self.request()
                return
            elif done:
                calls = [("DuelComCancelCommand2", 0)] if a > 3 else [("DuelComMovePhase", 5)]
            elif lent and who == lent[0]:
                calls = [("DuelComDoCommand", who, SPARE, 0, 3)]
            if not done and (not lent or view == "WaitInput" and 1 < a < 6 and who != lent[0]):
                back()
                lent = who, C.string_at(self.at + self.zone(who, SPARE), 28)
                C.memset(self.at + self.zone(who, SPARE), 0, 28)
                e("DuelComCheatCard", who, SPARE, 0, TRAP, 0, 0)
                calls = []  # it asks anew
            self.drift(calls, use, None if done else told)
        raise Lost("it does not ask me there")

    def step(self, q):
        """A list that my choice before has opened: the cards are put as they lay at that choice, and it is made."""
        k = len(self.asked) - 2
        real = self.asked[k]
        r = real["said"][0]
        if k < 0 or r["frame"]["window"] != "WaitInput" or r["frame"]["subtype"] not in (2, 3):
            raise Lost("no free choice before it")
        self.put(r, real["end"], real["lies"], k)
        self.request()
        self.settle(r)
        self.landing = k, self.keep("landing")
        self.stack = [self.landing[1]]
        self.depart()
        self.follow(q)

    def first_asked(self, last):
        """Whether what the last link does lets me chain to it, or I am only asked as well: the server has said so with its question before."""
        ask = next((x["ask"] for x in reversed(self.asked[:-1]) if x["ask"][0] == "RunDialog" and x["ask"][1] == 4), None)
        his = last["player"] != self.me
        mine = 2, 3 + 4 * his + (self.manner(last, 0) == 0), last["card"], 0x5000
        for k, x in zip(ASKS, mine if ask and ask[3] else (3, 205, 0, 0x2000)):
            self.word(k).value = x

    def manner(self, x, k):
        """How a link's effect was used: 0, a Spell or Trap Card's activation; 1, on the field; 2, elsewhere; 3, on the field, at any time."""
        if x["zone"] >= HAND:
            return 2
        if x["zone"] > 6:
            rows = self.want
            n = next((n for n in range(len(rows) - 1, 0, -1) if rows[n][0] == "ChainSet" and rows[n][3] & 0xFFFF == x["number"]), 0)
            n = next((m for m in range(n, 0, -1) if rows[m][0] == "CardHappen"), 0)
            view, a, b, c, _ = rows[n - 1]
            at = c if view == "CardMove" else a if view == "CardFlipTurn" and b == 1 else None
            if not x["effect"] or n and at is not None and place(at)[:2] == (x["player"], x["zone"]):
                return 0  # it had just come there, or been turned up
        return 3 if k else 1

    def chain(self, links):
        """The links of a chain that is being built, as the server told them, in place of the ones the engine has."""
        if len(links) > LINK_CAPACITY or any(not isinstance(x,dict) or type(x.get("number")) is not int
                                            or x["number"] != k for k,x in enumerate(links,1)):
            raise Lost("chain is not representable in the local link table")
        C.memset(self.at + LINKS, 0, LINK_SIZE * len(links))
        self.public.chain = []
        for k, x in enumerate(links):
            uid = self.uid(*x["now"]) if x.get("now") else 0
            aims = [t for t in x["targets"] if self.uid(*t)]
            codes = [t[0] | t[1] << 1 | self.uid(*t) << 6 | (self.e("DuelGetCardFace", *t) & 1) << 15 for t in aims][:7]
            row = [
                x["card"],
                x["player"],
                x["zone"],
                0,
                self.manner(x, k),
                0,
                1,
                1,
                0,
                0,
                0,
                uid,
                5,
                0,
                len(codes),
                int(bool(codes)),
                len(codes),
                *codes,
            ]
            row += [0] * (27 - len(row)) + [32]
            C.memmove(self.at + LINKS + LINK_SIZE * k, (C.c_uint16 * 28)(*row), LINK_SIZE)
            self.public.chain.append(
                dict(
                    player=x["player"],
                    zone=x["zone"],
                    uid=uid,
                    number=x["number"],
                    card=x["card"],
                    effect=x["effect"],
                    targets=[dict(slot=tuple(t), uid=self.uid(*t)) for t in aims],
                    state=0,
                )
            )
        for at, x in ((LINKED - 12, len(links)), (LINKED, len(links)), (LINKED + 12, LINKS + 8 + LINK_SIZE * len(links))):
            self.word(at).value = x

    def put(self, q, row, lies, nxt, late=False):
        """The engine is led on to the turn and phase of a board, where nobody does anything, and the cards are put as it has them, what lies there by
        the ledger too. row: how far the log had come there; nxt: my next question from there; late: a later phase of the turn will do."""
        b, e = q["frame"]["board"], self.e
        top = self.stack[self.mine()]
        self.back(top)
        since = max(self.cursor, max((n + 1 for n, r in enumerate(self.want[:row]) if r[0] == "TurnChange"), default=0))
        begun = max((n for n, r in enumerate(self.want[:row]) if r[0] == "TurnChange"), default=0)
        mine_ = [(n, r) for n, r in enumerate(self.want[:row]) if n > begun and r[0] == "CardHappen" and r[1] & 1 == self.me]
        uses = [(n, self.first(r[4] or r[2]), place(r[1])[1]) for n, r in mine_]
        self.gap = b["turn"], (self.gap[1] if self.gap[0] == b["turn"] else set()) | {
            card for n, card, _ in uses if n >= since
        }
        goal = b["turn"], b["phase"]
        asked = self.drift(top.ways[0]) if top.ways and top.ways[0] not in ([], ASKED) else self.waiting or self.drift([])

        draws = b["phase"] == 0 and any(r[0] == "CardMove" and r[1] >> 16 & 255 == 9 for r in self.want[row : row + 3])

        def there(view, a, who):
            """In a Main or Battle Phase the turn player may do what they like; in another one it is the first question, before or after the draw."""
            if 1 < b["phase"] < 5:
                return view == "WaitInput" and a == (3 if b["phase"] == 3 else 2) and who == b["turn_player"]
            return (view, a) == ("WaitInput", 1) if draws else (view, a) != ("WaitInput", 1)

        def calm(asked):
            """On to that question: nobody does anything on the way."""
            before = None
            seen = set()
            while True:
                view, a, x, c, who = asked
                now = e("DuelGetTurnNum"), e("DuelGetCurrentPhase")
                if now == goal and there(view, a, who) or late and goal < now < (goal[0] + 1, 0):
                    return
                if now > goal:
                    raise Lost("the shadow is farther on: %s, not %s" % (now, goal))
                state = asked, now, d.question_state(e)
                if state in seen:
                    raise Lost("unchanged question while reconstructing the board")
                seen.add(state)
                if view == "WaitInput" and a in (2, 3):
                    calls = [("DuelComMovePhase", 5 if now[0] < goal[0] or goal[1] == 5 else 3 if now[1] == 2 else 4)]
                elif view == "WaitInput" and a == 1:
                    calls = [("DuelComDoCommand", e("DuelWhichTurnNow"), DECK, 0, 13)]
                elif view == "RunDialog" and a in (2, 3, 4) and (view, a, x, c) != before:
                    calls = [("DuelDlgSetResult", int(a == 2))]
                elif view == "WaitInput" and a < 7 and (view, a, x, c) != before:
                    calls = [("DuelComCancelCommand2", 0)]
                else:
                    calls = d.unoffered(e, view, a, x, c, FIRST)
                if self.say:
                    self.say("   drift", asked, now, "goal", goal, "does", calls)
                before = view, a, x, c
                asked = self.drift(calls)

        try:
            calm(asked)
        except Lost:  # what lies there from before does something on the way: with nothing there nothing can
            self.back(top)
            for p in (0, 1):
                for z in (*range(HAND), HAND, GRAVE, OUT):
                    for i in reversed(range(1 if z < HAND else e("DuelGetCardNum", p, z))):
                        if e("DuelGetCardNum", p, z):
                            e("DuelComCheatCard", p, z, i, 0, 0, 0)
            self.stats["cards taken away first"] += 1
            calm(self.drift([]))
        came = {place(r[3])[:2] for r in self.want[top.cursor : row] if r[0] == "CardMove"}
        old = [(p, z) for p, z in sorted(came) if z < HAND and e("DuelGetCardNum", p, z)]
        for p, z in old:  # what lies there came after that, and is not the card that lay there then, though it may have its name
            e("DuelComCheatCard", p, z, 0, 0, 0, 0)
        if old:
            calm(self.drift([]))
        laid = set()  # the zones with a card that is put there now
        corrections = set()
        while rows := self.amiss(q, lies):
            state = tuple(map(tuple, rows)), d.question_state(e)
            if state in corrections:
                raise Lost("repeated correction while restoring the board")
            corrections.add(state)
            if self.say:
                self.say("   put", rows)
            for r in rows:
                if r[0] == "bare":
                    self.unhang(self.zone(*r[1:]) + 10, lambda *x: True)
                elif r[0] == "face":
                    C.c_uint16.from_address(self.at + FACES[r[1]] + 2 * r[2]).value = (
                        0 if r[3] else 0xF081
                    )  # of a banished card the call does not say how it lies
                else:
                    e("DuelComCheatCard", *r)
            self.stats["cards put"] += len(rows)
            laid |= {r[:2] for r in rows if r[0] in (0, 1) and r[1] < HAND and r[3]}
            if any(r[0] not in ("bare", "face") for r in rows):
                calm(self.drift([]))  # it asks anew; what the cards set off by coming is let go
        word = lambda at, kind: kind.from_address(kind_(at))
        kind_ = lambda at: C.c_uint64.from_address(e.d._handle + at).value  # what DLL_DuelGetLP reads
        for p in (0, 1):
            C.c_uint32.from_address(kind_(0x1253C50) + 0xDDC * p).value = b["lp"][p] ^ word(0x1253C48, C.c_uint16).value
        if [e("DuelGetLP", p) for p in (0, 1)] != list(b["lp"]):
            self.stats["Life Points not as they were put"] += 1
        turns = self.asked[-1]["said"][0]["frame"]["board"]["turn"] - sum(r[0] == "TurnChange" for r in self.want)
        public = self.public
        public.happened, public.chain, public.locked = [], [], []
        public.resolving = public.activating = public.said = public.notice = None
        for view, x, y, z, _ in self.want[:row]:
            turns += view == "TurnChange"
            if view == "CardHappen" and turns == b["turn"]:
                public.happened.append(dict(turn=turns, player=x & 1, zone=x >> 1 & 31, card=y, effect=z >> 16, uid=0))
        told = self.asked[nxt - 1]["end"] if nxt else 0
        self.seat.told, self.seat.log = told, [list(r) for r in self.want[told:row]]
        self.seat.picks.clear()
        self.early = None
        self.lots = {}
        self.stats["landed"] += 1
        self.shown, self.held, self.stay, self.told = {}, set(), {}, set()
        self.held_by_row = {}
        self.binds.clear()
        self.cursor, self.next = row, nxt
        book = self.book
        at = {book.of[s]: self.uid(p, z, i) for p, z, i, s in lies}
        self.uids = [at.get(book.of[s], 0) if s and n < row else 0 for n, s in enumerate(book.about)]
        self.here = {w: u for w, u in at.items() if u}
        for n, u in enumerate(self.uids):
            if u:
                self.binds[u].add(n)
        for w, u in at.items():
            if u and u & 1 == self.him and book.label(w):
                self.told.add(u)
        zones, lie = {}, {self.uid(self.me, z, 0) for z in range(HAND) if (self.me, z) not in laid}
        self.laid, self.made = ({uid: x for uid, x in some.items() if uid in lie} for some in (self.laid, self.made))
        for p, z in laid:
            n = self.came(p, z, row, begun)
            if p == self.me:
                zones[z] = n
                if not n and z < 7:
                    self.laid[self.uid(p, z, 0)] = None  # how it was summoned is not known
        for n, card, z in uses:
            for r in self.want[n + 1 : row]:  # what is noted on a card goes with it, but a monster that becomes an Equip Spell
                if z < HAND and r[0] == "CardMove" and place(r[2]) == (self.me, z, 0):  # is another card by then, if it is no Union Monster
                    p, to, i = place(r[3])
                    z = to if (p, i) == (self.me, 0) and (z > 6 or to < 7 or self.kind(card)[0] in UNION) else HAND
            if z < HAND and n > zones.get(z, since - 1) and (uid := self.uid(self.me, z, 0)):
                if z in zones:
                    self.laid.setdefault(uid, b["turn"])
        self.adrift = False

    def came(self, p, z, row, begun):
        """The row by which a card that was put on the field came there, 0 where the log does not tell it. A monster gets the marks the engine has by
        that: whether it was summoned, from where, by its own procedure, and whether that was this turn, which began at the row given last."""
        rows, at, n = self.want, (p, z), row
        while n := next((n for n in range(n - 1, 0, -1) if rows[n][0] == "CardMove" and place(rows[n][3])[:2] == at), 0):
            why, start = rows[n][1] >> 16 & 255, place(rows[n][2])
            if start[1] >= HAND:
                break
            at = start[:2]  # it only changed its place
        if not n or z > 6 or why not in (2, 3, 5):
            return n if z > 6 else 0
        up, uid = self.e("DuelGetCardFace", p, z, 0) & 255 > 0, self.uid(p, z, 0)
        mark = {2: 0x4001 if up else 1, 5: 3 if up else 1}.get(why, 0xC000) | up << 12
        if why == 3:
            does = next((r[0] == "ChainRun" for r in reversed(rows[:n]) if r[0] in ("ChainRun", "ChainEnd", "PhaseChange")), False)  # an effect
            spent, made = self.spent(n), next((t for t, kinds in MADE.items() if self.kind(self.card(uid))[0] in kinds), 0)
            mark |= {HAND: 0x40, EXTRA: 0x20, GRAVE: 4, DECK: 8}.get(start[1], 0)
            if start[1] == EXTRA and (spent or not does) or start[1] == HAND and (not does or spent and made == RITUAL):
                mark |= 0x100  # by its own procedure: what it was made of is noted on it
                head = 0x1BF2 + 8 * uid
                for m in (spent or [0]) if made else ():
                    self.hang(head, CONTACT if made == FUSION and not does else made, 5, self.uids[m] if m else 0)
                self.made[uid] = self.zone(p, z) + 12, len(spent)  # where a card counts those that are what it asks for, as it is summoned
        zone, new = self.zone(p, z), n > begun
        used = any(r[0] == "CardHappen" and r[3] >> 16 > 10 and place(r[1])[:2] == (p, z) for r in rows[max(n, begun) : row])
        if self.say:
            self.say("   came", at, z, "row", n, rows[n], "marks", hex(self.word(zone + 18).value), "->", hex(mark), self.hung(0x1BF2 + 8 * uid))
        self.word(zone + 18).value = mark
        self.word(zone + 20).value = {2: 0x41, 3: 0x44, 5: 0x50}[why] if new else 0
        fresh = new and why != 5 and all(r[0] != "PhaseChange" for r in rows[n:row])  # it was summoned in this phase
        self.word(zone + 22).value = 4 * fresh | 8 * used
        self.word(zone + 16).value = self.word(zone + 16).value & ~0x10 | (0x10 if why == 3 else 0)  # Special Summoned
        self.word(zone + 24).value = int(why == 2)  # Normal Summoned
        return n

    def spent(self, n):
        """The rows by which the cards left that a monster was made of, which came by row n: those just before it, what else left with them left
        out."""
        out = []
        for m in range(n - 1, 0, -1):
            view, a, b, *_ = self.want[m]
            if view == "CardMove":
                if a >> 16 & 255 in (0, 8) and (place(b)[1] >= HAND or not place(b)[2]):
                    out.append(m)
            elif view != "CardHappen":
                break
        return out

    def settle(self, q):
        """What lasts is made what the seat sees of it, where the engine keeps it: whether a card is negated, its counters, its values, what an equip
        is on, the effects on a player."""
        e, facts, mine = self.e, q["facts"], self.said
        cards = lambda b: {(c["player"], c["locate"]): c for c in b["cards"] if c["locate"] < HAND}
        here, real = cards(mine["frame"]["board"]), cards(q["frame"]["board"])
        for f in facts["field"]:
            p, z = at = tuple(f["at"])
            if here.get(at, {}).get("card_id") != real[at]["card_id"]:
                continue
            zone, flags = self.zone(p, z), self.word(self.zone(p, z) + 16)
            if bool(f.get("negated")) != bool(flags.value & 0x80):
                flags.value ^= 0x80
                self.unhang(zone + 8, lambda t, *_: t in NEGATED)
                if f.get("negated"):
                    self.hang(zone + 8, NEGATED[0], 3 | (1 - p) << 9)
            want, count = {int(k): v for k, v in f["counters"].items()}, lambda k: e("DuelGetThisCardCounter", p, z, k)
            for k in range(d.COUNTERS):
                if (v := want.get(k, 0)) != count(k):
                    number = self.word(zone + 12)
                    was, number.value = number.value, v
                    if count(k) != v:  # counters of some kinds are records of their own
                        number.value, t = was, C.c_uint32.from_address(e.d._handle + SEVERAL + 4 * k).value
                        self.unhang(zone + 8, lambda x, *_: x == t)
                        if v:
                            self.hang(zone + 8, t, 2, v)
            for t, at_, key in (ATTACK, 2, "atk"), (DEFENSE, 3, "def"), (LEVEL, 9, "level"):
                if (v := real[at].get(key)) is not None and v >= 0 and v != e.basic(p, z, 0)[at_]:
                    self.unhang(zone + 8, lambda x, *_: x == t)
                    if v != e.basic(p, z, 0)[at_]:
                        self.hang(zone + 8, t, 3, v)
        pairs = lambda x: {(*a[:2], *on[:2]) for a, on in x["equips"] if a and on}
        now, want, uid = pairs(mine["facts"]), pairs(facts), lambda p, z: self.uid(p, z, 0)
        for p, z, x, y in now - want:
            self.unhang(self.zone(x, y) + 8, lambda t, flags, *_: flags & 15 > 5 and t == p | z << 8)
            self.public.equips.pop(uid(p, z), None)
        for p, z, x, y in want - now:
            if uid(p, z) and uid(x, y):
                spell = e("DuelIsThisEquipCard", p, z) & 255
                self.hang(self.zone(x, y) + 8, p | z << 8, (10 if spell else 13) | p << 9)
                self.word(self.zone(p, z) + 16).value |= 0 if spell else 0x400
                self.public.equips[uid(p, z)] = uid(x, y)
        count = lambda x: collections.Counter(tuple(r[:3]) for r in x["players"])
        now, want = count(mine["facts"]), count(facts)
        if now != want:
            self.stats["effects on a player that could not be put"] += sum((now - want).values()) + sum((want - now).values())
        if q["frame"]["window"] == "WaitInput" and q["frame"]["subtype"] in (2, 3):
            offers = lambda r: {tuple(x["args"]) for x in r["frame"]["choices"] if x["api"] == "command"}
            turned = lambda r: {z for _, z, _, what in offers(r) if z < 7 and what in (5, 9, 10)}  # may still change their position this turn
            for z in turned(mine) ^ turned(q):
                self.word(self.zone(self.me, z) + 20).value ^= 0x40
            summons = lambda r: any(z == HAND and what in (4, 6) for _, z, _, what in offers(r))
            if summons(mine) != summons(q):
                self.word(self.players(self.me) + 12).value ^= 0x80  # the Normal Summon of the turn

    def depart(self):
        """From the question the cards were put at, by my answer there."""
        (k, p), self.landing = self.landing, None
        self.back(p)
        self.stack, self.next = [p], k + 1
        real = self.asked[k]
        for r in real["said"]:
            self.lay(r, real["lies"])
            self.request()
            calls = self.answer(r)
        self.answered(calls)

    def amiss(self, q, lies):
        """The rows that put the shadow's cards where the seat sees them, those nobody sees by the ledger."""
        e, me, b, rows, book = self.e, self.me, q["frame"]["board"], [], self.book
        facts = q["facts"]
        under = {tuple(f["at"]): f.get("under") or [] for f in facts["field"]}
        there = {(c["player"], c["locate"], c["index"]): c for c in b["cards"]}
        up, shown = {(p, i): card for p, i, card in facts["extra"]}, dict(map(tuple, facts["hand"]))
        at = {(p, z, i): s for p, z, i, s in lies}
        for p in (0, 1):
            for z in range(18):
                n, had = b["counts"][p][z], e("DuelGetCardNum", p, z)
                if z == DECK and p == me:
                    continue
                if z == DECK:
                    rows += [(p, z, i, MONSTER, 0, 0) for i in range(had, n)] + [(p, z, i, 0, 0, 0) for i in reversed(range(n, had))]
                    continue
                for i in range(min(1, n) if z < HAND else n):
                    c = there.get((p, z, i), {})
                    s = at.get((p, z, i))
                    w = book.of[s] if s else 0
                    card = (
                        c.get("card_id")
                        or (up.get((p, i), 0) if z == EXTRA else shown.get(i, 0) if z == HAND and p != me else 0)
                        or w
                        and book.label(w)
                    )
                    kind = w and book.must(w)
                    now = self.card(self.uid(p, z, i)) if i < had else 0
                    face, stance = bool(c.get("face_up")), bool(c.get("turned"))
                    gface = bool(e("DuelGetCardFace", p, z, i) & 255) if i < had else None
                    gst = bool(e("DuelGetCardTurn", p, z, i) & 255) if i < had else None
                    good = (
                        now == card
                        if card
                        else now
                        and (self.suits(now, kind) if kind else z in (HAND, EXTRA, OUT) or self.fits(now, "s" if z < 7 else "f" if z == 12 else "b"))
                    )
                    if z >= HAND:
                        ok = i < had and good and (z != OUT or gface == face)
                    else:
                        ok = i < had and good and gface == face and (z > 6 or not face or gst == stance)
                    if z == OUT and i < had and good:
                        rows += [("face", p, i, int(face))] * (gface != face)
                        continue
                    if not ok and z < HAND and now and (now == card or gface != face):
                        rows.append((p, z, i, 0, 0, 0))  # what lies there would stay as it lies
                    if not ok:
                        rows.append(
                            (
                                p,
                                z,
                                i,
                                card
                                or (
                                    FILLER[kind]
                                    if kind
                                    else LARGE if z == EXTRA else MONSTER if z < 7 or z >= HAND else FILLER["f" if z == 12 else "b"]
                                ),
                                int(face or z == GRAVE),
                                int(stance if face else z <= 6),
                            )
                        )
                if z <= 6:
                    lie, want = [self.card(self.uid(p, z, k)) for k in range(1, had)], under.get((p, z), [])[: max(0, n - 1)]
                    if lie != want:
                        rows += (
                            [("bare", p, z)] * bool(lie) + [(p, z, 0, 0, 0, 0)] * (not n) + [(p, z, k, card, 1, 0) for k, card in enumerate(want, 1)]
                        )
                        continue
                rows += [(p, z, i, 0, 0, 0) for i in reversed(range(n, had))]
        n, have = b["counts"][me][DECK], [self.card(u) for u in self.pile(me, DECK)]
        want = self.own - collections.Counter(c["card_id"] for c in b["cards"] if c["player"] == me)  # my deck holds what is left of it
        want -= collections.Counter(x for f in facts["field"] if f["at"][0] == me for x in f.get("under") or ())
        his = [c["card_id"] for c in b["cards"] if c["player"] != me and c["locate"] < HAND]
        for card in his + [x for f in facts["field"] if f["at"][0] != me for x in f.get("under") or ()]:
            if sum(want.values()) > n and want[card] > 0:
                want[card] -= 1  # one of mine that he has
        want = collections.Counter(sorted(want.elements())[:n])
        spare = collections.Counter(have) - want
        miss = list((want - collections.Counter(have)).elements())
        for i, card in enumerate(have):
            if miss and spare[card] > 0:
                spare[card] -= 1
                rows.append((me, DECK, i, miss.pop(), 0, 0))
        return (
            rows
            + [(me, DECK, len(have) + k, card, 0, 0) for k, card in enumerate(miss)]
            + [(me, DECK, i, 0, 0, 0) for i in reversed(range(n, len(have)))]
        )
