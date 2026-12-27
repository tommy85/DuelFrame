"""Where a frame has what, and what it means: a table for each array, a line for each column.

A line is the column's first byte, its name, how it is read and what it says. frame.py and check.py go by these places.

How a column is read:
    n, n2, n4   a number in one, two or four bytes, the high one first; low4 four bytes, the low one first
    0-3         a number from 0 to 3, and so with others
    yes         0 or 1
    card        a card's number in two bytes, the high one first: its place in the list of cards both sides use (cards.py);
                0 for no card, or for one the seat is not shown
    text        a card and one of its texts: the card's number in two bytes, then the text's number plus two (the scripts'
                aux.Stringid(card, k) is k + 2), or 1 where an effect is meant that the client does not name; 0: no text
    system      a system text, by its number in strings.py; 1 for an option shown without a text of its own
    player      0 the seat, 1 the other player
    side        0 the seat's own, 1 the other player's, 2 nobody's
    zone        1 deck, 2 hand, 3 monster zones, 4 Spell & Trap Zones, 5 graveyard, 6 banished, 7 Extra Deck; 0 nowhere
    column      a place in the monster zones (1 to 5, the extra ones 6 and 7) or the Spell & Trap Zones (1 to 5, the Field
                Zone 6, the old Pendulum Zones 7 and 8); 0 in any other zone
    square      a zone on the field in one byte: 1 to 7 the seat's monster zones, 8 to 12 its Spell & Trap Zones, 13 its
                Field Zone; the other player's 15 higher
    position    1 face-up (a monster: in Attack Position), 2 face-down in Attack Position, 4 face-up in Defense Position, 5 an
                Xyz material, 6 face-down, 7 in a deck, a hand or an Extra Deck, where the row does not say how it lies
    lies        a position as the engine's bits: 1 face-up Attack, 4 face-up Defense, 8 face-down Defense, 5 face-up and
                10 face-down outside the monster zones, 2 face-down Attack; 0 not told
    phase       0 draw, 1 standby, 2 main 1, 3 to 7 battle, 8 main 2, 9 end
    message     YGOPro's message of a question, by its place in MESSAGES
    act         1 set a Spell or Trap, 2 change a position, 3 Special Summon, 4 Normal Summon, 5 set a monster, 6 attack,
                8 activate (of a question: yes, or the option), 9 cancel (no); 0 for a card, a zone or a value
    attribute   1 earth, 2 water, 3 fire, 4 wind, 5 light, 6 dark, 7 divine; 0 none
    race        the Type's bit in YGOPro, from 1 (warrior) to 26 (illusion); 0 none
    types       YGOPro's type bits, a byte for each of TYPES
    row         a row of this frame's cards, from 1; 0 for none
A column without a line is 0 in every frame, or a constant of an older format where the line says so.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

MESSAGES = 0, 11, 16, 15, 20, 19, 12, 13, 10, 26, 14, 18, 23, 24, 141, 143, 142, 140, 130, 131, 35, 25
TYPES = tuple(1 << k for k in range(27) if k not in (3, 15))
SIZE = dict(n=1, n2=2, n4=4, low4=4, card=2, text=3, types=25)  # of a value; the others have one byte
RANGES = dict(yes=(0, 1), player=(0, 1), side=range(3), zone=range(8), column=range(9), square=range(31), position=(0, 1, 2, 4, 5, 6, 7),
              lies=(0, 1, 2, 4, 5, 8, 10), phase=range(10), message=range(len(MESSAGES)), act=(*range(7), 8, 9), attribute=range(8),
              race=range(27), types=(0, 1))  # what a byte of these can be; of the others anything


class Column(NamedTuple):
    at: int
    name: str
    kind: str
    count: int  # how many values of the kind
    about: str

    @property
    def end(self):
        return self.at + self.count * SIZE.get(self.kind, 1)


def columns(text):
    out = []
    for line in text.strip().splitlines():
        if line.startswith(" "):
            out[-1] = out[-1]._replace(about=f"{out[-1].about} {line.strip()}")
            continue
        at, name, kind, about = line.split(None, 3)
        count, _, kind = kind.rpartition("*")
        out.append(Column(int(at), name, kind, int(count or 1), about))
    return tuple(out)


GLOBAL = columns("""
0    lp             n2       the seat's Life Points
2    other_lp       n2       the other player's
4    turn           1-16     the turn; 16 for any later one
5    phase          phase    the phase
6    first          yes      the seat took the first turn
7    mine           yes      it is the seat's turn
8    counts         7*n      how many card rows the seat has in each zone, by the zone's number; a material is counted with its monster
15   other_counts   7*n      the other player's
25   old            9*n      1, 1, 0, 1, 1, 1, 1, 1, 1: constants of an older format
57   links          64*n     the chain's first eight links, eight bytes each (GLOBAL_LINK)
121  head           11*n     columns 0, 3, 4, 10, 11, 13, 12, 8, 9, 7 and 23 of the menu's first row
132  rows           n        how many rows the menu has
""")
GLOBAL_LINK = columns("""
0    there          yes      there is such a link
1    side           player   who activated it
2    card           card     the card
4    old            n        15: a constant of an older format
5    zone           zone     where it was activated
6    column         0-7      its place there from 0, in the monster and the Spell & Trap Zones
7    state          0-3      0 waits, 1 resolves, 2 has resolved, 3 was negated
""")
CARDS = columns("""
0    card           card     the card
2    zone           zone     where it is
3    column         column   its place there
4    side           player   on whose side
5    position       position how it lies
6    under          yes      it is an Xyz material, under the next row that is none
7    attribute      attribute its printed Attribute
8    race           race     its printed Type
9    level          n        its Level, Rank or Link Rating: of a face-up monster the one it has now
12   attack         n2       of a face-up monster the ATK it has now, else 0
14   defense        n2       its DEF; of a Link Monster the arrows' bits
16   types          types    its types
""")
MENU = columns("""
0    message        message  the question
1    act            act      what the row does
2    phase          0-3      the phase it goes on to: 1 battle, 2 main 2, 3 end
3    choice         yes      the question is a choice of cards
4    picked         n        how many cards or zones have been picked in this choice
5    finish         yes      it ends the choice with what is picked
6    cancel         yes      it cancels, or says no
7    old            n        of an order 1: a constant of an older format
8    finishable     yes      some row ends the choice
9    cancelable     yes      some row cancels
10   count          2*n      of an order twice how many cards are to be put in it
12   selected       n        as picked
14   effect         0-17     of a row that activates: the number of the effect's text plus two, 1 for one that is not named
15   source         card     the card a command, a chain or "use this effect?" is about
18   position       position the position to choose
19   square         square   the zone to choose
20   race           n        the Type to declare; of an order the card's number in the question, from 1
21   attribute      attribute the Attribute to declare
23   sort           n        of an order 3: a constant of an older format
24   source_row     row      the source's row, where the seat sees the card
25   candidate_row  row      the row of the card to choose, where the seat sees it
26   candidate      card     the card to choose, where it has no row: one of the own deck, or one a list names
""")
EVENTS = columns("""
0    turn           n        the turn it was in
1    place          n        its place among the turn's events, from 0; -1: the turn is over, and nothing else is said
2    told           yes      1
3    record         0-4      0 the seat's own answer, 2 a public event, 4 a turn begins, 3 any other
4    kind           0-11     0 own answer, 2 public event, 3 move, 4 draw, 5 change of position, 6 activation (a link of the
     chain), 7 target, 8 attack, 9 Life Points, 11 turn
5    what           n        of an own answer YGOPro's message; of a public event its number (WHAT)
6    side           side     whose it is: who drew or activated, whose Life Points, whose turn; nobody's where cards move or aim
7    phase          0-10     the phase it was in, one more than elsewhere; 0 before the first
8    card           card     the card
10   from_side      side     where it was
11   from_zone      zone     .
12   from_column    0-7      its place there from 0, in the monster and the Spell & Trap Zones
13   to_side        side     where it is now, or what is aimed at
14   to_zone        zone     .
15   to_column      0-7      .
16   from_lies      lies     how it lay
17   to_lies        lies     how it lies now
19   value          n        of an activation the state of the link (0 waits, 1 resolves, 2 has resolved, 3 was negated); of Life
     Points 0 damage, 1 gained, 2 paid, 3 set; of a declared Type its number, of a declared Attribute its number; of an
     option the number of its text plus two
20   amount         n2       of Life Points how many
22   count          n        of a draw how many cards
23   link           n        the link of the chain within which it happened, 0 outside
24   old            n        15: a constant of an older format
25   act            act      what the own answer did
""")
RECORDS = {0: 0, 2: 2, 3: 3, 4: 3, 5: 3, 6: 3, 7: 3, 8: 3, 9: 3, 11: 4}  # of each kind of event its record
WHAT = {1: "shown", 5: "race declared", 6: "attribute declared", 7: "card declared", 10: "option chosen", 11: "deck shuffled",
        12: "hand shuffled", 14: "set cards shuffled", 17: "equipped", 29: "card drawn", 32: "summon begins", 33: "special summon begins", 35: "card set"}
CONTEXT = columns("""
0    stage          0-3      0 no chain, 1 a link is being activated, 2 a link resolves, 3 a chain stands and no link of it acts
1    link           n        which link, from 1
2    purpose_kind   0-3      what a choice of cards is for: 1 a system text, 2 a card, 3 a text of a card; 0 not told
3    purpose        n2       the system text, YGOPro's number of it (HINTMSG_...)
5    purpose_card   card     the card
7    purpose_text   n        the number of its text, from 0
8    targets        0-16     how many targets the open links have, at most 16
9    more           n        how many more
10   target         32*n     of each target the number of its link and its row
42   told           yes      1
""")

WIDTHS = {"global": 141, "cards": 61, "menu": 36, "events": 29, "context": 48, "aux": 712, "menu_aux": 16, "card_aux": 29,
          "public_ids": 6, "own_ids": 2, "activations": 12}
BLOCKS = {}
for _name, _size in (("supplied", 4), ("selection", 152), ("ledger", 32), ("hand_limit", 8), ("chain", 49),
                     ("unpositioned", 128), ("effects", 128), ("effect_counts", 2), ("coverage", 1), ("activations", 5),
                     ("own", 8), ("sort", 53), ("sum", 44), ("placement", 8), ("receipt", 20), ("extra", 8),
                     ("zones", 8), ("hosts", 48), ("blocked", 4), ("purpose", 2)):
    _start = max((s.stop for s in BLOCKS.values()), default=0)
    BLOCKS[_name] = slice(_start, _start + _size)
# The rows a block has: the block, its first byte there, how many rows and how wide.
ROWS = dict(members=("selection", 8, 16, 9), limits=("hand_limit", 0, 2, 4), links=("chain", 1, 8, 6),
            unpositioned=("unpositioned", 0, 32, 4), effects=("effects", 0, 16, 8), own=("own", 0, 2, 4),
            sorted=("sort", 5, 16, 3), must=("sum", 8, 4, 9), extra=("extra", 0, 2, 4), hosts=("hosts", 0, 8, 6),
            blocked=("blocked", 0, 2, 2))

SELECTION = columns("""
0    there          yes      the question is a choice of cards
3    state          bits     1 a row ends it, 2 a row cancels it, 4: 1 for a choice of cards
4    offered        n        how many cards can be picked now
5    picked         n        how many have been
6    written        0-16     how many of those are told here
""")
MEMBER = columns("""
0    card           card     a card picked
2    zone           zone     where it was
3    side           player   on whose side
4    known          bits     1 the card, 2 its place
""")
HAND_LIMIT = columns("""
0    there          yes      the limit is known: it is six, for no card seen in the duel changes it
1    limit          n        6
2    hand           n        how many cards are in the hand
3    over           n        how many of them would have to be discarded
""")
CHAIN = columns("""
0    links          n        how many links the chain has
""")
CHAIN_LINK = columns("""
0    text           text     the effect
3    still          yes      its card is where it was activated
4    row            row      its card's row
5    known          bits     1 the effect, 2 where the card is, 4 the card has a row
""")
UNPOSITIONED = columns("""
0    card           card     a card the other player has in a hand or a pile the seat cannot look into
2    zone           zone     which
3    copies         n        how many at least
""")
ACTIVATED = columns("""
0    keys           n2       how many effects have been activated in the duel (rows of activations, were there no limit)
2    now            n2       how many of them this turn
4    rows           0-64     how many rows are written, at most 64: this turn's first, then the latest
""")
OWN = columns("""
0    known          n        how many cards of the pile are known
1    unknown        n        how many are not
2    state          bits     1 none is unknown, 2: 1
3    written        n        how many are written in own_ids
""")
SORT = columns("""
0    count          n        how many cards are to be put in order
1    done           n        how many have been
2    written        0-16     how many of those are told here
3    state          bits     1: 1, 2 the next one is the first, 4 they are the other player's, 8 they are all in one zone
4    zone           zone     that zone
""")
SORTED = columns("""
0    card           card     a card put in order
2    number         n        its number in the question, from 1
""")
PLACEMENT = columns("""
0    card           card     the card whose zone or position is asked for
5    known          bits     1 that card, 8 the monster below
6    summon         card     the monster whose summon the question is part of
""")
RECEIPT_ROW = columns("""
0    message        message  the question answered
1    picked         card     the card chosen
3    source         card     the card the row was about
5    rank           n        the place it was given in an order, from 1
6    square         square   the zone chosen
7    position       position the position chosen
8    number         n4       the number declared
12   option         system   the option chosen
13   text           text     the effect or option chosen
16   told           2*bits   what of these is told (RECEIPT), a number of two bytes
18   race           race     the Type declared
19   attribute      attribute the Attribute declared
""")
EXTRA = columns("""
0    cards          n        how many cards the Extra Deck has
1    up             n        how many lie face-up
2    down           n        how many face-down
3    under          n        how many materials lie there, of a monster being placed
""")
ZONES = columns("""
1    named          n        how many zones have been named in this choice
2    squares        n4       which: a bit for each square, from 1
6    there          yes      the question asks for zones to be named
""")
HOST = columns("""
0    state          0-4      the link's state plus one; 0: no such link
1    side           player   who activated it
2    card           card     the card
4    zone           zone     where it was activated
5    column         0-7      its place there from 0, in the monster and the Spell & Trap Zones
""")
BLOCKED = columns("""
0    monster        bits     the monster zones no card can be put in, a bit for each
1    spell          bits     the Spell & Trap Zones
""")
MENU_AUX = columns("""
0    candidate      card     the card to choose
2    option         system   the option, where it is a system text
3    text           text     the effect the row activates, or the option, where it is a text of a card
6    told           bits     what of these is told (MENU_BITS)
7    discard        n        how many cards the seat would discard, were the turn to end so
12   number         n4       the number to declare
""")
CARD_AUX = columns("""
0    counters       n        how many counters it has
1    negated        yes      its effects are negated
10   current        yes      the two lines below are told
17   attribute      bits     the Attribute it has now, YGOPro's bits
18   race           low4     the Type it has now, YGOPro's bits
22   host           row      the monster it is equipped to
23   equips         n        how many cards are equipped to it
28   told           bits     1 the numbers above, 2 the Attribute and the Type
""")
PUBLIC_IDS = columns("""
0    row            row      a card that lies face-up in an Extra Deck, or an Xyz material
1    card           card     the card
3    state          1-2      1 face-up in an Extra Deck, 2 a material
4    host           row      the monster it is under
5    known          bits     1 the card, 2 the monster
""")
OWN_IDS = columns("""
0    card           card     a card of the own main deck, by its number and not by its place; then of the own face-down banished ones
""")
ACTIVATIONS = columns("""
0    there          yes      1
1    card           card     the card
3    text           0-15     which of its texts the effect has, from 0; 15 for a text of another card or none
4    now            n        how often the seat activated it this turn
5    other_now      n        how often the other player did
6    resolved       n        how often it resolved this turn, of the seat's
7    other_resolved n        of the other player's
8    negated        n        how often it was negated this turn
9    times          n        how often the seat activated it in the duel
10   other_times    n        how often the other player did
11   since          n        how many turns ago the last time was
""")
MENU_BITS = dict(candidate=1, option=2, text=4, discard=8, value=16, number=32, attack=64, direct=128)
RECEIPT = dict(picked=1, sourced=2, ranked=4, zoned=8, positioned=16, numbered=32, cancelled=64, option=128, text=256,
               race=512, attribute=1024, attack=2048, direct=4096)
# The tables of a frame's arrays: of a block or an array with rows in it, those rows as well.
ARRAYS = dict(**{"global": GLOBAL}, cards=CARDS, menu=MENU, events=EVENTS, context=CONTEXT, menu_aux=MENU_AUX, card_aux=CARD_AUX,
              public_ids=PUBLIC_IDS, own_ids=OWN_IDS, activations=ACTIVATIONS)
IN_AUX = dict(selection=SELECTION, hand_limit=(), chain=CHAIN, unpositioned=(), activations=ACTIVATED, own=(), sort=SORT,
              placement=PLACEMENT, receipt=RECEIPT_ROW, extra=(), zones=ZONES, hosts=(), blocked=())
IN_ROWS = dict(members=MEMBER, limits=HAND_LIMIT, links=CHAIN_LINK, unpositioned=UNPOSITIONED, own=OWN, sorted=SORTED, extra=EXTRA,
               hosts=HOST, blocked=BLOCKED)


def fits(kind):
    """Of a value of this kind what each of its bytes can be."""
    low, _, high = kind.partition("-")
    if high:
        return [range(int(low), int(high) + 1)]
    return [range(256)] * 2 + [range(18)] if kind == "text" else [RANGES.get(kind, range(256))] * SIZE.get(kind, 1)


def values():
    """Of every array which value (first axis) each of its bytes (last axis) can have: 0 alone, where it has no line above."""
    out = {name: np.zeros((256, width), bool) for name, width in WIDTHS.items()}
    for x in out.values():
        x[0] = True

    def tell(where, table):
        for column in table:
            where[0, ..., column.at : column.end] = False
            for k, can in enumerate(fits(column.kind) * column.count):
                where[[*can], ..., column.at + k] = True

    for name, table in ARRAYS.items():
        tell(out[name], table)
    tell(out["global"][:, 57:121].reshape(256, 8, 8), GLOBAL_LINK)
    for name, table in IN_AUX.items():
        tell(out["aux"][:, BLOCKS[name]], table)
    for name, table in IN_ROWS.items():
        tell(rows(out["aux"], name), table)
    out["aux"][:, BLOCKS["supplied"]] = True
    return out


def rows(aux, name):
    """A block's rows of an aux array, of a frame or of many: an array or a tensor of the same kind."""
    block, first, count, width = ROWS[name]
    start = BLOCKS[block].start + first
    return aux[..., start : start + count * width].reshape(*aux.shape[:-1], count, width)
