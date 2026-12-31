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
from ..shadow.trigger import selected_grave, submitted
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
        self.first_link = None
        self.selected_target = None
        self.target_events = []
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

    def remember_trigger(self, q, row, verify):
        """Keep only our own committed choice until the next link or prompt."""
        self.first_link = None
        selected = submitted(q,self.me,row)
        if (not selected or self.public.chain or self.public.resolving or self.seat.told != selected.at
                or self.seat.log or self.public.locked or self.public.activating):
            return
        uid = self.room.at(self.me,selected.zone,0)
        if uid and self.room.card(uid) == selected.card:
            self.first_link = selected,uid,verify

    def restore_trigger(self):
        """An opponent replies directly to the monster just selected.
        Require link two and the original, unchanged public instance.
        A cost or another target in either link invalidates this proof."""
        pending, self.first_link = self.first_link, None
        if pending is None:
            return
        chosen, uid, verify = pending
        log, public, room = self.seat.log,self.public,self.room
        if (len(public.chain) != 1 or public.chain[0]["number"] != 2
                or len(log) != 4 or self.seat.told != chosen.at or not public.happened
                or public.resolving or public.activating or public.locked
                or any("log_at" in event for event in self.seat.events)
                or self.seat.battle_steps or self.seat.throws or self.seat.pile_refs or self.seat.back_refs or self.seat.inspections):
            return
        p,z = chosen.player,chosen.zone
        rival = 1-p
        reply, last = public.chain[0],public.happened[-1]
        zone, actor, other, effect = (reply[k] for k in ("zone","uid","card","effect"))
        slot = (p,z,0)
        address = rival | zone << 1 | 1 << 14
        if (p != self.me or zone not in chosen.covered or not actor or not other or not effect
                or room("DuelGetTurnNum") != chosen.turn or room("DuelWhichTurnNow") != p
                or room("DuelGetCurrentPhase") != chosen.phase
                or room.at(*slot) != uid or room.card(uid) != chosen.card
                or not room("DuelGetCardFace",*slot) & 255 or room.at(rival,zone,0) != actor
                or not room("DuelGetCardFace",rival,zone,0) & 255 or room.card(actor) != other
                or reply["player"] != rival or reply["state"] or reply["targets"] != [dict(slot=slot,uid=uid)]
                or last != dict(turn=chosen.turn,player=rival,zone=zone,card=other,effect=effect,uid=actor)
                or log != [["CardFlipTurn",address,1,0,other],["CardHappen",address,other,effect << 16,other],
                           ["CardLockon",p,z,0,0],["ChainSet",rival*257,zone,2,other]]):
            return
        markers = [i for i,x in enumerate(self.seat.events) if x["name"] == "CardFlipTurn"]
        if len(markers) != 1 or verify(chosen.seq) != chosen.rows():
            return
        # Only public rows are inserted. The live UID stays in the
        # local chain. The private engine's UID never enters this seat.
        head = dict(player=p,zone=z,card=chosen.card,effect=chosen.effect,uid=uid)
        public.happened.insert(-1,dict(head,turn=chosen.turn))
        public.chain.insert(0,dict(head,number=1,state=0,targets=[]))
        log[:0] = chosen.rows()
        self.seat.events[markers[0]:markers[0]] = [dict(name="CardHappen",card_id=chosen.card),dict(name="ChainSet")]
        self.transport["restored_first_links"] += 1
        return True

    def remember_target(self, q, row, verify):
        """Save just the identities visible to the owner at selection time."""
        self.selected_target = None
        chosen = selected_grave(q, self.me, row)
        if (not chosen or self.seat.told != chosen.at or self.seat.log or self.public.locked
                or self.public.chain or self.public.resolving):
            return
        p, z = self.me, chosen.zone
        source = self.room.at(p,z,0)
        if (not source or self.public.activating != chosen.activating(source)
                or self.room("DuelGetCardNum",p,d.GRAVE) != chosen.count):
            return
        before = tuple(self.room.at(p,d.GRAVE,i) for i in range(chosen.count))
        target = before[chosen.slot]
        stay = self.seat.stays.get(target)
        items = self.room.list()["items"]
        if (len(items) <= chosen.item or tuple(items[chosen.item][:3]) != (chosen.target,target,d.GRAVE)
                or not all(before) or len(set(before)) != chosen.count or self.room.card(target) != chosen.target
                or not stay or stay[1:] != (p,d.GRAVE,chosen.target) or not 0 < stay[0] <= chosen.at):
            return
        self.selected_target = chosen,source,before,stay,verify

    def flush_target(self):
        pending, self.target_events = self.target_events, []
        if self.display:
            for row in pending:
                self.display(row,self.me)

    def restore_target(self, view, a, b, c):
        """The first visible link already resolves, before its Set arrived.

        A following placement must name the selected UID. The shadow must
        independently reproduce the highlight, arrival and exact link.
        Only the current snapshot is repaired, never the raw delta cache.
        """
        pending, self.selected_target = self.selected_target, None
        if not pending:
            return
        q, source, before, stay, verify = pending
        seat, room, public = self.seat, self.room, self.public
        p,z,i = q.player,q.zone,q.slot
        target = before[i]
        placing = b if view == "WaitInput" and a == 7 else c & 65535 if view == "RunDialog" and a == 10 else None
        if (placing != target or self.me != p or seat.told != q.at or public.resolving != 1
                or public.chain or public.locked or public.activating != q.activating(source)
                or not public.happened or public.happened[-1] != dict(public.activating,turn=q.turn)
                or room("DuelGetTurnNum") != q.turn or room("DuelWhichTurnNow") != p
                or room("DuelGetCurrentPhase") != q.phase or room.at(p,z,0) != source
                or not room("DuelGetCardFace",p,z,0) & 255 or room.card(source) != q.source
                or room.card(target) != q.target or seat.stays.get(target) != stay
                or room("DuelGetCardNum",p,d.GRAVE) != q.count
                or seat.log != [["ChainRun",p*257,z,1,q.source],["ChainStep",p*257,z,0,q.source]]
                or seat.pile_refs or seat.back_refs or seat.throws or seat.inspections
                or seat.battle_steps or seat.level_changes or seat.race_changes or seat.coin_marks
                or any("log_at" in event for event in seat.events)):
            return
        current = tuple(room.at(p,d.GRAVE,k) for k in range(q.count))
        raised = before[:i]+before[i+1:]+(target,)
        # The partial packet only overwrote the very last slot. Do not
        # explain any other duplication with the same public highlight.
        if current not in (raised, before[:-1]+(target,)):
            return
        by, values = room.tables()
        keys = {p | d.GRAVE << 8 | k << 16 for k in range(q.count)}
        if (any(u in before and pos not in keys for pos,u in by.items())
                or any(u not in values or not room.card(u) or (other := seat.stays.get(u)) is None
                       or other[1:] != (p,d.GRAVE,room.card(u)) for u in before)):
            return
        markers = [k for k,x in enumerate(seat.events) if x["name"] == "ChainRun"]
        if len(markers) != 1 or verify(q.seq) != dict(rows=q.rows(), entry=stay[0]):
            return
        # The transport can leave an old slot pointing at the very same
        # instance now at the top. All other public cards retain order.
        corrected = dict(by)
        for k, uid in enumerate(raised):
            corrected[p | d.GRAVE << 8 | k << 16] = uid
        room.table = corrected, values
        lock = dict(slot=(p,d.GRAVE,q.count-1),uid=target)
        public.chain = [dict(public.activating,number=1,state=1,targets=[lock])]
        public.activating = None
        seat.log[:0] = q.rows()
        seat.pile_refs.append([q.at,stay[0]])
        seat.events[markers[0]:markers[0]] = [dict(name="CardLockon"),dict(name="ChainSet")]
        self.transport["restored grave targets"] += 1
        if self.display:
            for row in q.rows():
                self.display(row,p)

    def happen(self, view, a, b, c, who, *, room_confirmation=False):
        if self.selected_target and view in d.LOGGED:
            chosen, source = self.selected_target[:2]
            if (view != "ChainRun" or self.seat.log or who != self.me
                    or (a,b,c) != (self.me*257,chosen.zone,source << 16 | 1)):
                self.selected_target = None
                self.flush_target()
        self.public.event(view, a, b, c, room_confirmation=room_confirmation)
        offset = len(self.seat.log)
        self.seat.event(view, a, b, c, who)
        restored = False
        if self.first_link is not None:
            if view == "ChainSet":
                restored = self.restore_trigger()
            elif view in d.LOGGED and (view not in ("CardFlipTurn","CardHappen","CardLockon")
                                       or not self.seat.log or self.seat.log[0][0] != "CardFlipTurn"):
                self.first_link = None
        if self.selected_target and len(self.seat.log) > offset:
            self.target_events.extend(self.seat.log[offset:])
        elif self.display:
            log = self.seat.log
            for row in (log[:2] + log[offset+2:] if restored else log[offset:]):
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
            if (view == "CpuThinking" and not b and not ((self.first_link or self.selected_target) and self.seat.log)
                    and (said := self.seat.request(False))):
                yield "tell", said
            self.happen(view, a, b, c, me)
            if view == "CardLockon" and c == 2:
                # The server sends the lock without the local confirmation
                # text. Keep this provenance local to the generated event.
                uid = self.flip or room.at(a & 1, b & 255, b >> 8)
                self.happen("RunDialog", 2, 0, uid, 1 - me, room_confirmation=True)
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
        if who == self.me and not (view == "RunDialog" and a in d.NOTICES):
            self.first_link = None
            try:
                self.restore_target(view,a,b,c)
            finally:
                self.flush_target()
        self.happen(view, a, b, c, who)
        if who == self.me:
            yield "ask", (view, a, b, c)
