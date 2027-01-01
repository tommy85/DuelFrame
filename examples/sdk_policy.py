"""Small, deterministic CPU inference example for Agent Ladder and DuelFrame.

Run with SDK 1.9.2 using python -m ladder_sdk check --offline --agent examples/sdk_policy.py
Replace Model with your trained network. Keep encode and the index mapping
identical in your dataset producer and your inference process.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import NamedTuple


class Candidate(NamedTuple):
    code: int
    description: int
    spec: str
    action: str
    phase: str
    finish: bool
    number: int
    place: int
    position: int
    attribute: int
    race: int
    shown_now: bool  # This code was shown. It does not identify a particular copy.


@dataclass(frozen=True)
class Observation:
    prompt: int
    turn: int
    our_turn: bool
    own_lp: int
    their_lp: int
    round_index: int
    reveals: tuple
    candidates: tuple[Candidate, ...]


def encode(state):
    """Copy the SDK's visible information before the board advances."""
    me = state.our_player
    reveals = tuple((r.controller, r.location, r.code) for r in getattr(state,"reveals",()))
    recently_shown = {code for _,_,code in reveals if code}
    candidates = []
    for action in state.actions:
        # Since 1.9.1 this also recognizes a still-bound slot in a shown hand
        # or Extra Deck. An old reveal alone cannot identify a shuffled slot.
        code = state.public_code(action) if hasattr(state,"public_code") else action.code
        candidates.append(Candidate(
            code, action.desc, action.spec, action.act.name, action.phase.name,
            action.finish, action.number, action.place, action.position,
            action.attribute, action.race, code in recently_shown,
        ))
    return Observation(state.msg, state.turn, state.board.turn_player == me, state.lp[me],
                       state.lp[1-me], state.extra["round_index"], reveals, tuple(candidates))


class Model:
    """One score per candidate. These example weights are hand chosen."""

    weights = (3.0, 2.5, 1.0, 0.5, 0.1, 0.05, -2.0)

    def score(self, observation):
        values = []
        for row in observation.candidates:
            features = (
                row.action in ("ATTACK","DIRECT_ATTACK"),
                row.action in ("SUMMON","SPSUMMON"),
                row.phase=="BATTLE" and observation.our_turn,
                row.finish and observation.round_index>0,
                row.action=="ACTIVATE",
                row.shown_now,
                row.action=="CANCEL",
            )
            values.append(sum(w*x for w,x in zip(self.weights,features,strict=True)))
        return values


MODEL = Model()


def choose(state):
    """Return an index in the original current menu, including on later picks."""
    scores = MODEL.score(encode(state))
    if not state.n or len(scores)!=state.n or not all(math.isfinite(x) for x in scores):
        raise ValueError("Model must return one finite score for every legal row")
    return max(range(state.n), key=scores.__getitem__)
