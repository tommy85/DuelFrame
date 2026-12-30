"""Master Duel interface constants shared by the reader and the standalone shadow.

These are list types and system messages. A type on its own says nothing
about which pile is shown, whether the list is read-only, or who can pick.
"""

ORDER = 245  # Select cards to return to the Deck in the chosen order.
CHOOSE_ONE = 246
SHOW_CARDS = 59
CHOOSE_DECK_END = 294
DECK_TOP, DECK_BOTTOM = 438, 439
COUNTED_LIST_BASE = 6
FIRST_OPTIONAL_LIST = 39
REMAINDER_LISTS = (10, 11)  # Can sort the remainder after a selection.


def order_menu(kind, said):
    """Recognise a potential order list. Validate its rows separately."""
    return (type(kind) is int and COUNTED_LIST_BASE < kind < FIRST_OPTIONAL_LIST
            and (said or {}).get("text") == ORDER)


def order_size(kind, count, *, remainder=False):
    """Only a residual list may be shorter than the advertised group."""
    if type(kind) is not int or type(count) is not int or not COUNTED_LIST_BASE < kind < FIRST_OPTIONAL_LIST:
        return False
    capacity = kind - COUNTED_LIST_BASE
    return count == capacity or (remainder and kind in REMAINDER_LISTS and 1 < count < capacity)
