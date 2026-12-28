"""Connect an acknowledged blind choice to a subsequent public attachment."""

from typing import NamedTuple
from collections import Counter

from . import wire
from ..md.view import BANISHED as OUT, place


class Pick(NamedTuple):
    request: int
    at: int
    owner: int
    index: int
    before: tuple
    link: int
    actor: tuple
    printing: int
    materials: tuple


def host_snapshot(tell, board, facts, actor):
    """Both the field count and the printed materials must agree."""
    p,z,code = actor
    hosts = [x for x in board["cards"] if (x["player"],x["locate"]) == (p,z)]
    field = [x for x in facts.get("field",()) if x.get("at") == [p,z]]
    if len(hosts) != 1 or len(field) != 1:
        return None
    host = hosts[0]
    count, under = host.get("overlay"), field[0].get("under",[])
    if (not isinstance(under,list) or type(count) is not int or count != len(under)
            or host.get("index") != 0 or host.get("face_up") is not True or not code
            or tell.code(host.get("card_id")) != code or board["counts"][p][z] != count+1
            or any(type(mid) is not int or not tell.code(mid) for mid in under)):
        return None
    return host["card_id"],tuple(sorted(under))


def appearance(board, player):
    cards = [x for x in board["cards"] if (x["player"],x["locate"]) == (player,OUT)]
    cards.sort(key=lambda x:x["index"])
    if (type(board["counts"][player][OUT]) is not int or len(cards) != board["counts"][player][OUT]
            or any(type(x["index"]) is not int
            or i != x["index"] or type(x["face_up"]) is not bool
            or type(x["card_id"]) is not int or x["card_id"] < 0
            or x["face_up"] != bool(x["card_id"]) for i,x in enumerate(cards))):
        return None
    return tuple(x["card_id"] for x in cards)


def acknowledge(tell, previous, said, answer, events, replies):
    """Only a full, position-preserving menu can prove an anonymous
    address. Require both acknowledgements and the actual SDK reply."""
    if (not said or not answer or not events or not tell.field or not tell.resolving
            or tell.resolving != tell.applied_link or not tell.running_link
            or tell.running_link[0] != tell.me or tell.running_link[1] >= 7
            or tell.resolving in tell.disabled or tell.resolving in tell.negated):
        return None, None
    frame, facts = said["frame"],said.get("facts") or {}
    q, row = answer
    if (type(q) is not int or type(row) is not int or said["seq"] != q or not said.get("armed")
            or frame.get("subtype") != 7 or facts.get("ask") != ["RunList",tell.me,7,0]
            or facts.get("resolving") != tell.resolving or frame["board"]["my_player"] != tell.me
            or not 0 <= row < len(frame["choices"])):
        return None, None
    chain = [x for x in facts.get("chain",()) if x.get("state")==1]
    if (len(chain) != 1 or chain[0].get("number") != tell.resolving
            or chain[0].get("now") != [*tell.running_link[:2],0]
            or (chain[0].get("player"),chain[0].get("zone"),tell.code(chain[0].get("card")),
                chain[0].get("effect")) != tell.chain_cards.get(tell.resolving)):
        return None, None
    player = 1-tell.me
    host = host_snapshot(tell,frame["board"],facts,tell.running_link)
    if not host:
        return None, None
    order = appearance(frame["board"],player)
    if not order or len(order) > 255:
        return None, None
    action = frame["choices"][row]
    count = len(order)
    bounds = dict(min=1,max=1,count=count,multi=True,picked=[])
    ack = dict(choice=row,request=q)
    if previous is not None:
        selected = [previous.index]
        if (q != previous.request+1 or facts.get("log_at") != previous.at or facts.get("log") != []
                or row or len(frame["choices"]) != 1 or action.get("card_id") or action.get("text_id")
                or frame.get("selection") != dict(bounds,picked=selected)
                or action.get("api") != "multi" or action.get("args") != selected
                or previous.before != order or previous.owner != player
                or host != (previous.printing,previous.materials)
                or (previous.link,previous.actor) != (tell.resolving,tell.running_link)
                or events[0] != dict(ack,name="Submitted")
                or [x["name"] for x in events[1:] if x["name"] != "CardUpdate"] != ["CardMove","ChainEnd"]):
            return None, None
        return None, previous
    if (events != [dict(ack,name="Picked")] or frame.get("selection") != bounds
            or len(frame["choices"]) != count or len(replies) != 1 or order[row]
            or type(facts.get("log_at")) is not int):
        return None, None
    for i,(item,card) in enumerate(zip(frame["choices"],order)):
        if (item.get("api") != "pick" or item.get("args") != [i] or item.get("card_id") != card
                or item.get("text_id") or item.get("own_deck_candidate")
                or item.get("candidate_slot") != ([player,OUT,i] if card else None)
                or not card and item.get("candidate_pile") != [player,OUT]):
            return None, None
    messages, response = replies[0]
    raw = bytes([wire.SELECT_CARD,tell.player(tell.me),0,1,1,count]) + b"".join(
        wire.pack("<I4B",0,tell.player(player),wire.REMOVED,i,wire.OPEN if card else wire.CLOSED)
        for i,card in enumerate(order))
    if not messages or messages[-1] != raw or response != bytes([1,row]):
        return None, None
    return Pick(q,facts["log_at"]+len(facts["log"]),player,row,order,tell.resolving,tell.running_link,*host), None


def attached(tell, pick, k, source, dest, code, host):
    """The slot was chosen before its card was named. No other closed
    slot gets a name. Require the entire surviving public pile."""
    if not pick:
        return None
    p,z,top = place(source)
    if (p == tell.me or tell.board["my_player"] != tell.me
            or (p,z,top) != (pick.owner,OUT,len(pick.before)-1) or source >> 14 & 1
            or not code or pick.before[pick.index] or tell.rows[k][1] or k+1 >= len(tell.rows)
            or dest[:2] != pick.actor[:2] or dest[2] != len(host.under)+1
            or (tell.resolving,tell.applied_link,tell.running_link) != (pick.link,pick.link,pick.actor)
            or pick.link in tell.disabled or pick.link in tell.negated or host.code != pick.actor[2]):
        raise ValueError("unmatched blind attachment")
    end = tell.rows[k+1]
    if (end[:4] != ["ChainEnd",dest[0]*257,dest[1],pick.link] or tell.code(end[4]) != host.code
            or any(r[0] != "Idle" for r in tell.rows[k+2:])):
        raise ValueError("blind attachment belongs to another link")
    expected = tuple(sorted((*pick.materials,tell.rows[k][4])))
    if (host_snapshot(tell,tell.board,tell.facts,pick.actor) != (pick.printing,expected)
            or Counter(map(tell.code,pick.materials)) != Counter(x.code for x in host.under)):
        raise ValueError("blind attachment disagrees with the public materials")
    pile = tell.field.pile(p,OUT)
    if (len(pile) != top+1 or len(set(pile)) != len(pile) or pile != tell.observed_order(p,OUT)
            or not all((obj.position == wire.CLOSED if not mid else
                        obj.position & wire.OPEN and obj.code == tell.code(mid) and obj.code)
                       for obj,mid in zip(pile,pick.before))
            or appearance(tell.board,p) != pick.before[:pick.index] + pick.before[pick.index+1:]):
        raise ValueError("blind attachment disagrees with visible pile")
    chosen = pile[pick.index]
    if (chosen.code not in (0,code) or chosen.position != wire.CLOSED or chosen.pile_name
            or chosen.arrival or chosen.under or chosen.counters or chosen.kinds or chosen.status or chosen.now != (0,0)):
        raise ValueError("blind attachment conflicts with a previous disclosure")
    return chosen
