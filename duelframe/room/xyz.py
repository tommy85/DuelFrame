"""Correlate a visible Xyz host choice with the effect that asked for it."""
from __future__ import annotations

from typing import NamedTuple

from ..md.request import DETACHED, SCALES, XYZ
from ..md.view import ACTIVATE, DETACH
from . import wire
from .scripts import scripts

FROM_HOST = 532  # HINTMSG_DEATTACHFROM in the core's script constants


def registered_source(line, at, running):
    zone, _ = line
    places = {"FZONE":(12,), "PZONE":SCALES, "MZONE":range(7), "SZONE":range(7,12)}
    return at[1] in places.get(zone, ()) and tuple(at[:2]) != running[:2]


class Detach(NamedTuple):
    at: tuple
    mid: int
    link: int
    origin: tuple
    start: int


def from_effect(question, code, at):
    """Only called after resolving_description verified the public handler."""
    t, f = question.tell, question.facts
    if (t.conversion_version >= 2 and getattr(question.convert, "applying", {}).get(str(code)) == [FROM_HOST, DETACH]
            and type(f.get("log_at")) is int and f["log_at"] >= 0):
        origin = t.chain_cards[t.resolving]
        active = [r for r in f["chain"] if r["number"] == t.resolving and r["state"] == 1]
        if (len(active) == 1 and len(origin) == 4
                and type(origin[3]) is int and type(active[0].get("effect")) is int
                and active[0]["effect"] == origin[3]):
            return Detach(tuple(at), f["asking"]["card"], t.resolving, origin, f["log_at"] + len(f["log"]))


def choose_host(proof, now, facts, reader, convert, teller):
    """A confirmed, resolving effect selects a host before its material.

    MD uses one caption for both prompts. The previous accepted answer,
    the source's public application and the two script hints distinguish
    this from a single cost or the core detaching a material directly.
    """
    data = now.data
    me = data.get("me")
    if (proof is None or (data.get("prompt"), data.get("subtype")) != ("WaitInput", 8)
            or facts.get("said") != dict(text=DETACHED, mix=[]) or facts.get("activating") or facts.get("locked")
            or now.rule is not None or data.get("selection") or data.get("goes_on") or data.get("typed_group")
            or me != teller.me or teller.conversion_version < 2 or not reader.yes or not convert.last):
        return False
    link = facts.get("resolving")
    if (type(link) is not int or link <= 0 or link != teller.resolving or teller.applied_link is not None
            or link != proof.link or facts.get("log_at") != proof.start
            or teller.chain_cards.get(link) != proof.origin
            or not teller.running_link or link in teller.disabled or link in teller.negated
            or teller.running_link != teller.chain_cards.get(link, ())[:3]):
        return False
    active = [r for r in facts["chain"] if r["number"] == link or r["state"] == 1]
    if len(active) != 1:
        return False
    source, = active
    if (source["number"] != link or source["state"] != 1
            or type(proof.origin[3]) is not int or type(source.get("effect")) is not int or source["effect"] != proof.origin[3]
            or (source["player"], source["zone"], teller.code(source["card"])) != teller.running_link):
        return False
    msg, op, number, at = convert.last
    code = convert.about
    if (msg != wire.SELECT_EFFECTYN or op != ACTIVATE or not code or number != teller.cards.idx(code)
            or not isinstance(at, (tuple,list)) or len(at) != 3 or any(type(x) is not int for x in at)
            or at[0] != me or not 0 <= at[1] < 13 or at[2]
            or tuple(at) != proof.at or convert.applying.get(str(code)) != [FROM_HOST, DETACH]):
        return False
    line = scripts().get("solving",{}).get(str(code))
    if not line or not registered_source(line,at,teller.running_link):
        return False
    ask = facts.get("ask")
    if (not isinstance(ask, list) or len(ask) != 4 or ask[:2] != ["WaitInput",8]
            or type(ask[2]) is not int or ask[2] != proof.mid or teller.code(ask[2]) != code or ask[3] != -1
            or facts.get("log") != [["CardHappen", me + 2 * at[1], ask[2], 0, ask[2]]]):
        return False
    current = [c for c in data["cards"] if (c["player"],c["locate"],c["index"]) == tuple(at)]
    if len(current) != 1 or current[0]["card_id"] != ask[2] or current[0].get("face_up") is not True:
        return False
    actor = teller.field.on(me, at[1])
    if not actor or actor.code != code or not actor.position & wire.OPEN:
        return False
    if len(now.semantic) != len(data["actions"]):
        return False
    seen = set()
    for row, semantic in zip(data["actions"], now.semantic):
        args = row.get("args")
        if (row.get("api") != "target" or not isinstance(args, (tuple,list)) or len(args) != 4
                or any(type(x) is not int for x in args) or args[0] != me or not 0 <= args[1] < 7
                or args[1] in seen or tuple(args[2:]) != (0,12) or row.get("text_id") != 0):
            return False
        z = args[1]
        seen.add(z)
        host = teller.field.on(me,z)
        if semantic != (wire.SELECT_CARD,0,teller.code(row.get("card_id",0)),None,(me,z,0),"target",tuple(args)):
            return False
        copies = [c for c in data["cards"] if (c["player"],c["locate"],c["index"]) == (me,z,0)]
        if (not host or not host.under or not host.position & wire.OPEN or not teller.kind(host.code) & XYZ
                or len(copies) != 1 or copies[0].get("face_up") is not True
                or type(copies[0].get("overlay")) is not int or copies[0]["overlay"] != len(host.under)
                or copies[0]["card_id"] != row.get("card_id") or teller.code(copies[0]["card_id"]) != host.code):
            return False
        stacks = [s.get("under") for s in facts["field"] if s.get("at") == [me,z]]
        if (len(stacks) != 1 or not isinstance(stacks[0],list) or len(stacks[0]) != len(host.under)
                or any(type(mid) is not int or mid < 0 or (mid and not teller.code(mid))
                       or (mid and obj.code and teller.code(mid) != obj.code)
                       for mid,obj in zip(stacks[0],host.materials()))):
            return False
    return bool(seen)


def material_place(teller, facts, row, code):
    """Resolve a shown material to its host and zero-based YGOPro position."""
    slot = row.get("material_slot")
    if (not isinstance(slot,(tuple,list)) or len(slot)!=3 or any(type(v) is not int for v in slot)
            or row.get("api") not in ("list","pick") or row.get("candidate_slot") is not None
            or row.get("candidate_pile") is not None or row.get("own_deck_candidate")
            or not code or teller.code(row.get("card_id",0)) != code):
        raise ValueError("invalid public material row")
    player,zone,depth = slot
    if player not in (0,1) or not 0 <= zone < 7 or not 1 <= depth <= 255:
        raise ValueError("invalid material position")
    host = teller.field.on(player,zone)
    stacks = [r.get("under") for r in facts["field"] if r["at"] == [player,zone]]
    if (host and not host.position & wire.OPEN and player==teller.me
            and stacks==[None] and (facts.get("ask") or [])[:2]==["RunList",player]
            and depth<=len(host.under)):
        # A set host retains its material objects. Bind only an explicitly
        # named row at its original address in this seat's list.
        material=host.materials()[depth-1]
        if material.code==code and material.position & wire.OPEN:
            return teller.field.place(material)
    if (not host or not host.position & wire.OPEN or len(stacks) != 1 or not isinstance(stacks[0],list)
            or not depth <= len(stacks[0]) == len(host.under)
            or stacks[0][depth-1] != row["card_id"]):
        raise ValueError("material list disagrees with its host")
    if host.md_under is not None:
        # A transfer is a permutation of actual cards, even when every
        # title is identical. Validate the visible snapshot before using it.
        materials = host.materials()
        if any(mid and teller.code(mid)!=card.code for mid,card in zip(stacks[0],materials)):
            raise ValueError("material transfer disagrees with the public stack")
        return teller.field.place(materials[depth-1])
    positions = [i for i,x in enumerate(host.under) if x.code == code]
    shown = [i for i,mid in enumerate(stacks[0]) if teller.code(mid) == code]
    if len(positions) != len(shown) or (len(shown)>1 and shown != positions):
        raise ValueError("ambiguous material positions")
    return teller.field.place(host.under[positions[0] if len(positions)==1 else depth-1])


class MaterialList(NamedTuple):
    """One SDK reply is a sequence of concrete row picks followed by one commit."""

    ask: tuple
    start_at: int
    selection: dict
    entries: tuple
    picks: tuple
    used: int

    @classmethod
    def start(cls, q, rows):
        from copy import deepcopy

        selection = q.now.data["selection"]
        items = [(a,s) for a,s in zip(q.actions,q.now.semantic) if a["api"]=="pick"]
        order = tuple(q.actions[i]["args"][0] for i in rows)
        if (q.now.data["prompt"] != "RunList" or selection.get("multi") is not True or selection.get("picked") != []
                or len(items)!=selection["count"] or not selection["min"]<=len(order)<=selection["max"]
                or not order or len(set(order)) != len(order) or any(i not in range(len(items)) for i in order)
                or any(a["args"]!=[i] or s[5:]!=("pick",(i,)) for i,(a,s) in enumerate(items))):
            raise ValueError("unverified material list")
        return cls(tuple(q.facts["ask"]), q.facts["log_at"]+len(q.facts["log"]),
                   dict(selection),deepcopy(tuple(items)),order,1)

    def advance(self, now, facts, teller):
        prefix = list(self.picks[:self.used])
        data = now.data
        if (data["prompt"]!="RunList" or tuple(facts["ask"])!=self.ask
                or data["selection"]!=dict(self.selection,picked=prefix)
                or facts["log_at"]!=self.start_at or facts["log"] or len(data["actions"])!=len(now.semantic)):
            raise ValueError("material selection changed")
        for row, semantic in self.entries:
            if "material_slot" in row:
                material_place(teller,facts,row,semantic[2])
        choices = [(i,row,semantic) for i,(row,semantic) in enumerate(zip(data["actions"],now.semantic))
                   if row["api"]=="pick"]
        expected = ([e for i,e in enumerate(self.entries) if i not in prefix]
                    if self.used < self.selection["max"] else [])
        if [(row,s) for _,row,s in choices]!=expected:
            raise ValueError("material candidates changed")
        submits = [i for i,row in enumerate(data["actions"]) if row["api"]=="multi"]
        if (len(choices)+len(submits)!=len(now.semantic) or len(submits)!=int(self.used>=self.selection["min"])
                or any(data["actions"][i]["args"]!=prefix or now.semantic[i][5:]!=("multi",tuple(prefix))
                       for i in submits)):
            raise ValueError("material commit does not match the selected rows")
        if self.used == len(self.picks):
            return submits[0],None
        index, = [i for i,row,_ in choices if row["args"]==[self.picks[self.used]]]
        return index,self._replace(used=self.used+1)
