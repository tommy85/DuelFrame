"""Evidence for a submitted, public, cost-free summon trigger."""
from typing import NamedTuple

from . import engine as d


class Trigger(NamedTuple):
    seq: int
    at: int
    turn: int
    phase: int
    player: int
    zone: int
    card: int
    effect: int
    covered: tuple

    def rows(self):
        p,z = self.player,self.zone
        return [["CardHappen",p | z << 1 | 1 << 14,self.card,self.effect << 16,self.card],
                ["ChainSet",p*257,z,1,self.card]]


def submitted(q, player, index):
    """Accept exactly the announced monster's sole optional activation."""
    frame, facts = q["frame"],q.get("facts") or {}
    board = frame["board"]
    choices = frame["choices"]
    log = facts.get("log",())
    if (type(index) is not int or index != 0 or board.get("my_player") != player
            or board.get("turn_player") != player or board.get("phase") not in (2,4)
            or frame.get("window") != "RunList" or frame.get("subtype") != 39
            or frame.get("selection") != dict(min=1,max=1,count=1,multi=False,picked=[])
            or len(choices) != 2 or choices[0].get("api") != "list" or choices[0].get("args") != [0]
            or choices[1].get("api") != "pass" or facts.get("ask") != ["RunList",player,39,0]
            or facts.get("chain") != [] or facts.get("locked") != [] or facts.get("activating")
            or facts.get("resolving") or facts.get("said") != dict(text=403,mix=[])
            or len(log) < 3 or type(facts.get("log_at")) is not int):
        return None
    slot = choices[0].get("candidate_slot")
    mid, text = choices[0].get("card_id"),choices[0].get("text_id")
    if (not isinstance(slot,list) or len(slot) != 3 or slot[0] != player or slot[2] != 0
            or type(slot[1]) is not int or not 0 <= slot[1] < 7
            or type(mid) is not int or not 0 < mid < 65536 or type(text) is not int
            or text & 65535 != mid or not 0 < text >> 16 < 65535):
        return None
    z = slot[1]
    cards = [x for x in board["cards"] if (x["player"],x["locate"]) == (player,z)]
    move, summon, success = log[-3:]
    address = player | z << 1 | 1 << 14
    if (len(cards) != 1 or cards[0]["index"] != 0 or cards[0]["face_up"] is not True
            or cards[0]["card_id"] != mid or board["counts"][player][z] != 1
            or move[:2] != ["CardMove",2 << 16] or move[2] & 63 != player | d.HAND << 1
            or move[3:] != [address,mid] or summon != ["RunSummon",address,0,0,mid]
            or success != ["CutinSuccess",player,0,0,mid]):
        return None
    other = 1-player
    covered = []
    for zone in range(7,d.HAND):
        if board["counts"][other][zone] != 1:
            continue
        occupants = [x for x in board["cards"] if (x["player"],x["locate"]) == (other,zone)]
        if (len(occupants) == 1 and occupants[0]["index"] == 0 and occupants[0]["face_up"] is False
                and occupants[0]["card_id"] == 0):
            covered.append(zone)
    if covered:
        return Trigger(q["seq"],facts["log_at"]+len(log),board["turn"],board["phase"],
                       player,z,mid,(text >> 16)+1,tuple(covered))


class GraveChoice(NamedTuple):
    seq: int
    at: int
    turn: int
    phase: int
    player: int
    zone: int
    source: int
    effect: int
    item: int
    slot: int
    target: int
    count: int

    def rows(self):
        return [["CardLockon", self.player, (self.count-1) << 8 | d.GRAVE, 0, 0],
                ["ChainSet", self.player*257, self.zone, 1, self.source]]

    def activating(self, uid):
        return dict(player=self.player, zone=self.zone, card=self.source, effect=self.effect, uid=uid)


def selected_grave(q, player, index):
    """A single visible, non-top grave card selected during our activation."""
    facts = q.get("facts") or {}
    frame = q["frame"]
    rows = frame["choices"]
    board = frame["board"]
    source = facts.get("activating") or {}
    zone, cid, effect = (source.get(k) for k in ("zone", "card", "effect"))
    if (type(index) is not int or not 0 <= index < len(rows) or board.get("my_player") != player
            or board.get("turn_player") != player or board.get("phase") not in (2, 4)
            or frame.get("window") != "RunList" or frame.get("subtype") != 6
            or frame.get("selection") != dict(min=1, max=1, count=len(rows), multi=False, picked=[])
            or facts.get("ask") != ["RunList", player, 6, 0]
            or facts.get("chain") != [] or facts.get("locked") != [] or facts.get("resolving")
            or source.get("player") != player or type(zone) is not int or not 0 <= zone < 7
            or source.get("now") not in ([player, zone, 0], (player, zone, 0))
            or not all(type(x) is int and 0 < x < 65536 for x in (cid, effect))
            or facts.get("log") != [["CardHappen", 16384 | zone << 1 | player, cid, effect << 16, cid]]
            or type(facts.get("log_at")) is not int):
        return None
    choice = rows[index]
    slot = choice.get("candidate_slot")
    mid = choice.get("card_id")
    count = board["counts"][player][d.GRAVE]
    if (not isinstance(slot, (tuple,list)) or len(slot) != 3 or tuple(slot[:2]) != (player, d.GRAVE)
            or choice.get("api") != "list" or choice.get("args") != [index]
            or type(slot[2]) is not int or not 0 <= slot[2] < count-1 or type(mid) is not int or mid <= 0):
        return None
    visible = {(c["player"], c["locate"], c["index"]):c["card_id"] for c in board["cards"] if c["face_up"]}
    if visible.get(tuple(slot)) == mid and visible.get((player, zone, 0)) == cid:
        return GraveChoice(q["seq"], facts["log_at"]+1, board["turn"], board["phase"], player, zone,
                           cid, effect, index, slot[2], mid, count)


def confirmed_grave(s, q, target):
    """Require the exact two public events from this one recorded reply.
    The two engines can use different UIDs. Compare the visible arrival."""
    p, z = target.player, target.zone
    if (s.e.waiting != ("RunList",p,6,0,p) or s.public.locked
            or not (source := s.uid(p,z,0)) or s.public.activating != target.activating(source)
            or s.card(source) != target.source or not s.e("DuelGetCardFace",p,z,0) & 255):
        return None
    pile = s.pile(p,d.GRAVE)
    items = s.items()
    if (len(pile) != target.count or not (uid := pile[target.slot]) or target.item >= len(items)
            or tuple(items[target.item][:3]) != (target.target,uid,d.GRAVE)
            or not (stay := s.seat.stays.get(uid)) or stay[1:] != (p,d.GRAVE,target.target)):
        return None
    events = []
    prompt = d.after(s.e, s.answer(q), events)
    lock, link = target.rows()
    if (prompt and prompt[:3] == ("RunDialog",4,1) and s.e.waiting == (*prompt,1-p)
            and events == [("GraveTop",p,d.GRAVE,uid), tuple(lock[:4]),
                           ("ChainSet",link[1],z,source << 16 | 1),prompt]
            and s.pile(p,d.GRAVE) == pile[:target.slot]+pile[target.slot+1:]+[uid]):
        return dict(rows=target.rows(),entry=stay[0])


def projected(follower, seq):
    """Reproduce only the public callback prefix of our committed input.
    A payment or any extra operation invalidates the corresponding proof."""
    q, s = follower.last,follower.shadow
    if follower.pending or not q or q["seq"] != seq or s.adrift:
        return None
    trigger = submitted(q,s.me,q.get("row")) or selected_grave(q,s.me,q.get("row"))
    if not trigger or trigger.at != len(s.want):
        return None
    cached = {key:vars(s)[key] for key in ("said","lists") if key in vars(s)}
    try:
        with d.aside(s.e), s.isolated():
            s.follow(q)
            if s.cursor != trigger.at or s.apart(q) or s.public.chain or s.public.resolving:
                return None
            s.force.rest()
            if isinstance(trigger, GraveChoice):
                return confirmed_grave(s, q, trigger)
            if s.e.waiting != ("RunList",s.me,39,0,s.me):
                return None
            uid = s.uid(s.me,trigger.zone,0)
            if not uid or s.card(uid) != trigger.card or not s.e("DuelGetCardFace",s.me,trigger.zone,0) & 255:
                return None
            fire, link = trigger.rows()
            events = []
            notice = ("RunDialog",2,1,s.me << 16 | uid)
            if (d.after(s.e,s.answer(q),events) != notice or s.e.waiting != (*notice,0)
                    or events != [("CutinActivate",s.me,uid,fire[3] | 4),
                                  ("CardHappen",fire[1],fire[2],fire[3] | uid),notice]):
                return None
            events = []
            response = d.after(s.e,[("DuelDlgSetResult",1)],events)
            if (not response or response[:3] != ("RunDialog",4,1)
                    or s.e.waiting != (*response,s.him)
                    or events != [("CardUpdate",0,0,0),("ChainSet",link[1],link[2],uid << 16 | 1),response]):
                return None
            return trigger.rows()
    finally:
        for key in ("said","lists"):
            vars(s).pop(key,None)
        vars(s).update(cached)
