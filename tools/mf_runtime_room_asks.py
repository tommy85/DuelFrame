"""The yes/no questions of YGOPro's scripts, for a Master Duel duel told as a room of YGOPro's (duelframe/room/ask.py).

    python3 -I tools/mf_runtime_room_asks.py <directory with script/ and cards.cdb> duelframe/room/asks.json

Master Duel asks in general words, "Special Summon a monster to the field?", where YGOPro has a string of the card's. "asks" has for each card
the strings its script asks with, in the order it comes to them: [the string as YGOPro numbers it, when: 1 as an effect is activated, 2 as it
resolves, 0 for the others, the effect's own string or -1]. "words" has which of Master Duel's texts the strings are asked in, for cards
that ask with several. "counters" has YGOPro's number of the counters a card has a place for, and of those it puts on others, 0 for none.
"solving" holds an unambiguous SelectEffectYesNo about the handler itself during EVENT_CHAIN_SOLVING.
"resolution_groups" records the effect index, public purpose and fixed number of cards.
An addition is included only when the script publicly confirms that same complete group.
"xyz" holds the required level and the minimum and maximum material count of a standard Xyz procedure.
"binary" links an operation's only SelectYesNo to the script's activation and question descriptions.
"implicit_shuffle" identifies named operations which banish a group from the deck
and leave the shuffle to the core when the operation returns.
"other_target" identifies the default option of an attack response whose
menu requires a target outside the pair of battling monsters.
"deck_order" records simple scripts that preserve the core's last selecting
player, establish it by targeting, or remove a group before any selection.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mf_runtime_md_effects import ACTIVATABLE, created, effects, functions  # noqa: E402

ASK = re.compile(r"SelectYesNo\s*\(\s*[^,]+,\s*(?:aux\.Stringid\s*\(\s*(\w+)\s*,\s*(\d+)\s*\)|(\d+))|\b(?:s|c\d+)\.(\w+)\s*\(")
HOLDS, PUTS = re.compile(r"EnableCounterPermit\(\s*(0x[0-9a-f]+)"), re.compile(r":AddCounter\(\s*(0x[0-9a-f]+)")
STAGES = {"Condition": 1, "Cost": 1, "Target": 1, "Operation": 2}
# What the strings say by Master Duel's texts of the same: Special Summon, Normal Summon, add to the hand, destroy, Set, banish, tribute ...
SAID = {
    "特殊召唤|融合召唤|同调|超量召唤": (47, 53), "(?<!特殊)(?<!融合)(?<!超量)召唤": (49,), "加入手卡": (28, 208, 305, 350), "破坏": (353,), "盖放": (45, 52, 165),
    "除外": (74,), "解放": (345,), "装备": (291,), "超量素材": (212,), "无效": (426,), "回到手卡": (115, 117), "回到卡组": (230,),
    "墓地|丢弃": (34,), "出示|展示|观看": (351,), "攻击力": (472,), "抽": (340,), "回复": (464,), "控制权": (135,), "灵摆区域": (72,),
}


def asks(code, script):
    """[[string, when, the effect's string]] of a script."""
    known, out = functions(script), []

    def go(name, path=()):
        for card, k, system, call in ASK.findall(known.get(name, "")):
            if call:
                if call in known and call not in (name, *path):
                    yield from go(call, (*path, name))
            elif system or card == "id" or card.isdigit():
                yield int(system) if system else (code if card == "id" else int(card)) * 16 + int(k)

    made = [*effects(script), *(x for name, body in known.items() if name != "initial_effect" for x in created(body))]
    for x in made:
        for part, when in STAGES.items():
            if m := re.match(r"\s*(?:s|c\d+)\.(\w+)", x[part]):
                own = x["string"] if isinstance(x["string"], int) else -1
                out += [[text, when if ACTIVATABLE.search(x["Type"]) else 0, own] for text in go(m[1])]
    seen = {text for text, *_ in out}
    out += [[text, 0, -1] for name in known for text in go(name) if text not in seen]
    return [x for k, x in enumerate(out) if x not in out[:k]]


def binary(code, script, found):
    """One literal, owner-directed question in a named operation.

    Exclude menu scripts and effects sharing a description. A general
    'stop' line in the client can also be part of a real SelectOption.
    """
    clean = re.sub(r"--[^\n]*", "", script)
    if (len(found) != 1 or "--[" in script or re.search(r"""["']|\[=*\[|\b(?:SelectOption|SelectEffect\w*)\b""",clean)
            or len(re.findall(r"\bSelectYesNo\b",clean)) != 1):
        return None
    preamble = re.match(r"\s*local s,id(?:,o)?=GetID\(\)\s*\n(?=function s\.initial_effect\(c\))",clean)
    if not preamble:
        return None
    body = clean[preamble.end():]
    # Only ordinary top-level definitions on the original script table.
    # No shadowing or reassignment of the question's player and source.
    names = re.findall(r"^function s\.(\w+)\([^()\n]*\)[ \t]*\r?$",body,re.M)
    if (len(names) != len(re.findall(r"\bfunction\b",body)) or len(set(names)) != len(names)
            or re.search(r"\b(?:local|for)\s+[^=\n]*\b(?:tp|s|id|Duel|aux)\b",body)
            or re.search(r"\b(?:tp|id|s|Duel|aux)(?:\.\w+)?\s*(?:,\s*\w+\s*)*=(?!=)",body)):
        return None
    description,when,index = found[0]
    if (when != 2 or not 0 <= index < 16 or description >> 4 != code
            or description == code*16+index):
        return None
    made = [e for e in effects(clean) if e["string"] == index and ACTIVATABLE.search(e["Type"])]
    if len(made) != 1:
        return None
    match = re.fullmatch(r"s\.(\w+)",made[0]["Operation"])
    if not match:
        return None
    op = match[1]
    known = functions(clean)
    initial = known.get("initial_effect","")
    setters = re.findall(rf"^\s*(\w+):SetOperation\(s\.{op}\)\s*$",initial,re.M)
    if (len(setters) != 1 or re.search(r"\b(?:if|for|while|repeat|return|function)\b",initial)
            or re.search(r"\blocal\s+[^=\n]*\bc\b|\bc\s*(?:,\s*\w+\s*)*=(?!=)",initial)):
        return None
    variable, = setters
    uses = [line.strip() for line in initial.splitlines() if re.search(rf"\b{variable}\b",line)]
    if (len(uses) < 5 or uses[0] != f"local {variable}=Effect.CreateEffect(c)"
            or uses[-1] != f"c:RegisterEffect({variable})"
            or f"{variable}:SetDescription(aux.Stringid(id,{index}))" not in uses
            or any(not re.fullmatch(rf"{variable}:Set\w+\(.*\)",line) for line in uses[1:-1])
            or any(sum(x.startswith(f"{variable}:Set{field}(") for x in uses) != 1
                   for field in ("Operation","Type","Description"))
            or not re.search(rf"^function s\.{op}\(e,tp,eg,ep,ev,re,r,rp\)[ \t]*\r?$",body,re.M)):
        return None
    if re.search(rf"(?<![\w.:])Duel\.SelectYesNo\(tp,aux\.Stringid\(id,{description & 15}\)\)",known.get(op,"")):
        return [index,description]


def solving(code, script):
    """Accept only a directly registered continuous effect and a literal
    question about the handler in its own operation. Ambiguity is a miss."""
    if "EVENT_CHAIN_SOLVING" not in script or "SelectEffectYesNo" not in script:
        return None
    clean = re.sub(r"--[^\n]*", "", script)
    if ("--[" in script or len(re.findall(r"\bSelectEffectYesNo\b", clean)) != 1
            or len(re.findall(r"\bEVENT_CHAIN_SOLVING\b", clean)) != 1):
        return None
    table = rf"(?:s|c{code})"
    initial = re.findall(rf"^function ({table})\.initial_effect\(c\)\s*\n(.*?)^end\b", clean, re.M | re.S)
    if len(initial) != 1:
        return None
    owner, body = initial[0]
    # Limit this recognizer to the simple straight-line registration idiom.
    calls = [line.strip() for line in body.splitlines() if line.strip()]
    bindings = [m[1] for line in calls if (m := re.fullmatch(r"(\w+):SetCode\(EVENT_CHAIN_SOLVING\)", line))]
    if len(bindings) != 1:
        return None
    name, = bindings
    own = [x for x in calls if re.search(rf"\b{name}\b", x)]
    if (own[0] != f"local {name}=Effect.CreateEffect(c)" or own[-1] != f"c:RegisterEffect({name})"
            or any(not re.fullmatch(rf"{name}:Set\w+\(.*\)", x) for x in own[1:-1])
            or re.search(r"\b(if|for|while|repeat|return|function)\b|\bc\s*=(?!=)", body)
            or re.search(r"^\s*(?:local\s+)?(?:\w+\s*,\s*)*c\s*(?:,|$)", body, re.M)):
        return None
    made = created("\n".join(own))
    if len(made) != 1:
        return None
    effect, = made
    if (any(sum(x.startswith(f"{name}:Set{field}(") for x in own) != 1
            for field in ("Code", "Type", "Range", "Operation"))
            or effect["Type"] not in ("EFFECT_TYPE_FIELD+EFFECT_TYPE_CONTINUOUS",
                                      "EFFECT_TYPE_CONTINUOUS+EFFECT_TYPE_FIELD")
            or effect["Range"] not in ("LOCATION_FZONE", "LOCATION_PZONE", "LOCATION_MZONE", "LOCATION_SZONE")
            or not re.fullmatch(rf"{owner}\.\w+", effect["Operation"])):
        return None
    fn = re.escape(effect["Operation"])
    ops = re.findall(rf"^function {fn}\(e,tp,eg,ep,ev,re,r,rp\)[ \t]*\n(.*?)^end\b", clean, re.M | re.S)
    if len(ops) != 1 or len(re.findall(rf"\bfunction\s+{fn}\s*\(|\b{fn}\s*=", clean)) != 1:
        return None
    op, = ops
    ask = re.search(r"\bDuel\.SelectEffectYesNo\s*\(\s*tp\s*,\s*(e:GetHandler\(\)|c)\s*,\s*"
                    r"aux\.Stringid\s*\(\s*(id|\d+)\s*,\s*(\d+)\s*\)\s*\)", op)
    if not ask or ask[2] not in ("id", str(code)) or int(ask[3]) >= 16:
        return None
    prefix = op[:ask.start()]
    if re.search(r"""['"\[\];]|\b(?:function|for|while|repeat|do|else|end)\b""", prefix):
        return None
    # Only simple, single-name local bindings may precede the question.
    # Reject assignments to parameters and compound Lua left-hand sides.
    names = set()
    for raw in prefix.splitlines():
        line = raw.strip()
        if not (re.search(r"(?<![=~<>])=(?!=)", line) or re.search(r"\blocal\b", line)):
            continue
        binding = re.fullmatch(r"local (\w+)=(.+)", line)
        if (not binding or binding[1] in names or binding[1] in ("e", "tp", "id", "Duel", "aux")
                or re.search(r"(?<![=~<>])=(?!=)|\blocal\b", binding[2])
                or binding[1] == "c" and binding[2] != "e:GetHandler()"):
            return None
        names.add(binding[1])
    if ask[1] == "c" and "c" not in names:
        return None
    return [effect["Range"].removeprefix("LOCATION_"), int(ask[3])]


def direct_bindings(script, owner):
    """Accept only a file of named handlers with simple local bindings."""
    protected = {owner,"id","tp","Duel","aux","Card","Effect","_ENV"}
    assignment = r"(?<![=~<>])=(?!=)"
    text = re.sub(r"^\s*local s,id,o=GetID\(\)\s+","",script,count=1)
    handler = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not handler:
            if not re.fullmatch(rf"function {owner}\.\w+\([\w, ]*\)",raw.rstrip()):
                return False
            handler = True
            continue
        if raw.rstrip()=="end":
            handler = False
            continue
        if not raw[0].isspace() or re.search(r"\bfunction\b",line):
            return False
        if not re.search(assignment+r"|\blocal\b",line):
            continue
        binding = re.fullmatch(r"local (\w+)=(.+)",line)
        if (not binding or binding[1] in protected or binding[1].isupper()
                or re.search(assignment+r"|\blocal\b",binding[2])):
            return False
    return not handler


def resolution_groups(code, script):
    """Literal operation bounds when the script and the client use different group sizes."""
    if "Duel.RemoveOverlayCard" not in script or re.search(r"\[=*\[",script):
        return []
    clean = re.sub(r"--[^\n]*", "", script)
    if re.search(r"""["';\[\]]""",clean):
        return []
    header = re.match(rf"\s*(?:local s,id,o=GetID\(\)\s+)?function (s|c{code})\.initial_effect\(c\)[ \t]*\n"
                      r"(.*?)^end\b",clean,re.S|re.M)
    if (not header or clean.count("initial_effect")!=1 or header[1]=="s" and "GetID()" not in header[0]
            or re.search(r"\b(?:if|for|while|repeat|return|function|do|end)\b|\blocal c\b",header[2])
            or not direct_bindings(clean,header[1])):
        return []
    owner,initial = header.groups()
    all_effects = created(initial)
    out = []
    for effect in all_effects:
        index,handler = effect["string"],effect["Operation"].strip()
        if (effect["clone"] or type(index) is not int or not 0<=index<16
                or sum(e["string"]==index for e in all_effects)!=1
                or effect["Type"] not in ("EFFECT_TYPE_IGNITION","EFFECT_TYPE_QUICK_O","EFFECT_TYPE_TRIGGER_O")
                or effect["Range"]!="LOCATION_MZONE" or not re.fullmatch(rf"{owner}\.\w+", handler)):
            continue
        fn = re.escape(handler)
        registration = re.findall(rf"^\s*(\w+):SetOperation\({fn}\)\s*$",initial,re.M)
        if len(registration)!=1:
            continue
        name, = registration
        own = [line.strip() for line in initial.splitlines() if re.search(rf"\b{name}\b",line)]
        if (own[0]!=f"local {name}=Effect.CreateEffect(c)" or own[-1]!=f"c:RegisterEffect({name})"
                or effect["Description"]!=f"aux.Stringid(id,{index})"
                or not all(re.fullmatch(rf"{name}:Set\w+\(.*\)",x) for x in own[1:-1])
                or any(sum(x.startswith(f"{name}:Set{k}(") for x in own)!=1
                       for k in ("Description","Operation","Range","Type"))):
            continue
        ops=re.findall(rf"^function {fn}\(e,tp,eg,ep,ev,re,r,rp\)[ \t]*\n(.*?)^end\b",clean,re.M|re.S)
        if (len(ops)!=1 or len(re.findall(rf"\bfunction\s+{fn}\b",clean))!=1
                or re.search(rf"{fn}\s*=",clean)):
            continue
        body,=ops
        if re.search(r"\b(?:for|while|repeat|function)\b",body):
            continue
        # Only the first operation may be contracted. In particular a
        # second selection in another branch cannot supply its bounds.
        detach = re.match(rf"\s*(?:local (\w+)=Duel\.GetMatchingGroup\({owner}\.\w+,tp,LOCATION_DECK,0,nil\)\s+)?"
                          r"if Duel\.RemoveOverlayCard\(tp,1,0,([2-9]),\2,REASON_EFFECT\)",body)
        if not detach or body.count("RemoveOverlayCard")!=1:
            continue
        var,size = detach.groups()
        rest = body[detach.end():]
        if not re.match(r"(?:==0 then return end|~=0\s+(?:then|and))\b",rest):
            continue
        out.append([index,519,int(size)])
        if not var or var in ("tp","e","Duel","Card","aux"):
            continue
        search = re.fullmatch(rf"~=0\s+and {var}:GetClassCount\(Card\.GetCode\)>=([2-9]) then\s+"
                              r"Duel\.Hint\(HINT_SELECTMSG,tp,HINTMSG_ATOHAND\)\s+"
                              rf"local (\w+)={var}:SelectSubGroup\(tp,aux\.dncheck,false,\1,\1\)\s+"
                              r"if \2 then\s+Duel\.SendtoHand\(\2,nil,REASON_EFFECT\)\s+"
                              r"Duel\.ConfirmCards\(1-tp,\2\)\s+end\s+end\s*",rest)
        if search:
            out.append([index,506,int(search[1])])
    return sorted(out)


def xyz_procedure(code, script):
    """Literal base bounds of a standard summon without an alternate overlay route.

    Leave conditional registrations, level-free procedures, variable counts and
    cards with additional procedures to their own step-by-step selections.
    """
    if ("AddXyzProcedure" not in script or re.search(r"\[=*\[", script)
            or re.search(r"""["']""",re.sub(r"--[^\n]*","",script))):
        return None
    clean = re.sub(r"--[^\n]*", "", script)
    if (clean.count("initial_effect") != 1 or clean.count("AddXyzProcedure") != 1
            or "EFFECT_SPSUMMON_PROC" in clean):
        return None
    # Start at the file boundary. A nested, shadowed, reassigned or quoted
    # declaration cannot establish an unconditional summon procedure.
    match = re.match(rf"\s*(?:local s,id,o=GetID\(\)\s+function (?:s|c{code})|function c{code})"
                     r"\.initial_effect\(c\)[ \t]*\n\s*aux\.AddXyzProcedure\(\s*c\s*,\s*nil\s*,\s*"
                     r"([1-9]\d{0,2})\s*,\s*([1-9]\d{0,2})(?:\s*,\s*nil\s*,\s*nil\s*,\s*"
                     r"([1-9]\d{0,2}))?\s*\)[ \t]*(?:\n|$)", clean)
    if not match:
        return None
    level, minimum, maximum = int(match[1]), int(match[2]), int(match[3] or match[2])
    if 1 <= level <= 255 and 2 <= minimum <= 7 and minimum <= maximum <= 255:
        return [level, minimum, maximum]


def operation_body(script, path):
    """Accept only a named function with a plain header and nested if blocks."""
    name = path.split(".")[-1]
    if len(re.findall(rf"\bfunction\s+(?:\w+\.)?{name}\s*\(|\b{name}\s*=(?!=)", script)) != 1:
        return None
    header = re.search(rf"^function {re.escape(path)}\([\w, \t]*\)[ \t\r]*\n", script, re.M)
    if not header:
        return None
    depth = 0
    for token in re.finditer(r"\b(?:function|while|do|for|repeat|until|if|end)\b", script[header.end():]):
        if token[0] == "if":
            depth += 1
        elif token[0] != "end":
            return None
        elif depth:
            depth -= 1
        else:
            return script[header.end():header.end()+token.start()]


def other_target(code, script):
    """A guarded SelectOption emits no hint if only the battling monsters exist."""
    if "Duel.GetBattleMonster" not in script or "Duel.IsExistingTarget" not in script:
        return None
    clean = re.sub(r"--[^\n]*", "", script)
    if (clean.count("SelectOption") != 1 or re.search(r"""["'\[\]{}]|SelectFromOptions|HINT_OPSELECTED""", clean)):
        return None
    found = [x for x in effects(clean) if ACTIVATABLE.search(x["Type"])]
    if len(found) != 1 or found[0]["Code"] != "EVENT_ATTACK_ANNOUNCE":
        return None
    target = found[0]["Target"]
    if not re.fullmatch(rf"(?:s|c{code})\.\w+", target):
        return None
    body = operation_body(clean, target)
    if not body:
        return None
    # Check the data flow from the excluded pair to the guard. Do not
    # treat a different filter, exclusion or fallback value as equivalent.
    m = re.match(
        r"\s*(?:if\s+chk\s*==\s*0\s+then\s+return\s+true\s+end\s+)?"
        r"local\s+(?P<a>\w+),(?P<d>\w+)=Duel\.GetBattleMonster\([01]\)\s+"
        r"local\s+(?P<g>\w+)=Group\.FromCards\((?P=a),(?P=d)\)\s+"
        r"local\s+(?P<choice>\w+)=0\s+"
        r"local\s+(?P<test>\w+)=Duel\.IsExistingTarget\(nil,tp,LOCATION_MZONE,LOCATION_MZONE,1,(?P=g)\)\s+"
        r"if\s+(?P=test)\s+then\s+(?P=choice)=Duel\.SelectOption\(tp,aux\.Stringid\(id,(\d+)\),"
        r"aux\.Stringid\(id,(\d+)\)\)\s+end\b",
        re.sub(r"[ \t]*([,=])[ \t]*", r"\1", body))
    if not m or len(set(m.groupdict().values())) != 5:
        return None
    first, second = map(int, m.groups()[-2:])
    if first != second and max(first, second) < 16:
        return first


def implicit_shuffle(code, script):
    """Only direct group removals without scripted deck manipulation.

    A script can request an immediate shuffle, disable the ordinary one,
    or call another operation. Do not infer timing in those cases.
    """
    if "Duel.Remove(" not in script or "POS_FACEDOWN" not in script or re.search(r"\[=*\[", script):
        return []
    clean = re.sub(r"--[^\n]*", "", script)
    if re.search(r"""["']|Shuffle|ReverseDeck|\bDuel\s*(?:=|\[)|\blocal\s+Duel\b|\bDuel\.\w+\s*=""", clean):
        return []
    found = [x for x in effects(clean) if ACTIVATABLE.search(x["Type"])]
    out = []
    for x in found:
        index = x["string"]
        op = re.fullmatch(rf"(s|c{code})\.(\w+)", x["Operation"])
        if (not op or type(index) is not int or not 0 <= index < 16
                or not re.fullmatch(r"aux\.Stringid\(id,\s*\d+\)", x["Description"])
                or sum(e["string"] == index for e in found) != 1):
            continue
        body = operation_body(clean, op[0])
        if not body:
            continue
        calls = set(re.findall(r"\b([\w.:]+)\s*\(", body))
        for selected in re.findall(r"\blocal (\w+)\s*=\s*Duel\.SelectMatchingCard\(", body):
            calls.discard(selected + ":GetFirst")
        if (calls - {"Duel.GetTurnPlayer", "Duel.GetMatchingGroup", "Duel.Remove", "Duel.Destroy",
                     "Duel.BreakEffect", "Duel.GetLocationCount", "Duel.IsExistingMatchingCard",
                     "Duel.SelectYesNo", "Duel.SelectMatchingCard", "Duel.Hint", "Duel.HintSelection",
                     "Duel.SpecialSummon", "aux.NecroValleyFilter", "aux.Stringid", "e:GetHandler",
                     "if", "and", "or", "not"}
                or re.search(r"[{}\[\]]|\)\s*\(", body)):
            continue
        groups = re.findall(r"\blocal (\w+)\s*=\s*Duel\.GetMatchingGroup\((?:Card\.\w+|nil),\s*\w+,"
                            r"\s*LOCATION_DECK\s*,\s*0\s*,[^()\n]*\)", body)
        removed = re.findall(r"\bDuel\.Remove\((\w+),\s*POS_FACEDOWN,\s*REASON_EFFECT(?:,\s*\w+)?\)", body)
        if (not groups or sorted(groups) != sorted(removed) or len(set(groups)) != len(groups)
                or body.count("LOCATION_DECK") != len(groups) or body.count("Duel.Remove") != len(removed)
                or any(len(re.findall(rf"\b{v}\b", body)) != 2 + len(re.findall(rf"#\s*{v}\b", body))
                       or body.index(f"Duel.Remove({v},") < re.search(rf"\blocal {v}\s*=", body).start()
                       for v in groups)):
            continue
        out.append(index)
    return sorted(out)


def deck_order(code, script, implicit):
    """Prove only straight-line card selection effects. Unknown operations
    invalidate the selector, including a possible choice by the other seat.
    The public grave-return projection also relies on "target" excluding
    explicit confirmations. Never admit ConfirmCards into that class.
    """
    if "EFFECT_TYPE_ACTIVATE" not in script or re.search(r"\[=*\[", script):
        return None
    clean = re.sub(r"--[^\n]*", "", script)
    if re.search(r"""["'{}\[\]]|\)\s*\(|\b(?:Duel|Group|Card)\s*=|\b\w+\.\w+\s*=(?!=)""", clean):
        return None
    found = effects(clean)
    active = [x for x in found if x["Type"] == "EFFECT_TYPE_ACTIVATE"]
    if len(active) != 1 or (not implicit and len(found) != 1):
        return None
    effect, = active
    path = effect["Operation"]
    if not re.fullmatch(rf"(?:s|c{code})\.\w+", path) or not (operation := operation_body(clean, path)):
        return None
    prefix = clean
    rule = "unchanged"
    allowed = {"Duel.GetFieldGroup", "Duel.GetFieldGroupCount", "Duel.IsPlayerCanDraw",
               "Duel.SetOperationInfo", "Duel.Draw", "Duel.SendtoGrave", "Duel.BreakEffect",
               "Duel.Hint", "Duel.GetFirstTarget", "Duel.SendtoHand",
               "Duel.IsExistingMatchingCard", "Duel.IsExistingTarget"}
    if implicit:
        # The effect's later choices must never update an earlier group.
        if (len(implicit) != 1 or effect["string"] != implicit[0] or effect["Cost"]
                or "Duel.Remove(" not in operation):
            return None
        if clean.count(operation) != 1 or "RevealSelectDeckSequence" in clean:
            return None
        prefix = clean.replace(operation, operation[:operation.rindex("Duel.Remove(")] + "\n")
        # Separate registered operations cannot run before this removal.
        for other in found:
            if other is effect:
                continue
            different = other["Operation"]
            if (not re.fullmatch(rf"(?:s|c{code})\.\w+", different)
                    or not (later := operation_body(clean, different))
                    or clean.count(later) != 1 or clean.count(different) != 2):
                return None
            prefix = prefix.replace(later, "\n")
        allowed.update({"Duel.GetMatchingGroupCount", "Duel.IsPlayerCanRemove",
                        "Duel.GetMatchingGroup", "Duel.GetTurnPlayer", "Duel.Remove", "Duel.Destroy"})
        rule = "batch"
    elif "Duel.SelectTarget" in clean:
        if "ConfirmCards" in clean:
            return None
        target = effect["Target"]
        if (not re.fullmatch(rf"(?:s|c{code})\.\w+", target)
                or not (body := operation_body(clean, target))
                or not re.search(rf"^function {re.escape(target)}\(e,\s*tp(?:,|\))", clean, re.M)
                or re.search(r"\blocal\s+tp\b|\btp\s*(?:,\s*\w+\s*)*=(?!=)", body)
                or clean.count("Duel.SelectTarget") != 1
                or not re.search(r"\bDuel\.SelectTarget\(tp,", body)
                or "DiscardHand" in operation):
            return None
        if "DiscardHand" in clean:
            cost = effect["Cost"]
            if (not re.fullmatch(rf"(?:s|c{code})\.\w+", cost)
                    or not (paid := operation_body(clean, cost)) or clean.count("DiscardHand") != 1
                    or "Duel.DiscardHand(tp," not in paid):
                return None
            allowed.add("Duel.DiscardHand")
        allowed.add("Duel.SelectTarget")
        rule = "target"
    # Reject helpers with unknown side effects, indirect calls, and
    # aliases for engine functions. Allow only read-only card methods.
    allowed.update({"GetID", "Effect.CreateEffect", "aux.Stringid", "if", "and", "or", "not", "return"})
    prefix = prefix.replace("e:GetHandler():", "handler:")
    if re.search(r"\bDuel\b(?!\.\w+\s*\()", prefix):
        return None
    # Ignore declarations only. A helper call or callback whose body is
    # not available could choose a card for either player.
    functions_here = set(re.findall(rf"^function ((?:s|c{code})\.\w+)\(", prefix, re.M))
    if any(name not in functions_here for name in re.findall(rf"\b((?:s|c{code})\.\w+)\b", prefix)):
        return None
    for call in re.findall(r"\b([\w.:]+)\s*\(", prefix):
        if (call not in allowed and not re.fullmatch(rf"(?:s|c{code})\.\w+", call)
                and not re.fullmatch(r"\w+:(?:Is\w+|Get\w+|Set\w+|RegisterEffect)", call)):
            return None
    return rule


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    with sqlite3.connect(f"file:{a.project / 'cards.cdb'}?mode=ro&immutable=1", uri=True) as db:
        named = {c: words for c, *words in db.execute("select id, " + ", ".join(f"str{k}" for k in range(1, 17)) + " from texts order by id")}
    table, words, counters, resolution, scripts = {}, {}, {}, {}, hashlib.sha256()
    binary_prompts, xyz, groups, deferred = {}, {}, {}, {}
    other_targets, ordering = {}, {}
    for path in sorted((a.project / "script").glob("c*.lua")):
        text = path.read_bytes()
        scripts.update(path.name.encode() + hashlib.sha256(text).digest())
        code = path.stem[1:]
        text = re.sub(rf"\bStringid\(\s*{code}\s*,", "Stringid(id,", text.decode("utf8", "replace"))
        kinds = [{int(x, 16) for x in sign.findall(text)} for sign in (HOLDS, PUTS)]
        if code.isdigit() and any(len(x) == 1 for x in kinds):
            counters[int(code)] = [x.pop() if len(x) == 1 else 0 for x in kinds]
        if code.isdigit() and (group := resolution_groups(int(code),text)):
            groups[int(code)] = group
        if code.isdigit():
            if indices := implicit_shuffle(int(code),text):
                deferred[int(code)] = indices
            if rule := deck_order(int(code), text, indices):
                ordering[int(code)] = rule
        if code.isdigit() and (index := other_target(int(code),text)) is not None:
            other_targets[int(code)] = index
        if code.isdigit() and (bounds := xyz_procedure(int(code),text)):
            xyz[int(code)] = bounds
        if code.isdigit() and (question := solving(int(code),text)):
            resolution[int(code)] = question
        if code.isdigit() and (found := asks(int(code), text)):
            table[int(code)] = found
            if proof := binary(int(code),text,found):
                binary_prompts[int(code)] = proof
            several = {text for text, *_ in found}
            for text in several if len(several) > 1 else ():
                said = named.get(text >> 4, [""] * 16)[text & 15] if text >> 4 else ""
                if fits := sorted(n for sign, numbers in SAID.items() if re.search(sign, said) for n in numbers):
                    words[text] = fits
    source = dict(cards=hashlib.sha256((a.project / "cards.cdb").read_bytes()).hexdigest(), scripts=scripts.hexdigest())
    lines = [",\n".join(f'  "{k}": {json.dumps(v)}' for k, v in sorted(rows.items()))
             for rows in (table, words, counters, resolution, binary_prompts, xyz, groups, deferred, other_targets, ordering)]
    a.out.write_text('{"schema": "mirrorforce.room.asks/4",\n "source": %s,\n "asks": {\n%s\n },\n "words": {\n%s\n },\n "counters": {\n%s\n },\n "solving": {\n%s\n },\n "binary": {\n%s\n },\n "xyz": {\n%s\n },\n "resolution_groups": {\n%s\n },\n "implicit_shuffle": {\n%s\n },\n "other_target": {\n%s\n },\n "deck_order": {\n%s\n }}\n'
                     % (json.dumps(source), *lines), "utf8")
    print(len(table), "cards that ask,", sum(len({x[0] for x in v}) > 1 for v in table.values()), "with several strings,", len(words), "of them with words")


if __name__ == "__main__":
    main()
