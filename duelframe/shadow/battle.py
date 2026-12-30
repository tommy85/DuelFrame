"""Evidence for a hidden yes/no answer during a declared attack."""

from . import engine as d
from .ledger import place

NEGATE_ATTACK = 156  # system text of the yes/no prompt in the Battle Step
BOUNDARIES = ("BattleRun", "BattleEnd", "PhaseChange", "TurnChange", "DuelEnd")


def declaration(rows, stop, me):
    """Require both halves of this seat's declaration on a monster."""
    for i in range(stop - 1, 0, -1):
        view, a, other, target, card = rows[i]
        if view in BOUNDARIES:
            break
        if view == "BattleAttack":
            if (a & 255 == me and 0 <= a >> 8 < 7 and other == 1-me
                    and 0 <= target < 7 and not card
                    and rows[i-1] == ["BattleAttack", a, other, -1, 0]):
                return i
            break


def first_command(s, attack):
    """Only the first battle menu since declaration can close the attack.
    A contradictory menu blocks inference even if a later one is valid."""
    first = None
    for q in reversed(s.asked):
        if q["end"] <= attack:
            break
        if q["ask"][:2] == ["WaitInput", 3]:
            first = q
    if first is None:
        return None, None
    if not first["said"] or not attack < first["end"] <= len(s.want):
        return -1, None
    packet = first["said"][0]
    frame, facts = packet["frame"], packet["facts"]
    board, options = frame["board"], frame["choices"]
    if (first["ask"] != ["WaitInput",3,0,2] or facts["ask"] != first["ask"]
            or (frame["window"],frame["subtype"]) != ("WaitInput",3)
            or (board["my_player"],board["turn_player"],board["phase"]) != (s.me,s.me,3)
            or board["turn"] != s.e("DuelGetTurnNum")
            or facts["chain"] or facts["locked"] or facts["activating"] or facts["resolving"]
            or not options or not all(
                r["api"] == "phase" and r["args"] in ([4],[5])
                or r["api"] == "command" and len(r["args"]) == 4
                and r["args"][0] == s.me and r["args"][3] in (0,3) for r in options)):
        return -1, None
    return first["end"], board


def same_monster(s, board, slot):
    """Match the face-up occupant at the dialog with the public menu."""
    p,z,_ = slot
    occupants = [c for c in board["cards"] if (c["player"],c["locate"],c["index"]) == slot]
    if (len(occupants) != 1 or occupants[0]["face_up"] is not True
            or type(board["counts"][p][z]) is not int or type(occupants[0].get("overlay",0)) is not int
            or occupants[0].get("overlay",0)<0 or board["counts"][p][z]!=1+occupants[0].get("overlay",0)
            or not occupants[0]["card_id"] or not s.e("DuelGetCardFace",*slot) & 255):
        return False
    uid = s.uid(*slot)
    return bool(uid and s.card(uid) == occupants[0]["card_id"])


def same_back(s,board,slot,attack,stop):
    """Follow the attacked field cell from our target menu to the first
    regular battle command. A concealed name is never a witness."""
    p,z,i = slot
    if (p!=s.him or i or not 0<=z<7
            or any(view in ("CardFlipTurn","RunSummon","RunSpSummon") and place(a)==slot
                   or view=="CardSet" and (a,b)==slot[:2] for view,a,b,_,_ in s.want[attack+1:stop])):
        return False
    target = next((j for j,q in enumerate(s.asked) if q["end"]==attack and q["ask"][:2]==["WaitInput",8]),None)
    if (target is None or s.e("DuelGetCardFace",*slot)&255
            or s.e("DuelGetCardNum",p,z)!=1):
        return False
    attacker = s.me,s.want[attack][1]>>8,0
    at = attack
    for j in range(target,len(s.asked)):
        q = s.asked[j]
        if not q.get("said") or not at<=q["end"]<=stop:
            return False
        for k,packet in enumerate(q["said"]):
            frame,f = packet["frame"],packet["facts"]
            b = frame["board"]
            start = f.get("log_at")
            if (f.get("ask")!=q["ask"] or type(start) is not int or not 0<=start<=q["end"]
                    or (j!=target or k) and start!=at or f.get("log")!=s.want[start:q["end"]]
                    or (b.get("my_player"),b.get("turn_player"),b.get("turn"),b.get("phase"))!=
                       (s.me,s.me,board["turn"],3) or type(b["counts"][p][z]) is not int
                    or b["counts"][p][z]!=1 or not same_monster(s,b,attacker)
                    or [(x["index"],x["face_up"],x["card_id"]) for x in b["cards"]
                        if (x["player"],x["locate"])==(p,z)]!=[(0,False,0)]):
                return False
            if j==target and not k:
                ask = q["ask"]
                if (len(ask)!=4 or ask[3]!=2 or type(ask[2]) is not int or not 0<ask[2]<=65535
                        or f.get("chain")!=[] or f.get("locked")!=[]
                        or f.get("activating") is not None or f.get("resolving") is not None
                        or frame.get("window")!="WaitInput" or frame.get("subtype")!=8 or start>=attack
                        or [r.get("card_id") for r in frame["choices"]
                            if r.get("api")=="target" and r.get("args")==[p,z,0,12]]!=[0]):
                    return False
            if b is board:
                return q["ask"]==["WaitInput",3,0,2] and q["end"]==stop
            at = q["end"]
    return False


def boundary(s, row):
    """Do not commit an unreported attack result at an intervening
    ChainEnd. Live lookahead still runs on an isolated copy."""
    if not row or s.want[row-1][0] != "ChainEnd":
        return row
    attack = declaration(s.want, len(s.want), s.me)
    if attack is None or attack >= row or first_command(s, attack)[1] is not None:
        return row
    if any(r[0] == "ChainEnd" and r[1] & 1 == s.him for r in s.want[attack+1:row]):
        return attack + 1
    return row


def negation(s):
    """A return to regular commands with the same combatants and no
    damage calculation distinguishes a cancelled attack from a hit."""
    at = s.cursor
    if (s.waiting != ("RunDialog", 3, NEGATE_ATTACK, 0, s.him) or s.e.waiting != s.waiting
            or d.battle_step(s.e) != (2,0) or s.e("DuelWhichTurnNow") != s.me
            or not s.public.resolving or not 0 <= at < len(s.want)):
        return None
    chain = s.public.chain
    number = s.public.resolving
    if number != 1 or len(chain) != 1:
        return None
    link = chain[number-1]
    if (link["number"] != number or link["player"] != s.him or link["state"] != 1
            or s.want[at] != ["ChainEnd", s.him*257, link["zone"], number, link["card"]]):
        return None
    attack = declaration(s.want, at, s.me)
    if attack is None:
        return None
    _,source,other,target,_ = s.want[attack]
    combatants = {(s.me,source >> 8,0),(other,target,0)}
    stop, board = first_command(s, attack)
    if stop is not None and stop <= at:
        return None
    for view,a,b,c,_ in s.want[attack+1:stop]:
        if view == "BattleRun":
            return 0
        if (view == "BattleAttack" or view in BOUNDARIES
                or view in ("CardMove","CardSwap") and (place(b) in combatants or place(c) in combatants)
                or view == "CardFlipTurn" and place(a) in combatants and (not b or place(a)[0] == s.me)
                or view == "MonstShuffle" and any(a & 1 == p and b & 1 << z for p,z,_ in combatants)):
            return None
    if board is not None and all(same_monster(s,board,slot) or same_back(s,board,slot,attack,stop)
                                 for slot in combatants):
        return 1
    return None
