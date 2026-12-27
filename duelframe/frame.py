"""A frame: what a seat is told of one question, the same from YGOPro and from Master Duel.

A source, as md is one, gathers the facts of a question as arrays of the frame's own layout (layout.py). make() leaves out of them
what the other client could not tell, or tells in another way, and says the rest in the one way both can. So a network, or
any other reader, meets a duel of either client in the same words. The package's version is the frame's: whatever changes what a
frame says of a duel gives it another one.

    frame = make(facts, receipt)         # receipt: what the frame says of the seat's last answer, None before the first
    receipt = answer(frame, row)         # the row of the menu it was answered with
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

import numpy as np

from .layout import BLOCKS, MENU_BITS, MESSAGES, RECEIPT, rows

BATTLE, IDLE, EFFECT, YESNO, OPTION, CARDS, CHAIN, PLACE, POSITION = 10, 11, 12, 13, 14, 15, 16, 18, 19
TRIBUTE, SUM, ZONES, SORT, UNSELECT, RACE, ATTRIBUTE, NAME, NUMBER = 20, 23, 24, 25, 26, 140, 141, 142, 143
CHOICES = CARDS, TRIBUTE, SUM, UNSELECT  # YGOPro's messages of a choice of cards: a frame says which of them it is of none
ABOUT = IDLE, BATTLE, EFFECT, CHAIN  # the questions whose rows say which card they are about
DECK, HAND, MONSTER, SPELL, GRAVE, BANISHED, EXTRA = range(1, 8)
FIELD = MONSTER, SPELL
OWN, PUBLIC, MOVE, DRAW, TURNED, LINK, TARGET, ATTACK, LIFE, TURN = 0, 2, 3, 4, 5, 6, 7, 8, 9, 11  # kinds of events
SHOWN, TYPE, CARD, COUNT, CHOSEN, HAND_SHUFFLED, SET_SHUFFLED = 1, 5, 7, 8, 10, 12, 14  # public events
SHARED = {SHOWN, TYPE, 6, CARD, 11, HAND_SHUFFLED, SET_SHUFFLED, 17, 29, 32, 33, 35}  # those both clients tell; and an option with its text
FAILED = 3  # the last state of a link: YGOPro alone says whether its activation was negated or its effect
HEAD = 0, 3, 4, 10, 11, 13, 12, 8, 9, 7, 23  # the menu's columns that the board repeats
ANSWERED = 22  # the bit of aux "supplied" for the receipt, which make() supplies
SUPPLY = sum(1 << k for k in (0, 1, 2, 3, 4, 8, 9, 11, 12, 13, 14, 15, 17, 19, 20, ANSWERED, 23, 24, 25, 26))  # those of this version


@dataclass
class Frame:
    turn: int
    message: int  # YGOPro's number of the question's message
    global_: np.ndarray  # (141,)
    cards: np.ndarray  # (n, 61)
    menu: np.ndarray  # (m, 36)
    events: np.ndarray  # (k, 29), int16; every other array has bytes
    context: np.ndarray  # (48,)
    aux: np.ndarray  # (712,)
    menu_aux: np.ndarray  # (m, 16)
    card_aux: np.ndarray  # (c, 29): a row for each card on the field or known, in the cards' order (stored())
    public_ids: np.ndarray  # (p, 6)
    own_ids: np.ndarray  # (o, 2)
    activations: np.ndarray  # (a, 12)
    number: int = 0  # how many frames of the seat were answered before it (seat.py); no part of what it says

    def arrays(self):
        return {name.rstrip("_"): x for name, x in vars(self).items() if isinstance(x, np.ndarray)}

    def digest(self):
        out = sha256(repr((self.turn, self.message)).encode())
        for name, x in self.arrays().items():
            out.update(f"{name}{x.shape}{x.dtype.str}".encode() + x.tobytes())
        return out.hexdigest()

    def rows(self, block):
        """A block's rows of aux (layout.py ROWS)."""
        return rows(self.aux, block)


def number(x, at=0, width=2):
    return int.from_bytes(bytes(x[at:at + width].tolist()), "big")


def stored(cards):
    """Of each card row whether card_aux has a row for it, and a row reference may name it: on the field, or known."""
    return np.isin(cards[:, 2], FIELD) | cards[:, :2].any(1)


def make(facts, receipt=None):
    """facts: the arrays a source gathered. global, cards, menu, context, aux, menu_aux, card_aux (one row for each card
    row), public_ids, own_ids, activations, and changes: the events since the seat's last frame; with msg, YGOPro's number of
    the message, and turn. A fact this version leaves out may stand there or not."""
    msg, asked = facts["msg"], facts["menu"]
    cards, names = card_rows(facts["cards"], facts["public_ids"])
    aux, public = facts["aux"].reshape(-1).copy(), facts["public_ids"].copy()
    there = np.append(False, stored(cards))
    unknown = ~there[public[:, 4]]
    public[unknown, 4], public[unknown, 5] = 0, public[unknown, 5] & 1
    card_aux = card_numbers(facts["card_aux"], cards, there)
    menu_aux = facts["menu_aux"].copy()
    left_out = ["value"] + ["text"] * (msg in (EFFECT, YESNO)) + ["option"] * (msg == YESNO)  # YGOPro alone names a text there
    for name, at in dict(value=slice(8, 12), text=slice(3, 6), option=2).items():
        if name in left_out:
            menu_aux[:, at], menu_aux[:, 6] = 0, menu_aux[:, 6] & 255 - MENU_BITS[name]
    context, purpose = facts["context"].reshape(-1).copy(), number(aux, BLOCKS["purpose"].start)
    blocks(aux, msg, asked, there, receipt)
    if msg not in CHOICES or purpose:
        context[2:8] = 0
    if purpose and purpose != 0xffff:  # else the hint stands in the context, or there is none
        context[2:5] = 1, purpose >> 8, purpose & 255
    if not context[0]:  # the targets of a link that was negated stay in YGOPro's until the next chain
        context[8:42] = 0
    menu = menu_rows(asked, facts["cards"], names, msg, aux)
    return Frame(facts["turn"], msg, board(facts, cards, menu, aux), cards, menu, event_rows(facts["changes"]), context, aux,
                 menu_aux, card_aux[there[1:]], public, facts["own_ids"].copy(), facts["activations"].copy())


def card_rows(raw, public):
    """The cards as both clients show them, and the names of those a menu may refer to by their row (not a material, nor one
    that lies face-up in the other player's Extra Deck: the menu names those itself)."""
    out, zone, side, under = raw.copy(), raw[:, 2], raw[:, 4], raw[:, 6] > 0
    up, field = np.isin(raw[:, 5], (1, 4, 5)), np.isin(zone, FIELD)
    out[:, 41:] = out[:, 10:12] = 0  # what is told in card_aux
    out[(zone != MONSTER) | ~up, 12:16] = 0  # the numbers of a monster in play
    hidden = (zone == DECK) | under | ~up & (zone == BANISHED) | (side == 1) & (np.isin(zone, (HAND, EXTRA)) | field & ~up)
    out[hidden, :2] = 0
    names = out[:, :2].copy()
    lying = (under | (zone == EXTRA) & up) & raw[:, :2].any(1)  # these every player may look at, wherever they lie
    out[lying, :2], out[lying, 10:16] = raw[lying, :2], 0
    out[lying, 7:10], out[lying, 16:41] = raw[lying, 7:10], raw[lying, 16:41]
    out[~out[:, :2].any(1), 7:] = 0
    out[~field, 3] = 0
    out[~up, 5] = 6
    out[(zone == GRAVE) | up & (zone != MONSTER), 5] = 1
    out[np.isin(zone, (DECK, HAND, EXTRA)), 5] = 7
    out[under, 5] = 5
    out[lying & ~under, 5], out[:, 6] = 1, under
    for row, high, low, state, _, known in public.tolist():
        x = out[row - 1]
        if known & 1:
            x[:2] = high, low
        x[5:7] = (5, 1) if state == 2 else (1, 0)
    return out, names


def card_numbers(raw, cards, there):
    out = raw.copy()
    out[~cards[:, :2].any(1)] = 0
    out[~there[out[:, 22]], 22] = 0
    out[:, 2:10] = out[:, 11:17] = out[:, 24:28] = 0
    # Of each monster the equips whose rows name it, which a face-down one's does not.
    out[:, 23] = np.minimum(255, np.bincount(out[:, 22], minlength=len(out) + 1)[1:]) * cards[:, :2].any(1)
    return out


def blocks(aux, msg, asked, there, receipt):
    at = {name: aux[where] for name, where in BLOCKS.items()}
    for name in "ledger", "effects", "effect_counts", "coverage", "sum", "purpose":
        at[name][:] = 0
    select, links, place = at["selection"], rows(aux, "links"), at["placement"]
    if msg in CHOICES:  # which of YGOPro's four messages it is, and how many cards may be picked, Master Duel does not say
        ends = asked[:, 5:7].astype(bool)
        select[:5] = 1, 0, 0, 4 | ends[:, 0].any() | ends[:, 1].any() << 1, min(255, (~ends.any(1)).sum())
        members = rows(aux, "members")
        members[:, 4], members[:, 5:] = members[:, 4] & 3, 0
    gone = ~there[links[:, 4]]
    links[gone, 4], links[gone, 5] = 0, links[gone, 5] & 3
    state = rows(aux, "hosts")[:, 0]
    state[:] = np.minimum(state, FAILED + 1)
    place[2:5], place[5], at["zones"][0] = 0, place[5] & 9, 0
    at["receipt"][:] = 0 if receipt is None else receipt
    at["supplied"][:] = list(((number(aux, 0, 4) | 1 << ANSWERED) & SUPPLY).to_bytes(4, "big"))


def menu_rows(raw, cards, names, msg, aux):
    out, select, named = raw.copy(), aux[BLOCKS["selection"]], aux[BLOCKS["zones"]][1]
    out[:, 14:18] = out[:, 22] = out[:, 24:] = 0
    out[out[:, 1] == 7, 1] = 6  # that an attack may be direct is told in menu_aux
    if msg in CHOICES:
        out[:, [0, 3, 4, 7, 10, 11, 12, 13, 23]] = MESSAGES.index(CARDS), 1, select[5], 0, 0, 0, select[5], 0, 0
    elif msg == ZONES:
        out[:, [4, 7, 10, 11, 12]] = named, 0, 0, 0, named
    elif msg == NUMBER:
        out[:, 20] = 0
    # A question that names a text says so in menu_aux, one about a zone has no card, and so has one about the position of a
    # card that is not told.
    bare = msg in (OPTION, YESNO, PLACE, ZONES) or msg == POSITION and not aux[BLOCKS["placement"]][5] & 1
    placed = msg in (PLACE, POSITION, ZONES)  # which copy is placed is not told
    for x, m in zip(out, raw):
        if m[1] == 9 or m[5] or m[2]:
            continue
        x[24:28] = m[24:28] if msg in ABOUT else (0, *m[25:28])
        name, act = tuple(m[15:17]), m[1] == 8
        if m[24]:
            card, name = cards[m[24] - 1], tuple(names[m[24] - 1])
            if card[2] == DECK and not card[4] and act:
                name, x[24] = tuple(card[:2]), 0
            elif not any(name) and card[2] not in FIELD:
                x[24] = 0
        elif msg != EFFECT or not (names == name).all(1).any():
            name = 0, 0
        if msg in ABOUT:
            x[15:17] = name
        if msg in ABOUT and msg != EFFECT and act and any(name):  # the effect's text by its number, or that there is one
            x[14] = m[14] if m[17] == 2 and x[24] and name == tuple(m[15:17]) and 2 <= m[14] <= 17 else 1
        if m[25]:
            card = cards[m[25] - 1]
            if card[2] == DECK and not card[4]:
                x[26:28], x[25] = card[:2], 0
            elif not names[m[25] - 1].any():
                x[26:28], x[25] = 0, x[25] if card[2] in FIELD else 0
        if bare:
            x[26:28] = 0
        if placed:
            x[25] = 0
    return out


def board(facts, cards, menu, aux):
    out = facts["global"].reshape(-1).copy()
    out[4], out[6] = min(facts["turn"], 16), bool(out[7]) == (facts["turn"] % 2 == 1)
    out[8:22] = np.bincount(cards[:, 2].astype(int) + 7 * cards[:, 4], minlength=15)[1:15].clip(max=255)
    out[22:121] = out[133:] = 0
    out[25:34], out[27] = 1, 0
    for link, (state, side, high, low, zone, column) in zip(out[57:121].reshape(8, 8), rows(aux, "hosts")):
        if state:
            link[:] = 1, side, high, low, 15, zone, column, state - 1
    out[121:132] = menu[0, HEAD]
    return out


def lies(zone, position):
    """How a card lies in a zone, as both clients can tell it: a monster by its position, any other card face-up or -down."""
    if not zone or not position:
        return position
    if zone == MONSTER:
        return {5: 1, 10: 8}.get(position, position)
    return 5 if zone == GRAVE or zone not in (DECK, HAND) and position & 5 else 10


def event_rows(changes):
    """The events both clients tell, each as both can tell it."""
    return np.array([x for e in changes.tolist() if (x := event(e))], np.int16).reshape(-1, 29)


def event(e):
    """An event as a frame has it, None for one that is not told. Beside the columns of a frame a source's row has, of a move in
    26 whether the card was an Xyz material (1) and whether it is one (2); of a target there 1 where the link that aims at it
    is resolving, and not being activated; of a declared Type or number the whole of it in 18, 26, 27 and 28, the low byte
    first; and of an option there its text's number plus two, 0 and its card."""
    kind, what, source, target = e[4], e[5], e[11], e[14]
    marks, whole = e[26], e[18] | e[26] << 8 | e[27] << 16 | e[28] << 24
    card = e[8:10]
    if kind == PUBLIC and what not in SHARED and not (what == CHOSEN and whole):
        return None
    if kind == MOVE and (source == target == DECK or target == EXTRA and marks & 3 == 3) or kind == TARGET and marks:
        return None  # cards put in order in a deck, materials that go under another monster with their own; a card merely pointed at
    e = [*e[:18], 0, *e[19:24], 15 if e[2] == 1 else 0, 6 if e[25] == 7 else e[25], 0, 0, 0]
    e[12], e[15] = e[12] * (source in FIELD), e[15] * (target in FIELD)
    if kind == DRAW and e[6]:
        e[8:10] = 0, 0
    elif kind == MOVE:
        seen = any(zone == GRAVE or zone >= MONSTER and how & 5 or side == 0 and zone > DECK
                   for side, zone, how in ((e[10], source, e[16]), (e[13], target, e[17])))
        if marks & 3:  # who goes under a monster or leaves from under one is seen, wherever from or to
            e[8:10] = card
        elif not seen:
            e[8:10] = 0, 0
        if marks & 1 or not source:  # a material lies no way of its own, nor does a card that is nowhere, as a Token before
            e[16] = 0
        if marks & 2 or not target:
            e[17] = 0
        if marks & 1 and source != MONSTER:  # its monster has already left the field
            e[11:13] = MONSTER, 0
    elif kind == OWN:
        if what == PLACE:  # where the card placed was, the clients know by different rules
            e[10:13] = 2, 0, 0
        elif what in CHOICES:
            e[5] = CARDS
        elif what == YESNO:
            e[8:10] = 0, 0
    elif kind == LINK:
        e[19] = min(e[19], FAILED)
    elif kind == PUBLIC and what == TYPE:
        e[19] = (whole & 0xffffffff).bit_length()
    elif kind == PUBLIC and what == CHOSEN:
        e[8:10], e[19] = [whole >> 16 & 255, whole >> 24 & 255], whole & 255
    if kind in (PUBLIC, MOVE, ATTACK):  # nobody's side where there is no place
        e[10], e[13] = e[10] if e[11] else 2, e[13] if target else 2
    e[16], e[17] = lies(e[11], e[16]), lies(target, e[17])
    if kind == PUBLIC and what == SHOWN:
        e[6] = e[10]  # not whom it was shown to
    elif kind == PUBLIC and what == HAND_SHUFFLED:
        e[23] = 0  # YGOPro shuffles a hand within the link that added to it, Master Duel once it is over
    return e


def answer(frame, row):
    """What the next frame says of the answer."""
    m, x, msg = frame.menu[row], frame.menu_aux[row], frame.message
    out, told = np.zeros(20, np.uint8), 0

    def tell(name, at, *value):
        nonlocal told
        if any(value):
            out[at:at + len(value)], told = value, told | RECEIPT[name]

    name = lambda row: frame.cards[row - 1, :2] if row else (0, 0)
    out[0] = m[0]
    if msg in (*CHOICES, SORT, NAME):
        tell("picked", 1, *(x[:2] if x[6] & 1 else m[26:28] if m[26:28].any() else name(m[25])))
    tell("sourced", 3, *(m[15:17] if m[15:17].any() else name(m[24])))
    if msg == SORT and not m[6]:
        tell("ranked", 5, frame.aux[BLOCKS["sort"]][1] + 1)
    if msg in (PLACE, ZONES):
        tell("zoned", 6, m[19])
    if msg == POSITION:
        tell("positioned", 7, m[18])
    if x[6] & MENU_BITS["number"]:
        out[8:12], told = x[12:16], told | RECEIPT["numbered"]
    tell("option", 12, x[2])
    if x[6] & MENU_BITS["text"]:
        tell("text", 13, *x[3:6])
    if msg == RACE:
        tell("race", 18, m[20])
    if msg == ATTRIBUTE:
        tell("attribute", 19, m[21])
    told |= RECEIPT["cancelled"] * bool(m[6]) | int(x[6] & 192) << 5  # an attack, and that it could be direct
    out[16:18] = told >> 8, told & 255
    return out


def narrow(facts, keep):
    """The facts with these rows of the menu alone."""
    menu, aux, glob = facts["menu"][keep].copy(), facts["menu_aux"][keep], facts["global"].copy()
    ends = menu[:, 5:7].any(0)
    menu[:, 8:10] = ends
    flat = glob.reshape(-1)
    flat[128:130], flat[132] = ends, min(255, len(menu))
    return dict(facts, menu=menu, menu_aux=aux, **{"global": glob})
