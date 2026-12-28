"""One seat of a private room, using the same events and prompts as the offline driver.

table = Table(name)                 # of the duel
for what, x in table.packet(body):  # a DATA message of the server's
    "tell", request                 # the other player is asked: a request without a question
    "ask", (view, a, b, c)          # this seat is asked
    "end", (result, finish)         # the duel is over
"""

from collections import Counter
from struct import unpack_from

from ..cards import Cards
from ..shadow import engine as d
from ..shadow.client import OutOfSync
from .packets import CLOCK, DIALOG, EFFECT, FIELD, FLIPS, FUSION, INPUT, PLACES, RUNLIST, chain
from .roomstate import Room, State
from .session import opening_artwork

VIEWS = d.VIEWS
RESULTS = {1: "Win", 2: "Lose", 3: "Draw"}  # of DuelEnd, for the one who is told


class Seat(d.Seat):
    def ahead(self, frame, facts):
        return {}  # no engine is here that could be asked: the follower's facts take its place


class Table:
    def __init__(self, name, deck=None, display=None):
        self.deck = deck
        self.display = display
        self.transport = Counter()
        self.name, self.room, self.me, self.names, self.flip, self.clock, self.over = name, None, None, None, None, (0, 0), None

    def check_opening(self, state, at, cards):
        """Verify our complete initial packet before posting or enabling input."""
        me = self.me
        hand, extra, draw = (state.place[me, z].get("count", 0) for z in (d.HAND, d.EXTRA, d.DECK))
        if not draw or not state.info.get(("lp", me)):
            raise OutOfSync("没有收到完整开局。请在下一局匹配前开始监听，不能在对局中途接管。")
        main_n, extra_n = (len(self.deck[k]["ids"]) for k in "me")
        if (hand + draw, extra) != (main_n, extra_n):
            raise OutOfSync(
                f"开局牌表与 YDK 不一致。游戏主卡组 {hand + draw} 张，额外 {extra} 张，"
                f"YDK 主卡组 {main_n} 张，额外 {extra_n} 张。请手动接管。"
            )
        visible = [dict(player=me, locate=zone, index=i, card_id=mid)
                   for zone, n in ((d.HAND, hand), (d.EXTRA, extra)) for i in range(n)
                   if (mid := cards.get(at.get(me | zone << 8 | i << 16, 0), {}).get("id"))]
        self.opening = dict(my_player=me, cards=visible)
        opening_artwork(self.deck, self.opening, me, Cards.load())

    def begin(self, commands):
        """The first packet: the opening state, in which only this seat's hand has names."""
        s = State()
        for _, t, v, data in commands:
            if t == FIELD:
                s.take(v[1], data, v[2])
        at, cards = {x["pos"]: x["uid"] for x in s.order}, {x["uid"]: x for x in s.cards}
        named = [
            any(
                cards.get(at.get(p | z << 8 | i << 16, 0), {}).get("id")
                for z in (d.HAND, d.EXTRA)
                for i in range(s.place[p, z].get("count", 0))
            )
            for p in (0, 1)
        ]
        if named[0] == named[1]:
            raise ValueError("not the opening state of a duel: %s" % named)
        self.me = named.index(True)
        if self.deck is not None:
            self.check_opening(s, at, cards)
        o = 1 - self.me

        def count(*zones):
            return sum(s.place[o, z].get("count", 0) for z in zones)

        self.first, self.counts = s.info["player"] == 0, (count(d.DECK, d.HAND), count(d.EXTRA))
        self.room = Room(self.me)
        self.public = d.Public(self.room)
        self.seat = Seat(self.room, self.public, self.me, self.name)

    def packet(self, body):
        commands, end = chain(body, 0, len(body))
        if end != len(body):
            # Report the command shape only. Keep the remaining payload
            # and any unseen card data out of the diagnostic.
            where = f"incomplete room event at byte {end} of {len(body)}"
            if len(body) - end >= 17:
                kind, view, act = unpack_from(">Bii", body, end)
                where += f", type {kind}"
                if kind == INPUT:
                    where += f", view {view}, act {act}"
            raise ValueError(where)
        if self.room is None:
            self.begin(commands)
        # The server can package the same public events differently
        # for each seat. Keep counts only, never the received bytes.
        self.transport["packets"] += 1
        self.transport["commands"] += len(commands)
        self.transport.update(f"type_{t}" for _, t, _, _ in commands)
        if not commands:
            self.transport["empty"] += 1
        elif all(t == CLOCK for _, t, _, _ in commands):
            self.transport["clock_only"] += 1
        for _, t, v, data in commands:
            yield from self.take(t, v, data)

    def happen(self, view, a, b, c, who):
        self.public.event(view, a, b, c)
        offset = len(self.seat.log)
        self.seat.event(view, a, b, c, who)
        if self.display:
            for row in self.seat.log[offset:]:
                self.display(row, self.me)

    def terminal(self):
        """Room results are relative to this seat. The local copy reports
        the result for player zero on both sides, independent of turn order."""
        result, finish = self.over
        absolute = 3 - result if self.me == 1 and result in (1, 2) else result
        terminal = self.seat.terminal(absolute, finish)
        rows = terminal["log"]
        if not rows or rows[-1][:3] != ["DuelEnd", result, finish]:
            raise ValueError("room result is missing from the public log")
        rows[-1] = ["DuelEnd", absolute, *rows[-1][2:]]
        return terminal

    def take(self, t, v, data):
        room, me = self.room, self.me
        if t == FIELD:
            room.s.take(v[1], data, v[2])
            room.changed()
        elif t == CLOCK:
            self.clock = v[:2]
        elif t == FLIPS:
            for uid, card in (data or [v[1:3]]) if v[1] == -1 else [v[1:3]]:
                room.s.shown[uid & 0xFFFF] = card & 0xFFFF
                self.flip = uid & 0xFFFF
        elif t in (EFFECT, FUSION):
            view, (a, b, c) = VIEWS[v[0]], v[1:]
            if view == "CpuThinking" and not b and (said := self.seat.request(False)):
                yield "tell", said
            self.happen(view, a, b, c, me)
            if view == "CardLockon" and c == 2:  # a room is not sent the notice that names the card
                self.happen("RunDialog", 2, 0, self.flip or room.at(a & 1, b & 255, b >> 8), 1 - me)
            if view != "CpuThinking":
                self.flip = None
            if view == "DuelEnd":
                self.over = a, b
                yield "end", (RESULTS.get(a, "None"), b)
        elif t == DIALOG:
            room.box = data
            room.mix = [[m >> 28 & 15, m & 0xFFFFFFF] for m in data["mix"]]
            yield from self.ask("RunDialog", *v[1:], data["player"])
        elif t == RUNLIST or t == INPUT and v[1] in (4, 5):
            self.names = t, v, data  # where its cards are from comes next
        elif t == PLACES and self.names:
            (kind, w, names), self.names = self.names, None
            if kind == RUNLIST:
                names["itemFrom"] = data
                room.names = names
                yield from self.ask("RunList", *w[1:], w[1])
            else:
                room.beside((names or {}).get("items") or [], data or [])
                yield from self.ask("WaitInput", *w[1:], me)
        elif t == INPUT:
            room.ways = (data or {}).get("ways", [])
            yield from self.ask("WaitInput", *v[1:], me)

    def ask(self, view, a, b, c, who):
        self.happen(view, a, b, c, who)
        if who == self.me:
            yield "ask", (view, a, b, c)
