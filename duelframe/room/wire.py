"""YGOPro's protocol as a duel server speaks it to one player: a duel's messages (ocgcore's common.h, sent on by the server's
single_duel.cpp), what its queries tell of a card, and the packets of a room (network.h)."""

from __future__ import annotations

from struct import pack

# Local recording metadata only. Older journals bind response indices to
# their original conversion rules, never to a newly sorted command list.
CONVERSION_VERSION = 15  # preserve a confirmed material across a forced list and its continuation

DECK, HAND, MZONE, SZONE, GRAVE, REMOVED, EXTRA, OVERLAY = (1 << k for k in range(8))  # where a card is
OPEN, CLOSED = 5, 10  # how one lies that is no monster on the field: face-up, face-down; a monster: 1, 4 face-up, 8 face-down

HINT, START, WIN, UPDATE_DATA, UPDATE_CARD = 2, 4, 5, 6, 7
SELECT_BATTLECMD, SELECT_IDLECMD, SELECT_EFFECTYN, SELECT_YESNO, SELECT_OPTION, SELECT_CARD, SELECT_CHAIN = range(10, 17)
SELECT_PLACE, SELECT_POSITION, SELECT_TRIBUTE, SELECT_DISFIELD, SORT_CARD, SELECT_UNSELECT_CARD = 18, 19, 20, 24, 25, 26
CONFIRM_DECKTOP, CONFIRM_CARDS, SHUFFLE_DECK, SHUFFLE_HAND, SHUFFLE_SET_CARD = 30, 31, 32, 33, 36
SHUFFLE_EXTRA = 39
NEW_TURN, NEW_PHASE, MOVE, POS_CHANGE, SET, SWAP = 40, 41, 50, 53, 54, 55
SUMMONING, SUMMONED, SPSUMMONING, SPSUMMONED, FLIPSUMMONING, FLIPSUMMONED = range(60, 66)
CHAINING, CHAINED, CHAIN_SOLVING, CHAIN_SOLVED, CHAIN_END, CHAIN_NEGATED, CHAIN_DISABLED = range(70, 77)
RANDOM_SELECTED = 81
BECOME_TARGET, DRAW, DAMAGE, RECOVER, EQUIP, LPUPDATE, PAY_LPCOST, ADD_COUNTER, REMOVE_COUNTER = 83, 90, 91, 92, 93, 94, 100, 101, 102
ATTACK, BATTLE, DAMAGE_STEP_START, DAMAGE_STEP_END = 110, 111, 113, 114
MISSED_EFFECT = 120
ANNOUNCE_RACE, ANNOUNCE_ATTRIB, ANNOUNCE_CARD, ANNOUNCE_NUMBER = 140, 141, 142, 143
CARD_HINT, CHINT_CARD = 160, 2
QUESTIONS = frozenset((*range(SELECT_BATTLECMD, SELECT_CHAIN + 1), SELECT_PLACE, SELECT_POSITION, SELECT_TRIBUTE,
                       SELECT_DISFIELD, SORT_CARD, SELECT_UNSELECT_CARD, ANNOUNCE_RACE, ANNOUNCE_ATTRIB,
                       ANNOUNCE_CARD, ANNOUNCE_NUMBER))

# Of a hint: the time a window is of, the purpose of the choice that comes next, an option the other player chose, what it declared.
TIME, PURPOSE, CHOSEN, RACE, ATTRIBUTE, NAME = 1, 3, 4, 6, 7, 8
PHASES = 1, 2, 4, 8, 0x100, 0x200  # by Master Duel's number: draw, standby, main 1, battle, main 2, end

# What a query tells of a card, by the refreshes of the server's: code, place, alias, type, level, rank, attribute, race, attack,
# defense, both as printed, reason and status, and then the scales, the Link rating with its arrows, or both.
SCALES, LINKS = 0x600000, 0x800000
TOLD = 0x81fff
SIZE = {SCALES: 72, LINKS: 72, SCALES | LINKS: 80}  # of a card's part of the message


def say(msg, form="", *values):
    return pack("<B" + form, msg, *values)


def hidden(more):
    """The part of a card the player may not see."""
    return pack("<I", SIZE[more]) + bytes(SIZE[more] - 4)


def query(more, words, scales, link, *, single=False):
    """words: the fields of TOLD, as they come."""
    last = (*(scales if more & SCALES else ()), *(link if more & LINKS else ()))
    # RefreshSingle requests the full 0xf81fff mask. The extra bit
    # carries no additional word in this version of the core.
    return pack(f"<2I8I4i2I{len(last)}I", SIZE[more], TOLD | more | (0x100000 if single else 0), *words, *last)
