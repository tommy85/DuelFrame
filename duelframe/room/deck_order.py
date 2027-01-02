"""Track a previously revealed deck prefix through an acknowledged sort."""

from typing import NamedTuple

from ..md.view import DECK
from ..md_prompts import ORDER, order_size
from . import wire


class DeckOrder(NamedTuple):
    owner: int
    link: int
    actor: tuple
    end: int
    kind: int
    size: int
    cards: tuple
    codes: tuple
    order: tuple = ()
    used: int = 0
    cancelled: bool = False

    @classmethod
    def read(cls, question, rows):
        """A sort has absolute addresses only for a proven, visible prefix."""
        t, facts = question.tell, question.facts
        data = question.now.data
        kind, n = data.get("subtype"), len(rows)
        if (n < 2 or not order_size(kind, n, remainder=True)
                or facts.get("said") != dict(text=ORDER, mix=[])
                or len(question.actions) != n or rows != list(range(n))
                or question.leave is not None or question.finish is not None
                or not t.resolving or not t.running_link or t.running_link[0] != t.me
                or type(facts.get("log_at")) is not int):
            return None
        pile = t.field.pile(t.me, DECK)
        if not n <= len(pile) <= 255:
            return None
        items = tuple(reversed(pile[-n:]))
        group = cls(t.me, t.resolving, t.running_link, facts["log_at"] + len(facts["log"]),
                    kind, len(pile), items, tuple(x.code for x in items))
        if group.current(t, data, facts) and group.menu(t, question.actions):
            return group

    def current(self, t, data, facts):
        n = len(self.cards)
        pile = t.field.pile(self.owner, DECK)
        return (t.me == self.owner == data.get("me") and data.get("prompt") == "RunList"
                and data.get("subtype") == self.kind and not facts.get("activating")
                and facts.get("ask") == ["RunList", self.owner, self.kind, 0]
                and facts.get("said") == dict(text=ORDER, mix=[])
                and type(facts.get("log_at")) is int and facts["log_at"] + len(facts["log"]) == self.end
                and (not self.used or not facts["log"])
                and facts.get("resolving") == t.resolving == t.applied_link == self.link
                and self.actor == t.running_link and self.link not in t.disabled | t.negated
                and len(pile) == self.size == data["counts"][self.owner][DECK]
                and tuple(reversed(pile[-n:])) == self.cards and len(set(self.cards)) == n
                and all(code and x.code == code and x.position in (8, wire.CLOSED)
                        for x, code in zip(self.cards, self.codes, strict=True))
                and data.get("selection") == dict(min=n, max=n, count=n, multi=True,
                                                  picked=list(self.order[:self.used])))

    def menu(self, t, actions):
        remaining = [i for i in range(len(self.cards)) if i not in self.order[:self.used]]
        return (len(actions) == len(remaining)
                and all(a.get("api") == "pick" and a.get("args") == [i]
                        and a.get("own_deck_candidate") is True and a.get("candidate_slot") is None
                        and a.get("candidate_pile") in (None, [self.owner, DECK])
                        and t.code(a.get("card_id")) == self.codes[i]
                        for a, i in zip(actions, remaining)))

    def accepted(self, seat, answer, event):
        """Check every prefix, including the final multi-submit. No input is repeated."""
        t, data = seat.teller, seat.now.data
        if (not self.current(t, data, seat.facts) or not answer or answer[0] != seat.said["seq"]
                or any(type(event.get(k)) is not int for k in ("request", "choice"))
                or (event["request"], event["choice"]) != answer):
            return None
        actions = seat.said["frame"]["choices"]
        k = answer[1]
        if self.used < len(self.order):
            if (event["name"] == "Picked" and self.menu(t, actions) and 0 <= k < len(actions)
                    and actions[k]["args"] == [self.order[self.used]]):
                return self._replace(used=self.used + 1)
            return None
        if (event["name"] != "Submitted" or k != 0 or len(actions) != 1
                or actions[0].get("api") != "multi" or actions[0].get("args") != list(self.order)
                or sorted(self.order) != list(range(len(self.cards)))):
            return None
        # A private permutation invalidates the pre-sort addresses. The
        # order prompt alone does not distinguish top from bottom. Keep
        # the original reveal in history and leave other slots alone.
        # Older clients and advances without a LIST receipt can retire
        # stale addresses, but cannot publish a particular permutation.
        observed = event.get("receipt") == "matched"
        seat.confirmed_order = self if observed else None
        for i, index in enumerate(self.order):
            card = self.cards[index]
            card.code = 0
            if observed and not self.cancelled:
                at = t.player(self.owner), wire.DECK, self.size - 1 - i, card.position
                seat.waiting.append(wire.say(wire.MOVE, "I4B4BI", 0, *at, *at, 0))
        return None


    def bottom(self, seat, event):
        """Require both the original submission and the follower's exact placement."""
        t = seat.teller
        n = len(self.cards)
        pile = t.field.pile(self.owner, DECK)
        keys = ("log_at", "player", "link", "count", "size")
        if (any(type(event.get(k)) is not int for k in keys)
                or tuple(event[k] for k in keys) != (self.end, self.owner, self.link, n, self.size)
                or self.owner != t.me or not n < len(pile) == self.size or seat.standing.heard != self.end
                or t.running_link != self.actor or t.resolving != self.link or t.applied_link != self.link
                or self.link in t.disabled | t.negated
                or tuple(reversed(pile[-n:])) != self.cards or any(card.code for card in self.cards)):
            raise ValueError("deck return disagrees with the confirmed order")
        player = t.player(self.owner)
        # The core repeatedly moves the sorted top card to sequence zero.
        # This seat already saw all these cards and supplied their order.
        placed = []
        for i in self.order:
            card = self.cards[i]
            card.code = self.codes[i]
            placed.append(card)
            seat.waiting.append(wire.say(wire.MOVE, "I4B4BI", card.code,
                                         player, wire.DECK, self.size-1, card.position,
                                         player, wire.DECK, 0, card.position, 0))
        pile[:] = placed[::-1] + pile[:-n]


def annotate(rows, start, markers):
    """Attach each public return to the end of its own visible link."""
    from ..deck_display import remainder
    from .seat import PublicMove

    out = list(rows)
    for at, (owner, link, n, size) in markers.items():
        i = at - start
        group = remainder(rows, i, owner)
        if not group or group[0] != link or len(group[1]) - len(group[2]) != n:
            raise ValueError("a deck return needs a complete public display")
        _, shown, moved = group
        if any(getattr(rows[k], "blind_display", None) or getattr(rows[k], "selected_display", None)
               for k in shown):
            raise ValueError("unordered display is not a deck prefix")
        item = PublicMove(rows[i])
        item.public_return = (owner, link, n, size,
                              tuple(rows[k][4] for k in shown), tuple(rows[k][4] for k in moved))
        out[i] = item
    return out


def public_return(t, k, actor):
    """Only anonymous MOVE packets cross to the non-ordering seat."""
    from collections import Counter
    from .field import Card

    owner, link, n, size, shown, moved = t.rows[k].public_return
    pile = t.field.pile(owner, DECK)
    prefix = pile[-n:]
    codes = Counter(t.code(mid) for mid in shown)
    codes.subtract(t.code(mid) for mid in moved)
    mixed = len({x.position for x in prefix}) > 1
    if (owner != 1-t.me or actor != t.running_link or actor != t.chain_cards.get(link, ())[:3]
            or link != t.applied_link or link != t.resolving or link in t.disabled | t.negated
            or not 2 <= n < len(pile) == size or not all(t.code(mid) for mid in (*shown,*moved))
            or Counter(x.code for x in prefix) != codes or len(set(prefix)) != n
            or any(x.position not in (8,wire.CLOSED) for x in prefix)
            or mixed and t.conversion_version<15):
        raise ValueError("inconsistent public deck return")
    # Returned cards may carry CLOSED while original deck cards carry 8.
    # Every card is face down. Never encode their private relative order.
    player, pos = t.player(owner), 8 if mixed else prefix[0].position
    for index in range(size-1, size-n-1, -1):
        address = player, wire.DECK, index, pos
        t.say(wire.MOVE, "I4B4BI", 0, *address, *address, 0)
    for _ in range(n):
        t.say(wire.MOVE, "I4B4BI", 0, player, wire.DECK, size-1, pos, player, wire.DECK, 0, pos, 0)
    pile[:] = [Card(0,pos) for _ in range(n)] + pile[:-n]
