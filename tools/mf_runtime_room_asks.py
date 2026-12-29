"""The yes/no questions of YGOPro's scripts, for a Master Duel duel told as a room of YGOPro's (duelframe/room/ask.py).

    python3 -I tools/mf_runtime_room_asks.py <directory with script/ and cards.cdb> duelframe/room/asks.json

Master Duel asks in general words, "Special Summon a monster to the field?", where YGOPro has a string of the card's. "asks" has for each card
the strings its script asks with, in the order it comes to them: [the string as YGOPro numbers it, when: 1 as an effect is activated, 2 as it
resolves, 0 for the others, the effect's own string or -1]. "words" has which of Master Duel's texts the strings are asked in, for cards
that ask with several. "counters" has YGOPro's number of the counters a card has a place for, and of those it puts on others, 0 for none.
"solving" holds an unambiguous SelectEffectYesNo about the handler itself during EVENT_CHAIN_SOLVING.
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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    with sqlite3.connect(f"file:{a.project / 'cards.cdb'}?mode=ro&immutable=1", uri=True) as db:
        named = {c: words for c, *words in db.execute("select id, " + ", ".join(f"str{k}" for k in range(1, 17)) + " from texts order by id")}
    table, words, counters, resolution, scripts = {}, {}, {}, {}, hashlib.sha256()
    for path in sorted((a.project / "script").glob("c*.lua")):
        text = path.read_bytes()
        scripts.update(path.name.encode() + hashlib.sha256(text).digest())
        code = path.stem[1:]
        text = re.sub(rf"\bStringid\(\s*{code}\s*,", "Stringid(id,", text.decode("utf8", "replace"))
        kinds = [{int(x, 16) for x in sign.findall(text)} for sign in (HOLDS, PUTS)]
        if code.isdigit() and any(len(x) == 1 for x in kinds):
            counters[int(code)] = [x.pop() if len(x) == 1 else 0 for x in kinds]
        if code.isdigit() and (question := solving(int(code),text)):
            resolution[int(code)] = question
        if code.isdigit() and (found := asks(int(code), text)):
            table[int(code)] = found
            several = {text for text, *_ in found}
            for text in several if len(several) > 1 else ():
                said = named.get(text >> 4, [""] * 16)[text & 15] if text >> 4 else ""
                if fits := sorted(n for sign, numbers in SAID.items() if re.search(sign, said) for n in numbers):
                    words[text] = fits
    source = dict(cards=hashlib.sha256((a.project / "cards.cdb").read_bytes()).hexdigest(), scripts=scripts.hexdigest())
    lines = [",\n".join(f'  "{k}": {json.dumps(v)}' for k, v in sorted(rows.items())) for rows in (table, words, counters, resolution)]
    a.out.write_text('{"schema": "mirrorforce.room.asks/3",\n "source": %s,\n "asks": {\n%s\n },\n "words": {\n%s\n },\n "counters": {\n%s\n },\n "solving": {\n%s\n }}\n'
                     % (json.dumps(source), *lines), "utf8")
    print(len(table), "cards that ask,", sum(len({x[0] for x in v}) > 1 for v in table.values()), "with several strings,", len(words), "of them with words")


if __name__ == "__main__":
    main()
