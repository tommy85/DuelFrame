"""What the parts of the follower share: the places, what stands for a card nobody knows, the states it comes back to, and how two requests are
compared."""

import json
from . import engine as d
from ..cards import EXTRA_MONSTER_TYPES, Cards, monster_names, previous_monster_names

HAND, EXTRA, DECK, GRAVE, OUT = d.HAND, d.EXTRA, d.DECK, d.GRAVE, d.BANISHED
LEVELS = {"m": (0, 4), "m1": (5, 6), "m2": (7, 12)}  # of a monster that is Set without a Tribute, with one, with two


def placeholders(cards):
    """Anonymous slots need valid engine identifiers, even before anyone knows a card's name.

    Pick ordinary cards from the installed catalogue by type and Level only.
    Prefer monsters with no effect. A placeholder never identifies a real card.
    """
    normal, xyz, trap, field = 0x11, 0x800001, 4, 0x80002
    # An extra illustration must not replace the original in the set of
    # anonymous class representatives, regardless of which ID is larger.
    ids = {code: mid for mid, code in cards.md.items()
           if code in cards.stats and code not in cards.art and cards.original_id(mid)==mid}
    def one(kind, level=None):
        return min(mid for code, mid in ids.items()
                   if cards.stats[code][0] == kind and (level is None or cards.stats[code][3] == level))

    basic = one(normal, 3)
    return dict(m=basic, m1=one(normal, 6), m2=one(normal, 8), n=basic, s=basic, b=one(trap), f=one(field), extra=one(xyz))


_catalogue = Cards.load()
FILLER = placeholders(_catalogue)
CARD_TYPES = {mid: _catalogue.stats[code][0] & 7 for mid, code in _catalogue.md.items() if code in _catalogue.stats}
TUNERS = frozenset(mid for mid, code in _catalogue.md.items() if _catalogue.stats.get(code, (0,))[0] & 0x1000)
SYNCHROS = frozenset(mid for mid, code in _catalogue.md.items() if _catalogue.stats.get(code, (0,))[0] & 0x2000)
RITUAL_MONSTERS = frozenset(mid for mid, code in _catalogue.md.items() if _catalogue.stats.get(code, (0,))[0] & 0x81 == 0x81)


def placement_classes(cards):
    """Class constraints for still-unidentified Set monsters. A sample is
    a local normal monster of the compatible Level, Attribute or Type."""
    samples, rules = {}, {}
    for mid, code in sorted(cards.md.items()):
        kind, attribute, race, level, *_ = cards.stats[code]
        if kind == 0x11 and 7 <= (level & 255) <= 12:
            samples.setdefault(("double_attribute", attribute), mid)
            samples.setdefault(("double_race", race), mid)
    for code, rule, value in cards.placements:
        if rule.startswith("double_"):
            if (rule, value) not in samples:
                continue
            value = samples[rule, value]
        rules.setdefault(code, {})[rule] = value
    return {mid: rules[base] for mid, code in cards.md.items() if (base := cards.art.get(code, code)) in rules}


PLACEMENT = placement_classes(_catalogue)
# Only monsters originating in the Extra Deck can be face-down in it.
# A Pendulum Monster shown there can also have come from the Main Deck.
EXTRA_MONSTERS = frozenset(mid for mid, code in _catalogue.md.items()
                           if _catalogue.stats.get(code, (0,))[0] & EXTRA_MONSTER_TYPES)
# Recipe membership is a public attribute just like Level. Every
# illustration of a material has the same membership.
_by_code = {code: mid for mid, code in sorted(_catalogue.md.items(), reverse=True)}


def xyz_classes(cards):
    """Index printed properties for every artwork in the catalogue.
    No activation codes, effect numbers or opposing deck are inputs."""
    series, ranks, listed, products = {}, {}, {}, {}
    for mid, code in sorted(cards.md.items()):
        base = cards.art.get(code, code)
        groups = cards.series.get(base, frozenset())
        if groups:
            series[mid] = groups
        kind, _, _, rank, *_ = cards.stats.get(base, (0, 0, 0, 0))
        if kind & 0x800001 != 0x800001:
            continue
        ranks[mid] = rank & 255
        if base != code:
            continue
        for name in cards.references.get(code, ()):
            listed.setdefault(name, set()).add(mid)
        for group in groups:
            products.setdefault((group, ranks[mid]), set()).add(mid)
    named = {mid: listed[base] for mid, code in cards.md.items() if (base := cards.art.get(code, code)) in listed}
    return series, ranks, named, products


SERIES, XYZ_RANKS, XYZ_LISTED, XYZ_PRODUCTS = xyz_classes(_catalogue)
PRINTED = {mid: _catalogue.stats[_catalogue.art.get(code, code)][:4]
           for mid, code in _catalogue.md.items() if _catalogue.art.get(code, code) in _catalogue.stats}


def comparison_traits(stats):
    """The high bytes of the Level column can contain Pendulum Scales."""
    _,attribute,race,level,attack,defence = stats[:6]
    return attribute,race,level & 255,attack,defence


MONSTER_TRAITS = {mid:comparison_traits(_catalogue.stats[_catalogue.art.get(code,code)])
                  for mid,code in _catalogue.md.items()
                  if mid in PRINTED and PRINTED[mid][0] & 1 and mid not in EXTRA_MONSTERS}
NORMAL_TRAITS = {mid:traits for mid,traits in sorted(MONSTER_TRAITS.items())
                 if PRINTED[mid][0] == 0x11 and _catalogue.md[mid] not in _catalogue.art}


def counter_classes(cards, monsters):
    """Match artworks to one printed permission. Use a stable witness
    for each counter and Level, independently of any player's deck."""
    allowed, samples = {}, {}
    for mid,code in sorted(cards.md.items()):
        base = cards.art.get(code,code)
        if base in cards.counter_permits:
            allowed[mid] = cards.counter_permits[base]
            if mid in monsters and code == base:
                for kind in allowed[mid]:
                    samples.setdefault((kind,monsters[mid][2]),mid)
    return allowed, samples


COUNTER_TYPES, COUNTER_SAMPLE = counter_classes(_catalogue, MONSTER_TRAITS)
FUSION_GROUPS = {}
for _mid, (_kind, _attribute, _race, _level) in sorted(PRINTED.items()):
    if _kind & 0x41 == 0x41 and _catalogue.md[_mid] not in _catalogue.art:
        for _group in SERIES.get(_mid, ()):
            FUSION_GROUPS.setdefault(_group, set()).add(_mid)
_uses = {}
for fusion, material in _catalogue.materials:
    if fusion in _by_code:
        _uses.setdefault(material, set()).add(_by_code[fusion])
FUSIONS = {mid: tuple(sorted(_uses[base])) for mid, code in _catalogue.md.items()
           if (base := _catalogue.art.get(code, code)) in _uses}


def referenced_fusions(cards, uses):
    """Only a single named material provides an unambiguous class."""
    out = {}
    for mid, code in cards.md.items():
        refs = cards.references.get(cards.art.get(code,code), ())
        if len(refs) == 1:
            material, = refs
            if material in uses:
                out[mid] = tuple(sorted(uses[material]))
    return out


def referenced_monsters(cards, by_code, monsters):
    """Index only unambiguous references to a different Main Deck monster."""
    out = {}
    for mid,code in cards.md.items():
        original = cards.art.get(code,code)
        refs = cards.references.get(original,())
        if len(refs) != 1:
            continue
        name, = refs
        name = cards.art.get(name,name)
        if name != original and by_code.get(name) in monsters:
            out[mid] = by_code[name]
    return out


REFERENCED_FUSIONS = referenced_fusions(_catalogue, _uses)
REFERENCED_MONSTERS = referenced_monsters(_catalogue, _by_code, MONSTER_TRAITS)
_names = {(code, z): name for code, name, *zones in _catalogue.material_names for z in zones}
MATERIAL_ZONES = {(mid, z): tuple(sorted(_uses[name])) for mid, code in _catalogue.md.items() for z in range(17)
                  if (name := _names.get((_catalogue.art.get(code, code), z))) in _uses}
del _by_code, _uses, _names
MONSTER, TRAP, LARGE = FILLER["m"], FILLER["b"], FILLER["extra"]
FILLERS = set(FILLER.values())


def level_classes(cards):
    """Represent each available Level in the same class as a normal
    placeholder, for numeric costs constrained by a possible deck search."""
    out = {}
    for mid, code in sorted(cards.md.items()):
        kind, _, race, level, *_ = cards.stats[code]
        if kind == 0x11 and 1 <= level <= 12:
            out.setdefault((race, level), mid)
    return {mid: {level: out[race, level] for level in range(1, 13) if (race, level) in out}
            for mid in FILLERS if (race := cards.stats[cards.md[mid]][2])}


LEVEL_CLASSES = level_classes(_catalogue)


def fusion_levels(cards):
    """Represent each possible Fusion Level by a catalogue entry.
    Prefer a non-effect monster and exclude alternate illustrations."""
    choices = {}
    for mid, code in cards.md.items():
        kind, _, _, level, *_ = cards.stats[code]
        if code not in cards.art and kind in (0x41, 0x61) and level:
            choices.setdefault(level, []).append((kind, mid))
    return {level: min(group)[1] for level, group in choices.items()}


FUSION_LEVELS = fusion_levels(_catalogue)
DISTINCT_MONSTER = next((mid for mid in LEVEL_CLASSES.get(MONSTER, {}).values() if mid != MONSTER), None)
del _catalogue
SPELL, FIELD_SPELL, RAISED = (
    13,
    2,
    {4, 5, 27, 28, 29, 30, 31, 38, 40, 47, 52, 53},
)  # kinds and an icon of the engine's: a Spell, a Field Spell, monsters that are only Special Summoned
SYSTEM = 1000  # texts below it are the client's own, the others a card's (its line << 16 | its number)

# Where the engine keeps what no call of its own tells or changes, for the one duel.dll that engine.py knows (DLL_SIZE)
IDS, LOW, HIGH = 7148, d.LOW, d.HIGH  # the cards' numbers by unique id; what of the memory changes in a duel
SLOTS = {
    HAND: (484, 4032),
    DECK: (964, 4512),
    EXTRA: (1444, 4992),
    GRAVE: (2044, 5592),
    OUT: (2644, 6192),
}  # a pile's cards, four bytes each, by player
NODES = 11244  # where the engine's records begin: what lasts on a card or a player, materials (land.py)
NEGATED, ATTACK, DEFENSE, LEVEL, SEVERAL = (1028, 1027), 1047, 1048, 1050, 0xF07B30  # numbers of such records; where the ones of some counters stand
FACES = 3244, 6792  # how each banished card lies, two bytes, by player
LOTS = 15356  # the state its random numbers come from, which goes on with every step
PENDING_PHASE = 22290  # pending transition after a response to the end of Main Phase 1
PHASE_TIMING = (15448, 15460)  # associated trigger flags in this engine build
PHASE_REQUEST, PHASE_DESTINATION = 15608, 23596  # first response window before either player acts
BATTLE_EXIT_FLAG, BATTLE_DESTINATION = 15468, 15516  # pending exit at the end of the Battle Phase
TIMES, PLUS = 0x343FD, 0x269EC3  # the next one: so many times that state and so much more

PLACES = 2 * 3548  # so far the memory holds what lies where, for one player after the other
AHEAD = "opens", "forced", "pendulum", "cost_slots"  # what the real duel does not say before a choice has begun


def card_slots(low, uid, identity):
    """Addresses of actual field and pile entries for a card. Effect
    records can start with identical bytes but do not refer to this UID."""
    if not uid or identity == b"\x00\x00":
        return
    pos = 0
    while (pos := low.find(identity, pos, PLACES)) >= 0:
        within = pos % 3548
        if (pos % 4 == 0 and low[pos + 3] == uid >> 1 and low[pos + 2] & 1 == uid & 1
                and (484 <= within < 3244 or 92 <= within < 456 and (within - 92) % 28 == 0)):
            yield pos
        pos += 1


class Lost(Exception):
    pass


class Drawn(Exception):
    """A card that was known has come out of a deck, and by the log it is not the one that came."""

    def __init__(self, uid, card, row):
        super().__init__("card %d drawn for %d" % (uid, card))
        self.uid, self.card, self.row = uid, card, row


class Off(Exception):
    def __init__(self, want, got, raw):
        super().__init__("%s for %s" % (got, want))
        self.want, self.got, self.raw = want, got, raw


ERRORS = Lost, Drawn, Off, ValueError, IndexError, KeyError, TypeError, StopIteration, OSError
# what a way that leads nowhere may raise, or a state the engine or the rules were not made for


class First:
    """In place of a random number generator: always the first."""

    choice = staticmethod(lambda xs: xs[0])
    randrange = staticmethod(lambda n: 0)
    sample = staticmethod(lambda xs, k: list(xs)[:k])
    random = staticmethod(lambda: 0.9)


FIRST = First()


class Mine(d.Seat):
    """My seat in the shadow. What Master Duel shows only once a choice has begun is looked for when the shadow has come to the real duel's question,
    not at each request on the way there."""

    def ahead(self, frame, facts):
        return {}


class Point:
    """A state to come back to: the engine's memory, what the seat has been told, how far the log is matched, the open question."""

    __slots__ = (
        "low",
        "high",
        "mind",
        "cursor",
        "waiting",
        "ways",
        "n",
        "why",
        "names",
        "next",
        "here",
        "mark",
        "fails",
        "first",
        "cost",
        "done",
        "offer",
        "nomination",
        "disclosure",
        "rigged",
        "no",
        "came",
        "applied",
    )

    def __init__(self):
        self.applied = None
        self.nomination = None
        self.disclosure = None

    def count_response(self, calls, stats):
        """Measure distinct paths actually entered from this checkpoint.
        Revisiting the same answer is free. This never prunes a branch."""
        answer = tuple(map(tuple, calls))
        if self.applied is None:
            self.applied = {answer}
            stats["decision_points"] += 1
        elif answer not in self.applied:
            if len(self.applied) == 1:
                stats["branched_points"] += 1
            self.applied.add(answer)
            stats["alternate_responses"] += 1

    def looks(self):
        b = bytearray(self.low)
        b[15356:15360] = b[15636:15640] = bytes(4)
        return hash((bytes(b), self.high))  # but for what only counts the calls


class Fail:
    """A way that did not lead on: the row it came to, what the engine did there, the questions since my last answer and what was tried of each."""

    __slots__ = ("row", "off", "path", "ns", "text")

    def __init__(self, row, off, path, text):
        self.row, self.off, self.path, self.ns, self.text = row, off, path, [p.n for p in path], text


def differ(x, y, at=""):
    """Where two requests differ, numbers in the paths left out."""
    if type(x) is not type(y) and not (isinstance(x, (int, float)) and isinstance(y, (int, float))):
        return [(at, x, y)]
    if isinstance(x, dict):
        return [z for k in sorted({*x, *y}, key=str) for z in (differ(x.get(k), y.get(k), "%s.%s" % (at, k)))]
    if isinstance(x, list):
        if len(x) != len(y):
            return [(at + "#", x, y)]
        return [z for i, (p, q) in enumerate(zip(x, y)) for z in differ(p, q, at + "[]")]
    return [] if x == y else [(at, x, y)]


def alike(x):
    """The cards of a Pendulum Summon's second list come in the order of the list."""
    return dict(x, cards=sorted(x["cards"])) if isinstance(x, dict) and "cards" in x else x


def plain(said, room=True):
    """A request without what only the engine's own numbers make different, its list in the order of what the rows say."""
    f, x = json.loads(json.dumps(said["frame"])), json.loads(json.dumps(said["facts"]))
    if (f["window"] == "RunList" and f["subtype"] == 143
            and (f.get("selection") or {}).get("declaration") == "monster"
            and f["selection"]["count"] != len(monster_names())):
        # Only normalize a fully verified older enumeration. An
        # arbitrary subset or modified row remains a mismatch.
        old = previous_monster_names()
        if (f["selection"]["count"] == len(f["choices"]) == len(old)
                and all(r == dict(api="list", args=[i], card_id=mid, text_id=0)
                        for i, (mid, r) in enumerate(zip(old, f["choices"])))
                and x.get("texts") == [[0, 0]] * len(old)):
            legal = frozenset(monster_names())
            f["choices"] = [r for r in f["choices"] if r["card_id"] in legal]
            f["selection"]["count"] = len(f["choices"])
            x["texts"] = [[0, 0]] * len(f["choices"])
    [x.pop(k, None) for k in ("log", "cost_prompt", "throws", "damage_steps", "battle_steps", "pile_refs", "back_refs", "inspections",
                              "level_changes", "race_changes", "coin_marks", "grave_marks", "deck_resets", *AHEAD)]
    if f.get("selection"):
        f["selection"]["picked"] = len(f["selection"].get("picked") or ())
        x.pop("log_at", None)
        f.pop("gate", None)
    ask = x.get("ask") or [""]
    if ask[0] == "RunDialog":
        x["ask"] = ask[:3] + ask[3:] * (ask[1] == 4)
    if ask[:2] == ["RunDialog", 4]:
        x.pop("asking", None)
    if ask[0] == "WaitInput":
        x["ask"] = ask[:2] + ([] if ask[1] >= 7 else ask[2:])
    if room:  # what a room does not send
        for r in x["field"]:
            r.pop("effects", None)
        x["texts"] = [t[:1] for t in x.get("texts", ())]
    x["players"] = d.effect_keys(x["players"])
    x.pop("said", None)
    x.pop("notice", None)
    x["zones"] = x.get("zones", 0) & 0x7FFFFFFF if ask[:2] == ["RunDialog", 10] or ask[0] == "WaitInput" else 0
    if f["window"] == "RunList":
        for r in f["choices"]:
            r.pop("args", None)
        f["choices"].sort(key=lambda r: json.dumps(r, sort_keys=True))
    return f, x


def goes_on(q, r):
    """Whether r is the same question asked on: another card is picked, the stance after the zone, the line after whether an effect is used."""
    if r["facts"]["log"] or q.get("row") is None:
        return False
    a, b, row = q["facts"]["ask"], r["facts"]["ask"], q["frame"]["choices"][q["row"]]
    return (
        row["api"] == "pick"
        if a == b
        else a[:2] == ["WaitInput", 7]
        and b[:2] == ["RunDialog", 10]
        and a[2] == b[3] & 0xFFFF
        or a[:3] == ["RunDialog", 3, d.UNUSED]
        and b[:2] == ["RunDialog", 6]
        and row["args"] == [1]
    )
