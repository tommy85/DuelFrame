"""Compile prompt traits from a YGOPro script tree and its localized strings.

Run with the same project and effects file used for the public view. The
catalogue is data, never an opponent deck list. No passcode is special.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3

if __package__:
    from .mf_runtime_md_effects import effects as script_effects, functions
else:
    from mf_runtime_md_effects import effects as script_effects, functions

COMMENT = re.compile(r"--\[(=*)\[.*?\]\1\]|--[^\n]*", re.S)
CALL = re.compile(r"Duel\.(?:SpecialSummon|SpecialSummonStep|SelectPosition)\s*\(")
MASK = re.compile(r"POS_FACEUP_ATTACK\s*[+|]\s*POS_FACEDOWN_DEFENSE|POS_FACEDOWN_DEFENSE\s*[+|]\s*POS_FACEUP_ATTACK")


def arguments(text, start):
    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] == "(") - (text[i] == ")")
        if not depth:
            return text[start + 1 : i]
    return ""


def ignition(script, code, effects):
    """System dialog labels stand for different ignition effects. Identify
    the lines by location, category and the script's description index."""
    descriptions = {n: int(k) for n, k in re.findall(rf"(\w+):SetDescription\(aux\.Stringid\((?:id|{code}),(\d+)\)\)", script)}
    numbers = {i: int(n) for n, i in effects.get("cards", {}).get(str(code), {}).items() if i is not None}
    labels = {}
    for name in re.findall(r"(\w+):SetType\(EFFECT_TYPE_IGNITION\)", script):
        number = numbers.get(descriptions.get(name))
        if not number:
            continue
        zone = re.search(rf"\b{name}:SetRange\(([^)]+)\)", script)
        category = re.search(rf"\b{name}:SetCategory\(([^)]+)\)", script)
        if not zone or not category:
            continue
        labels[zone[1], category[1]] = number
    out = {}
    for (zone, category), line in labels.items():
        if zone == "LOCATION_HAND" and ("LOCATION_HAND+LOCATION_GRAVE", "CATEGORY_SPECIAL_SUMMON") in labels:
            out.update(dict.fromkeys((415, 436, 412, 499), line))
            out[449] = labels["LOCATION_HAND+LOCATION_GRAVE", "CATEGORY_SPECIAL_SUMMON"]
        if zone == "LOCATION_MZONE" and "CATEGORY_TOKEN" in category and (zone, "CATEGORY_DESTROY") in labels:
            out[471], out[412] = line, labels[zone, "CATEGORY_DESTROY"]
    return out


def detach_costs(script, code, effects):
    """Bind each fixed cost to its own effect's text, independently of Lua definition order."""
    options = effects.get("options", {}).get(str(code))
    if options != {"0": 0, "1": 1} or code not in effects.get("branches", ()):
        return
    compact = re.sub(r"\s+", "", script)
    bodies = functions(script)
    costs = {}
    for name, index in re.findall(rf"(\w+):SetDescription\(aux\.Stringid\((?:id|{code}),([01])\)\)", compact):
        callbacks = re.findall(rf"\b{name}:SetCost\((?:\w+\.)?(\w+)\)", compact)
        if len(callbacks) != 1 or index in costs:
            return
        body = re.sub(r"\s+", "", bodies.get(callbacks[0], ""))
        payments = re.findall(r":RemoveOverlayCard\(tp,(\d+),\1,REASON_COST\)", body)
        if len(payments) != 1 or body.count(":RemoveOverlayCard(") != 1:
            return
        costs[index] = int(payments[0])
    if len(set(costs.values())) == 2:
        return [costs["0"], costs["1"]]


OPTION_ENDINGS = {"不处理效果": 452, "结束": 452, "什么都不做": 452, "选两方适用": 418}


def indexed_options(compact, strings, code):
    """Earlier scripts build the list and a parallel index table by
    hand. Only accept an uninterrupted group of numbered branches
    followed by one unconditional stop and a single direct selector."""
    marker = "localoff=1localops={}localopval={}"
    call = "localop=Duel.SelectOption(tp,table.unpack(ops))"
    if compact.count(marker) != 1 or compact.count(call) != 1:
        return None
    body, sep, rest = compact.split(marker)[1].partition(call)
    if not sep or not rest.startswith("ifopval[op]==1then"):
        return None
    item = re.compile(r"ops\[off\]=aux\.Stringid\((id|[1-9]\d*),(\d+)\)opval\[off-1\]=(\d+)off=off\+1")
    entries = list(item.finditer(body))
    if (len(entries) < 3 or len({m[1] for m in entries}) != 1 or entries[0][1] not in ("id", str(code))
            or any(int(m[3]) != i for i, m in enumerate(entries, 1))):
        return None
    branches = "".join(f"ifb{i}then{m[0]}end" for i, m in enumerate(entries[:-1], 1))
    lines = [int(m[2]) for m in entries]
    if (body != branches + entries[-1][0] or lines != list(range(lines[0], lines[0]+len(lines)))
            or any(i >= len(strings) or not strings[i] for i in lines)
            or OPTION_ENDINGS.get(strings[lines[-1]]) != 452):
        return None
    return lines


def optional_lines(compact, strings, code=None):
    """Map ordered choices and their closing system label to Lua strings.

    The last row of this form of SelectFromOptions is named by the
    script too. MD uses general text for 'stop' or 'apply both'.
    Require one direct group and the exact corresponding closing line.
    """
    # A second selector or quoted Lua source makes the group ambiguous.
    # Only read a direct call, never a suffix of another table's name.
    marker = re.search(r"(?<![\w.:])aux\.SelectFromOptions\(", compact)
    if (len(re.findall(r"Select(?:From)?Options?\(", compact)) != 1
            or re.search(r"""['"]|\[=*\[""", compact)):
        return None
    if not marker:
        return indexed_options(compact, strings, code)
    body = arguments(compact, marker.end() - 1)
    # SelectFromOptions defaults the third value to the original
    # one-based position, even when earlier entries are unavailable.
    # Older scripts use their own numeric passcode instead of "id".
    token = re.compile(r"\{([a-zA-Z_]\w*),aux\.Stringid\((id|[1-9]\d*),(\d+)\)(?:,(\d+))?\}")
    rows = list(token.finditer(body))
    if len(rows) < 3 or body != "tp," + ",".join(m.group(0) for m in rows):
        return None
    lines = [int(m[3]) for m in rows]
    if (len({m[2] for m in rows}) != 1
            or rows[0][2] not in ("id", str(code))
            or any(m[4] is not None and int(m[4]) != i for i, m in enumerate(rows, 1))
            or lines != list(range(lines[0], lines[0] + len(lines)))
            or any(i >= len(strings) or not strings[i] for i in lines)
            or strings[lines[-1]] not in OPTION_ENDINGS
            or OPTION_ENDINGS[strings[lines[-1]]] == 418
            and (len(lines) != 3 or any(row[1] != "true" for row in rows[:2]))):
        return None
    return lines


def activation_negations(script, code, effects):
    """Compile only a specific response to EVENT_CHAINING on the preceding link."""
    numbers = effects.get("cards", {}).get(str(code), {})
    if not numbers or "NegateActivation" not in script:
        return []
    known, rules = functions(script), {}
    for effect in script_effects(script):
        if effect["Code"] not in ("EVENT_CHAINING", "EVENT_FREE_CHAIN", ""):
            continue
        if not re.search(r"EFFECT_TYPE_(?:ACTIVATE|QUICK|TRIGGER)", effect["Type"]):
            continue
        line = effect["string"]
        if line is not None and line // 16 == code:
            line %= 16
        ids = [int(k) for k, v in numbers.items() if v == line]
        if len(ids) != 1:
            continue
        operation = effect["Operation"].strip().split(".")[-1]
        body = re.sub(r"\s+", "", known.get(operation, ""))
        ok = (effect["Code"] == "EVENT_CHAINING" and "Duel.NegateActivation(ev)" in body
              and not re.search(r"Duel\.Negate(?:Effect|RelatedChain)\(|EFFECT_DISABLE\b", body))
        rules.setdefault(ids[0], set()).add(ok)
    return sorted(n for n, flags in rules.items() if flags == {True})


def traits(script, code, strings, effects):
    script = COMMENT.sub("", script)
    row = {}
    # The MD event for a disabled link does not distinguish the
    # activation from its effect. Only infer it for a single unambiguous
    # operation on the preceding link, never a mixed script.
    if numbers := activation_negations(script, code, effects):
        row["negate_activation"] = numbers
    if any(MASK.search(arguments(script, m.end() - 1)) for m in CALL.finditer(script)):
        row["face_down"] = True
    if "EFFECT_RITUAL_LEVEL" in script:
        row["ritual_level"] = True
    compact = re.sub(r"\s+", "", script)
    if "notb2orDuel.SelectYesNo(" in compact and re.search(r"b2and\(op==0or[^\n]{0,220}?Duel\.SelectYesNo\(", compact):
        row["sequential"] = True
    if "LOCATION_HAND+LOCATION_ONFIELD" in compact:
        for n in re.findall(r":SelectSubGroup\([^,]+,[^,]+,false,(\d+),\1\)", compact):
            if all(f":FilterCount(Card.IsType,nil,TYPE_{kind})=={n}" in compact for kind in ("MONSTER", "SPELL", "TRAP")):
                row["same_type"] = int(n)
                if re.search(r"Duel\.Hint\(HINT_SELECTMSG,tp,HINTMSG_TOGRAVE\)"
                             r"(?:local)?\w+=\w+:SelectSubGroup\([^,]+,[^,]+,false," + n + "," + n + r"\)", compact):
                    row["group_hint"] = 504  # HINTMSG_TOGRAVE
    if "EFFECT_TYPE_IGNITION" in compact:
        if labels := ignition(compact, code, effects):
            row["ignition"] = labels
    if code in effects.get("either", ()):
        if "Duel.Release(" in compact:
            row["activation"] = "released", [0, 1]
        elif "Duel.SelectTarget(" in compact:
            row["activation"] = "targets", [0, 1]
    if ":RemoveOverlayCard(" in compact and (costs := detach_costs(script, code, effects)):
        row["activation"] = "materials", costs
    if "Duel.SelectOption(" in compact:
        ids = [(i, value) for i, value in enumerate(strings) if value]
        for i, value in ids:
            if "自己" in value and "卡组" in value and re.sub("自己", "对方", value) in strings:
                row["options"] = {584: i, 585: strings.index(value.replace("自己", "对方"))}
            if "给对方观看" in value and "EVENT_PHASE+PHASE_END" in compact:
                omit = next((j for j, text in ids if text.startswith("破坏")), None)
                if omit is not None:
                    row["options"] = {493: i, 494: omit}
        amounts = {int(m[1]): i for i, text in ids if (m := re.fullmatch(r"除外(\d+)张卡发动", text))}
        if len(amounts) >= 2 and "REASON_COST" in compact:
            row["amounts"] = amounts
    # Preserve an existing paired option mapping as a unit. Never pair
    # the new numbered rows with another selector's system labels.
    if ("options" not in row and str(code) not in effects.get("options", {})
            and (lines := optional_lines(compact, strings, code))):
        row["option_lines"] = dict(enumerate(lines[:-1]))
        row["options"] = {OPTION_ENDINGS[strings[lines[-1]]]: lines[-1]}
    return row


def build(project, effects):
    db = project / "cards.cdb"
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as con:
        strings = {code: values for code, *values in con.execute("select id,str1,str2,str3,str4,str5,str6,str7,str8 from texts")}
    scripts = hashlib.sha256()
    found = {}
    for f in sorted((project / "script").glob("c*.lua")):
        raw = f.read_bytes()
        scripts.update(f.name.encode() + hashlib.sha256(raw).digest())
        if f.stem[1:].isdecimal():
            code = int(f.stem[1:])
            if row := traits(raw.decode("utf-8", "replace"), code, strings.get(code, []), effects):
                found[code] = row
    source = dict(cards=hashlib.sha256(db.read_bytes()).hexdigest(), scripts=scripts.hexdigest())
    if source != effects["source"]:
        raise ValueError("the scripts and effect catalogue do not have the same source")
    return dict(schema="duelframe.traits/1", source=source, cards=found)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("effects", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    data = build(args.project, json.loads(args.effects.read_text("utf8")))
    args.out.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf8")
