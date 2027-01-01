"""The native FusionSpell menus for a confirmed, fixed material count."""

from collections import Counter
from typing import NamedTuple

from ..md.request import FUSED, FUSION, words
from ..md.view import BANISHED, DECK, EXTRA_DECK, GRAVE, HAND, place
from ..md.seat import lookup
from . import wire
from .selection import deck_sequences

SUMMON_DESCRIPTION = 1169  # shared FusionSpell.CreateSummonEffect description
FUSION_TYPE = 0x40
MATERIAL = 511


class Proof(NamedTuple):
    link: int
    source: tuple
    monster: int
    turn: int
    size: int
    picks: tuple


def accepted(t, now, reader, facts):
    """Advance the group only on a matching client receipt."""
    if not now or "fusion_size" not in now.data or not reader.series:
        return None
    series = reader.series
    size = now.data["fusion_size"]
    link = facts["resolving"]
    source = t.chain_cards.get(link)
    if (not source or source[:3] != t.running_link or t.applied_link != link
            or series["key"] != (link,FUSED)):
        return None
    proof = Proof(link,source,series["monster"],reader.turn,size,tuple(series["picks"]))
    if size == 0:
        return proof if not proof.picks else None
    old = t.fusion_proof
    if old and old[:4] == proof[:4] and old.size in (0,size) and old.picks == proof.picks[:-1]:
        return proof
    return None


def step(t, reader, now, facts):
    """Zero means the extra deck list. A positive number is the exact
    group size displayed by MD, never the count of available candidates.
    """
    link = facts.get("resolving")
    if (t.conversion_version < 12 or not link or not reader.piece
            or not now.semantic or now.data.get("typed_group")):
        return None
    active = [x for x in facts.get("chain", ()) if x["number"] == link]
    if len(active) != 1:
        return None
    source, = active
    player = now.data["me"]
    if (source.get("state") != 1 or source.get("player") != player
            or t.system_description(source.get("card",0), source.get("effect",0)) != SUMMON_DESCRIPTION):
        return None
    said = facts.get("said") or {}
    if reader.piece["fusion"] and words(said) == FUSION:
        if all(api == "list" and slot and slot[:2] == (player, EXTRA_DECK) and t.kind(code) & FUSION_TYPE
               for _,_,code,_,slot,api,_ in now.semantic):
            return 0
        return None
    prior,proof = reader.series,t.fusion_proof
    if (not proof or proof.link != link or proof.turn != reader.turn or proof.source != t.chain_cards.get(link)
            or proof.source != (player,source["zone"],t.code(source["card"]),source["effect"])
            or t.resolving != t.applied_link or t.resolving != link or link in t.disabled or link in t.negated
            or not prior or reader.piece.get("going") is not prior or prior["key"] != (link,FUSED)
            or proof.monster != prior["monster"] or proof.picks != tuple(now.chosen)
            or not t.kind(prior["monster"]) & FUSION_TYPE or prior["picks"] != now.chosen
            or not all(api in ("list","target") for _,_,_,_,_,api,_ in now.semantic)):
        return None
    mix = said.get("mix") or []
    if (said.get("text") != 1 or len(mix) != 2 or mix[0] != [1,FUSED[0]]
            or len(mix[1]) != 2 or mix[1][0] != 8 or type(mix[1][1]) is not int):
        return None
    size = mix[1][1]
    if not 2 <= size <= 255 or len(now.chosen) >= size or proof.size not in (0,size):
        return None
    if facts.get("log") or len(now.semantic) != len(now.data["actions"]):
        return None
    seen = set()
    for _,slot,code in now.chosen:
        if slot is not None:
            seen.add(tuple(slot))
    for action, (_, _, code, _, slot, _, _) in zip(now.data["actions"], now.semantic):
        if not code or t.code(action["card_id"]) != code:
            return None
        if slot is None:
            if not action.get("own_deck_candidate"):
                return None
        elif (slot[0] not in (0,1) or slot[1] in (HAND,EXTRA_DECK) and slot[0] != player
              or slot[1] not in (HAND,GRAVE,BANISHED,EXTRA_DECK) and (not 0 <= slot[1] < 7 or slot[2])
              or tuple(slot) in seen):
            return None
        else:
            if slot[1] in (GRAVE,BANISHED,EXTRA_DECK):
                at = t.slots.get(tuple(slot))
                location = {GRAVE:wire.GRAVE, BANISHED:wire.REMOVED, EXTRA_DECK:wire.EXTRA}[slot[1]]
                if not at or at[:2] != (t.player(slot[0]),location) or not matches(t,code,at):
                    return None
            elif slot[0] != player:
                obj = t.field.on(*slot[:2])
                if not obj or not obj.position & wire.OPEN or obj.code != code:
                    return None
            seen.add(tuple(slot))
    return size


def matches(t, code, address):
    """Verify the exact native object, preserving MD indices for the reverse map."""
    p,z,i,pos = address
    if p not in (0,1) or (p != t.player(t.me) and not pos & wire.OPEN):
        return False
    if z == wire.MZONE:
        obj = t.field.on(t.player(p),i) if 0 <= i < 7 else None
    elif z in (wire.HAND,wire.GRAVE,wire.REMOVED,wire.EXTRA):
        pile = t.field.piles[p,z]
        obj = pile[i] if 0 <= i < len(pile) else None
    else:
        return False
    return bool(obj and obj.code == code and t.field.place(obj) == address)


def materials(question, rows, cards, previous):
    """All picks, including forced picks, are native SelectUnselect.
    The selected subset is reported for context; no undo action is offered.
    """
    q = question
    size = q.now.data["fusion_size"]
    if not rows or q.leave is not None or q.finish is not None:
        raise ValueError("unexpected controls for fixed fusion materials")
    shown = []
    for index, slot, code in q.now.chosen:
        at = previous.get((index,slot,code)) or previous.get((slot,code))
        if not at or slot is not None and q.tell.slots.get(tuple(slot)) != at:
            raise ValueError("lost earlier fusion material address")
        shown.append((q.base(code), *at))
    seen = set()
    for code,p,z,i,pos in [*cards,*shown]:
        if p not in (0,1) or not code or p != q.me and z not in (wire.MZONE,wire.GRAVE,wire.REMOVED):
            raise ValueError("unknown fusion material")
        if z == wire.DECK:
            continue
        if (p,z,i) in seen:
            raise ValueError("conflicting fusion material addresses")
        if not matches(q.tell,code,(p,z,i,pos)):
            raise ValueError("fusion material changed")
        seen.add((p,z,i))
    if len(shown) > 1 and all(x[1:3] == (q.me,wire.HAND) for x in shown):
        # The original opening hand is dealt from the end of the
        # engine's registration order. A shuffled hand loses that proof.
        pile = q.tell.field.pile(q.tell.me, HAND)
        if all(x[3] < len(pile) and pile[x[3]].enabled_at for x in shown):
            shown.sort(key=lambda x: pile[x[3]].enabled_at, reverse=True)
    shown = deck_sequences(shown,q.me,sum(x[1:3] == (q.me,wire.DECK) for x in cards))
    q.say(wire.SELECT_UNSELECT_CARD,
          bytes([q.me,0,0,size,size,len(rows)]) + q.shown(cards) + bytes([len(shown)]) + q.shown(shown),
          0 if shown else MATERIAL)
    return lambda r: (rows[q.picked(r,1,1,len(rows))[0]], ())


def payment(t, start):
    """Reconstruct a complete, already public payment before emitting its moves.

    The native procedure confirms concealed materials, highlights the public
    ones, then sends the group to the graveyard. MD can show the placement
    question between those moves and the actual summon.
    """
    link = t.resolving
    if (t.conversion_version < 12 or not link or t.applied_link != link
            or link in t.disabled or link in t.negated or not t.running_link
            or not t.field or t.shown_selection or t.attached):
        return False
    actor = t.chain_cards.get(link)
    prior = next((r for r in reversed(t.rows[:start]) if r[0] != "Idle"), None)
    if (not actor or actor[:3] != t.running_link or type(actor[3]) is not int
            or prior and (prior[:4] != ["ChainStep",actor[0]*257,actor[1],0] or t.code(prior[4]) != actor[2])):
        return False
    if lookup()[0].get("system",{}).get(str(actor[2]),{}).get(str(actor[3])) != SUMMON_DESCRIPTION:
        return False
    p = actor[0]
    grave = t.field.pile(p, GRAVE)
    first = len(grave)
    end = start
    while end < len(t.rows) and t.rows[end][:2] == ["CardMove",0]:
        _,_,src,dst,mid = t.rows[end]
        if (src & 1 != p or not t.code(mid)
                or dst != (1<<14 | (first+end-start)<<6 | GRAVE<<1 | p)):
            return False
        end += 1
    if end-start < 2:
        return False
    if end == len(t.rows):
        placing = t.facts.get("placing") or {}
        result = t.code(placing.get("card",0))
        if (t.me != p or not placing.get("seen") or (placing.get("at") or [])[:2] != [p,EXTRA_DECK]
                or not t.kind(t.code(placing.get("card",0))) & FUSION_TYPE):
            return False
    else:
        move = t.rows[end]
        result = t.code(move[4])
        if (move[:2] != ["CardMove",3<<16] or place(move[2])[:2] != (p,EXTRA_DECK)
                or place(move[3])[0] != p or place(move[3])[1] >= 7 or place(move[3])[2]
                or not t.kind(t.code(move[4])) & FUSION_TYPE
                or t.rows[end+1:end+2] != [["RunSpSummon",move[3],0,0,move[4]]]):
            return False
    hand = list(t.field.pile(p,HAND))
    anchors = t.hand_order.get(p,{})
    if anchors:
        if (set(anchors) != set(range(len(hand))) or set(anchors.values()) != set(hand)
                or len(set(hand)) != len(hand)):
            return False
        hand = [anchors[i] for i in range(len(hand))]
    deck = t.field.pile(p,DECK)
    ordered, visible, hidden = [], [], []
    for i in range(start,end):
        _,_,src,_,mid = t.rows[i]
        code = t.code(mid)
        _,zone,index = place(src)
        if zone == HAND and not src >> 14 and index < len(hand):
            obj = hand.pop(index)
            if obj.code not in (0,code) or p in t.display_slots:
                return False
            at = t.field.place(obj)
            hidden.append((code,*at[:3]))
        elif zone == DECK and src == (p | DECK<<1):
            if len(deck) <= len(hidden) or any(x.code or x.position & wire.OPEN for x in deck):
                return False
            obj = None
            at = (t.player(p),wire.DECK,len(hidden),8)
            hidden.append((code,*at[:3]))
        elif zone < 7 and not index and src >> 14 & 1:
            obj = t.field.on(p,zone)
            if not obj or obj.code != code or not obj.position & wire.OPEN or obj.under:
                return False
            at = t.field.place(obj)
            visible.append(at)
        else:
            return False
        ordered.append((at[1],at[2],i,obj))
    if (not hidden or len({row[2] for row in hidden}) != 1
            or len(set(visible)) != len(visible) or len(visible) > 1):
        return False
    if p == t.me:
        proof = t.fusion_proof
        if (not proof or proof.link != link or proof.source != actor or proof.monster != result
                or proof.turn != t.board.get("turn")
                or proof.size != end-start or len(proof.picks) != proof.size):
            return False
        deck_address = (t.player(p), wire.DECK)
        selected = Counter()
        for _,slot,code in proof.picks:
            at = deck_address if slot is None else t.slots.get(tuple(slot))
            if slot is not None:
                if not at or slot[0] != p or at[0] != t.player(p):
                    return False
                if slot[1] == HAND:
                    if at[1] != wire.HAND:
                        return False
                elif not (0 <= slot[1] < 7 and slot[2] == 0 and at[1:3] == (wire.MZONE,slot[1])):
                    return False
            selected[code,at] += 1
        actual = Counter((t.code(t.rows[i][4]),t.field.place(obj) if obj else deck_address) for _,_,i,obj in ordered)
        if actual != selected:
            return False
    deck_only = hidden[0][2] == wire.DECK
    if deck_only and visible:
        return False
    md_order = list(t.observed_order(p,GRAVE))
    if len(md_order) != first or set(md_order) != set(grave):
        return False
    if not deck_only or t.me != p:
        # Use synthetic deck indices just as for a public group display.
        # No pre-shuffle position is available from either seat.
        t.say(wire.CONFIRM_CARDS, "3B"+"I3B"*len(hidden), 1-t.player(p),0,len(hidden),
              *(v for item in hidden for v in item))
    for at in visible:
        t.say(wire.BECOME_TARGET,"5B",1,*at)
    serial = t.pile_serial
    added = {}
    for _,_,i,obj in sorted(ordered):
        t.CardMove(i,*t.rows[i][1:],top=obj)
        added[i] = grave[-1]
        # Only the SDK address changed. An MD grave reference still
        # counts public arrivals in the original event order.
        grave[-1].arrival = serial + i-start + 1
    t.field.promoted[t.player(p),wire.GRAVE] = md_order + [added[i] for i in range(start,end)]
    t.skip = end
    t.fusion_proof = None
    return True
