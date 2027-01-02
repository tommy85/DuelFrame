"""The question of a frame as YGOPro's server puts it to a player, and what the player's answer says.

    q = Question(teller, converter, now, frame, facts, places)   # of the request the teller has just heard
    q.messages                                           # the hint and the question, as the server sends them
    k, steps = q.read(response)                          # the row of the frame, and what goes with it; None while the choice goes on
                                                         # with another question, whose messages are there then

One answer of YGOPro's can be several of Master Duel's: a card and which of its effects, all the cards of a choice, an order of
cards. The first is a row of this frame. The others answer the questions that follow, as long as they are the ones meant (follow()).
"""

from __future__ import annotations

from collections import Counter
from typing import NamedTuple

from ..cards import declarations, previous_monster_names
from ..md.request import CANCEL, DIRECT, DUE, HAND, LINK, POSITIONS, SPECIAL, XYZ
from ..md.view import ACTIVATE, ATTACK, EXTRA_DECK, LIMITS, NORMAL, NUMBERED, PURPOSE, SPOKEN, UNUSED, words
from ..strings import FIRST, SYSTEM
from ..traits import GROUP_HINT, TYPED
from . import fusion, wire, xyz
from .field import PILES, spot
from .deck_order import DeckOrder
from .xyz_materials import Group as XyzGroup, MATERIAL as XYZ_MATERIAL
from .selection import TopMenu, deck_sequences, ordered as selection_order
from .scripts import scripts

LAY, TURN, SUMMON, SET = 1, 2, 4, 5  # a menu row's action, with SPECIAL and those of view.py: Set a spell, change a position ...
IDLE = SUMMON, SPECIAL, TURN, SET, LAY  # the lists of the Main Phase's question before that of the effects, as they come
BATTLE, MAIN2, END = 1, 2, 3  # a menu row's phase
ATTACKED, DISCARD, PICKED, ZONE = 549, 501, 500, 570  # hints: an attack's target, the hand's limit, tributes, a zone to block
TRIGGER, TOGETHER = 221, 0x7f  # "Activate the effect of ... that is triggered?"; and what a window of triggers has for a number
ASKED = {225: 31, 223: 30}  # Master Duel's yes/no texts of the rules: "Attack directly?", "Go on with the attack?"
USE = 94  # "Use this card's effect now?": for a question whose own text is not known
CODE, OR = 0x40000100, 0x40000005  # of a filter for a card's name: it is this one; either of two
MOST = 85  # names to declare: as many as the message has room for
MARK = {0: 1, 4: 2}  # how a window marks what is no activation, by the kind of what a time offers: it is to be done, or it ends
TIMES = {1: 20, 2: 21, 128: 25, 512: 26}  # the event a phase's window is told with ("It is the End Phase."), by the phase
LIES = {wire.HAND: wire.CLOSED, wire.GRAVE: wire.OPEN, wire.REMOVED: wire.OPEN}  # how a card of a pile is named; in a deck: 8
EXTRA = 0x40 | 0x2000 | XYZ | LINK  # the types of the monsters of an Extra Deck


def whole(response):
    """The number a response is, as the core reads one."""
    return int.from_bytes(response[:4].ljust(4, b"\0"), "little", signed=True)


def among(n, response):
    """The number a response is, of n things."""
    value = whole(response)
    if not 0 <= value < n:
        raise ValueError(f"not one of {n}")
    return value


class Step(NamedTuple):
    """An answer that goes with the one before it."""

    kind: str  # "option": a line of a dialog, by its text; "list": a card by its place in the list; "card": by where it is and its name;
    value: object = None  # "end": no more cards; "then": of the hand's list after the Extra Deck's, the first card's place in it and name, or None


def follow(step, now, going):
    """The row of a frame a step stands for, None where the question is another one. going: it is a choice on the field, or in the hand,
    of which cards were picked before; a list says so itself, and one after another list is a question of its own."""
    kind, value = step
    if kind == "material_effect":
        at, expected, selected = value
        actions = now.data["actions"]
        if ((now.data.get("prompt"), now.data.get("subtype"), now.data.get("me")) != ("RunList", 39, at[0])
                or len(actions) != len(now.semantic) or len(actions) != len(expected)):
            return None
        seen, indices = {}, set()
        for i, (a, semantic) in enumerate(zip(actions, now.semantic)):
            word = a.get("text_id")
            args = a.get("args")
            if (a.get("api") != "list" or not isinstance(args, (tuple, list)) or len(args) != 1
                    or type(args[0]) is not int or not 0 <= args[0] < len(expected) or args[0] in indices
                    or type(word) is not int or word in seen or word not in expected
                    or word & 0xffff != a.get("card_id") or len(semantic) != 7
                    or semantic[0] != wire.SELECT_OPTION or semantic[5] != "list"
                    or tuple(args) != tuple(semantic[6])):
                return None
            source, slot = expected[word]
            if semantic[2] != source or tuple(a.get("candidate_slot") or ()) != slot:
                return None
            seen[word] = i
            indices.add(args[0])
        return seen.get(selected)
    if now.data["prompt"] == "RunList":
        going = bool((now.data["selection"] or {}).get("picked"))
    for k, (a, (_, op, code, _, dest, api, args)) in enumerate(zip(now.data["actions"], now.semantic)):
        if kind == "option":
            fits = (now.data["prompt"], now.data["subtype"]) == ("RunDialog", 6) and a["text_id"] == value
        elif kind == "then":
            fits = now.pendulum == "hand" and not going and (api == "pick" and (args[0], code) == value if value else api == "multi")
        elif not going:
            return None
        elif kind == "end":
            fits = bool(now.menu[k, 5])
        elif kind == "list":
            fits = api in ("pick", "list") and args[0] == value
        else:  # the cards of a hand close up as one of them leaves
            place, name = value
            fits = dest is not None and code == name and (dest == place or dest[:2] == place[:2] and place[1] == 13)
        if fits:
            return k
    return None


def typed_group(data, facts, cards):
    """A resolving SelectSubGroup over our hand and face-up field."""
    if (data.get("prompt"), data.get("subtype")) != ("WaitInput", 8) or data.get("selection"):
        return None
    link = next((x for x in facts.get("chain") or () if x["number"] == facts.get("resolving")), None)
    if not link or link.get("player") != data.get("me"):
        return None
    code = cards.md.get(link["card"])
    size = TYPED.get(code)
    if not size or code not in GROUP_HINT:
        return None
    # A joined type dialog maps the selected card to its type first.
    # Direct targets must have the matching "send to grave" instruction.
    if "joined" not in data and (facts.get("said") or {}).get("text") != 58:
        return None
    choices = data["actions"]
    if not choices or not all(a["api"] == "target" for a in choices):
        return None
    visible = {(c["player"], c["locate"], c["index"]): c["card_id"] for c in data["cards"]
               if c["player"] == data["me"] and (c["locate"] == HAND or 0 <= c["locate"] < HAND and c["face_up"])}
    for a in choices:
        if not a["card_id"] or a["card_id"] != visible.get(tuple(a["args"][:3])):
            raise ValueError("typed selection is not an owned hand or face-up field card")
    return size, GROUP_HINT[code]


class Question:
    def __init__(self, teller, converter, now, frame, facts, places, *, choose_host=False, xyz_source=None,
                 resolution_source=None, material_prefix=None):
        """places: YGOPro's of the cards offered since a choice began, by Master Duel's place and the name; kept by the caller."""
        self.tell, self.convert, self.now, self.frame, self.facts, self.places = teller, converter, now, frame, facts, places
        self.me, self.actions, self.menu, self.aux = teller.player(teller.me), now.data["actions"], now.menu, frame["menu_aux"]
        self.choose_host, self.xyz_source = choose_host, xyz_source
        self.resolution_source = resolution_source
        self.material_prefix = material_prefix
        self.ops = [row[1] for row in now.semantic]
        self.leave = next((k for k, op in enumerate(self.ops) if op == CANCEL), None)
        self.finish = next((k for k, x in enumerate(now.menu) if x[5]), None)
        self.messages, self.asked = [], False  # asked: a choice of several questions has begun
        self.read = {10: self.battle, 11: self.idle, 12: self.effect, 13: self.yes, 14: self.option, 15: self.cards, 16: self.chain,
                     18: self.zone, 19: self.position, 24: self.zone, 25: self.order, 140: self.race, 141: self.attribute, 142: self.name,
                     143: self.number}[frame["msg"]]()

    def say(self, msg, body=b"", hint=0):
        if hint:
            self.messages.append(wire.say(wire.HINT, "2BI", wire.PURPOSE, self.me, hint))
        self.messages.append(bytes([msg]) + body)

    # What it is made of ------------------------------------------------------------------------------------------------
    def base(self, code):
        return self.tell.cards.art.get(code, code)

    def text(self, idx, index):
        """A string of a card as YGOPro numbers it."""
        return self.tell.text((idx, index))

    def at(self, slot, code):
        """YGOPro's place of a card by Master Duel's: player, location, sequence, position."""
        if slot is None:
            return self.me, 0, 0, 0
        player, zone, index = slot
        if zone < 7 and index:
            x = self.tell.field.find(player, zone, index, self.base(code))
            return x and self.tell.field.place(x) or (self.tell.player(player), wire.MZONE | wire.OVERLAY, zone, index - 1)
        location, sequence = spot(zone)
        return self.tell.slots.get(tuple(slot)) or (self.tell.player(player), location, sequence or 0, LIES.get(location, 8))

    def listing(self, rows):
        """The cards of a choice: of each its code and its place."""
        out, under = [], []
        opened = self.displayed_extra(rows)
        positioned = any("material_slot" in self.actions[k] for k in rows)
        for n, k in enumerate(rows):
            a, (_, _, code, _, dest, _, _) = self.actions[k], self.now.semantic[k]
            if "material_slot" in a:
                if dest is not None or k in opened or self.now.data["prompt"] != "RunList":
                    raise ValueError("conflicting material location")
                at = xyz.material_place(self.tell, self.facts, a, self.base(code))
                self.places[(a["args"][0],dest,code)] = at
            elif k in opened:
                at = opened[k]
            else:
                pile = a.get("candidate_pile")
                if (positioned and dest is None and not a.get("own_deck_candidate")
                        and (not pile or pile[1] < 7)):
                    raise ValueError("missing material position")
                at = self.unplaced(a, self.base(code), n, under) if dest is None else self.at(dest, code)
            if at[1] & wire.OVERLAY and any(at == row[1:] for row in out):
                raise ValueError("repeated material position")
            if "material_slot" not in a:
                self.places[dest, code] = at
            out.append((self.base(code), *at))
        return out

    def displayed_extra(self, rows):
        """A full display can include face-up Pendulum cards that
        started in the main deck. Bind their public positions before
        allocating synthetic slots to the face-down part of the list.
        """
        player = 1 - self.tell.me
        faces = {i: self.base(self.tell.code(card)) for p, i, card in self.facts.get("extra", ()) if p == player}
        if not faces or len(rows) != len(self.tell.field.pile(player, EXTRA_DECK)):
            return {}
        known = {}
        for k in rows:
            action = self.actions[k]
            _, _, code, _, dest, api, args = self.now.semantic[k]
            if (dest is not None or api not in ("list", "pick") or not code or action.get("own_deck_candidate")
                    or action.get("candidate_pile", [player, EXTRA_DECK]) != [player, EXTRA_DECK]):
                return {}
            i = args[0]
            if i in faces:
                slot = self.tell.slots.get((player, EXTRA_DECK, i))
                if not slot or not slot[3] & wire.OPEN or self.base(code) != faces[i]:
                    return {}
                known[k] = slot
            elif not self.tell.kind(code) & EXTRA:
                return {}
        return known if len(set(known.values())) == len(faces) == len(known) else {}

    def unplaced(self, a, code, n, under):
        """The place of a card that Master Duel lists without one. under: the materials found for the cards before it."""
        field = self.tell.field
        if a.get("own_deck_candidate"):  # it does not say where in the deck
            return self.me, wire.DECK, n, 8
        player, zone = (a.get("candidate_pile") or a.get("origin") or (1 - self.tell.me, None))[:2]
        if not code and zone is not None and zone < 7:
            raise ValueError("anonymous material has no public position")
        if code and (zone is None or zone < 7):  # a monster's material: of the one that acts first
            acts = tuple(((self.facts.get("activating") or {}).get("at") or ())[:2])
            for at in sorted(((p, z) for p in (0, 1) for z in range(7)), key=lambda at: (at != (player, zone), at != acts, at[0] != self.tell.me, at)):
                host = field.on(*at)
                x = next((x for x in host.under if x.code == code and x not in under), None) if host else None
                if x:
                    under.append(x)
                    return field.place(x)
        location = PILES.get(zone) or (wire.EXTRA if self.tell.kind(code) & EXTRA else wire.DECK)
        if location == wire.EXTRA and player != self.tell.me and code:
            # A previous reveal pins the card to an SDK sequence. MD may
            # put the same card at the end of the next display without a
            # MOVE. Keep its SDK identity and use each copy only once.
            group = self.tell.confirmed_extra(player) if hasattr(self.tell,"confirmed_extra") else ()
            card = next((x for x in group if x.code == code and x not in under), None)
            if card is None:
                card = field.hidden_extra(player, code, under)
            if card:
                under.append(card)
                return field.place(card)
        return self.tell.player(player), location, n, LIES.get(location, 8)

    def hint(self):
        """What cards are chosen for: a system text of YGOPro's or one of a card."""
        kind, high, low, *text = map(int, self.frame["context"][2:8])
        return high << 8 | low if kind == 1 else self.tell.cards.codes[text[0] << 8 | text[1]] * 16 + text[2] if kind == 3 else 0

    def lines(self, k):
        """The effects a card can be activated for, each as YGOPro's text of it and what Master Duel is to be told of it then. It
        shows them once the card is opened: "opens" of the facts has those that are known before."""
        x, code = self.aux[k], self.now.semantic[k][2]
        if x[6] & 4:
            return [(self.text(int(x[3]) << 8 | int(x[4]), int(x[5])), ())]
        if x[6] & 2:
            return [(SYSTEM[x[2] - FIRST], ())]
        if self.convert.window:
            asking = self.facts.get("asking") or {}
            at = asking.get("at")
            system = self.tell.system_description(asking.get("card", 0), asking.get("effect", 0), at)
        else:
            entry = self.actions[k]
            word = (self.facts["texts"][k][0] if entry["api"] == "command" else entry.get("text_id", 0))
            at = self.now.semantic[k][3]
            system = self.tell.system_description(word & 0xffff, (word >> 16) + 1, at)
        if system:
            return [(system, ())]
        offered = (self.facts.get("opens") or {}).get(str(self.now.seen[k]), ())
        words = tuple(t for t in offered if t != UNUSED)
        if len(offered) == 2 and len(words) == 1 and not self.convert.window:
            # The command already means "activate". With just one enabled
            # effect plus "do not activate", the client confirms that
            # effect itself. No option step may carry into a later dialog.
            word, = words
            if (entry["api"] == "command" and at is not None and code
                    and all(type(x) is int for x in offered) and NUMBERED <= word >> 16 <= 0xffff
                    and self.tell.code(word & 0xffff) == self.base(code)):
                return [(self.opened(code, word, at) or 0, ())]
        if len(words) <= 1:
            return [(0, ())]
        if len(words) > 1 and (grant := self.material_lines(code, at, words)):
            return grant
        out = [(self.opened(code, text, at), (Step("option", text),)) for text in words]
        return out if all(text is not None for text, _ in out) else [(0, ())]

    def material_lines(self, code, at, words):
        """Bind effects from a single host and its visible granting materials."""
        if not at or at[0] != self.tell.me or not 0 <= at[1] < 7 or at[2] or len(set(words)) != len(words):
            return None
        field = [x for x in self.facts.get("field", ()) if x["at"] == list(at[:2])]
        if len(field) != 1:
            return None
        grants = set(field[0].get("under", ())) & set(field[0].get("effects", ()))
        sources = [self.tell.code(w & 0xffff) for w in words]
        if not grants or code not in sources or all(c == code for c in sources):
            return None
        descriptions, expected = [], {}
        for word, source in zip(words, sources):
            mid, number = word & 0xffff, word >> 16
            if source == code and number >= NUMBERED:
                label = self.convert.text(mid, number+1)
            elif mid in grants and 0 < number < NUMBERED:
                label = self.convert.wording(source, self.convert.granted.get(str(source)))
            else:
                return None
            if not label:
                return None
            expected[word] = source, tuple(at) if source == code else ()
            descriptions.append(self.tell.text(label))
        if len(set(descriptions)) != len(words):
            return None
        return [(desc, (Step("material_effect", (tuple(at), expected, word)),))
                for desc, word in zip(descriptions, words)]

    def opened(self, code, text, at=None):
        """YGOPro's text of an effect that Master Duel offers in a dialog, None for what is a line of one effect."""
        convert, number, card = self.convert, text >> 16, self.tell.cards.md.get(text & 0xffff, 0)
        if card and (number >= NUMBERED or str(card) in convert.branches):
            return (self.tell.system_description(text & 0xffff, number + 1, at)
                    or self.tell.text(convert.line(card, number) or convert.text(text & 0xffff, number + 1)))
        return self.tell.text(convert.effect(code, SPOKEN[code][text])) if text in SPOKEN.get(code, ()) else None

    def commands(self, op):
        """The rows of an action as YGOPro's list has them: row, text, steps. An effect of a card is one of its own there."""
        rows = [k for k, x in enumerate(self.ops) if x == op]
        if op != ACTIVATE:
            return [(k, 0, ()) for k in rows]
        result = [(k, *x) for k in rows for x in self.lines(k)]
        # chain::chain_operation_sort orders one handler's effects by
        # description. The MD row and any later steps travel with it.
        groups = {}
        for i,(k,_,steps) in enumerate(result):
            if any(step.kind == "material_effect" for step in steps):
                # A host can list actions from distinct material handlers.
                continue
            code,slot = self.now.semantic[k][2:4]
            if (code and slot is not None and len(slot) == 3 and all(type(v) is int for v in slot)
                    and slot[0] in (0, 1) and 0 <= slot[1] <= 17 and slot[2] >= 0):
                groups.setdefault((tuple(slot),self.base(code)),[]).append(i)
        for indices in groups.values():
            if len(indices) > 1:
                ordered = sorted((result[i] for i in indices), key=lambda item:item[1])
                for i,item in zip(indices,ordered):
                    result[i] = item
        return result

    def listed(self, rows, form="", more=lambda k, text: ()):
        out = [bytes([len(rows)])]
        for k, text, _ in rows:
            code, slot = self.now.semantic[k][2:4]
            out.append(wire.pack("<I3B" + form, self.base(code), *self.at(slot, code)[:3], *more(k, text)))
        return b"".join(out)

    def phases(self):
        return {int(x[2]): k for k, x in enumerate(self.menu) if x[2]}

    # The questions -----------------------------------------------------------------------------------------------------
    def idle_effects(self):
        return self.by_registration(self.commands(ACTIVATE))

    def by_registration(self, effects, *, summon=False):
        """Match chain_operation_sort and the sorted field-effect set
        used for special summons. Require identified handlers throughout.
        The original row and any following actions move as a unit.
        """
        t = self.tell
        if len(effects) < 2 or t.conversion_version < 2:
            return effects
        times = []
        for k, _, steps in effects:
            code, slot = self.now.semantic[k][2:4]
            if (not slot or len(slot) != 3 or slot[0] != t.me or not code
                    or any(step.kind == "material_effect" for step in steps)):
                return effects
            at = t.slots.get(tuple(slot))
            if not at or at[0] != self.me:
                return effects
            p, zone, i, position = at
            if (zone == wire.HAND or summon and zone == wire.EXTRA and position == 8) and 0 <= i < len(t.field.piles[p, zone]):
                card = t.field.piles[p, zone][i]
                if any(x.code == card.code and not x.enabled_at for x in t.field.piles[p, zone]):
                    return effects  # an indistinguishable copy has no reliable order
            elif not summon and zone in (wire.MZONE, wire.SZONE) and position & wire.OPEN:
                card = t.field.zones.get((p, zone, i))
            else:
                return effects
            if not card or not card.enabled_at or card.code != self.base(code) or t.field.place(card) != at:
                return effects
            times.append(card.enabled_at)
        # Stable sort preserves commands()'s description order and its
        # binding of each YGOPro response to the MD action and follow-up.
        return [row for _, row in sorted(zip(times, effects), key=lambda item: item[0])]

    def by_location(self, op, rows):
        """The core scans the hand for both sets, the field for turns,
        and both in that order for normal summons. The MD display order
        may differ from the sequence already reported on the wire.
        """
        t = self.tell
        if len(rows) < 2 or t.conversion_version < 13:
            return rows
        addresses = []
        for k, _, _ in rows:
            code, slot = self.now.semantic[k][2:4]
            if (not code or not slot or len(slot) != 3 or slot[0] != t.me
                    or not all(type(v) is int and v >= 0 for v in slot)):
                return rows
            at = t.slots.get(tuple(slot))
            if not at or at[0] != self.me:
                return rows
            p, zone, i, _ = at
            if zone == wire.HAND and op in (SUMMON,SET,LAY) and slot[1] == HAND:
                pile = t.field.piles[p,zone]
                card = pile[i] if 0 <= i < len(pile) and slot[2] < len(pile) else None
            elif zone == wire.MZONE and op in (SUMMON,TURN) and tuple(slot[1:]) == (i,0) and 0 <= i < 7:
                card = t.field.zones.get((p,zone,i))
            else:
                return rows
            if not card or card.code != self.base(code) or t.field.place(card) != at:
                return rows
            addresses.append((zone,i))
        if len(set(addresses)) != len(rows):
            return rows
        return [row for _,row in sorted(zip(addresses,rows))]

    def idle(self):
        lists, effects, phases = [self.commands(op) for op in IDLE], self.idle_effects(), self.phases()
        for i,op in enumerate(IDLE):
            lists[i] = self.by_registration(lists[i],summon=True) if op == SPECIAL else self.by_location(op,lists[i])
        self.say(wire.SELECT_IDLECMD, bytes([self.me]) + b"".join(map(self.listed, lists)) + self.listed(effects, "I", lambda k, text: (text,))
                 + bytes([BATTLE in phases, END in phases, 0]))
        return lambda r: self.command(r, [*lists, effects], {6: phases.get(BATTLE), 7: phases.get(END)})

    def battle(self):
        effects, phases = self.commands(ACTIVATE), self.phases()
        attacks = [(k, 0, ()) for k, op in enumerate(self.ops) if op in (ATTACK, DIRECT)]
        self.say(wire.SELECT_BATTLECMD, bytes([self.me]) + self.listed(effects, "I", lambda k, text: (text,))
                 + self.listed(attacks, "B", lambda k, text: (self.ops[k] == DIRECT,)) + bytes([MAIN2 in phases, END in phases]))
        return lambda r: self.command(r, [effects, attacks], {2: phases.get(MAIN2), 3: phases.get(END)})

    @staticmethod
    def command(response, lists, phases):
        value = whole(response) & 0xffffffff
        which, n = value & 0xffff, value >> 16
        if phases.get(which) is not None:
            return phases[which], ()
        k, _, steps = lists[which][n]
        return k, steps

    def lies(self, code):
        """Where the card of an effect is that Master Duel offers without a place: where the player sees one of that name, else out of sight."""
        field, piles = self.tell.field, [(p, location) for location in (wire.GRAVE, wire.REMOVED, wire.HAND) for p in (0, 1)]
        # A pending effect can be offered after its source returned to
        # the Extra Deck. The player sees their own copies there. Keep
        # the SDK's established sequence rather than assigning slot 0.
        piles.append((self.me, wire.EXTRA))
        # An effect can also be due after its monster has become an Xyz
        # material. Preserve the host zone and the material's subindex,
        # even if another copy is still in the Extra Deck.
        materials = [x for host in field.zones.values() for x in host.under]
        cards = [*field.zones.values(), *materials, *(x for at in piles for x in field.piles[at][::-1])]
        places = [field.place(x) for x in cards if x.code and self.base(x.code) == self.base(code)]
        away = self.me, wire.EXTRA if self.tell.kind(code) & EXTRA else wire.DECK, 0, 8
        return min(places, key=lambda at: at[0] != self.me, default=away)

    def times(self):
        """What a time offers in its window comes with the time's name."""
        if any("phase_item" in a for a in self.actions):
            self.messages.append(wire.say(wire.HINT, "2BI", wire.TIME, self.me, TIMES[self.now.board.phase]))

    def chain(self):
        rows, asking = self.commands(ACTIVATE), self.facts.get("asking") or {}
        alike = Counter(self.now.same.values())  # offers that say the same of themselves: one row of the frame, but entries of their own here
        rows = [x for x in rows for _ in range(1 + alike[self.now.seen[x[0]]])]
        kinds, triggers = [self.actions[k].get("phase_item") for k, *_ in rows], self.convert.window or self.now.data["prompt"] == "RunList"
        out = [wire.pack("<3B2I", self.me, len(rows), TOGETHER if triggers else len(rows), 0, 0)]
        must = [kind in DUE or self.now.seen[k] in self.facts.get("forced", ()) for (k, *_), kind in zip(rows, kinds)]
        for (k, text, _), kind, forced in zip(rows, kinds, must):
            code, slot = self.now.semantic[k][2:4]
            if self.convert.window:  # one effect that is triggered while links wait
                code, slot = self.convert.about, asking.get("at")
            at = self.lies(code) if slot is None else self.at(slot, code)
            out.append(wire.pack("<2BI4BI", MARK.get(kind, 0), forced or self.leave is None and not any(must), self.base(code), *at, text))
        self.times()
        self.say(wire.SELECT_CHAIN, b"".join(out))
        return lambda r: (self.leave, ()) if whole(r) == -1 and self.leave is not None else rows[among(len(rows), r)][::2]

    def effect(self):
        """Whether to activate an effect that is triggered, alone and without a chain, or the one that waits for a phase."""
        x, code = self.aux[self.ops.index(ACTIVATE)], self.convert.about
        at = (self.now.data.get("asking") or self.facts.get("asking") or {}).get("at")
        text = SYSTEM[x[2] - FIRST] if x[6] & 2 else 0 if self.facts["chain"] or self.now.data["prompt"] == "WaitInput" else TRIGGER
        if text == 95 and (description := self.resolving_description(code,at)):
            text = description
            self.detach = xyz.from_effect(self,code,at)
        self.times()
        self.say(wire.SELECT_EFFECTYN, wire.pack("<BI4BI", self.me, self.base(code), *(self.lies(code) if at is None else self.at(at, code)), text))
        return self.either

    def resolving_description(self, code, at):
        """A continuous handler can ask before the active link applies.
        Guard the script text by the actual public source and timing."""
        t, facts = self.tell, self.facts
        code = self.base(code)
        line = scripts().get("solving",{}).get(str(code))
        if not line:
            return None
        asking = facts.get("asking") or {}
        link = facts.get("resolving")
        prompt = facts.get("ask") or []
        named = asking.get("card",0)
        if (type(link) is not int or not link or link != t.resolving or not t.running_link
                or t.applied_link is not None or link in t.disabled or link in t.negated
                or self.convert.links.get(link,{}).get("works")
                or t.running_link != t.chain_cards.get(link,())[:3]
                or len(prompt) != 4 or prompt[:3] != ["RunDialog",3,1] or asking.get("text") != prompt[2]
                or type(prompt[3]) is not int or not 0 < prompt[3] < 65536
                or asking.get("mix") != [[1,226],[5,named]]
                or asking.get("effect") != 0 or t.code(named) != code
                or not isinstance(at,(list,tuple)) or len(at) != 3 or any(type(i) is not int for i in at)
                or list(at) != asking.get("at") or at[0] != t.me or at[2]):
            return None
        chain = [x for x in facts["chain"] if x["number"] == link or x["state"] == 1]
        if (len(chain) != 1 or chain[0]["number"] != link or chain[0]["state"] != 1
                or (chain[0]["player"],chain[0]["zone"],t.code(chain[0]["card"])) != t.running_link):
            return None
        _,index = line
        if not xyz.registered_source(line,at,t.running_link):
            return None
        obj = t.field.on(*at[:2])
        if obj and obj.position & wire.OPEN and self.base(obj.code) == code:
            return code*16 + index
        return None

    def either(self, response):
        return self.ops.index(ACTIVATE) if among(2, response) else self.leave, ()

    def yes(self):
        said = words(self.facts.get("asking"))
        text = ASKED.get(said) or said >> 16 and self.tell.text(self.convert.text(said & 0xffff, (said >> 16) + 1)) or self.scripted(said) or USE
        self.say(wire.SELECT_YESNO, wire.pack("<BI", self.me, text))
        return self.either

    def scripted(self, said):
        """What the script of the card that acts asks with, where Master Duel asks in general words: of its strings those for what the
        card does now, with these words, and the first of them it has not asked with. 0 for a card that does not ask."""
        convert, asks, meant = self.convert, scripts()["asks"], scripts()["words"]
        link = next((x for x in self.facts["chain"] if x["number"] == self.facts["resolving"]), None)
        if link:
            code, when, told, own = convert.whose(link), 2, convert.heard(link), convert.told_text(link)
        else:
            code, own = self.tell.cards.md.get((self.facts.get("activating") or {}).get("card", 0), 0), None
            when, told = int(code > 0), convert.links.get(convert.begun, {})
        rows, before = asks.get(str(code), ()), told.setdefault("asked", [])
        for fits in (lambda x: x[1] == when, lambda x: own and x[2] == own[1] - 2, lambda x: said in meant.get(str(x[0]), ())):
            rows = [x for x in rows if fits(x)] or rows
        text = next((x[0] for x in rows if x[0] not in before), rows[-1][0] if rows else 0)
        before.append(text)
        return text

    def binary_description(self, texts):
        """A single named operation and the client's stop button can
        represent SelectYesNo. Only the script's own question text can
        justify replacing an option menu and reversing its answer."""
        if (len(texts) != 2 or not texts[0] or texts[1] or len(self.actions) != 2
                or self.facts.get("ask") != ["RunDialog",6,1,0] or self.facts.get("activating")
                or self.now.data["prompt"] != "RunDialog" or self.now.data["subtype"] != 6):
            return None
        yes,no = self.actions
        mid = yes.get("text_id",0)
        code = yes.get("option_code")
        link = self.facts.get("resolving")
        if (not code or yes["api"] != "dialog" or yes.get("md_effect") != 0 or yes["args"] != [0]
                or no["api"] != "dialog" or no.get("option_code") or no["text_id"] != 452
                or len(no["args"]) != 1 or no["args"][0] <= 0
                or self.tell.cards.md.get(mid) != code or type(link) is not int or not link
                or self.tell.resolving != link or self.tell.applied_link != link
                or link in self.tell.disabled or link in self.tell.negated
                or self.facts.get("asking") != dict(text=1,mix=[[1,209],[5,mid]],card=0,at=None,effect=0)):
            return None
        active = [x for x in self.facts["chain"] if x.get("state") == 1 or x["number"] == link]
        proof = scripts().get("binary",{}).get(str(code))
        if len(active) != 1 or not proof:
            return None
        source, = active
        index,description = proof
        effect = source.get("effect")
        if (source["state"] != 1 or source["number"] != link or source["player"] != self.tell.me
                or source["card"] != mid or self.tell.running_link != (self.tell.me,source["zone"],code)
                or type(effect) is not int or effect < NUMBERED
                or self.tell.chain_cards.get(link) != (*self.tell.running_link,effect)
                or self.convert.effects.get(str(code),{}).get(str(effect)) != index
                or self.convert.whose(source) != code or texts[0] != code*16+index
                or self.tell.text(self.convert.told_text(source)) != texts[0]
                or description >> 4 != code or scripts()["asks"].get(str(code)) != [[description,2,index]]):
            return None
        return description

    def option(self):
        texts = [self.text(int(x[3]) << 8 | int(x[4]), int(x[5])) if x[6] & 4 else SYSTEM[x[2] - FIRST] if x[6] & 2 and x[2] >= FIRST else 0
                 for x in self.aux]
        if description := self.binary_description(texts):
            self.say(wire.SELECT_YESNO,wire.pack("<BI",self.me,description))
            return lambda r: (1-among(2,r), ())
        # ocgcore offers the ordinary summon before the optional procedure.
        # MD asks whether to use the procedure, so its Yes is the second
        # YGOPro option. Do not change the order of any ordinary effect menu.
        if (len(texts) == 2 and texts[1] == NORMAL and self.tell.conversion_version >= 8
                and (fork := self.convert.fork) and fork[1] == NORMAL and isinstance(fork[0], tuple)
                and texts[0] == self.tell.text(fork[0]) and texts[0] > NORMAL
                and self.now.data["prompt"] == "RunDialog" and self.now.data["subtype"] == 3
                and [(a["api"], list(a["args"])) for a in self.actions] == [("dialog", [1]), ("dialog", [0])]):
            self.say(wire.SELECT_OPTION, wire.pack("<2B2I", self.me, 2, NORMAL, texts[0]))
            return lambda r: (1 - among(2, r), ())
        self.say(wire.SELECT_OPTION, wire.pack(f"<2B{len(texts)}I", self.me, len(texts), *texts))
        return lambda r: (among(len(texts), r), ())

    def zone(self):
        """One zone of those that are free; for a card that is placed by a command it can be taken back."""
        rows, free, placing = {}, 0, self.facts.get("placing") or self.now.data.get("placing") or {}
        for k, (_, op, _, _, _, api, args) in enumerate(self.now.semantic):
            if api == "target":
                player, (location, sequence) = self.tell.player(args[0]), spot(args[1])
                rows[player, location, sequence], free = k, free | 1 << sequence + 8 * (location == wire.SZONE) + 16 * (player != self.me)
        blocks = self.frame["msg"] == 24
        hint = PURPOSE.get(words(self.facts.get("said")), ZONE) if blocks else self.tell.code(placing.get("card", 0))
        self.say(wire.SELECT_DISFIELD if blocks else wire.SELECT_PLACE, wire.pack("<2BI", self.me, self.leave is None, ~free & 0xffffffff), hint)
        return lambda r: (rows[tuple(r[:3])] if r[1] or self.leave is None else self.leave, ())

    def position(self):
        rows = {POSITIONS[x[18]]: k for k, x in enumerate(self.menu)}
        placing = self.facts.get("placing") or self.now.data.get("placing") or {}
        self.say(wire.SELECT_POSITION, wire.pack("<BIB", self.me, self.tell.code(placing.get("card", 0)), sum(rows)))
        return lambda r: (rows[whole(r)], ())

    def order(self):
        """The first card of an order comes to lie above the others, in YGOPro as in Master Duel."""
        rows = [k for k in range(len(self.ops)) if k not in (self.leave, self.finish)]
        group = DeckOrder.read(self, rows)
        cards = ([(code, self.me, wire.DECK, group.size - 1 - i) for i, code in enumerate(group.codes)]
                 if group else [x[:4] for x in self.listing(rows)])
        self.say(wire.SORT_CARD, bytes([self.me, len(cards)]) + b"".join(wire.pack("<I3B", *x) for x in cards))

        def read(response):
            ranks = list(range(len(rows))) if response[0] == 255 else list(response[:len(rows)])
            if sorted(ranks) != list(range(len(rows))):
                raise ValueError("an order")
            order = [rows[ranks.index(n)] for n in range(len(rows))]
            if group:
                self.deck_order = group._replace(order=tuple(order), cancelled=response[0] == 255)
            return self.several(order)
        return read

    # Cards ---------------------------------------------------------------------------------------------------------------
    def cards(self):
        """Master Duel asks for the cards of a choice one by one. How many they may be it says of a list, not on the field: there
        the choice is the first card, and then, if it goes on, another one with those picked shown (SELECT_UNSELECT_CARD)."""
        now, convert = self.now, self.convert
        rows, bounds = [k for k in range(len(self.ops)) if k not in (self.leave, self.finish)], now.data["selection"]
        previous = self.places.copy() if now.data.get("fusion_size") else None
        if not convert.going:
            self.places.clear()
        if now.pendulum and not now.chosen and (now.pendulum == "hand" or "pendulum" in self.facts):
            return self.together(rows)
        top = None if convert.going else TopMenu.read(self,rows,bounds)
        if top:
            self.tell.top_menu = top
            self.top_request = top
            cards = [(x.code,*self.tell.field.place(x)) for x in top.items]
        else:
            cards = self.listing(rows)
        known = bool(bounds or convert.limit)
        if not convert.going and not top:
            self.confirm(cards)
        if group := now.data.get("typed_group"):
            # The native script uses SelectUnselect for every member,
            # including the first and the last forced card. The selectable
            # part of this group follows card_operation_sort.
            size, hint = group
            if self.leave is not None or self.finish is not None or len(convert.picks) >= size:
                raise ValueError("unexpected group selection controls")
            ordered = sorted(zip(rows, cards), key=lambda pair: pair[1][2:4])
            rows = [i for i, _ in ordered]
            cards = [card for _, card in ordered]
            return self.another(rows, cards, bounds, None, size=size, purpose=hint)
        # Confirmation follows display order. The selectable rows then
        # follow the core's card_operation_sort. Their original MD indices
        # travel with them for the response and all later picks.
        rows, cards = self.ordered(rows, cards)
        if previous is not None:
            return fusion.materials(self, rows, cards, previous)
        if source := getattr(self,"resolution_source",None):
            if answer := source.question(self,rows,cards):
                return answer
        if getattr(self,"choose_host",False):
            if self.leave is not None or self.finish is not None or bounds or not rows:
                raise ValueError("unexpected controls for a required Xyz host")
            self.say(wire.SELECT_CARD, bytes([self.me, 0, 1, 1, len(rows)]) + self.shown(cards), xyz.FROM_HOST)
            return lambda r: (rows[self.picked(r, 1, 1, len(rows))[0]], ())
        stage, hand = int(self.frame["context"][0]), self.frame["aux"][LIMITS:LIMITS + 4]
        ends = self.finish if self.finish is not None else self.leave
        low = high = 1
        if bounds:
            low, high = bounds["min"], bounds["max"]
        elif convert.limit and hand[0]:
            low = high = max(1, int(hand[3]))
        attack = self.frame["msg"] == 15 and self.hint() == ATTACKED
        if not bounds and convert.summon and convert.summoned and not stage and not convert.going:
            group = XyzGroup.read(self,rows,cards)
            if group:
                n = len(rows)
                self.say(wire.SELECT_CARD, bytes([self.me,1,group.low,group.high,n]) + self.shown(cards), XYZ_MATERIAL)

                def materials(response):
                    if whole(response) == -1:
                        return self.leave, ()
                    picks = self.picked(response,group.low,group.high,n)
                    self.xyz_group = group.select(picks)
                    return rows[picks[0]], ()
                return materials
        if convert.going or not bounds and convert.summon and convert.summoned and not stage:
            return self.another(rows, cards, bounds, ends)
        if not bounds and convert.summon and not stage and not convert.limit:
            return self.tributes(rows, cards)
        low, high = max(1, low), min(high, len(rows))
        self.say(wire.SELECT_CARD, bytes([self.me, (2 if attack else 1) * (ends is not None), low, high, len(rows)]) + self.shown(cards),
                 DISCARD if convert.limit else self.hint())
        def reply(r):
            self.extra_request = None
            if whole(r) == -1 and ends is not None:
                return ends, ()
            chosen = self.picked(r,low,high,len(rows))
            if len(chosen) == 1 and high == 1 and hasattr(self.tell,"confirmed_extra"):
                cid,p,zone,i,_ = cards[chosen[0]]
                if zone == wire.EXTRA and p != self.me:
                    for obj in self.tell.confirmed_extra(1-self.tell.me):
                        if obj.code == cid and self.tell.field.place(obj)[:3] == (p,zone,i):
                            self.extra_request = self.tell.extra_group,obj
            return self.several([rows[i] for i in chosen], known)
        return reply

    @staticmethod
    def picked(response, low, high, n):
        """The cards of a response, of n: at least low of them and at most high."""
        out = list(response[1:1 + response[0]])
        if not low <= response[0] <= high or len(set(out)) != response[0] or max(out) >= n:
            raise ValueError(f"{low} to {high} cards of {n}")
        return out

    def confirm(self, cards):
        """A player is shown the cards it chooses from in the other one's deck or Extra Deck, or among those banished face-down, before it chooses:
        YGOPro's scripts do that (Duel.ConfirmCards). Else the choice would be a blind one, as it names no card of the other player's."""
        cards = [x for x in cards if x[0] and x[1] != self.me and x[2] in (wire.DECK, wire.EXTRA, wire.REMOVED) and x[4] & wire.OPEN != x[4]]
        if cards:
            extra = {x[3]: x[0] for x in cards if x[2] == wire.EXTRA}
            if len(extra) == len(cards) and hasattr(self.tell,"confirmed_extra"):
                group = self.tell.confirmed_extra(1-self.tell.me)
                published = {(x.code,*self.tell.field.place(x)[:3]) for x in group}
                if published and all(x[:4] in published for x in cards):
                    return
            display = getattr(self.tell, "extra_display", None)
            if display and len(extra) == len(cards):
                link, player, codes = display
                if (self.tell.resolving == link and player == 1-self.me
                        and all(0 <= i < len(codes) and codes[i] == code for i, code in extra.items())):
                    return
            skip = 0
            if extra:
                self.tell.field.reveal_extra(1 - self.tell.me, extra)
                if len(extra) == len(cards) and hasattr(self.tell, "reported_extra"):
                    skip = int(self.tell.reported_extra(1 - self.tell.me, extra))
            self.say(wire.CONFIRM_CARDS, bytes([self.me, skip, len(cards)]) + b"".join(wire.pack("<I3B", *x[:4]) for x in cards))

    def ordered(self, rows, cards):
        turn = self.tell.player(self.tell.board["turn_player"])
        return selection_order(rows, cards, turn, self.me, self.tell.cards.stats)

    def shown(self, cards):
        """Cards to choose from as YGOPro's server names them to a player: of the other one's it says the place alone (single_duel.cpp)."""
        return b"".join(wire.pack("<I4B", x[0] if x[1] == self.me else 0, *x[1:]) for x in cards)

    def several(self, rows, ends=True):
        """The rows of the cards of one answer, in the order picked. ends: there are no more; else the player is asked, if there may be."""
        if self.now.semantic[rows[0]][5] == "pick" and any("material_slot" in a for a in self.actions):
            self.material_plan = xyz.MaterialList.start(self,rows)
            return rows[0], ()
        steps = []
        for k in rows[1:]:
            _, _, code, _, dest, api, args = self.now.semantic[k]
            steps.append(Step("card", (dest, code)) if api == "target" else Step("list", args[0]))
        return rows[0], (*steps, Step("end")) if ends and self.now.semantic[rows[0]][5] != "list" else ()

    def another(self, rows, cards, bounds, ends, *, size=None, purpose=None):
        """A choice that goes on, or one whose cards the summon's procedure asks for one by one in YGOPro as well."""
        now = self.now
        before = now.chosen if now.data["prompt"] == "RunList" else [(None,slot,code) for _,code,slot in self.convert.picks]
        shown = [(self.base(code), *(self.places.get((index,slot,code)) or self.places.get((slot,code))
                                     or self.at(slot,code))) for index,slot,code in before]
        if (before and now.data["prompt"]=="RunList" and getattr(now,"before",0) and getattr(self.tell,"conversion_version",0)>=15
                and any(self.actions[k].get("material_slot") for k in rows)
                and any(slot is None for _,slot,_ in before)):
            prefix = getattr(self,"material_prefix",None)
            if prefix:
                if not (material:=prefix.place(self,rows,cards)):
                    raise ValueError("missing confirmed material position")
                shown = [material]
                self.used_material_prefix = True
            elif (any(not x[2] or any(x[1:]==c[1:] for c in cards) for x in shown)
                  or len({x[1:] for x in shown})!=len(shown)):
                raise ValueError("missing confirmed material position")
        if size is not None:
            low = high = size
            addresses = {x[1:4] for x in (*cards, *shown)}
            if len(addresses) != len(cards) + len(shown):
                raise ValueError("repeated card in typed selection")
            if not all(p == self.me and (loc == wire.HAND or loc in (wire.MZONE, wire.SZONE) and face & wire.OPEN)
                       for _, p, loc, _, face in (*cards, *shown)):
                raise ValueError("unexpected controller or face in typed selection")
            if len(addresses) < size:
                raise ValueError("incomplete typed selection")
            # The chosen suffix represents a set. Keep the SDK's
            # stable slot order even when the user selected in reverse.
            shown.sort(key=lambda x: x[2:4])
        elif len(before) > now.before and bounds:  # with cards of this very list
            low, high = now.before + bounds["min"], now.before + bounds["max"]
        else:
            low, high = len(before) + (self.finish is None), len(before) + (bounds["max"] if bounds and bounds["multi"] else len(rows))
        if shown:
            shown = deck_sequences(shown, self.me, sum(x[1:3] == (self.me, wire.DECK) for x in cards))
        body = [bytes([self.me, self.finish is not None, self.leave is not None and not before, low, high, len(rows)])]
        hint = 0 if before else self.hint() if purpose is None else purpose
        self.say(wire.SELECT_UNSELECT_CARD, b"".join((*body, self.shown(cards), bytes([len(shown)]), self.shown(shown))), hint)
        return lambda r: (ends, ()) if whole(r) == -1 and ends is not None else (rows[self.picked(r, 1, 1, len(rows))[0]], ())

    def together(self, rows):
        """The monsters of a Pendulum Summon. Master Duel lists those of the Extra Deck and then those of the hand; YGOPro has one choice
        of them all, one after another (procedure.lua PendOperation). The second list is known before ("pendulum" of the facts): its
        cards, and how many of them there may be after none, one, two ... of the first one's."""
        now, ahead = self.now, self.facts.get("pendulum") or dict(cards=[], most=[0] * (self.now.data["selection"]["max"] + 1))
        then = [(self.tell.code(card), tuple(slot)) for card, slot in ahead["cards"]]
        cards, most, picked = self.listing(rows) + [(self.base(code), *self.at(slot, code)) for code, slot in then], ahead["most"], []
        none, high = next(k for k, x in enumerate(now.semantic) if x[5] == "multi"), max(n + m for n, m in enumerate(most))

        def allowed(group):
            first = sum(i < len(rows) for i in group)
            return first < len(most) and len(group) - first <= most[first]

        def chosen():
            first, rest = [rows[i] for i in picked if i < len(rows)], [i - len(rows) for i in picked if i >= len(rows)]
            steps = [Step("list", now.semantic[k][6][0]) for k in first[1:]] + [Step("end")] * bool(first)
            steps += [Step("then", (rest[0], then[rest[0]][0])), *(Step("list", i) for i in rest[1:]), Step("end")] if rest else [Step("then")]
            return first[0] if first else none, tuple(steps)

        def turn():
            """The question of the next one. Once there can be none, what Master Duel is told."""
            free = [i for i in range(len(cards)) if i not in picked and allowed([*picked, i])]
            if not free:
                return chosen()
            free, offered = self.ordered(free, [cards[i] for i in free])
            body = [bytes([self.me, bool(picked), not picked, 1, high, len(free)]), self.shown(offered)]
            body += [bytes([len(picked)])] + [wire.pack("<I4B", *cards[i]) for i in picked]
            self.messages = []
            self.say(wire.SELECT_UNSELECT_CARD, b"".join(body), 0 if self.asked else self.hint())
            self.asked = True

            def read(response):
                if whole(response) == -1:
                    return chosen()
                i, = self.picked(response, 1, 1, len(free) + len(picked))
                if i < len(free):
                    picked.append(free[i])
                else:  # one that was picked is taken back
                    picked.pop(i - len(free))
                return turn()
            self.read = read
        turn()
        return self.read

    def tributes(self, rows, cards):
        """Of an ordinary Tribute Summon: as many as the monster's Level says."""
        level = self.tell.cards.stats.get(self.convert.raised, (0,) * 4)[3] & 255
        n = min(max(1, (level > 4) + (level > 6)), len(rows))
        self.say(wire.SELECT_TRIBUTE, bytes([self.me, self.leave is not None, n, n, len(rows)])
                 + self.shown([(*x[:4], 1) for x in cards]), PICKED)
        return lambda r: (self.leave, ()) if whole(r) == -1 and self.leave is not None else self.several([rows[i] for i in self.picked(r, n, n, len(rows))])

    # What to declare -----------------------------------------------------------------------------------------------------
    def bits(self, msg, column):
        rows = {1 << int(x[column]) - 1: k for k, x in enumerate(self.menu) if x[column]}
        self.say(msg, wire.pack("<2BI", self.me, 1, sum(rows)))
        return lambda r: (rows[whole(r)], ())

    def race(self):
        return self.bits(wire.ANNOUNCE_RACE, 20)

    def attribute(self):
        return self.bits(wire.ANNOUNCE_ATTRIB, 21)

    def number(self):
        numbers = [int.from_bytes(bytes(x[12:16]), "big") for x in self.aux]
        self.say(wire.ANNOUNCE_NUMBER, wire.pack(f"<2B{len(numbers)}I", self.me, len(numbers), *numbers))
        return lambda r: (among(len(numbers), r), ())

    def active_declarations(self, link):
        """Intersect previously resolved declarations with live player
        attachments. A declaration on a negated or expired link is free."""
        t = self.tell
        if (getattr(t,"conversion_version",0)<15 or self.now.data["subtype"]!=147
                or not link or link!=self.facts.get("activating") or link.get("player")!=t.me):
            return ()
        source,effect = t.code(link.get("card")),link.get("effect")
        if not source or not effect or t.pending_link!=(t.me,link.get("zone"),source,effect):
            return ()
        # Both forms occur on the declaring player, including a
        # declaration made during the other player's turn.
        active = {t.code(mid) for p,origin,kind,mid in self.facts.get("players",())
                  if p==t.me and kind in (0x4003,0x4013) and t.code(origin)==source and mid}
        return tuple(dict.fromkeys(code for code in t.applied_names.get((source,effect),()) if code in active))

    def name(self):
        query = self.now.data
        if (query.get("selection") or {}).get("declaration") is not None:
            menu = declarations()[0].get(query.get("subtype"))
            if not menu:
                raise ValueError("unknown declaration predicate")
            label, names, predicate = menu
            legacy = query["subtype"] == 143 and query["selection"].get("count") != len(names)
            legal = frozenset(names) if legacy else None
            if legacy:
                # Preserve the original response index. An old client
                # does not expand today's legal declaration predicate.
                names = previous_monster_names()
            bounds = dict(min=1, max=1, count=len(names), multi=False, picked=[], declaration=label)
            actions = sorted(self.actions, key=lambda x: x["args"])
            if (query.get("prompt") != "RunList" or query["selection"] != bounds
                    or len(actions) != len(names) or any(v["api"] != "list" or v["args"] != [i]
                    or v["card_id"] != names[i] for i, v in enumerate(actions))):
                raise ValueError("the declaration does not match the public catalogue")
            if len(self.now.semantic) != len(names):
                raise ValueError("incomplete declaration menu")
            indices, seen = {}, set()
            for k, (action, row) in enumerate(zip(self.actions, self.now.semantic)):
                code = self.tell.cards.name_code(action["card_id"])
                if self.base(row[2]) != code or code in seen:
                    raise ValueError("declaration code differs from its action")
                seen.add(code)
                if legal is None or action["card_id"] in legal:
                    indices[code] = k
            facts = getattr(self, "facts", {})
            link = facts.get("activating") or next((x for x in facts.get("chain") or ()
                                                    if x["number"] == facts.get("resolving")), {})
            purpose = 564 if not legacy and self.tell.cards.md.get(link.get("card")) in declarations()[2] else 0
            for code in self.active_declarations(link):
                if code in indices:
                    del indices[code]
                    # Extend the native RPN predicate with AND NOT ISCODE.
                    predicate = (*predicate,code,CODE,0x40000007,0x40000004)
            if not indices or len(predicate)>255:
                raise ValueError("invalid active declaration filter")
            self.say(wire.ANNOUNCE_CARD, wire.pack(f"<2B{len(predicate)}I", self.me, len(predicate), *predicate), purpose)

            def accept(response):
                code = self.base(whole(response))
                if code not in indices:
                    raise ValueError("undeclarable card in response")
                return indices[code], ()

            return accept
        rows = {}
        for k, row in enumerate(self.now.semantic):
            if row[2] and len(rows) < MOST:
                rows.setdefault(self.base(row[2]), k)
        codes = [x for n, code in enumerate(rows) for x in ((code, CODE, OR) if n else (code, CODE))]
        self.say(wire.ANNOUNCE_CARD, wire.pack(f"<2B{len(codes)}I", self.me, len(codes), *codes))
        return lambda r: (rows[whole(r)], ())
