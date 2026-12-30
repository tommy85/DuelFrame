"""Connect an acknowledged blind choice to a subsequent public attachment."""

from typing import NamedTuple
from collections import Counter

from . import wire
from .selection import ordered
from .tell import PROPER
from ..md.view import BANISHED as OUT, DECK, HAND, place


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
    prefix: tuple
    turned: bool
    timing: tuple
    addresses: tuple
    monsters: tuple


def timing(board, player):
    return (board.get("turn"), board.get("turn_player"), board.get("phase"),
            board["counts"][player][HAND],board["counts"][player][DECK])


def monsters(board):
    """Keep the public endpoints of a possible later attack. A set
    monster is only an occupied position, never a name to inspect."""
    out = {}
    for x in board["cards"]:
        p,z = x["player"],x["locate"]
        if not 0 <= z < 7:
            continue
        up,n = x.get("face_up"),x.get("overlay",0)
        name = x.get("card_id") if up is True else 0
        if (type(p) is not int or p not in (0,1) or type(z) is not int or (p,z) in out
                or x.get("index") != 0 or type(up) is not bool or type(n) is not int or n<0
                or type(name) is not int or up and name<=0):
            return None
        out[p,z] = name,n
    for p in (0,1):
        for z in range(7):
            count = board["counts"][p][z]
            if type(count) is not int or count != (out[p,z][1]+1 if (p,z) in out else 0):
                return None
    return tuple(sorted(out.items()))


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


def addresses(tell, player, visible):
    """Bind displayed slots to the individual SDK cards before sorting.
    A previous highlight can move a card to the end of the MD list."""
    if not visible:
        return ()
    pile = tell.field.pile(player, OUT)
    order = tell.observed_order(player, OUT)
    if (len(pile) != len(visible) or len(order) != len(pile)
            or len(set(pile)) != len(pile) or set(order) != set(pile)):
        return None
    slots = getattr(tell, "slots", None)
    result = []
    for i, (item, mid) in enumerate(zip(order, visible)):
        expected = (tell.player(player), wire.REMOVED, pile.index(item), item.position)
        if slots is not None and slots.get((player, OUT, i)) != expected:
            return None
        if mid and (item.position != wire.OPEN or not item.code or item.code != tell.code(mid)):
            return None
        if not mid and item.position != wire.CLOSED:
            return None
        # Keep any previously public printing of a completed summon
        # stable across both receipts. These checks never go on the wire.
        known = item.code if item.status == PROPER else 0
        result.append((expected[2], item.back, item.arrival, item.status, known))
    return tuple(result)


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
    if not order:
        return None,None
    # Some effects list only the opposing pile, even when this
    # player has banished cards too. Use the actual menu width.
    count = (frame.get("selection") or {}).get("count")
    prefix = () if count == len(order) else appearance(frame["board"],tell.me)
    if not order or prefix is None or not all(prefix) or len(order)+len(prefix) > 255:
        return None, None
    own, other_slots = addresses(tell, tell.me, prefix), addresses(tell, player, order)
    if own is None or other_slots is None:
        return None, None
    action = frame["choices"][row]
    count = len(prefix)+len(order)
    bounds = dict(min=1,max=1,count=count,multi=True,picked=[])
    when = timing(frame["board"],player)
    ack = dict(choice=row,request=q)
    if previous is not None:
        selected = [len(prefix)+previous.index]
        changes = [x["name"] for x in events[1:] if x["name"] != "CardUpdate"]
        if (q != previous.request+1 or facts.get("log_at") != previous.at or facts.get("log") != []
                or row or len(frame["choices"]) != 1 or action.get("card_id") or action.get("text_id")
                or frame.get("selection") != dict(bounds,picked=selected)
                or action.get("api") != "multi" or action.get("args") != selected
                or previous.before != order or previous.owner != player or previous.prefix != prefix
                or previous.addresses != (own, other_slots)
                or previous.monsters != monsters(frame["board"])
                or when != previous.timing
                or host != (previous.printing,previous.materials)
                or (previous.link,previous.actor) != (tell.resolving,tell.running_link)
                or events[0] != dict(ack,name="Submitted")
                or changes not in (["CardMove","ChainEnd"],["CardMove","ChainEnd","TurnChange"],
                                   ["CardMove","ChainEnd","TurnChange","PhaseChange"])):
            return None, None
        return None, previous._replace(turned=len(changes)>2)
    if (events != [dict(ack,name="Picked")] or frame.get("selection") != bounds
            or len(frame["choices"]) != count or len(replies) != 1 or row < len(prefix) or order[row-len(prefix)]
            or type(facts.get("log_at")) is not int):
        return None, None
    for i,(item,card) in enumerate(zip(frame["choices"],prefix+order)):
        owner, index = (tell.me,i) if i < len(prefix) else (player,i-len(prefix))
        if (item.get("api") != "pick" or item.get("args") != [i] or item.get("card_id") != card
                or item.get("text_id") or item.get("own_deck_candidate")
                or item.get("candidate_slot") != ([owner,OUT,index] if card else None)
                or not card and item.get("candidate_pile") != [player,OUT]):
            return None, None
    messages, response = replies[0]
    if not all(tell.code(mid) for mid in prefix):
        return None,None
    me, other = tell.player(tell.me), tell.player(player)
    turn = frame["board"].get("turn_player")
    if prefix and (type(turn) is not int or turn not in (0, 1)):
        return None, None
    cards = [(tell.code(mid), me, wire.REMOVED, slot[0], wire.OPEN) for slot,mid in zip(own,prefix)]
    cards.extend((0, other, wire.REMOVED, slot[0], wire.OPEN if card else wire.CLOSED)
                 for slot,card in zip(other_slots,order))
    indices, cards = ordered(range(count), cards, tell.player(turn) if prefix else other, me, {})
    raw = bytes([wire.SELECT_CARD,me,0,1,1,count])
    raw += b"".join(wire.pack("<I4B", *item) for item in cards)
    if not messages or messages[-1] != raw or response != bytes([1,indices.index(row)]):
        return None, None
    return Pick(q,facts["log_at"]+len(facts["log"]),player,row-len(prefix),order,
                tell.resolving,tell.running_link,*host,prefix,False,when,(own,other_slots),monsters(frame["board"])), None


def attached_field(pick, board):
    """Only the confirmed host gained a material in this interval."""
    if not pick.monsters:
        return None
    field = dict(pick.monsters)
    host = pick.actor[:2]
    if field.get(host) != (pick.printing,len(pick.materials)):
        return None
    field[host] = pick.printing,len(pick.materials)+1
    current = monsters(board)
    return field if current is not None and field == dict(current) else None


def same_turn(pick, tail, board):
    """An attachment can be acknowledged before the next question,
    even when the question is a response to an attack. Follow phase
    boundaries and the declaration only. No card may move here."""
    turn,player,phase,hand,deck = pick.timing
    after = timing(board,pick.owner)
    if not tail:
        return after == pick.timing
    if (not all(type(v) is int for v in (*pick.timing,*after))
            or player not in (0,1) or turn < 0 or hand < 0 or deck < 0):
        return False

    field = attached_field(pick,board)
    if not field:
        return False

    next_phase = {0:(1,),1:(2,),2:(3,5),3:(4,5),4:(5,)}
    attacker = None
    for kind,a,b,c,mid in tail:
        if any(type(x) is not int for x in (a,b,c,mid)) or mid:
            return False
        if kind == "PhaseChange":
            if attacker is not None or a!=player or b not in next_phase.get(phase,()) or c:
                return False
            phase = b
        elif kind == "BattleAttack":
            if (phase != 3 or b != 1-player or a&255 != player
                    or not field.get((player,a>>8),(0,))[0]):
                return False
            if attacker is None:
                if c != -1:
                    return False
                attacker = a
            elif a != attacker or c != 7 and (b,c) not in field:
                return False
            else:
                attacker = -1
        else:
            return False
    return attacker in (None,-1) and after == (turn,player,phase,hand,deck)


def after_link(pick, rows, board):
    """The next question may already be in the other player's Draw Phase."""
    tail = [x for x in rows if x[0] != "Idle"]
    if not pick.turned:
        return same_turn(pick,tail,board)
    p = pick.owner
    turn, previous, phase, hand, deck = pick.timing
    after = timing(board,p)
    return (all(type(n) is int for n in (*pick.timing,*after))
            and previous == 1-p and phase == 5 and turn >= 0 and 0 <= hand < 255 and deck > 0
            and after == (turn+1,p,0,hand+1,deck-1)
            and attached_field(pick,board) is not None
            and len(tail) in (3,4) and tail[0] == ["TurnChange",p,0,0,0]
            and tail[1] == ["PhaseChange",p,0,0,0]
            and tail[2] == ["CardMove",9 << 16,p | DECK << 1,p | HAND << 1 | hand << 6,0]
            and (len(tail)==3 or tail[3] == ["HandShuffle",p,0,0,0]))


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
            or not after_link(pick,tell.rows[k+2:],tell.board)
            or pick.prefix and appearance(tell.board,tell.me) != pick.prefix):
        raise ValueError("blind attachment belongs to another link")
    expected = tuple(sorted((*pick.materials,tell.rows[k][4])))
    if (host_snapshot(tell,tell.board,tell.facts,pick.actor) != (pick.printing,expected)
            or Counter(map(tell.code,pick.materials)) != Counter(x.code for x in host.under)):
        raise ValueError("blind attachment disagrees with the public materials")
    pile = tell.field.pile(p,OUT)
    if (len(pile) != top+1 or pick.addresses != (addresses(tell,tell.me,pick.prefix), addresses(tell,p,pick.before))
            or appearance(tell.board,p) != pick.before[:pick.index] + pick.before[pick.index+1:]):
        raise ValueError("blind attachment disagrees with visible pile")
    chosen = pile[pick.addresses[1][pick.index][0]]
    # Properly summoned monsters retain that status in the graveyard
    # and while banished. A closed card is still that exact instance
    # when its public arrival and departure refer to the same back.
    proper = (chosen.status == PROPER and chosen.code == code and chosen.back
              and getattr(tell.rows[k], "back", 0) == chosen.back)
    if (chosen.code not in (0,code) or chosen.position != wire.CLOSED or chosen.pile_name
            or chosen.arrival or chosen.under or chosen.counters or chosen.kinds
            or (chosen.status and not proper) or chosen.now != (0,0)):
        raise ValueError("blind attachment conflicts with a previous disclosure")
    return chosen
