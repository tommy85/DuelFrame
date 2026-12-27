"""What no valid frame shows. check(frame) names every such thing once, and nothing for a valid frame: for a source of one's own,
or a frame that was stored or sent."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from .frame import (ATTRIBUTE, BATTLE, CHOICES, EFFECT, EXTRA, FAILED, FIELD, IDLE, MONSTER, NAME, NUMBER, OPTION, OWN, PLACE,
                    POSITION, PUBLIC, RACE, SORT, SPELL, SUPPLY, YESNO, ZONES, board, card_rows, number, stored)
from .layout import BLOCKS, MENU_BITS, MESSAGES, RECEIPT, RECORDS, WHAT, WIDTHS, values
from .strings import PLACED, SYSTEM, USES, system

# The blocks a source has to supply where a question uses them, by their bit: any other is needed in every frame.
WHERE = {1: (OPTION,), 3: CHOICES, 17: (SORT,), 19: (NUMBER,), 20: (PLACE, POSITION), 23: (ZONES,), 24: (BATTLE,)}
VALUES, LAST_TEXT = values(), 17
TOLD = {name: x[1:].any(0) for name, x in VALUES.items()}  # the bytes that are not 0 in every frame


def text(x):
    """A card and the number of one of its texts, or neither."""
    return 2 <= x[2] <= LAST_TEXT if number(x) else not x[2]


def answers(msg, x):
    """Whether a question can be answered so: a zone of either side, a position, a Type or an Attribute."""
    allowed = {PLACE: range(1, 31), ZONES: range(1, 31), POSITION: (1, 2, 4, 6), RACE: range(1, 27), ATTRIBUTE: range(1, 8)}
    return x in allowed.get(msg, (0,))


def cancels(msg):
    return msg not in (IDLE, BATTLE, OPTION, PLACE, POSITION, ZONES, SORT) and msg < RACE


def option(x):
    return x == 1 or 16 <= x < 16 + len(SYSTEM)


def check(frame):
    return Check(frame).bad


class Check:
    def __init__(self, frame):
        self.f, self.bad, self.msg = frame, [], frame.message
        if self.shapes():
            self.f = f = replace(frame, **{name: x.astype(int) for name, x in vars(frame).items() if isinstance(x, np.ndarray)})
            self.aux = {name: f.aux[at] for name, at in BLOCKS.items()}
            self.stored = np.append(False, stored(f.cards))
            for part in (self.board, self.events, self.supply, self.choice, self.order, self.zones, self.chain, self.context, self.counts,
                         self.own, self.extra, self.placement, self.menu, self.cards, self.receipt):
                part()

    def need(self, value, what):
        if not value and what not in self.bad:
            self.bad.append(what)
        return bool(value)

    def shapes(self):
        f, n, m = self.f, len(self.f.cards), len(self.f.menu)
        for name, x in f.arrays().items():
            many = () if name in ("global", "context", "aux") else (dict(cards=n, menu=m, menu_aux=m).get(name, len(x)),)
            if not self.need(x.shape == (*many, WIDTHS[name]) and x.dtype == (np.int16 if name == "events" else np.uint8), "shape"):
                return False
            if name == "events":  # its first two columns are longer than a byte
                self.need((x[:, 0] > 0).all() and (x[:, 1] >= -1).all() and not x[x[:, 1] < 0, 2:].any(), "an event's place")
                x = np.where(np.arange(WIDTHS[name]) < 2, 0, x)
            if not self.need(((x >= 0) & (x < 256)).all() and VALUES[name][x, np.arange(WIDTHS[name])].all(), "a value its column cannot have"):
                return False  # the other parts go by these
        if not self.need(1 <= n <= 255 and m, "shape"):
            return False
        rows = f.public_ids[:, 0].astype(int)
        if not self.need(max(f.menu[:, 24:26].max(), f.context[11:42:2].max()) <= n, "a row that is not there"):
            return False
        return (self.need((np.diff(rows, prepend=0) > 0).all() and (rows <= n).all(), "a public identity")
                and self.need(len(f.card_aux) == stored(f.cards).sum(), "shape")
                and self.need(self.msg in MESSAGES[1:] and (f.menu[:, 0] == MESSAGES.index(15 if self.msg in CHOICES else self.msg)).all(), "the message"))

    def board(self):
        """The arrays that repeat others, and the rows of cards: what frame.py makes of them once more is what they are."""
        f = self.f
        self.need((board({"global": f.global_, "turn": f.turn}, f.cards, f.menu, f.aux) == f.global_).all(), "the board")
        self.need((card_rows(f.cards, f.public_ids)[0] == f.cards).all() and f.cards[:, 2].all(), "a card")
        ends = f.menu[:, 5:7].any(0)
        self.need((f.menu[:, 8:10] == ends).all(), "the menu's ends")

    def events(self):
        x = self.f.events
        at = [(turn, place if place >= 0 else 1 << 15) for turn, place in x[:, :2].tolist()]
        self.need(at == sorted({*at}) and all(turn <= self.f.turn for turn, _ in at), "the events' order")
        x = x[x[:, 1] >= 0]
        for told, record, kind, what in {*map(tuple, x[:, 2:6].tolist())}:
            self.need(told and RECORDS.get(kind) == record and (what in MESSAGES[1:] if kind == OWN else what in WHAT if kind == PUBLIC else not what),
                      "an event's kind")
        for side in 10, 13:  # where a card was, and where it is
            self.need(((x[:, side] == 2) == (x[:, side + 1] == 0)).all(), "an event's side")
            self.need(not x[~np.isin(x[:, side + 1], FIELD), side + 2].any(), "an event's column")
        self.need(not x[x[:, 4] != OWN, 25].any(), "an act that is no answer")

    def supply(self):
        told = number(self.f.aux, 0, 4)
        self.need(not told & ~SUPPLY, "supply bits")
        for bit in range(27):
            if SUPPLY >> bit & 1 and self.msg in WHERE.get(bit, (self.msg,)):
                self.need(told >> bit & 1, "a block its source does not supply")

    def choice(self):
        head, members, menu = self.aux["selection"], self.f.rows("members"), self.f.menu
        if self.msg not in CHOICES:
            return self.need(not head.any(), "a choice outside its question")
        ends = menu[:, 5:7].astype(bool)
        self.need(head[0] == 1 and not head[1:3].any() and head[3] == (4 | ends[:, 0].any() | ends[:, 1].any() << 1), "the choice's ends")
        self.need(head[4] == min(255, (~ends.any(1)).sum()) and head[6] == min(head[5], 16) and not head[7], "the choice's counts")
        there, rest = members[:head[6]], members[head[6]:]
        self.need(not rest.any(), "a member past the last")
        known = there[:, :2].any(1)
        self.need(((there[:, 4] == 2 + known) & (there[:, 2] >= 1) & (there[:, 2] <= 7) & (there[:, 3] < 2) & ~there[:, 5:].any(1)).all(), "a member")
        keys = [(-number(x), x[2], x[3]) for x in there]
        self.need(keys == sorted(keys), "the members' order")

    def order(self):
        head, done = self.aux["sort"], self.f.rows("sorted")
        if self.msg != SORT:
            return self.need(not head.any(), "an order outside its question")
        count, n, written, state, zone = head[:5]
        self.need(count and n < count and written == min(n, 16) and state & 1 and state < 16 and bool(state & 2) == (not n)
                  and bool(state & 8) == bool(zone) and zone <= 7, "the order's head")
        numbers = done[:written, 2]
        self.need(not done[written:].any(), "a card past the last put in order")
        self.need(((numbers >= 1) & (numbers <= count)).all() and len({*numbers.tolist()}) == len(numbers), "a card put in order")

    def zones(self):
        head, blocked, menu = self.aux["zones"], self.aux["blocked"], self.f.menu
        self.need((blocked[0::2] < 128).all() and (blocked[1::2] < 32).all(), "a blocked zone")
        if self.msg != ZONES:
            return self.need(not head.any(), "zones outside their question")
        named = [k for k in range(32) if number(head, 2, 4) >> k & 1]
        same = lambda square: {21: 7, 22: 6}.get(square, square)  # both players see an extra monster zone, as their own 6 or 7 and as the other's 7 or 6
        each = [same(k + 1) for k in named]
        self.need(not head[0] and head[6] == 1 and not head[7] and head[1] <= 20 and all(k < 30 for k in named) and len(named) == head[1]
                  and len({*each}) == len(each), "the zones")
        self.need(not {*each} & {same(x) for x in menu[:, 19] if x}, "a zone named twice")

    def chain(self):
        count, links, hosts = self.aux["chain"][0], self.f.rows("links"), self.f.rows("hosts")
        for k, (x, host) in enumerate(zip(links, hosts)):
            if k >= count:
                self.need(not x.any() and not host.any(), "a link past the last")
                continue
            self.need((x[5] & 1) == (number(x) != 0) and text(x) and x[3] < 2 and x[5] < 8 and (x[5] & 2 or not x[3] and not x[5] & 4)
                      and bool(x[5] & 4) == bool(x[4]), "a link's host")
            self.need(not x[4] or self.row(x[4]), "a link's row")
            self.need(1 <= host[0] <= FAILED + 1 and host[1] < 2 and number(host, 2) and 1 <= host[4] <= 7 and (host[4] in FIELD or not host[5]), "a link")

    def context(self):
        x, links = self.f.context, self.aux["chain"][0]
        stage, link, kind, aims, more = x[[0, 1, 2, 8, 9]]
        self.need(x[42] and bool(stage) == bool(links) and (link == links if stage == 1 else 1 <= link <= links if stage == 2 else not link),
                  "the chain's stage")
        self.need((number(x, 3) > 0) == (kind == 1) and (number(x, 5) > 0) == (kind > 1) and (kind == 3 or not x[7])
                  and (not kind or self.msg in CHOICES), "what a choice is for")
        self.need(x[10:10 + 2 * aims:2].all() and not x[10 + 2 * aims:42].any() and (aims == 16 or not more) and (stage or not aims), "the targets")

    def row(self, k):
        return k < len(self.stored) and self.stored[k]

    def counts(self):
        limits = self.f.rows("limits")
        self.limit = bool(limits[0, 0])
        want = [[1, 6, hand, max(0, hand - 6)] for hand in self.f.global_[[9, 16]]]
        self.need((limits == (want if self.limit else 0)).all(), "a hand limit")
        elsewhere = self.f.rows("unpositioned")
        there = elsewhere[:, 3] > 0
        keys = [(int(x[2]), number(x)) for x in elsewhere[there]]
        self.need(not elsewhere[~there].any() and there[:len(keys)].all() and keys == sorted({*keys})
                  and all(code and 1 <= zone <= 7 for zone, code in keys), "a card without its place")
        done, rows = self.aux["activations"], self.f.activations
        self.need(done[4] == len(rows) == min(number(done), 64) and number(done, 2) <= number(done) and (rows[:, 0] == 1).all(), "the activations")

    def own(self):
        (known, unknown, state, written), down = self.f.rows("own")
        codes = [number(x) for x in self.f.own_ids]
        if self.need(known == written and down[0] == down[3] and len(codes) == known + down[0], "the own cards' counts"):
            self.need(known + unknown == self.f.global_[8] and state & 2 and down[2] & 2, "the own deck")
            self.need(all(codes) and codes[:known] == sorted(codes[:known]) and codes[known:] == sorted(codes[known:]), "the own cards' order")

    def extra(self):
        cards, up, under = self.f.cards, [0, 0], [0, 0]
        for row, high, low, state, host, known in self.f.public_ids.tolist():
            card = cards[row - 1]
            (up if state == 1 else under)[card[4]] += card[2] == EXTRA
            self.need(state == 2 or card[2] == EXTRA, "a public identity")
            self.need(bool(known & 1) == bool(high or low) and known < 4 and (not card[:2].any() or [*card[:2]] == [high, low]), "two cards in one row")
            self.need(bool(known & 2) == bool(host) and (not host or state == 2 and self.row(host) and self.under(row, host)), "a material's host")
        for side, (total, faces, down, below) in enumerate(self.f.rows("extra")):
            self.need(total == faces + down and faces == up[side] and below == under[side] and total + below == self.f.global_[14 + 7 * side],
                      "an Extra Deck's counts")

    def under(self, row, host):
        """Whether a material's monster is this one: the next row that is no material, in the same place."""
        cards = self.f.cards
        after = next((k for k in range(row, len(cards)) if not cards[k, 6]), None)
        return after is not None and after + 1 == host and (cards[after, 2:5] == cards[row - 1, 2:5]).all()

    def placement(self):
        x, menu = self.aux["placement"], self.f.menu
        self.need(not x[2:5].any() and not x[5] & ~9 and (x[5] & 1) == (number(x) != 0) and bool(x[5] & 8) == (number(x, 6) != 0), "the placement")
        self.need(self.msg in (PLACE, POSITION) or not x[5] & 1, "a placement outside its question")
        self.need(not x[5] & 8 or self.msg not in (IDLE, BATTLE), "a summon outside its questions")  # a command ends it
        if self.msg == POSITION and x[5] & 1:
            named = menu[menu[:, 26:28].any(1), 26:28]
            self.need((named == x[:2]).all(), "two cards placed")

    def menu(self):
        f, msg = self.f, self.msg
        names, said = np.append([[0, 0]], f.cards[:, :2], 0), set()
        about = msg == EFFECT and USES or msg == IDLE and (PLACED,) or ()
        self.need((f.menu[:, 6] > 0).sum() <= cancels(msg), "a cancel row")
        for m, x in zip(f.menu, f.menu_aux):
            bits, ends = x[6], m[5] or m[6]
            asks = msg in (PLACE, ZONES, POSITION, RACE, ATTRIBUTE, NAME, NUMBER)
            self.need(m[6] or not asks or not m[1] and not m[5], "a row that is not what its question asks for")
            if msg == NAME:
                self.need(m[26:28].any() and tuple(m[26:28]) not in said, "a name to declare")
                said.add(tuple(m[26:28]))
            answer = m[{PLACE: 19, ZONES: 19, POSITION: 18, RACE: 20}.get(msg, 21)]
            self.need((msg in (PLACE, ZONES) or not m[19]) and (msg == POSITION or not m[18]) and (msg == ATTRIBUTE or not m[21])
                      and (not answer if m[6] else answers(msg, answer)), "a row's zone, position, Type or Attribute")
            self.need(not answer or answer not in said, "an answer twice")
            said.add(answer)
            for name, at in dict(candidate=slice(0, 2), option=slice(2, 3), text=slice(3, 6), discard=slice(7, 8), value=slice(8, 12),
                                 number=slice(12, 16)).items():
                self.need(bits & MENU_BITS[name] or not x[at].any(), "a value of a row without its bit")
            self.need(not bits & 1 or x[:2].any(), "a candidate")
            shown = m[26:28] if m[26:28].any() and msg not in (YESNO, OPTION, POSITION) else names[m[25]]
            self.need(not shown.any() or (x[:2] == shown).all(), "two cards for one candidate")
            self.need(not bits & 4 or x[3:5].any() and text(x[3:6]) and msg not in (EFFECT, YESNO), "a text")
            self.need(bool(m[6]) == (m[1] == 9) and not (m[5] and m[6]), "a cancel row")
            if msg == OPTION:
                self.need(not ends and m[1] == 8, "an option that ends the choice")
                self.need(bool(bits & 2) != bool(bits & 4) and (not bits & 2 or option(x[2])), "an option")
            else:
                self.need(not bits & 2 or m[1] == 8 and x[2] in map(system, about) and (msg != IDLE or not bits & 4), "an option outside its question")
            if self.limit and m[2] == 3:
                self.need(bits & 8 and x[7] == min(15, f.rows("limits")[0, 3]), "a discard count")
            else:
                self.need(not bits & 8, "a discard count")
            self.need(not bits & 16, "a card's value")
            self.need(bool(bits & 32) == (msg == NUMBER), "a number")
            attack = m[1] == 6
            if attack:
                card = f.cards[m[24] - 1] if m[24] else np.zeros(61, np.uint8)
                self.need(msg == BATTLE and 3 <= f.global_[5] <= 7 and card[:2].any() and card[2] == MONSTER and not card[4] and not card[6]
                          and card[5] in (1, 4), "an attack outside the battle")
            self.need(bool(bits & 64) == attack and (attack or not bits & 128), "an attack's standing")

    def cards(self):
        f, k, equips = self.f, 0, np.zeros(len(self.f.cards) + 1, int)
        where = {}
        for row, card in enumerate(f.cards, 1):
            if not self.stored[row]:
                continue
            x, k = f.card_aux[k], k + 1
            if not card[:2].any():
                self.need(not x.any(), "an unknown card's numbers")
                continue
            where[row] = x[23]
            self.need(x[28] & 1 and x[28] < 4, "a card's numbers")
            self.need(card[2] == MONSTER and not card[6] and card[5] in (1, 4) and x[10] == 1 if x[28] & 2 else not x[10:22].any(), "a card's Type and Attribute")
            if x[22] and self.need(self.row(x[22]), "an equip's monster"):
                host = f.cards[x[22] - 1]
                self.need(card[2] == SPELL and host[2] == MONSTER and not host[6], "an equip's monster")
                equips[x[22]] += host[:2].any()
        self.need(all(said == min(255, equips[row]) for row, said in where.items()), "a monster's equips")

    def receipt(self):
        x = self.aux["receipt"]
        told, asked = number(x, 16), MESSAGES[x[0]] if x[0] < len(MESSAGES) else 0
        if not x[0]:
            return self.need(not x.any(), "the receipt")
        of = lambda *messages: asked in messages
        allowed = dict(
            picked=(slice(1, 3), of(CHOICES[0], SORT, NAME)), sourced=(slice(3, 5), asked != OPTION), ranked=(slice(5, 6), of(SORT)),
            zoned=(slice(6, 7), of(PLACE, ZONES) and answers(asked, x[6])), positioned=(slice(7, 8), of(POSITION) and answers(asked, x[7])),
            option=(slice(12, 13), option(x[12]) if of(OPTION) else x[12] in map(system, USES if of(EFFECT) else (PLACED,) if of(IDLE) else ())),
            text=(slice(13, 16), text(x[13:16]) and not of(EFFECT, YESNO)), race=(slice(18, 19), of(RACE) and answers(asked, x[18])),
            attribute=(slice(19, 20), of(ATTRIBUTE) and answers(asked, x[19])))
        ok = all(bool(told & RECEIPT[name]) == x[at].any() and (fits or not told & RECEIPT[name]) for name, (at, fits) in allowed.items())
        ok &= of(NUMBER) if told & RECEIPT["numbered"] else not x[8:12].any()
        ok &= not of(OPTION) or bool(told & RECEIPT["option"]) != bool(told & RECEIPT["text"])
        # A cancelled question was answered with nothing: the card it was about is all that is left.
        ok &= not told & RECEIPT["cancelled"] or cancels(asked) and not told & ~(RECEIPT["cancelled"] | RECEIPT["sourced"])
        must = {PLACE: "zoned", ZONES: "zoned", POSITION: "positioned", NAME: "picked", RACE: "race", ATTRIBUTE: "attribute", NUMBER: "numbered"}
        ok &= asked not in must or bool(told & RECEIPT[must[asked]])
        ok &= asked not in (0, *CHOICES[1:]) and told < 8192 and (not told & RECEIPT["direct"] or told & RECEIPT["attack"]) and (not told & RECEIPT["attack"] or of(BATTLE))
        self.need(ok, "the receipt")
