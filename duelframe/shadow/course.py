"""From one question of the seat's to the next: how the duel went on by the log, and what the engine is asked aside."""

import collections
import heapq
import itertools
import json
import pickle
import time
import traceback
from contextlib import contextmanager

from ..cards import RACES
from . import engine as d, extra, eligibility, coin, display, token_placement, battle, registration
from .base import ERRORS, EXTRA, HAND, OUT, PENDING_PHASE, Drawn, Fail, Lost, Off, Point, differ
from .land import ASKED
from .ledger import orders, place

STAY = 66, 96  # "Do you want to go on with this phase?"
VALUES = {"frame.board.cards[].%s" % k for k in ("level", "rank", "atk", "def")}
HERE = """book uids binds told waive turned stay lots shown held held_by_row bad here pushed widened blind missing due habit next early sure known released pairs ordered_locks excluded absent_nominations registrations""".split()
# what is known of a duel, but for the engine's memory and the ways gone


class Course:
    def answered(self, calls):
        """My answer to the open question: the engine goes on from here."""
        if calls is None and not (self.next < len(self.asked) and self.asked[self.next]["ask"][0] == "DuelEnd"):
            raise Lost("the partial selection has no continuation")
        p = self.keep("mine")
        p.ways = [calls]
        p.offer, self.blind = self.blind, None
        if (p.waiting and p.waiting[:3] == ("RunList",self.me,6) and self.public.resolving
                and self.public.said == dict(text=59,mix=[]) and self.e.waiting == p.waiting):
            # A unique nomination has no ambiguous-copy offer. Keep the
            # private cells separately, including the index after any
            # later disambiguation of equivalent copies.
            menu = self.e.list()
            if menu["min"] == menu["max"] == 1 and not menu["multi"]:
                p.nomination = tuple((x[1],x[2]) for x in menu["items"])
        self.stack.append(p)

    def identify_picks(self, p):
        """Resolve anonymous selections after the log identifies the cards.

        The location chosen by the agent is unchanged. An anonymous row
        can denote a different UID in the private copy of the engine.
        """
        kind, api, picks, alike, xs = p.offer
        stop = next((n for n in range(self.cursor, len(self.want))
                     if self.want[n][0] in ("ChainEnd", "TurnChange", "PhaseChange")), len(self.want))
        about = [self.whose(n) for n in range(self.cursor, stop)]
        best, give = list(picks), lambda some: d.submit(self.e, "RunList", kind, dict(api=api, args=list(some)))
        for a, i in enumerate(picks):
            if i in alike:
                same = (i, *alike[i])
                best[a] = next((k for u in about if u for k in same if xs[k][1] == u and k not in best[:a]), i)
                # A search menu names the original printing of every
                # copy. A single public exit identifies the artwork, even
                # though the deck position and UID were never disclosed.
                if (xs[i][0] and xs[i][2] == d.DECK and sum(j in picks for j in same) == 1
                        and all(xs[j][1] and xs[j][1] & 1 == self.me and xs[j][2] == d.DECK for j in same)):
                    names = {xs[j][0] for j in same}
                    exits = [card for view, _, b, _, card in self.want[self.cursor:stop]
                             if view == "CardMove" and place(b)[:2] == (self.me, d.DECK) and card in names]
                    if len(exits) == 1 and len(names) > 1:
                        best[a] = next(j for j in same if xs[j][0] == exits[0])
        p.ways = [give(best)]

    def mine(self):
        return next((k for k in range(len(self.stack) - 1, 0, -1) if self.stack[k].why == "mine"), 0)

    def pending_phase(self, real, bad, tried):
        """Main Phase 1 can stay open across a response. A later timing
        window reveals which transition was pending. Change just that
        field in our local checkpoint and require the exact menu again."""
        asking = real["said"][0]["facts"]
        if (asking["ask"][:3] != ["RunDialog", 4, 1] or bad != [("facts.ask[]", 3, 1)]
                or self.e("DuelGetCurrentPhase") != 2 or self.e("DuelWhichTurnNow") != self.him):
            return None
        point = self.stack[-1]
        if (point.why != "mine" or point.cursor != self.cursor or not point.n
                or point.ways[point.n - 1] != [("DuelDlgSetResult", 0)]
                or point.low[PENDING_PHASE:PENDING_PHASE+2] != b"\x05\x00"):
            return None
        last = next((p for p in reversed(self.stack) if p.why == "WaitInput 2 0" and p.n), None)
        if (not last or last.ways[last.n-1] != [("DuelComMovePhase", 5)]
                or [("DuelComMovePhase", 3)] not in last.ways
                or any(r[0] in ("TurnChange", "PhaseChange") for r in self.want[last.cursor:self.cursor])):
            return None
        key = "pending phase", last.cursor, self.cursor
        if tried[key]:
            return None
        tried[key] += 1
        if not self.change_phase(last, point, 3):
            return None
        self.stats["pending phase from the timing window"] += 1
        return len(self.stack) - 1

    def value_choice(self, last, tried):
        """An unannounced optional effect or quantity can change board
        values. An earlier choice is ruled out by our last matched board.
        Start from the latest unresolved choice in that interval."""
        for k in range(len(self.stack) - 1, last, -1):
            point = self.stack[k]
            if not point.n or point.n >= len(point.ways):
                continue
            if point.why.startswith(("RunDialog 3 ", "RunDialog 13 ")) or (
                    point.why.startswith("RunList") and point.cursor < len(self.want)
                    and self.want[point.cursor][0] == "CardLockon" and self.want[point.cursor][3] == 0):
                key = "value", point.no, str(point.ways[point.n - 1])
                if not tried[key]:
                    tried[key] += 1
                    return k
        return None

    def tell(self, q):
        """The real duel's next question to me, and what was told before it. The shadow need not come to it as long as nothing is to be chosen there:
        what the log tells later makes the way easier to find."""
        rows, book = q["facts"]["log"], self.book
        levels = self.observed_levels(rows,q["facts"].get("level_changes",()))
        races = self.observed_changes(rows,q["facts"].get("race_changes",()),race=True)
        marks = (coin.read(rows,len(self.want),q["facts"]["coin_marks"],self.him)
                 if "coin_marks" in q["facts"] else {})
        # Earlier journals recorded only Damage Step activations.
        older = ((at, 3, sub) for at, sub in q["facts"].get("damage_steps", ()))
        timing = {}
        for at, step, sub in itertools.chain(older, q["facts"].get("battle_steps", ())):
            if (any(type(n) is not int for n in (at, step, sub)) or not 1 <= step <= 4
                    or (not 1 <= sub <= 5 if step == 3 else sub != 0)
                    or not len(self.want) <= at < len(self.want) + len(rows)
                    or rows[at - len(self.want)][0] != "CardHappen" or at in timing):
                raise ValueError("invalid Battle Phase activation")
            timing[at] = step, sub
        self.arrivals.read(len(self.want), rows, q["facts"].get("pile_refs", ()), q["facts"].get("back_refs", ()),
                           grave_marks=q["facts"].get("grave_marks", ()))
        if q["facts"].get("inspections"):
            extra.register(self, q["facts"]["inspections"], len(self.want), len(self.want)+len(rows))
        self.battle_steps.update(timing)
        for at, event, result in q["facts"].get("throws", ()):
            if not len(self.want) <= at <= len(self.want) + len(rows) or event not in ("RunCoin", "RunDice"):
                raise ValueError("roll outside the reported events")
            self.throws[at].append((event, result))
        if self.asked:
            self.picks(self.asked[-1]["said"])
        self.asked.append(dict(ask=q["facts"]["ask"], end=len(self.want) + len(rows), said=[q]))
        if levels:
            self.asked[-1]["level_changes"] = levels
        if races:
            self.asked[-1]["race_changes"] = races
        if marks:
            self.asked[-1]["coin_marks"] = marks
        order, aimed, same = orders(q, len(self.want), self.me, book.piles())
        self.want += rows
        self.uids += [0] * len(rows)
        book.read(rows, order, aimed, same, arrivals=self.arrivals)
        book.lie(q["frame"]["board"], q["facts"]["hand"])
        if (len(self.asked)>1 and len(rows)>=3 and rows[-1][0] == "CardMove"
                and q["facts"]["ask"] == ["RunList",self.me,6,0]
                and (name := display.transferred_name(self.asked[-2],q,self.me,self.first))):
            # Keep the wire move anonymous. The next menu supplies the
            # printing only to this seat's private copy ledger.
            stay = book.about[-1]
            hand = book.at[self.him,HAND]
            if (stay and hand and hand[-1] == stay and len(hand) == q["frame"]["board"]["counts"][self.him][HAND]
                    and book.first[book.of[stay]] == len(self.want)-1 and not book.card(len(self.want)-1)[0]):
                book.learn(stay,name)
        self.asked[-1]["lies"] = [(p, z, i, s) for (p, z), xs in book.at.items() for i, s in enumerate(xs) if s]

    def observed_levels(self, rows, observations):
        return self.observed_changes(rows, observations, race=False)

    def observed_changes(self, rows, observations, *, race):
        changes = {}
        last = len(self.want)-1
        for sample in observations:
            if (not isinstance(sample,(list,tuple)) or len(sample) != 7
                    or any(type(x) is not int for x in sample)):
                raise ValueError("invalid public monster sample")
            at,p,z,number,mid,before,after = sample
            if (not last < at < len(self.want)+len(rows) or p != self.him or not 0 <= z < 7
                    or not 0 < number < 65536 or not 0 < mid < 65536 or before == after
                    or not 0 < before <= 255 or not 0 < after <= 255
                    or race and (before not in RACES or after not in RACES)
                    or d.resolution_zone(rows,at-len(self.want),p,z,number,mid) is None):
                raise ValueError("inconsistent public monster change")
            changes[at] = tuple(sample[1:])
            last = at
        return changes

    def picks(self, said):
        """Which of the cards that lie banished face-down I picked: they look the same to me, but stand in the list as they lie."""
        last, first = said[-1], said[0].get("frame")
        real = last["frame"]["choices"][last["row"]] if "row" in last and first else {}
        for p in (0, 1) if real.get("api") in ("list", "multi") else ():
            down = [x["args"][0] for x in first["choices"] if x["api"] in ("list", "pick") and x.get("candidate_pile") == [p, OUT]]
            if any(i in down for i in real["args"]):
                self.book.pick(p, OUT, [down.index(i) for i in real["args"] if i in down], len(down))

    def settled(self):
        """The last of my questions before the chain that is worked on, or what is done now without one: how he answered up to there the log has
        told."""
        row = battle.boundary(self, self.begin(len(self.want)))
        return next(
            (
                k
                for k in range(len(self.asked) - 2, self.next - 1, -1)
                if (end := self.asked[k]["end"]) < row or end == row and (not k or self.asked[k - 1]["end"] < row)
                and self.asked[k]["ask"][:2] != ["RunDialog", 3]
            ),
            self.next - 1,
        )  # what he chose between two at that very row the rows after it tell

    def catch(self, goal):
        """On to a question of mine that lies behind, and past my answer there."""
        if goal < 0:
            return 0
        runs = self.follow(self.asked[goal]["said"][0], goal=goal)
        if runs < 0:
            return 0
        real = self.asked[goal]
        for r in real["said"]:
            self.lay(r, real["lies"])
            self.request()
            calls = self.answer(r)
        self.answered(calls)
        return runs

    def come(self, q, on=False, wanted=False):
        """The seat's next question, told as it comes. The duel is followed up to where the log has said how it went on. wanted: what only the engine
        knows of this one is needed: it is gone on to aside, and that is forgotten again. on: the question before it goes on. {"ahead": ...} where
        that was looked for, "differs" where the request here is another one than the real one; "behind": why the duel could not be followed: an
        error."""
        out, start = {}, time.perf_counter()
        self.asked[-1]["said"].append(q) if on else self.tell(q)
        wanted = wanted and not on
        groups = () if on else tuple(display.candidates(self.want,q["facts"]["log_at"]))
        if not on:
            groups += tuple(display.mixed_candidates(self.want,q["facts"]["log_at"]))
        token = not on and self.room and token_placement.missing(q, self.me, self.e.dealt)
        if groups and q["facts"]["ask"][0] == "RunList" and q["facts"]["ask"][2] == 138:
            groups = tuple(g for g in groups if len(g)==5 or g[0]+g[3] < len(self.want))
        try:
            if self.adrift and not on:
                raise Lost("adrift")
            if self.landing and not on:
                self.depart()
            if (goal := self.settled()) >= self.next or wanted or groups or token:
                out["runs"] = self.catch(goal)
            else:
                out["late"] = 1
            if wanted or groups or token:
                self.look(q, out, groups, wanted)
        except ERRORS as error:
            out.pop("ahead", None)
            out.update(behind=repr(error)[:900], where="aside" if "main" in out else "main")
            if self.say:
                self.say(traceback.format_exc())
            if not self.reconstruct:
                # The live caller must never receive predictions from a
                # replacement board after losing the original timeline.
                self.adrift = True
                out["ms"] = round(1e3 * (time.perf_counter() - start), 2)
                return out
            free = q["frame"]["window"] == "WaitInput" and q["frame"]["subtype"] in (2, 3)
            if not on and ("main" not in out or free):  # in the middle of a chain more is told later: the duel is followed on from where it was
                self.adrift = True
                try:
                    self.land(q)
                except ERRORS as no:
                    out["no landing"] = repr(no)[:300]
                else:
                    out["landed"] = out.pop("behind")
                    p = self.keep()
                    out.update(self.apart(q))
                    if wanted:
                        out["ahead"] = self.ahead(q)
                    self.back(p)
            if wanted and "ahead" not in out:
                self.glance(q, out)
        out["ms"] = round(1e3 * (time.perf_counter() - start), 2)
        return out

    def glance(self, q, out):
        """The same where the way to the question was not found: it is put as the seat sees it, and that is forgotten again."""
        kept, mind = self.aside(), {k: self.__dict__[k] for k in ("laid", "made", "gap", "landing", "adrift")}
        landed = self.stats["landed"]
        self.stack = [self.twig(self.stack[-1])]
        try:
            (self.stand if q["frame"]["window"] == "WaitInput" else self.step)(q)
            out.update(self.apart(q))
            rows = lambda r: {x["text_id"] for x in r["frame"]["choices"] if x.get("phase_item") == 1}
            if not rows(q) <= rows(self.said):
                raise Lost("something of this time it does not know")
            out["ahead"] = self.ahead(q)
            out["stood"] = out.pop("behind")
        except ERRORS as no:
            out["no standing"] = repr(no)[:300]
            if self.say:
                self.say(traceback.format_exc())
        finally:
            self.force.rest()
            self.leave(kept)
            self.__dict__.update(mind)
            self.stats["stood"] += 1
            self.stats["landed"] = landed

    @contextmanager
    def isolated(self):
        """Keep the live history unchanged while inspecting a pending input."""
        kept = self.aside()
        # An effect can be checked as the previous link resolves, before the
        # window in which the opponent actually activates it. Keep the point
        # just before that event for the isolated look too.
        start = self.begin(self.stack[-1].cursor)
        k = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i].cursor < start), 0)
        if any(row[:3] == ["PhaseChange", self.him, 4] for row in self.want[start:]):
            # The destination of a Battle Phase exit was selected before
            # the final response chain. Only a subsequent Main 2 action
            # can distinguish it from an exit directly to the End Phase.
            phase = next((i for i in range(start - 1, -1, -1) if self.want[i][0] in ("PhaseChange", "TurnChange")), -1)
            command = next((i for i in range(k, -1, -1) if self.stack[i].cursor > phase and
                            self.stack[i].why.startswith("WaitInput 3 ")), None)
            if command is not None:
                k = command
        self.stack = [self.twig(p) for p in self.stack[k:]]
        try:
            yield
        finally:
            self.leave(kept)

    def look(self, q, out, groups=(), wanted=True):
        """The question is gone on to aside, for what only the engine knows of it, and all that is forgotten again."""
        out["main"] = 1
        with self.isolated():
            out["aside"] = self.follow(q)
            out.update(self.apart(q))
            card = None if "differs" in out else token_placement.generated(self, self.said, q)
            if groups and "differs" not in out:
                display.confirmed(self,groups,out,display.blind_markers(q))
            if wanted:
                out["ahead"] = self.ahead(q)
        if card:
            out["generated_token"] = card

    def apart(self, q):
        """Where the request here is another one than the real one. Once the cards had to be put, what lasts on them is put right first."""
        self.lay(q, self.asked[-1]["lies"])
        seat = self.seat
        told, log = seat.told, seat.log
        for put in (self.stats["landed"] > 0, False):
            seat.told, seat.log = told, log
            (f1, x1), (f2, x2) = self.comparable(self.request(), q), self.plain(q)
            bad = differ(f1, f2, "frame") + differ(x1, x2, "facts")
            if bad and put:
                self.settle(q)
        seat.told, seat.log = told, log
        return dict(differs=[[p, str(x)[:900], str(y)[:900]] for p, x, y in bad[:12]]) if bad else {}

    def twig(self, p):
        """The state a look aside starts from: what is done there leaves the state kept as it is."""
        q = Point()
        [setattr(q, k, getattr(p, k)) for k in Point.__slots__]
        q.applied = None  # the isolated prediction gets a new checkpoint number
        q.low, q.ways, q.done, q.fails, q.no = bytearray(p.low), list(p.ways), dict(p.done), {}, next(self.serial)
        return q

    def aside(self):
        """All that is known here, to be put back once a question has been looked at from which on the log does not say yet how it goes on."""
        return self.keep("aside"), self.stack, pickle.dumps({k: v for k, v in self.__dict__.items() if k in HERE}, -1), len(self.names)

    def leave(self, kept):
        p, self.stack, mind, n = kept
        del self.names[n:]
        self.__dict__.update(pickle.loads(mind))
        self.book.judge(self.fits, self.suits)
        self.back(p)

    @contextmanager
    def replay_from(self, point):
        """Inspect an earlier command without changing the live bindings.

        The caller can still hold references to the ledger and stack.
        Use copies during playback and restore the original objects.
        """
        saved, _, mind, _ = self.aside()
        live = vars(self).copy()
        try:
            self.__dict__.update(pickle.loads(mind))
            self.book.judge(self.fits, self.suits)
            self.names, self.tributed = list(self.names), []
            self.stack = [self.twig(point)]
            self.back(self.stack[0])
            yield
        finally:
            self.__dict__.update(live)
            self.back(saved)

    def follow(self, q, goal=None):
        """On to the question told last, q: the request there is self.said. If no way is found all stays as it was."""
        self.known += 1
        self.learned()
        if goal is not None and self.next > goal:
            return -1
        stack = self.stack
        kept = [(p, p.n, list(p.ways)) for p in stack]
        try:
            return self.search(q, len(self.asked) - 1 if goal is None else goal)
        except ERRORS:
            stack[:] = [p for p, _, _ in kept]
            for p, n, ways in kept:
                p.n, p.ways = n, list(ways)
            raise

    def begin(self, row):
        """Where the chain began that a row belongs to, or what is done there without one."""
        return next(
            (
                n
                for n in range(min(row, len(self.want)), 0, -1)
                if self.want[n - 1][0] in ("PhaseChange", "TurnChange") or self.want[n - 1][0] == "ChainEnd" and self.want[n - 1][3] == 1
            ),
            0,
        )

    def search(self, q, goal):
        """The ways since my last answer are gone in the order of how often they leave what the log makes likeliest; what he must have for the
        farthest of them to lead on is put there; then come the ways before that answer."""
        book, stack = self.book, self.stack
        deep = low = len(stack)
        ending = q["frame"]["window"] == "DuelEnd"
        wish = None if ending else self.plain(q)
        runs, far, best, m, tried, pool, serial, gone, fresh, contradicted, alike, seen, near = (
            0,
            0,
            None,
            0,
            collections.Counter(),
            [],
            itertools.count(),
            set(),
            None,
            set(),
            collections.Counter(),
            collections.Counter(self.stats),
            None,
        )
        floor = 1 << 30

        def went(text, off=None, fail=True):
            nonlocal far, best
            if fail and off:
                registration.remember(self,off)
            if self.cursor >= far:
                far, best = self.cursor, text
            if fail:
                fails = stack[m].fails
                fails.setdefault((self.cursor, stack[-1].why, off.got[0] if off and off.got else None), Fail(self.cursor, off, stack[m + 1 :], text))
            if self.say:
                self.say("   " + "  " * (len(stack) % 40), text, "at", self.cursor, "/", len(self.want))

        def spent(p, n):
            return p.done.get(str(p.ways[n])) == self.known

        def push(cost, k=None):
            """The next way from a question of the path, its last one if none is named, is one to be gone, if it is not known by now to lead
            nowhere."""
            path = stack[m + 1 : k and k + 1]
            p = path[-1] if path else stack[m]
            n = next((n for n in range(p.n, len(p.ways)) if not spent(p, n)), None)
            if n is not None:
                heapq.heappush(pool, (-p.cursor, cost, -next(serial), path, [*[x.n for x in path[:-1]], n] if path else [n]))

        def renew():
            """The path has changed: what is open are the other ways from each of its questions since my last answer."""
            nonlocal m, low, fresh, seen, floor
            if self.say:
                self.say("   " + "  " * (len(stack) % 40), "mended", dict(self.stats - seen), "level", len(stack), "at", stack[-1].cursor)
            seen = collections.Counter(self.stats)
            floor = min(floor, stack[-1].cursor)  # what lies before the last question that was come to is settled: to go back there is an error
            m = self.mine()
            # A deferred chain can contain several of our own questions.
            # Resolve each of them, including those inside the final batch.
            if stack[m].why == "mine" and stack[m].offer and not stack[m].n and len(stack[m].ways) == 1:
                self.identify_picks(stack[m])
            low = min(low, len(stack))
            fresh = None
            pool.clear()
            gone.clear()
            alike.clear()
            path = stack[m + 1 :]
            del stack[m + 1 :]
            if not path:
                push(0)
            for p in path:
                if p.n > 1:
                    p.ways.insert(0, p.ways.pop(p.n - 1))
                    p.n = 1
                p.cost = 0
                stack.append(p)
                push(p.n)

        renew()
        while True:
            out = not pool or -pool[0][0] < floor
            if not pool and stack[m].no in contradicted:
                contradicted.discard(stack[m].no)
                if (level := self.wider(m, far)) is not None:
                    fresh = None
                    self.known += 1
                    self.again(level)
                    renew()
                    continue
            hard = 2 if out or pool[0][1] >= 3 else 1 if pool[0][1] >= 2 else 0
            # A repaired discrepancy is not evidence about later actions.
            # Never roll back a path that has gone beyond that row.
            if hard and (not pool or -pool[0][0] <= far) and not tried["provided", m, far, hard, book.swaps, self.stats["used by force"]]:
                tried["provided", m, far, hard, book.swaps, self.stats["used by force"]] += 1
                level = self.provide(m, tried)
                fresh = None  # the engine has been elsewhere
                if level is not None:
                    self.known += 1
                    self.again(level)
                    renew()
                    continue
            if not pool:
                if not m or stack[m].cursor < self.begin(far):
                    raise Lost("no way after %d runs: %s" % (runs, best))
                for p in reversed(stack[:m]):  # what led to that answer of mine leads nowhere
                    if p.why == "mine" or not p.ways:  # where the cards were put no way led to
                        break
                    p.done[str(p.ways[p.n - 1])] = self.known
                    if not all(spent(p, n) for n in range(len(p.ways))):
                        break
                del stack[m:]
                renew()
                continue
            x, y, _, path, ns = heapq.heappop(pool)
            cost = y
            stack[m + 1 :] = path
            top = stack[-1]
            for p, n in zip(path or [top], ns):
                p.n = n
            if (top.no, top.n) in gone or spent(top, top.n):
                continue
            gone.add((top.no, top.n))
            runs += 1
            if top is not fresh:
                self.back(top)
                self.rigs(top)
            fresh = None
            way = top.ways[top.n]
            top.n += 1
            push(top.cost + 1 + alike[top.no] // 4)
            if self.say:
                self.say(
                    "   " + "  " * (len(stack) % 40),
                    len(stack),
                    "does",
                    way,
                    "%d/%d" % (top.n, len(top.ways)),
                    top.why,
                    "cost",
                    cost,
                    "at row",
                    self.cursor,
                    "/",
                    len(self.want),
                )
            if way is not None:  # an external end can interrupt a multi-part input
                top.count_response(way, self.stats)
            try:
                asked = self.go(way)
            except Drawn as off:
                self.known += 1
                went(str(off), fail=False)
                self.redraw(off, tried)
                renew()
                continue
            except Off as off:
                went("%s for %s after %s" % (off.got, off.want, top.why), off)
                if off.want and off.got and (
                    off.want[0] == "ChainSet" and off.got[0] == "RunDialog" and top.why.startswith("RunDialog 6 ")
                    or off.want[0] == off.got[0] == "CutinSuccess" and off.want[4] == off.got[4] and off.want[3] != off.got[3]
                ):
                    # The target of a copied effect determines both its
                    # declarations and how a summon is performed. Exclude
                    # a target whose public consequences contradict the log.
                    earlier = next((i for i in range(len(stack) - 2, m, -1)
                                    if stack[i].why.startswith("RunList ") and stack[i].n < len(stack[i].ways)
                                    and self.begin(self.cursor) <= stack[i].cursor < len(self.want)
                                    and self.want[stack[i].cursor][0] == "CardLockon"), None)
                    if earlier is not None:
                        point = stack[earlier]
                        point.done[str(point.ways[point.n - 1])] = self.known
                        self.drop(earlier)
                        renew()
                        continue
                alike[top.no, str(off)] += 1
                alike[top.no] = max(alike[top.no], alike[top.no, str(off)])
                level = self.mend(off, tried)
                if level is not None:
                    self.known += 1
                    self.again(level) if level >= 0 else self.learned()
                    renew()
                    continue
                if self.cursor == top.cursor:
                    push(top.cost)  # it could not be gone at all: the next one is no less likely for that
                if (level := self.jump(off)) is None:
                    top.done[str(way)] = self.known
                    continue
                self.stats["jumps"] += 1
                if level > m:
                    push(stack[level].cost + 0.5, level)
                elif off.got and (
                    off.got[0] in ("PhaseChange", "TurnChange")
                    and off.want[0] in ("PhaseChange", "TurnChange")
                    or "ChainEnd" in (off.got[0], off.want[0])
                ):
                    self.drop(level)
                    renew()
                continue
            if self.say:
                self.say("   " + "  " * (len(stack) % 40), "-> asked", asked, "at", self.cursor)
            if asked is None:
                if ending and self.next == goal and self.cursor == len(self.want):
                    # This is the engine's own result after executing the
                    # last answer and every subsequent public event.
                    actual = (self.e("DuelGetDuelResult"), self.e("DuelGetDuelFinish"),
                              self.e("DuelGetTurnNum"), [self.e("DuelGetLP", i) for i in (0, 1)])
                    board = q["frame"]["board"]
                    expected = (*q["facts"]["ask"][1:3], board["turn"], board["lp"])
                    if actual == expected:
                        extra.verify(self, self.asked[self.next])
                        return self.won(runs, low < deep)
                    went(f"terminal result {actual}, expected {expected}", fail=False)
                    continue
                went("the duel is over", fail=False)
                continue
            view, a, b, c, who = asked
            if who != self.me:
                self.seat.request(False)
                if view == "RunList" and b == 39 and self.missing_announced_option(top, way):
                    # Rebuild the same menu using the observed source.
                    # No decline, other effect or phase command was sent.
                    self.pushed.add(self.cursor)
                    self.stats["announced source missing from selector"] += 1
                    self.known += 1
                    self.again(len(stack) - 1)
                    renew()
                    continue
                if view == "RunList" and b == 6 and self.empty_search():
                    self.known += 1
                    self.again(len(stack) - 1)
                    renew()
                    continue
                if view == "RunList":
                    self.bind_hand_selection()
                if view == "WaitInput" and a == 8 and not c:
                    eligibility.shuffled_comparison(self)
                    eligibility.align_hidden_hand_summon(self)
                p = self.keep("%s %d %d" % (view, a, b))
                level = self.lacks(tried)
                if level is not None:
                    self.known += 1
                    self.again(level)
                    renew()
                    continue
                p.mark = p.looks()
                k = len(stack) - 1
                while k > 0 and stack[k].cursor == p.cursor and stack[k].mark != p.mark:
                    k -= 1
                if stack[k].cursor == p.cursor and stack[k].mark == p.mark:
                    went("the same question again", fail=False)
                    continue
                self.open(p, self.habit)
                act = self.missing
                p.cost = cost
                if not p.ways and act and self.twin(act):
                    p = self.keep("%s %d %d" % (view, a, b))
                    p.mark = p.looks()
                    self.open(p, self.habit)
                    act, p.cost = self.missing, cost
                if self.none and (level := self.missing_hand_target(self.none, tried)) is not None:
                    self.known += 1
                    self.again(level)
                    renew()
                    continue
                if self.none and self.exclude(self.none):
                    self.stats["cards he does not have"] += 1
                    self.known += 1
                    self.again(len(stack) - 1)
                    renew()
                    continue
                if self.short and (level := self.fill(*self.short, tried)) is not None:
                    self.known += 1
                    self.again(level) if level >= 0 else self.learned()
                    renew()
                    continue
                if p.ways:
                    stack.append(p)
                    push(cost)
                    fresh = p
                    if p.cursor >= floor:
                        floor, near = p.cursor, p
                    continue
                if act:
                    (x, z, i), ks = act[:2]
                    uid = self.uid(x, z, i)
                    went(
                        "he cannot do %s at %s %d: card %d %s, his hand %s, may %s: %s"
                        % (
                            act,
                            view,
                            a,
                            self.card(uid),
                            "known" if self.real(uid) else "free",
                            [(u, self.card(u), "known" if self.real(u) else self.book.must(self.way(u))) for u in self.pile(self.him, HAND)],
                            ["%d.%d.%d:%x" % x for x in self.e.commands() if x[1] < EXTRA],
                            self.rows(3),
                        ),
                        Off(self.want[self.cursor], None, None),
                    )
                    if 3 in ks and self.cursor not in self.pushed and not self.soon():
                        # The log explicitly names an unoffered activation.
                        # Apply that evidence before processing any passes.
                        level = self.paid_set(self.cursor)
                        if level is None:
                            level = self.provide(m, tried)
                        fresh = None
                        if level is not None:
                            self.known += 1
                            self.again(level)
                            renew()
                            continue
                else:
                    went("no answer to %s" % (asked,))
                if p.cursor == top.cursor:
                    push(top.cost)
                continue
            if (asked==("RunList",self.me,6,0,self.me) and self.waiting==self.e.waiting==asked
                    and eligibility.absent_nomination(self)):
                self.stats["mandatory nomination excluded by public resolution"] += 1
                self.known += 1
                self.again(len(stack)-1)
                renew()
                continue
            try:
                answered = self.reply(asked, goal)
            except ERRORS as error:
                went("my answer there: %r" % error, Off(self.want[self.cursor], None, None) if self.cursor < len(self.want) else None)
                continue
            if answered == 1:
                if stack[-1].why == "mine":
                    renew()
                else:
                    cost += stack[-1].cost
                    stack[-1].cost = cost
                    push(cost)
                fresh = near = stack[-1]
                floor = max(floor, near.cursor)
                continue
            k = self.next - (answered > 0)
            real = self.asked[k]
            if answered:
                if self.listed(real["said"][0], tried):
                    self.again(len(stack) - 1)
                    renew()
                    continue
                state, bad = None, self.bad
                if answered == 2:
                    self.lay(q, real["lies"])
                    state = self.keep("asked")
                    mine = self.comparable(self.request(), q)
                    bad = differ(mine[0], wish[0], "frame") + differ(mine[1], wish[1], "facts")
                    if not bad:
                        self.back(state)
                        return self.won(runs, low < deep)
                if (level := self.pending_phase(real, bad, tried)) is not None:
                    self.again(level)
                    renew()
                    continue
                if (level := self.battle_window(real["said"][0], tried)) is not None:
                    self.again(level)
                    renew()
                    continue
                n = self.value_choice(m, tried) if bad and {p for p, *_ in bad} <= VALUES else None
                # A later selection can itself change the observed value
                # (e.g. a copied continuous effect). Keep that branch and
                # its evidence before ruling out an earlier choice.
                if n and (not pool or stack[n].cursor >= -pool[0][0]):
                    self.drop(n)
                    p = stack[n]
                    p.done[str(p.ways[p.n - 1])] = self.known
                    self.stats["values identified by the board"] += 1
                    renew()
                    continue
                if any(path == "facts.ask[]" for path, *_ in bad) and (level := self.wider(m, self.cursor)) is not None:
                    self.known += 1
                    self.again(level)
                    renew()
                    continue
                contradicted.add(stack[m].no)
                went("another request: %s" % [(p, str(x)[:80], str(y)[:80]) for p, x, y in bad[:3]], fail=False)
                continue
            if (
                asked[:2] == ("RunDialog", 3) and asked[2] in STAY
            ):  # that comes where he used something as soon as I had chosen the next phase, not where he did after my own window
                k = next(
                    (
                        k
                        for k in range(len(stack) - 2, 0, -1)
                        if stack[k].why == "RunDialog 4 1"
                        and stack[k + 1].why == "WaitInput 4 0"
                        and stack[k].ways[stack[k].n - 1] == [("DuelDlgSetResult", 1)]
                    ),
                    None,
                )
                if k and stack[k].n < len(stack[k].ways) and stack[k].cursor < self.cursor and not tried["stay", stack[k].no]:
                    tried["stay", stack[k].no] += 1
                    self.stats["used after my window"] += 1
                    self.drop(k)
                    renew()
                    continue
            if (
                self.cursor < real["end"]
                and (r := next((r for r in reversed(self.want[: self.cursor]) if r[0] in ("PhaseChange", "TurnChange")), None))
                and r[0] == "PhaseChange"
                and r[2] == 4
                and self.deed(True)
            ):
                k = next(
                    (k for k in range(len(stack) - 1, 0, -1) if stack[k].why.startswith("WaitInput 3")), None
                )  # he goes on after the Battle Phase, but was sent to the end of the turn
                if k and stack[k].n and stack[k].ways[stack[k].n - 1] == [("DuelComMovePhase", 5)] and stack[k].n < len(stack[k].ways):
                    self.stats["Main Phase 2 after all"] += 1
                    self.drop(k)
                    renew()
                    continue
            went(
                "asks me %s for %s, row %d of %d: %s"
                % (list(asked[:4]), real["ask"], self.cursor, real["end"], self.want[self.cursor] if self.cursor < len(self.want) else None),
                Off(self.want[self.cursor], None, None) if self.cursor < real["end"] else None,
            )

    def automatic(self, point):
        """Do not send the same automatic reply to an unchanged callback.
        Compare the current path only. A fresh real question, a public
        event or a changed rule state starts a new input, even if the
        dialog looks identical. Silent engine ticks are not callbacks.
        """
        for previous in reversed(self.stack):
            if previous.cursor != point.cursor or previous.next != point.next:
                break
            if (not previous.n or previous.why != point.why or previous.waiting != point.waiting
                    or previous.high != point.high or previous.low[:15356] != point.low[:15356]
                    or previous.low[15360:15636] != point.low[15360:15636]
                    or previous.low[15640:] != point.low[15640:]):
                continue
            used = previous.ways[previous.n - 1]
            point.ways = [way for way in point.ways if way != used]
            if not point.ways:
                return 0
        self.stack.append(point)
        return 1

    def activation_link(self, index, end):
        """Recognise a public activation, possibly moving its source as cost."""
        row = self.want[index]
        if row[0] != "CardHappen" or not row[4]:
            return None
        p,z,_ = origin = place(row[1])
        at = index+1
        if at < end and self.want[at][0]=="CardMove":
            cost = self.want[at]
            if place(cost[2])!=origin or cost[4]!=row[4]:
                return None
            at += 1
        if at < end and self.want[at]==["ChainSet",257*p,z,len(self.public.chain)+1,row[4]]:
            return p
        return None

    def solo_dialog(self, asked, real):
        """A Solo UI can consume a confirmation before it publishes a
        stable menu. A recorded prompt always takes precedence. Only
        progress already visible on this seat may authorize the reply."""
        if (self.room or asked[0]!="RunDialog" or asked[-1]!=self.me or not real.get("said")
                or not 0 <= self.cursor <= real["end"] <= len(self.want)):
            return None
        view,a,b,c,_ = asked
        at,end = self.cursor,real["end"]
        target = real["ask"]
        if at==end and list(target[:2])==[view,a]:
            return None
        packet = real["said"][0]
        frame, facts = packet.get("frame",{}), packet.get("facts",{})
        start = self.asked[self.next-1]["end"] if self.next else 0
        if (frame.get("board",{}).get("my_player")!=self.me
                or facts.get("ask")!=target or not start<=at
                or facts.get("log_at")!=start or facts.get("log")!=self.want[start:end]):
            return None
        if (a,b)==(2,1) and start<at and c & 0xffff and self.uids[at-1]==(c & 0xffff):
            shown = self.want[at-1]
            if (shown[0]=="CardLockon" and shown[1]==self.me and shown[2]&255==HAND
                    and shown[3]==2 and shown[4]):
                return 1
        if a==2 and start<at<end:
            # The activation has already entered the chain on the live seat.
            owner = self.activation_link(at-1,end)
            if ((owner==self.me or owner==1-self.me and b==1 and c>>16==owner)
                    and self.uids[at-1] and self.uids[at-1]==(c & 0xffff)):
                return 1
        if (a,b)!=(4,1):
            return None
        if at<end and c==0:
            kind,p,phase,arg,card = self.want[at]
            if kind=="CardHappen" and self.activation_link(at,end)==1-self.me:
                return 0
            if (p in (0,1) and arg==card==0 and
                    (kind=="PhaseChange" and phase in range(6) or kind=="TurnChange" and phase==0)):
                return 0
            if kind=="ChainRun" and self.public.chain:
                top = self.public.chain[-1]
                if (not top["state"] and top["number"]==len(self.public.chain)
                        and (p,phase,arg,card)==(257*top["player"],top["zone"],top["number"],top["card"])):
                    return 0
        if (at==end and c==0 and target[0]=="WaitInput" and target[1] in (2,3)
                and (frame.get("window"), frame.get("subtype"))==tuple(target[:2])
                and not self.public.chain
                and any(r.get("api") in ("command","phase") for r in frame.get("choices",()))):
            return 0
        if at==end and c in (1,2,3) and target[:2]==["WaitInput",5]:
            # Yes opens the list. It does not pick an effect. reply() must
            # still reproduce the full list, including the option to pass.
            if ((frame.get("window"),frame.get("subtype"))==("WaitInput",5)
                    and any(r.get("api")=="command" for r in frame["choices"])):
                return 1
        return None

    def reply(self, asked, goal):
        """The engine asks me. 1: it is a question of the real duel, and answered as there; 2: it is the last one, numbered goal; 3: what I am shown
        is not what the real duel showed me there; 0: it is another question."""
        view, a, b, *_ = asked
        # Earlier offline recordings could include a separate question
        # to decline this same activation. Respect its recorded answer.
        if (view == "RunDialog" and a == 6 and getattr(self.seat,"from_pile",False)
                and self.next < len(self.asked) and self.asked[self.next]["end"] == self.cursor
                and self.asked[self.next]["ask"][:3] == ["RunDialog",3,d.UNUSED]):
            self.seat.commanded = 0
        early, (placed, row) = self.seat.earlier(), self.seat.placed or (0, None)
        if (view, a, b) == ("WaitInput", 7, placed):
            self.seat.placed = None
            p = self.keep("zone chosen before")
            p.ways = [d.submit(self.e, view, a, row)]
            return self.automatic(p)
        now, real = early or self.seat.prompt, self.asked[self.next]
        ask = real["ask"]
        sure, self.sure = self.sure, False
        if not self.room and not sure and (confirmation := self.solo_dialog(asked,real)) is not None:
            p = self.keep("confirmed")
            p.ways = [[("DuelDlgSetResult",confirmation)]]
            return self.automatic(p)
        if self.room and view == "RunDialog" and a in (2, 5) and (tuple(ask[:2]) != (view, a) or self.cursor != real["end"]):
            p = self.keep("confirmed")
            p.ways = [[("DuelDlgSetResult", 1)]]
            return self.automatic(p)
        if (
            self.room and (view, a, b) == ("RunDialog", 4, 1) and not sure
        ):  # nor the same window once more after I passed it, nor from the Main Phase on one in which nothing can be used
            c, here = asked[3], tuple(ask[:3]) == (view, a, b) and self.cursor == real["end"]
            # Effects can expire one at a time between two otherwise
            # identical empty windows. The public state orders them.
            expires = here and not c and not ask[3] and any(
                not x["negated"] and self.e.negated(*x["at"], self.me)
                for x in real["said"][0]["facts"]["field"]
            )
            if c == 4 or not c and not here or expires or self.e("DuelGetCurrentPhase") > 1 and not (c and here):
                p = self.keep("confirmed")
                p.ways = [[("DuelDlgSetResult", 0)]] + [ASKED] * (here and ask[3] > 0)
                p.cost = 3 * (c & 3 > 0)
                return self.automatic(p)
        if self.room and view == "RunList" and b == d.AUTO:
            p = self.keep("a copy")
            p.ways = [self.selected_copy(real)]
            return self.automatic(p)
        if self.cursor != real["end"] or now[:2] != tuple(ask[:2]) or now[0] != "WaitInput" and now[2] != ask[2]:
            return 0
        extra.verify(self, real)
        self.early, self.seat.prompt, self.seat.placed = early, now, None
        self.next += 1
        if self.next > goal >= 0:
            return 2
        for k, r in enumerate(real["said"]):
            self.lay(r, real["lies"])
            self.request()
            if not k and not self.like(real):
                return 3
            calls = self.answer(r)
        self.answered(calls)
        return 1

    def phase_response(self, calculated, observed):
        """The phase-action flag can differ across private decks. Only
        accept an answered dialog followed by the identical complete
        card selector. Keep the recorded prompt and native reply intact.
        """
        if not self.room or self.next >= len(self.asked):
            return False
        native, actual = calculated["facts"]["ask"],observed["facts"]["ask"]
        if (native[:3] != ["RunDialog",4,1] or actual[:3] != native[:3]
                or len(native) != 4 or len(actual) != 4
                or self.waiting != (*native,self.me) or self.e.waiting != self.waiting):
            return False
        here, real = calculated["frame"], observed["frame"]
        i = observed.get("row")
        phase = here["board"]["phase"]
        # 251: End Phase, 64: leaving Main 1. A cancel confirmation
        # (flag 4) can never stand in for a new priority window.
        caption = {(5,3,1):251,(2,1,3):64}.get((phase,native[3],actual[3]))
        if (not caption or here["board"] != real["board"]
                or type(i) is not int or not 0 <= i < len(real["choices"])
                or real["choices"][i]["api"] != "dialog" or real["choices"][i]["args"] != [1]):
            return False
        mix = (observed["facts"].get("asking") or {}).get("mix")
        if (not mix or mix != (calculated["facts"].get("asking") or {}).get("mix")
                or len(mix) != 3 or mix[0] != [1,caption] or mix[1] not in ([2, 0], [2, 1]) or mix[2] != [1, 269]):
            return False
        q = self.asked[self.next]
        if (q["end"] != self.cursor or q["ask"][:2] != ["WaitInput", 4] or not q["said"]):
            return False
        menu = q["said"][0]["frame"]
        if (menu["board"] != real["board"] or menu["window"] != "WaitInput" or menu["subtype"] != 4
                or not any(x["api"] == "command" for x in menu["choices"])
                or any("phase_item" in x or x["api"] == "command" and x["args"][1] == d.NOWHERE
                       for x in menu["choices"])):
            return False
        with d.aside(self.e):
            events = []
            opening = d.after(self.e, [("DuelDlgSetResult", 1)], events)
            if (opening != tuple(q["ask"]) or self.e.waiting != (*opening, self.me)
                    or any(v[0] in d.LOGGED for v in events) or self.e.list()["items"]):
                return False
            rows = []
            def add(api, args, card=0, text=0, **kw):
                rows.append(dict(api=api, args=list(args), card_id=card, text_id=text, **kw))
            self.seat.wait(4, opening[3], here["board"], add)
            return rows == menu["choices"]

    def comparable(self, calculated, observed):
        """Compare public field facts when supplied. An explicit change
        back to the printed identity still counts in modern journals."""
        frame, facts = self.plain(calculated)
        if token_placement.generated(self, calculated, observed):
            facts["placing"]["card"] = 0
        if (facts.get("ask") in (["RunDialog",4,1,3],["RunDialog",4,1,1])
                and self.phase_response(calculated,observed)):
            facts["ask"] = list(observed["facts"]["ask"])
        if "pile_names" not in observed["facts"]:
            facts.pop("pile_names", None)
        for row, other in zip(facts["field"], observed["facts"]["field"]):
            for key in ("current_id", "trap_form"):
                if key not in other:
                    row.pop(key, None)
        return frame, facts

    def like(self, real):
        """All observable fields must match the current question."""
        if "plain" not in real:
            real["plain"] = self.plain(real["said"][0])
        mine, wish = self.comparable(self.said, real["said"][0]), real["plain"]
        self.bad = differ(mine[0], wish[0], "frame") + differ(mine[1], wish[1], "facts")
        return not self.bad

    def request(self):
        self.said = self.seat.request(True)
        return self.said

    def battle_window(self, observed, tried):
        """The attack declaration and the Damage Step can have the same
        log offset. A loss of optional responses identifies a later
        window. Advance to it and require the entire menu again."""
        here, real = self.said["frame"], observed["frame"]
        if (here["window"], here["subtype"], here["board"]["phase"]) != ("WaitInput", 5, 3):
            return None
        if self.said["facts"]["ask"] != observed["facts"]["ask"]:
            return None
        rows, allowed = here["choices"], real["choices"]
        if len(rows) <= len(allowed) or not any(r["api"] == "pass" for r in allowed):
            return None
        commands = {tuple(x["args"]) for x in allowed if x["api"] == "command"}
        def absent(r):
            return (r["api"] == "command" and r["args"][0] == self.me and r["args"][3] == 3
                    and r["args"][1] != d.NOWHERE and tuple(r["args"]) not in commands)
        indices = [i for i, row in enumerate(rows) if not absent(row)]
        if len(indices) != len(allowed):
            return None
        choices = [rows[i] for i in indices]
        texts = [self.said["facts"]["texts"][i] for i in indices]
        filtered = dict(self.said, frame=dict(here, choices=choices), facts=dict(self.said["facts"], texts=texts))
        if self.comparable(filtered, observed) != self.plain(observed):
            return None
        attack = next((i for i in range(self.cursor - 1, -1, -1)
                       if self.want[i][0] in ("BattleAttack", "BattleRun", "BattleEnd", "PhaseChange", "TurnChange")), None)
        if attack is None or self.want[attack][0] != "BattleAttack":
            return None
        yes, no = [("DuelDlgSetResult", 1)], [("DuelDlgSetResult", 0)]
        for k in range(len(self.stack) - 1, -1, -1):
            p = self.stack[k]
            if p.cursor <= attack:
                break
            if (p.cursor == attack+1 and p.why == "RunDialog 4 1" and p.n and p.ways[p.n-1] == yes
                    and no in p.ways and not tried["window", p.cursor, p.mark]):
                tried["window", p.cursor, p.mark] += 1
                p.done[str(yes)] = self.known
                p.n = p.ways.index(no) + 1
                self.stats["battle responses deferred"] += 1
                return k
        return None

    def ahead(self, q):
        """What only the engine knows of the question, by the rows of the real one. Of a card one of whose effects I used this turn while the duel was
        not followed it says nothing: it may have been the last time this turn; nor of one of mine that was put on the field (land.py)."""
        got = json.loads(json.dumps(d.Seat.ahead(self.seat, q["frame"], q["facts"])))
        there = [x["args"] for x in self.said["frame"]["choices"] if x["api"] == "command"]
        got["opens"] = {k: x for k, x in got.get("opens", {}).items() if q["frame"]["choices"][int(k)]["args"] in there}
        if not got["opens"]:
            del got["opens"]
        if self.banned(q) and got.pop("opens", None):
            self.stats["a ban that is not known here"] += 1
        opens = got.get("opens", {})
        for k in [k for k, lines in opens.items() if not self.sure_of(q["frame"]["choices"][int(k)]["args"], lines)]:
            self.stats["effects that go by what is not known"] += 1
            del opens[k]
        if not got.get("opens", True):
            del got["opens"]
        gone = [uid for uid, turn in self.laid.items() if turn in (None, q["frame"]["board"]["turn"])]
        put = [k for k in got.get("opens", ()) if self.seat.subject(q["frame"]["choices"][int(k)]["args"]) in gone]
        if put:  # what its summon lets a card do the engine does not know of one that was put there
            self.stats["effects of cards put there"] += len(put)
            got["opens"] = {k: x for k, x in got["opens"].items() if k not in put}
            if not got["opens"]:
                del got["opens"]
        turn, used = self.gap
        if turn == q["frame"]["board"]["turn"] and got.get("opens"):
            rows = q["frame"]["choices"]
            card = lambda k: self.first(rows[int(k)]["card_id"] or self.card(self.seat.subject(rows[int(k)]["args"])))
            if gone := [k for k in got["opens"] if card(k) in used]:
                self.stats["effects used unseen"] += len(gone)
                got["opens"] = {k: x for k, x in got["opens"].items() if k not in gone}
            if not got["opens"]:
                del got["opens"]
        return got

    def sure_of(self, args, lines):
        """Whether the engine says the same of a card however many of its materials are what it asks for, where that is not known here: only the
        engine that summoned it counted them."""
        at, n = self.made.get(self.seat.subject(args), (0, 0))
        if not at or self.word(at).value:
            return True
        self.word(at).value = n
        same = self.seat.lines(args) == lines
        self.word(at).value = 0
        return same

    def banned(self, q):
        """Whether the server offers fewer Special Summons than this engine: something bans them that is not known here, and of what kind it is
        nothing tells."""
        rows = lambda r: {
            tuple(x["args"]) for x in r["frame"]["choices"] if x["api"] == "command" and x["args"][3] == 2 and x["args"][1] in (HAND, EXTRA)
        }
        return bool(rows(self.said) - rows(q))

    def selected_copy(self, real):
        """The following placement discloses the slot of a copy the
        client took automatically. Match its UID within this list."""
        at = (real["said"][0]["facts"].get("placing") or {}).get("at")
        if at is not None and (uid := self.uid(*at)):
            index = next((i for i, item in enumerate(self.items()) if item[1] == uid), None)
            if index is not None:
                return d.submit(self.e, "RunList", d.AUTO, dict(api="list", args=[index]))
        return d.auto_copy(self.e)

    def answer(self, r):
        """What I answered to the open question by the recording: the calls, or None while the question goes on."""
        view, a, b, c, who = self.waiting
        seat = self.seat
        kind, rows = self.said["frame"]["subtype"], self.said["frame"]["choices"]
        if "unoffered" in r:
            if view == "RunList" and d.display_list(b):
                # Earlier recordings marked a row on a read-only view.
                return []
            return [tuple(x) for x in r["calls"]]
        if "copies" in r:
            if view == "RunList" and kind == d.AUTO and self.next < len(self.asked):
                return self.selected_copy(self.asked[self.next])
            return d.submit(self.e, view, kind, dict(api=(seat.copies or r["copies"])[0], args=(seat.copies or r["copies"])[1]))
        say = lambda x: [
            x["api"],
            x["card_id"],
            x["text_id"],
            x.get("candidate_slot"),
            x.get("own_deck_candidate"),
            x.get("candidate_pile"),
            None if x["api"] in ("list", "pick", "multi") else x["args"],
        ]
        real = r["frame"]["choices"][r["row"]]
        if self.room and view == "WaitInput" and a in (2, 3) and real["api"] == "command" and self.next < len(self.asked):
            # A mouse command can be superseded by a phase change in the
            # client. The following request is the receipt: no summon or
            # intermediate prompt occurred. Keep the original input intact.
            change = self.want[self.cursor] if self.cursor < self.asked[self.next]["end"] else None
            if change and change[:2] == ["PhaseChange", self.me] and real["args"][3] in (4, 6, 7):
                phase = next((x for x in rows if x["api"] == "phase" and x["args"] == [change[2]]), None)
                if phase:
                    self.stats["client changed phase instead"] += 1
                    real = phase
        same = [x for x in rows if say(x) == say(real)]
        nth = sum(say(x) == say(real) for x in r["frame"]["choices"][: r["row"]])
        if not same and view == "RunDialog":
            same, nth = [x for x in rows if (x["api"], x["args"]) == (real["api"], real["args"])], 0
        if not same:
            raise Lost("my answer is not offered: %s" % real)
        if view == "RunList" and not seat.picks:
            self.lists = self.unmask([x[:3] for x in self.items()], self.him), {x["args"][0]: say(x) for x in rows if x["api"] in ("list", "pick")}
        row = same[min(nth, len(same) - 1)]
        if self.early:
            seat.prompt, self.early = (view, a, b, c), None
            if seat.zones:
                seat.zones, seat.placed = 0, (c & 0xFFFF, row)
            elif row["args"] == [0]:
                return [("DuelDlgSetResult", seat.unused())]
            return None
        if row["api"] == "pick":
            seat.picks.append(row["args"][0])
            return None
        if view == "RunList" and row["api"] in ("list", "multi"):
            xs, says = self.lists
            alike = {i: [k for k in says if k != i and says[k] == says[i]] for i in row["args"] if i in says}
            if any(alike.values()):
                self.blind = kind, row["api"], list(row["args"]), {i: ks for i, ks in alike.items() if ks}, xs
        args = row["args"]
        command = row["api"] == "command"
        seat.commanded = d.activation_uid(seat,view,kind,row)
        seat.scales = command and args[1] in d.SCALES and args[3] == 2
        return d.submit(self.e, view, kind, row)
