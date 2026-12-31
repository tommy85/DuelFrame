"""Translate a standard public Xyz material group into one YGOPro reply."""
from typing import NamedTuple

from ..md.request import CANCEL, EXTRA, LINK, SPECIAL, XYZ
from . import wire
from .scripts import scripts

MATERIAL = 513  # HINTMSG_XMATERIAL
SELECT = 12  # MD Target


def summon_command(said, answer, teller, last):
    """Return the exact accepted Extra Deck special summon command."""
    if not said or not answer or said.get("seq") != answer[0] or not said.get("armed"):
        return None
    frame, k, me = said["frame"], answer[1], teller.me
    if ((frame["window"],frame["subtype"]) != ("WaitInput",2)
            or type(k) is not int or not 0 <= k < len(frame["choices"])):
        return None
    selected = frame["choices"][k]
    args, mid = selected.get("args"), selected.get("card_id")
    if (selected.get("api") == "command" and type(mid) is int and mid > 0
            and isinstance(args,(tuple,list)) and len(args)==4 and all(type(v) is int for v in args)
            and tuple(args[:2])==(me,EXTRA) and args[2]>=0 and args[3]==2):
        # The command's third argument is a menu index. The semantic
        # origin identifies the Extra Deck slot. Match both independently.
        code = teller.code(mid)
        if (code and last and last[3] and last[3][:2] == (me,EXTRA)
                and last == (wire.SELECT_IDLECMD,SPECIAL,code,last[3],None,"command",tuple(args))):
            return me,mid,last[3]


def visible(data, teller, zone, mid, level):
    """Recheck a bare, face-up monster, including after it left the menu."""
    me = teller.me
    same = [c for c in data["cards"] if (c["player"],c["locate"],c["index"]) == (me,zone,0)]
    if len(same) != 1:
        return None
    shown = same[0]
    if (shown["card_id"] != mid or shown["face_up"] is not True or type(shown.get("level")) is not int
            or shown["level"] != level or shown.get("rank") or shown.get("overlay")
            or type(shown.get("turned")) is not bool or data["counts"][me][zone] != 1):
        return None
    obj = teller.field.on(me,zone)
    if obj and obj.code == teller.code(mid) and obj.position == (4 if shown["turned"] else 1) and not obj.under:
        return obj.position


def members(now, facts, teller, host, level, *, first, may_finish=False):
    """Match each visible material to one specific field slot, never by name."""
    data, me = now.data, teller.me
    if (data.get("me") != me or data.get("prompt") != "WaitInput" or data.get("subtype") != 8
            or data.get("selection") or data.get("typed_group") or data.get("joined")
            or facts.get("ask") != ["WaitInput",8,host,4 if may_finish else 2]
            or facts.get("said") != dict(text=385,mix=[])
            or facts.get("resolving") or facts.get("activating") or facts.get("chain") or facts.get("locked")
            or len(now.semantic) != len(data["actions"])):
        return None
    result, back, finish = {}, 0, None
    for i,(row,meaning) in enumerate(zip(data["actions"],now.semantic)):
        if row.get("api") == "finish" and row.get("args") == []:
            if (not may_finish or finish is not None or meaning != (wire.SELECT_CARD,0,0,None,None,"finish",())
                    or row.get("card_id") != 0 or row.get("text_id") != 0):
                return None
            finish = i
            continue
        if row.get("api") == "pass" and row.get("args") == []:
            if (meaning != (wire.SELECT_CARD,CANCEL,0,None,None,"pass",())
                    or row.get("card_id") != 0 or row.get("text_id") != 0):
                return None
            back += 1
            continue
        args = row.get("args")
        if (row.get("api") != "target" or row.get("text_id") != 0 or not isinstance(args,(tuple,list))
                or len(args) != 4 or any(type(x) is not int for x in args)
                or args[0] != me or not 0 <= args[1] < 7 or tuple(args[2:]) != (0,SELECT)):
            return None
        zone = args[1]
        mid = row.get("card_id")
        code = teller.code(mid)
        if (type(mid) is not int or not code or teller.kind(code) & (XYZ | LINK)
                or meaning != (wire.SELECT_CARD,0,code,None,(me,zone,0),"target",tuple(args))):
            return None
        position = visible(data,teller,zone,mid,level)
        if zone in result or position is None:
            return None
        result[zone] = (code,mid,position,i)
    if back != int(first) or (finish is not None) != may_finish:
        return None
    return result,finish


def unrestricted(teller, facts, cards, level):
    """A partial group needs unchanged, unmodified base materials."""
    if facts.get("blocked") != []:
        return False
    for z,code,mid,_ in cards:
        shown = [f for f in facts.get("field",()) if f.get("at") == [teller.me,z]]
        if (len(shown) != 1 or shown[0].get("current_id") != mid or shown[0].get("effects") != []
                or shown[0].get("under") != [] or shown[0].get("trap_form") is not None
                or shown[0].get("negated") is not False or teller.cards.stats[code][3] & 255 != level):
            return False
    return True


class Group(NamedTuple):
    host: int
    at: int
    level: int
    cards: tuple
    low: int
    high: int
    count: int = 0
    used: int = 0

    @classmethod
    def read(cls, q, rows, cards):
        """Use only the literal bounds of an unambiguous standard procedure."""
        t, f, convert = q.tell, q.facts, q.convert
        ask = f.get("ask")
        if (getattr(t,"conversion_version",1) < 2 or not isinstance(ask,list) or len(ask) != 4
                or ask[:2] != ["WaitInput",8] or type(ask[2]) is not int or not ask[2]
                or not getattr(q,"xyz_source",None)
                or type(f.get("log_at")) is not int or f["log_at"] < 0 or f.get("log") != []
                or q.leave is None or q.finish is not None or q.now.chosen or q.now.before
                or q.hint() != MATERIAL or convert.picks or convert.going):
            return None
        host = ask[2]
        code = t.code(host)
        procedure = scripts().get("xyz",{}).get(str(code))
        if (not procedure or not t.kind(code) & XYZ or code != convert.summoned
                or convert.summon != t.cards.idx(code) or not convert.last
                or convert.last[:3] != (wire.SELECT_IDLECMD,SPECIAL,convert.summon)
                or not convert.last[3] or convert.last[3][:2] != (t.me,EXTRA)
                or q.xyz_source != (t.me,host,convert.last[3])):
            return None
        level, low, high = procedure
        if not 2 <= low <= len(rows) == len(cards) <= 7:
            return None
        matches = members(q.now, f, t, host, level, first=True)
        if not matches or len(matches[0]) != len(rows):
            return None
        offered,_ = matches
        items = []
        for k,(name, p, loc, zone, pos) in zip(rows,cards):
            if (p != q.me or loc != wire.MZONE or zone not in offered or not 0 <= k < len(q.actions)
                    or offered[zone] != (name,q.actions[k]["card_id"],pos,k)):
                return None
            items.append((zone,name,q.actions[k]["card_id"],pos))
        if len(items) > low and not unrestricted(t,f,items,level):
            return None
        if len({i[0] for i in items}) == len(rows):
            return cls(host,f["log_at"],level,tuple(items),low,min(high,len(rows)))

    def select(self, picks):
        """Keep the SDK permutation together with the original public identities."""
        if (not self.low <= len(picks) <= self.high or len(set(picks)) != len(picks)
                or any(type(k) is not int or not 0 <= k < len(self.cards) for k in picks)):
            raise ValueError("invalid Xyz material group")
        indices = [*picks, *(i for i in range(len(self.cards)) if i not in picks)]
        return self._replace(cards=tuple(self.cards[i] for i in indices), count=len(picks), used=1)

    def advance(self, now, facts, teller, reader):
        if (facts.get("log_at") != self.at or facts.get("log") != []
                or reader.materials != [item[:2] for item in self.cards[:self.used]]
                or any(visible(now.data,teller,z,mid,self.level) != pos for z,_,mid,pos in self.cards[:self.used])):
            return None
        if len(self.cards) > self.low and not unrestricted(teller,facts,self.cards,self.level):
            return None
        match = members(now,facts,teller,self.host,self.level,first=False,may_finish=self.used>=self.low)
        if not match:
            return None
        offered,finish = match
        remaining = self.cards[self.used:]
        if (not offered or len(offered) != len(remaining)
                or any(zone not in offered or offered[zone][:3] != (code,mid,pos)
                       for zone,code,mid,pos in remaining)):
            return None
        if self.used == self.count:
            return (finish,None) if finish is not None else None
        k = offered[remaining[0][0]][3]
        # The client closes at the maximum. Otherwise it offers an explicit
        # Finish row, which is the only way to submit a shorter chosen group.
        return k, self._replace(used=self.used+1) if self.used+1 < self.high else None
