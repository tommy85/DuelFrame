"""Prove where our visible ordered prefix went, using the accepted shadow path."""

from ..cards import matches_listing
from ..md_prompts import ORDER, order_menu
from .engine import DECK


def just_ordered(s, index):
    """A full local order, never the other seat's hidden permutation."""
    if not 0 <= index < len(s.asked):
        return False
    request = s.asked[index]
    ask = request["ask"]
    if (ask[:2] != ["RunList", s.me] or not request.get("said")
            or not order_menu(ask[2], request["said"][0]["facts"].get("said"))
            or not s.ordered_deck(request, s.me, remainder=True)):
        return False
    first, last = request["said"][0], request["said"][-1]
    row = last.get("row")
    n = len(first["frame"]["choices"])
    if (n < 2 or type(row) is not int or not 0 <= row < len(last["frame"]["choices"])
            or len(request["said"]) != n + 1 or not first["facts"].get("resolving")):
        return False
    action = last["frame"]["choices"][row]
    order = action.get("args", ())
    if (action.get("api") != "multi" or len(order) != n
            or any(type(i) is not int for i in order) or sorted(order) != list(range(n))):
        return False
    for i, packet in enumerate(request["said"]):
        f, frame = packet["facts"], packet["frame"]
        choice = packet.get("row")
        if (f.get("ask") != ask or f.get("said") != dict(text=ORDER, mix=[])
                or f.get("resolving") != first["facts"]["resolving"]
                or f["log_at"] + len(f["log"]) != request["end"] or i and f["log"]
                or type(choice) is not int or not 0 <= choice < len(frame["choices"])
                or frame.get("selection") != dict(min=n, max=n, count=n, multi=True, picked=order[:i])):
            return False
        if i < n and frame["choices"][choice] != first["frame"]["choices"][order[i]]:
            return False
    return True


def submission(s, calls):
    """Capture the corresponding local handles before the actual multi-submit."""
    index = s.next - 1
    if (not calls or s.waiting != s.e.waiting or not just_ordered(s, index)
            or s.public.said != dict(text=ORDER, mix=[])):
        return None
    request = s.asked[index]
    first, last = request["said"][0], request["said"][-1]
    order = last["frame"]["choices"][last["row"]]["args"]
    n = len(order)
    link = s.public.resolving
    if (request["end"] != s.cursor or tuple(request["ask"]) != s.waiting[:4]
            or not link or link != first["facts"]["resolving"]
            or calls != [("DuelListSetCardExData", k, i) for i, k in enumerate(order, 1)] + [("DuelListSetIndex", n)]):
        return None
    menu = s.e.list()
    deck = tuple(s.pile(s.me, DECK))
    if ((menu["multi"], menu["min"], menu["max"]) != (1, n, n) or len(menu["items"]) != n
            or not n < len(deck) <= 255 or len(set(deck)) != len(deck)
            or first["frame"]["board"]["counts"][s.me][DECK] != len(deck)):
        return None
    for i, item in enumerate(menu["items"]):
        mid = first["frame"]["choices"][i]["card_id"]
        if (len(item) != 6 or not deck[i] or deck[i] & 1 != s.me or item[1:3] != [deck[i], DECK]
                or item[0] != mid or not matches_listing(s.card(deck[i]), mid)):
            return None
    return index, s.cursor, link, deck, tuple(deck[i] for i in order)


def observe(s, prefix):
    """Check only the placement of the group. No engine handle leaves this process."""
    index, at, link, before, ordered = prefix
    n = len(ordered)
    if (s.cursor != at or s.trail != [("DeckReset", s.me, DECK, 0)] * n
            or tuple(s.pile(s.me, DECK)) != before[n:] + ordered):
        return
    s.seat.bottom_order = index, at, s.me, link, n, len(before)


def report(s, index, out):
    marker = getattr(getattr(s, "seat", None), "bottom_order", None)
    if marker and marker[0] == index and s.next > index and just_ordered(s, index):
        out["deck_bottom"] = list(marker[1:])
