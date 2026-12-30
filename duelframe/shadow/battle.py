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
    if (not board["counts"][p][z] or len(occupants) != 1 or occupants[0]["face_up"] is not True
            or not occupants[0]["card_id"] or not s.e("DuelGetCardFace",*slot) & 255):
        return False
    uid = s.uid(*slot)
    return bool(uid and s.card(uid) == occupants[0]["card_id"])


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
    if board is not None and all(same_monster(s, board, slot) for slot in combatants):
        return 1
    return None
