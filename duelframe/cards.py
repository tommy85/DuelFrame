"""The cards a frame names, each by a number: its place in cards.json, from 1; 0 is no card, or one that is not known. A card
with another artwork has the number of the card it is, wherever a frame names it.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from . import catalog

# Build tools write to the source tree. Runtime callers use the selected snapshot.
TABLE = Path(__file__).with_name("cards.json")
EXTRA_MONSTER_TYPES = 0x40 | 0x2000 | 0x800000 | 0x4000000  # Fusion, Synchro, Xyz, Link
# Typed searches use the public catalogue. Other declaration types
# enumerate a particular set of names supplied with the question.
NAME_SEARCHES = {140: "card", 141: "main", 143: "monster", 147: "normal"}

# Master Duel Attributes (light, dark, water, fire, earth, wind, divine)
# mapped to YGOPro bits for both observation and standalone shadow.
ATTRIBUTES = dict(enumerate((0x10, 0x20, 2, 4, 1, 8, 0x40), 1))

# Master Duel's monster Type numbers as YGOPro race bits. The standalone
# shadow and the observation converter need the same public mapping.
RACES = dict(enumerate((
    0x2000, 0x10, 8, 0x80, 0x40000, 0x100, 0x20, 0x20000, 0x10000, 0x800, 0x4000, 0x8000, 0x400, 0x40, 1, 0x200, 4, 2,
    0x1000, 0x80000, 0x100000, 0x800000, 0x1000000, 0x200000, 0x2000000), 1))


@lru_cache(maxsize=1)
def declarations():
    """Public, deck-independent filters and their YGOPro opcodes."""
    data = json.loads(catalog.path("md/declarations.json").read_text("utf8"))
    if data["schema"] != "duelframe.declarations/1":
        raise ValueError("unsupported name catalogue")
    return ({int(k): (v["kind"], tuple(v["ids"]), tuple(v["opcodes"])) for k, v in data["menus"].items()},
            frozenset(data["hints"]), frozenset(data["purposes"]))


def monster_names():
    """Names that pass the public monster filter."""
    return declarations()[0][143][1]


@lru_cache(maxsize=1)
def name_catalogue():
    return Cards.load()


@lru_cache(maxsize=1)
def declaration_prints():
    """MD illustration to YGOPro passcode for card-name declarations."""
    cards = name_catalogue()
    return {mid: cards.name_code(mid) for mid, code in cards.md.items() if code}


def same_declared_name(left, right):
    """Only compare declared names, never card instances or their locations."""
    if type(left) is not int or type(right) is not int:
        return False
    prints = declaration_prints()
    return bool(prints.get(left) and prints[left] == prints.get(right))


def matches_listing(printing, listed):
    """Does a menu name match this physical card's printing?

    A generic name can represent any of its illustrations. An explicit
    alternative illustration is more specific. Neither proves identity,
    so callers must independently verify the instance and its position.
    """
    return (type(printing) is int and type(listed) is int and printing > 0 and listed > 0
            and (printing == listed or name_catalogue().original_id(printing) == listed))


@lru_cache(maxsize=1)
def previous_monster_names():
    """Exact older 143 enumeration, before excluding names changed by rule."""
    cards = Cards.load()
    names = {}
    for mid, code in sorted(cards.md.items()):
        base = cards.art.get(code, code)
        if cards.stats.get(base, (0,))[0] & 0x4001 == 1:
            names.setdefault(base, mid)
    return tuple(names.values())


def check_sections(cards, main, extra):
    """Use the same passcode and artwork rules at every fixture and room boundary."""
    for in_extra, codes in ((False,main),(True,extra)):
        for code in codes:
            features = cards.stats.get(cards.art.get(code,code))
            if not features:
                raise ValueError(f"unknown card passcode {code}")
            if bool(features[0] & EXTRA_MONSTER_TYPES) != in_extra:
                raise ValueError(f"passcode {code} is in the wrong deck section")


def check_md_sections(cards, deck):
    def convert(zone):
        for mid in deck[zone]["ids"]:
            if mid not in cards.md:
                raise ValueError(f"unknown game card {mid}")
            yield cards.md[mid]
    check_sections(cards,convert("m"),convert("e"))


class Cards:
    def __init__(self, cards, artworks=(), md=(), materials=(), material_names=(), placements=(), series=(), references=(),
                 md_artworks=(), counter_permits=()):
        """cards: in the order of their numbers, each one's passcode, type, attribute, race, level, attack and defense, as
        YGOPro's database has them; artworks: the passcodes of other artworks, each with that of its card; md: Master Duel's
        numbers of the cards, each with the passcode."""
        self.codes = [0, *(code for code, *_ in cards)]
        self.numbers = {code: n for n, code in enumerate(self.codes)}
        self.stats = {code: tuple(row) for code, *row in cards}
        self.art, self.md = dict(artworks), dict(md)
        self.md_artworks = dict(md_artworks)
        if any(variant not in self.md or normal not in self.md or normal in self.md_artworks
               or self.md[variant] != self.md[normal] for variant, normal in self.md_artworks.items()):
            raise ValueError("invalid MD illustration mapping")
        self.materials = tuple(map(tuple, materials))
        self.material_names = tuple(map(tuple, material_names))
        self.placements = tuple(map(tuple, placements))
        self.series = {code: frozenset(sets) for code, *sets in series}
        self.references = {code: frozenset(names) for code, *names in references}
        self.counter_permits = {code: frozenset(kinds) for code, *kinds in counter_permits}
        self.stats.update((code, self.stats[card]) for code, card in self.art.items() if code not in self.stats)

    @classmethod
    def load(cls, path=None):
        data = json.loads((Path(path) if path is not None else catalog.path("cards.json")).read_text("utf8"))
        return cls(data["cards"], data["artworks"], data["md"], data.get("materials", ()),
                   data.get("material_names", ()), data.get("placements", ()), data.get("series", ()), data.get("references", ()),
                   data.get("md_artworks", ()), data.get("counter_permits", ()))

    def idx(self, code):
        """The number of the card with this passcode, 0 for one that is not in the table."""
        return self.numbers.get(self.art.get(code, code), 0)

    def original_id(self, mid):
        """The MD catalogue's original artwork. An illustration can have a lower ID."""
        return self.md_artworks.get(mid,mid)

    def name_code(self, mid):
        """Resolve a physical MD illustration to the original YGOPro name.
        Do not use a name to identify a physical instance or slot.
        """
        code = self.md[self.original_id(mid)]
        return self.art.get(code,code)

    def deck(self, codes):
        """A deck list with each card by the passcode it has here, whatever artwork the list names. A card that is not in the
        table is an error: what is left in the deck would not be known."""
        codes = [*codes]
        unknown = sorted({code for code in codes if not self.idx(code)})
        if unknown:
            raise ValueError(f"cards that are not in the table: {', '.join(map(str, unknown))}")
        return [self.codes[self.idx(code)] for code in codes]

    def deck_key(self, main, extra):
        """Identify a registered deck without disclosing its order. Section,
        multiplicity and original passcode matter, artwork does not."""
        parts = [sorted(self.art.get(c, c) for c in section) for section in (main, extra)]
        return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode("ascii")).hexdigest()

    def md_key(self, deck):
        return self.deck_key(*[[self.name_code(mid) for mid in deck[section]["ids"]] for section in ("m", "e")])
