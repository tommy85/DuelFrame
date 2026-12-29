"""Identify a generated Token before it enters a zone.

An instance outside the original deck can already have a public name in
the rules engine while the room table has no row for it yet. The opening
and the public link must agree at the exact same placement question.
"""
import json
from functools import lru_cache

from ..cards import Cards

TOKEN = 0x4000


@lru_cache(maxsize=1)
def token_names():
    cards = Cards.load()
    return frozenset(i for i, code in cards.md.items() if cards.stats.get(code, (0,))[0] & TOKEN)


def placement(q):
    facts = q.get("facts") or {}
    ask = facts.get("ask") or ()
    if len(ask) != 4:
        return None
    if tuple(ask[:2]) == ("WaitInput", 7):
        uid = ask[2]
    elif tuple(ask[:2]) == ("RunDialog", 10) and type(ask[3]) is int:
        uid = ask[3] & 0xffff
    else:
        return None
    if type(uid) is not int or not 0 < uid <= 0xffff:
        return None
    frame = q["frame"]
    if (frame["window"], frame["subtype"]) != tuple(ask[:2]):
        return None
    board = frame["board"]
    link = facts.get("resolving")
    chain = facts.get("chain", ())
    sources = [r for r in chain if r["number"] == link]
    if (not link or len(sources) != 1 or not sources[0]["card"] or sources[0]["state"] != 1
            or type(sources[0].get("zone")) is not int or sum(r["state"] == 1 for r in chain) != 1
            or sources[0]["player"] != board["my_player"]):
        return None
    return (uid, board["my_player"], board["turn"], board["phase"], link,
            json.dumps(chain, sort_keys=True))


def missing(q, me, dealt):
    facts = q.get("facts") or {}
    if facts.get("placing") != dict(card=0, at=None, seen=False):
        return None
    key = placement(q)
    if key and key[1] == me == (key[0] & 1) and key[0] >> 1 > dealt[me] > 0:
        return key
    return None


def generated(shadow, calculated, observed):
    """For comparison only. Every other field is checked as usual."""
    if not (observed.get("facts") or {}).get("placing") or not shadow.room:
        return None
    key = missing(observed, shadow.me, shadow.e.dealt)
    if not key or placement(calculated) != key:
        return None
    placing = calculated["facts"].get("placing") or {}
    card = placing.get("card")
    if (type(card) is int and placing == dict(card=card, at=None, seen=False)
            and card in token_names()):
        return card
    return None


def named(q, proof):
    """Return a service-only copy. The seat recording stays untouched."""
    key, card = proof
    facts = q["facts"]
    if (not key or placement(q) != key or facts.get("placing") != dict(card=0, at=None, seen=False)
            or type(card) is not int or card not in token_names()):
        raise ValueError("a different Token placement was observed")
    return dict(q, facts=dict(facts, placing=dict(facts["placing"], card=card)))
