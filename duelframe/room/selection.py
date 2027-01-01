"""Native YGOPro selection order with a reversible mapping to MD rows."""

from typing import NamedTuple

from ..md.view import BANISHED, DECK, HAND, place

from . import wire


class TopMenu(NamedTuple):
    """A public, ordered deck-top display immediately followed by its list."""
    owner: int
    link: int
    actor: tuple
    size: int
    items: tuple
    codes: tuple

    def current(self, tell, *, opening=False):
        pile = tell.field.pile(self.owner,DECK)
        return (self.link and self.actor and self.actor[0] == 1-self.owner and self.actor[2]
                and self.link == tell.resolving == tell.applied_link
                and self.actor == tell.running_link == tell.chain_cards.get(self.link,())[:3]
                and self.link not in tell.disabled | tell.negated
                and self.size == len(pile) and len(set(self.items)) == len(self.items)
                and self.items == tuple(reversed(pile[-len(self.items):]))
                # A starting card lies in face-down defense. A card sent
                # back by the core lies face-down with both bits set.
                and all((x.code == c or opening and not x.code) and x.position in (8,wire.CLOSED)
                        for x,c in zip(self.items,self.codes,strict=True)))

    def packet(self,t):
        player = t.player(self.owner)
        body = [v for i,c in enumerate(self.codes) for v in (c,player,wire.DECK,self.size-1-i)]
        return wire.say(wire.CONFIRM_DECKTOP,"2B"+"I3B"*len(self.codes),player,len(self.codes),*body)

    @classmethod
    def read(cls, question, rows, bounds):
        t = question.tell
        n = len(rows)
        if (not n or not bounds or bounds.get("multi") is not False
                or any(type(bounds.get(k)) is not int or bounds[k] != v
                       for k,v in (("count",n),("min",1),("max",1))) or bounds.get("picked") != []
                or question.finish is not None or question.leave is not None
                or question.facts.get("ask") != ["RunList",t.me,6,0]
                or not question.facts.get("resolving") or question.facts["resolving"] != t.resolving
                or any(question.now.semantic[k][4] is not None for k in rows)):
            return None
        retry = t.repeated_top
        if not retry and len(t.rows) < n:
            return None
        p = 1-t.me
        pile = t.field.pile(p,DECK)
        if not n <= len(pile) <= 255 or t.board["counts"][p][DECK] != len(pile):
            return None
        codes = []
        for i,k in enumerate(rows):
            action = question.actions[k]
            _,_,code,_,dest,api,args = question.now.semantic[k]
            if (api != "list" or args != (i,) or k != i or dest is not None or not code
                    or action.get("api") != api or action.get("args") != [i]
                    or action.get("own_deck_candidate") or action.get("candidate_slot") is not None
                    or any(action.get(label) not in (None,[p,DECK]) for label in ("candidate_pile","origin"))):
                return None
            if not retry:
                lock = t.rows[-n+i]
                if lock[:4] != ["CardLockon",p,i << 8 | DECK,2] or t.code(lock[4]) != question.base(code):
                    return None
            codes.append(question.base(code))
        menu = cls(p,t.resolving,t.running_link,len(pile),tuple(reversed(pile[-n:])),tuple(codes))
        if not menu.current(t):
            return None
        # An unordered confirmation, even of the same names, never
        # proves this menu or any position in a shuffled deck.
        latest = next((m for m in reversed(t.out) if m[0] not in (wire.UPDATE_DATA,wire.UPDATE_CARD)),None)
        if retry:
            return menu if menu == retry and latest is None else None
        return menu if latest == menu.packet(t) else None

    @classmethod
    def departure(cls,t,k,rows):
        """The selected top card is marked once more before leaving.
        The deck owner receives the whole display and this mark together.
        Both seats see its original ordinal, even among duplicate names."""
        end = k+len(rows)
        # A conflicting repeat is never another display. In particular
        # field.find() must not reassign a known card to a different depth.
        repeated = (t.top_menu is not None and t.top_menu.owner == rows[0][1] or
                    len(rows) > 1 and rows[0][1] == t.me and rows[-1][2] != (len(rows)-1)<<8 | DECK
                    and all(r[2] & 255 == DECK for r in rows)
                    and end < len(t.rows) and t.rows[end][0] == "CardMove"
                    and place(t.rows[end][2])[:2] == (t.me,DECK)
                    and place(t.rows[end][3])[:2] == (t.me,BANISHED) and not t.rows[end][3] >> 14)
        if not repeated:
            return None
        selected = cls.selection(t,k,rows,end)
        if selected is None:
            raise ValueError("conflicting deck-top selection")
        return selected

    @classmethod
    def selection(cls,t,k,rows,end):
        if (not t.resolving or end+2 > len(t.rows) or not t.running_link
                or any(r[0] != "CardLockon" or r[3] != 2 or any(type(v) is not int for v in r[1:])
                       for r in rows)
                or t.rows[end][0] != "CardMove" or t.rows[end+1][0] != "ChainEnd"):
            return None
        owner = rows[-1][1]
        if owner not in (0,1) or owner == t.running_link[0]:
            return None
        _,reason,src,dst,mid = t.rows[end]
        _,actor,zone,number,source = t.rows[end+1]
        p,z,i = place(dst)
        if (reason or src != 1 << 14 | DECK << 1 | owner or (p,z) != (owner,BANISHED)
                or dst >> 14 or i != len(t.field.pile(owner,BANISHED)) or number != t.resolving
                or actor != (1-owner)*257 or (actor & 1,zone,t.code(source)) != t.running_link):
            return None
        if owner == t.me:
            n = len(rows)-1
            pile = t.field.pile(owner,DECK)
            if (not 0 < n <= len(pile) <= 255 or not mid
                    or any(r[:4] != ["CardLockon",owner,j << 8 | DECK,2] for j,r in enumerate(rows[:-1]))):
                return None
            codes = tuple(t.code(r[4]) for r in rows[:-1])
            menu = cls(owner,number,t.running_link,len(pile),tuple(reversed(pile[-n:])),codes)
            if not all(codes) or not menu.current(t,opening=True):
                return None
        else:
            menu = t.top_menu
            if (not menu or len(rows) != 1 or mid or any(x[0] != "Idle" for x in t.rows[:k])
                    or t.top_choice != rows[-1][2] >> 8
                    or menu.owner != owner or not menu.current(t)):
                return None
        mark = rows[-1]
        offset = mark[2] >> 8
        if (mark[2] & 255 != DECK or not 0 <= offset < len(menu.items)
                or t.code(mark[4]) != menu.codes[offset] or mid and t.code(mid) != menu.codes[offset]):
            return None
        if owner == t.me:
            for item,code in zip(menu.items,menu.codes,strict=True):
                item.code = code
            t.out.append(menu.packet(t))
        return menu.items[offset]


def ordered(rows, cards, turn, me, stats):
    """Keep distinct entries, including repeated printings and unknown backs.

    The turn player comes first. Pile addresses are absolute SDK addresses,
    independent of the order in which MD displays or promotes the cards.
    Only cards in the selecting player's deck get synthetic sequences.
    """
    def key(pair):
        _, (code, player, loc, index, position) = pair
        if loc & wire.OVERLAY:
            return player != turn, wire.OVERLAY, index, position
        if loc == wire.DECK and player == me:
            if position & wire.OPEN:
                return player != turn, loc, 1, -index
            # A concealed deck displays a sorted menu. No list position
            # can be used to reconstruct the player's future draws.
            info = stats.get(code)
            kind = (info[0] & 7) if info else 0
            level = (info[3] & 255) if kind == 1 else 0
            return player != turn, loc, 0, -kind, level, -code
        if loc in (wire.DECK, wire.GRAVE, wire.REMOVED, wire.EXTRA):
            index = -index
        return player != turn, loc, index

    items = sorted(zip(rows, cards, strict=True), key=key)
    return [row for row, _ in items], deck_sequences([card for _, card in items], me)


def deck_sequences(cards, me, start=0):
    """The core numbers our own deck across both sections of one
    SelectUnselect prompt, without reordering the selected suffix."""
    result = []
    for card in cards:
        if card[1] == me and card[2] == wire.DECK:
            card = (*card[:3], start, card[4])
            start += 1
        result.append(card)
    return result


class DeckSelector:
    """Track the provable part of ocgcore's selecting_player.

    field.h initializes it to native seat zero. A card selection, unlike
    a change of turn, can transfer it. Unknown scripts or operations
    discard the proof. Only our own deck can have a known sort key.
    """

    def __init__(self, first, rules):
        self.player = first
        self.rules = rules
        self.batch = False

    def observe(self, t, k):
        view, a, b, c, mid = t.rows[k]
        if view in ("BattleAttack", "RunSpSummon", "Begins", "Missed", "CardSwap"):
            self.player = None
            self.batch = False
        elif view == "CardHappen" and str(t.code(mid)) not in self.rules:
            self.player = None
            self.batch = False
        elif view == "ChainSet":
            code = t.code(mid)
            rule = self.rules.get(str(code))
            self.batch = False
            if (c != 1 or a not in (0,257) or t.resolving or not t.pending_link
                    or t.pending_link[:3] != (a & 1, b, code)):
                self.player = None
            elif rule == "batch":
                self.batch = self.player == t.me
                # Only the first removal has a proved ordering. There
                # can be more player selections later in this operation.
                self.player = None
            elif rule == "target":
                # SelectTarget(tp,...) succeeded only if a target was
                # announced. A chained response cannot prove this.
                self.player = a & 1 if k and t.rows[k-1][0] == "CardLockon" and t.rows[k-1][3] == 0 else None
            elif rule != "unchanged":
                self.player = None
        elif view in ("ChainEnd", "Ended"):
            self.batch = False
        elif view == "CardMove":
            from .tell import SPECIAL, RELEASED, NORMAL, NORMAL_TYPE, DISCARDED
            stats = t.cards.stats.get(t.code(mid)) if a == NORMAL << 16 else None
            ordinary = (stats and stats[0] == (1 | NORMAL_TYPE) and 1 <= stats[3] & 255 <= 4
                        and place(b)[1] == HAND and place(c)[1] < 7 and b & 1 == c & 1)
            kind = a >> 16 & 255
            # A hand-limit discard itself prompts for cards. Only the
            # discard of a verified non-selecting operation is exempt.
            passive = (kind == DISCARDED and t.resolving == t.applied_link and t.running_link
                       and self.rules.get(str(t.running_link[2])) == "unchanged")
            if (kind in (SPECIAL, RELEASED, NORMAL) and not ordinary or kind == DISCARDED and not passive):
                self.player = None
                self.batch = False
            elif self.batch and not a and b == (DECK << 1 | t.me) and place(c)[:2] == (t.me, BANISHED):
                self.batch = False
                return self.exits(t, k)
        return False

    @staticmethod
    def exits(t, start):
        """Emit a simultaneous group in native order and retain MD addresses.
        Neither the raw rows nor their per-instance arrival stamps are sorted.
        """
        owner = t.me
        rows = t.rows
        end = start
        pile = t.field.pile(owner, BANISHED)
        items, stamps = [], set()
        while end < len(rows) and rows[end][:3] == ["CardMove", 0, DECK << 1 | owner]:
            r = rows[end]
            code = t.code(r[4])
            stamp = getattr(r, "back_arrival", 0)
            if (not code or code not in t.cards.stats or not stamp or stamp in stamps
                    or t.cards.md.get(r[4]) != code
                    or r[3] != ((len(pile)+len(items)) << 6 | BANISHED << 1 | owner)):
                return False
            stamps.add(stamp)
            items.append((code, owner, wire.DECK, end-start, 8))
            end += 1
        if (len(items) < 2 or len(items) > len(t.field.pile(owner, DECK))
                or any(x.back in stamps for x in pile)):
            return False
        # Validate the entire group, including the other player's
        # anonymous exits if present, and reject any exposed deck top.
        other = 1-owner
        base = len(t.field.pile(other, BANISHED))
        first = start
        while first and rows[first-1][0] == "CardMove" and place(rows[first-1][2])[1] == DECK:
            first -= 1
            base -= 1
            if base < 0 or rows[first] != ["CardMove", 0, DECK<<1 | other, base<<6 | BANISHED<<1 | other, 0]:
                return False
        stop = end
        while stop < len(rows) and rows[stop][0] == "CardMove" and place(rows[stop][2])[1] == DECK:
            if (first != start or stop-end >= len(t.field.pile(other, DECK))
                    or rows[stop] != ["CardMove", 0, DECK<<1 | other, (base+stop-end)<<6 | BANISHED<<1 | other, 0]):
                return False
            stop += 1
        if owner not in t.implicit_deck_shuffle(stop):
            return False
        indices, _ = ordered(range(start, end), items, owner, owner, t.cards.stats)
        if indices == list(range(start, end)):
            return False
        previous = list(t.observed_order(owner, BANISHED))
        if len(previous) != len(pile) or set(previous) != set(pile):
            return False
        inserted = {}
        for k in indices:
            t.CardMove(k, *rows[k][1:])
            inserted[k] = pile[-1]
        t.field.promoted[t.player(owner), wire.REMOVED] = previous + [inserted[i] for i in range(start, end)]
        t.skip = end
        return True
