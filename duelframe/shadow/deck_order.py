"""Prove where our visible ordered prefix went, using the accepted shadow path."""

from ..cards import matches_listing
from ..md_prompts import ORDER, order_menu, order_size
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


def public_submission(s, calls):
    """The viewer knows the exposed group, never the ordering chosen for it."""
    from ..deck_display import remainder
    owner = s.him
    at = s.cursor
    if (not s.waiting or s.waiting != s.e.waiting or s.waiting[:2] != ("RunList", owner)
            or s.waiting[3:] != (0, owner) or not order_menu(s.waiting[2], s.public.said)
            or not (group := remainder(s.want, at, owner))):
        return None
    link, shown, moved = group
    n = len(shown) - len(moved)
    if (link != s.public.resolving or not order_size(s.waiting[2], n, remainder=True)
            or not calls or len(calls) != n+1 or calls[-1] != ("DuelListSetIndex", n)
            or any(len(c) != 3 or c[0] != "DuelListSetCardExData" or type(c[1]) is not int
                   or c[2] != rank for rank, c in enumerate(calls[:-1], 1))
            or sorted(c[1] for c in calls[:-1]) != list(range(n))):
        return None
    menu = s.e.list()
    if (menu["multi"],menu["min"],menu["max"],len(menu["items"])) != (1,n,n,n):
        return None
    revealed = [s.uids[k] for k in shown]
    departed = {s.uids[k] for k in moved}
    if (not all(revealed) or len(set(revealed)) != len(shown)
            or not departed <= set(revealed) or len(departed) != len(moved)
            or any(not matches_listing(s.card(s.uids[k]), s.want[k][4]) for k in (*shown, *moved))):
        return None
    remaining = [u for u in revealed if u not in departed]
    deck = tuple(s.pile(owner, DECK))
    if (not n < len(deck) <= 255 or len(set(deck)) != len(deck)
            or any(type(uid) is not int or uid <= 0 or uid & 1 != owner for uid in deck)
            or not departed.isdisjoint(deck) or deck[:n] != tuple(remaining)
            or any(len(item) != 6 or item[1:3] != [uid, DECK] or uid & 1 != owner
                   or not matches_listing(s.card(uid), item[0]) for item,uid in zip(menu["items"],remaining))):
        return None
    return at, owner, link, n, deck


def observe_public(s, prefix):
    """The untouched suffix advances as one. The private order is immaterial."""
    at, owner, link, n, before = prefix
    # Wait through the entire callback group. A longer run also
    # contains the expected prefix and would otherwise look complete.
    if (s.cursor != at or len(s.trail) <= n
            or s.trail[:n] != [("DeckReset", owner, DECK, 0)] * n
            or any(v[0] not in ("CardUpdate", "WaitFrame", "CpuThinking") for v in s.trail[n:-1])
            or list(s.trail[-1][:3]) != s.want[at][:3] or s.trail[-1][3] & 0xffff != link):
        return
    after = tuple(s.pile(owner, DECK))
    if after[:-n] == before[n:] and len(before) == len(after) and set(after[-n:]) == set(before[:n]):
        s.seat.public_bottoms[at] = (at, owner, link, n, len(before))


def report_public(s, facts, out):
    """A real client reset and the accepted engine path must agree."""
    evidence = getattr(getattr(s,"seat",None), "public_bottoms", {})
    markers = facts.get("deck_resets", ())
    if not isinstance(markers, (list, tuple)):
        return
    accepted = []
    previous = -1
    for observed in markers:
        if (not isinstance(observed, (list, tuple)) or len(observed) != 4
                or any(type(i) is not int for i in observed) or observed[0] <= previous):
            return
        at = previous = observed[0]
        proof = evidence.get(at)
        if (proof and proof[:4] == tuple(observed) and proof[1] == s.him
                and facts["log_at"] <= at < facts["log_at"]+len(facts["log"]) and at < s.cursor):
            accepted.append(list(proof))
    if accepted:
        out["public_bottoms"] = accepted
