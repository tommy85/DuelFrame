"""Build the public card-name menus from the card table and the corresponding YGOPro scripts.

Usage: python tools/mf_runtime_md_declarations.py PROJECT duelframe/cards.json duelframe/md/declarations.json
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3


def build(project, table):
    db = project / "cards.cdb"
    digest = sha256(db.read_bytes()).hexdigest()
    if digest != table["source"]["cards"]:
        raise ValueError("the declaration database and public catalogue differ")
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as con:
        # An alias is either a different printing or a card whose
        # name is changed by rule. Neither adds a declarable name.
        types = {code: kind for code, kind in con.execute(
            "SELECT id,type FROM datas WHERE alias=0 AND type & 16384=0")}
    art = dict(table["artworks"])
    available = {}
    for mid, code in sorted(table["md"]):
        code = art.get(code, code)
        if code in types:
            available.setdefault(code, mid)
    normal, hints, purposes = set(), [], []
    for path in sorted((project / "script").glob("c*.lua")):
        if not path.stem[1:].isdecimal():
            continue
        raw = path.read_text("utf8", errors="replace")
        raw = re.sub(r"--\[(=*)\[.*?\]\1\]", "", raw, flags=re.S)
        script = re.sub(r"\s+", "", re.sub(r"--[^\n]*", "", raw))
        if "Duel.AnnounceCard(" not in script:
            continue
        if "Duel.Hint(HINT_SELECTMSG,tp,HINTMSG_CODE)" in script:
            purposes.append(int(path.stem[1:]))
        # The Normal Monster filter also accepts a script-supplied
        # original name. Never infer that name from an alias range.
        normal.update(map(int, re.findall(
            r"announce_filter=\{TYPE_MONSTER,OPCODE_ISTYPE,TYPE_NORMAL,OPCODE_ISTYPE,"
            r"([0-9]+),OPCODE_ISCODE,OPCODE_OR,OPCODE_AND\}", script)))
        if ("Duel.AnnounceCard(tp)" in script and "Duel.SetTargetParam(ac)" in script
                and "Duel.GetChainInfo(0,CHAININFO_TARGET_PARAM)" in script and ":SetHint(CHINT_CARD,ac)" in script):
            hints.append(int(path.stem[1:]))
    if len(normal) != 1 or not normal <= available.keys():
        raise ValueError("no unique declaration predicate for Normal Monsters")
    original, = normal
    def menu(kind, ops, include):
        return dict(kind=kind, opcodes=ops, ids=sorted(mid for c, mid in available.items() if include(c, types[c])))

    is_type, is_code, either, both = 0x40000102, 0x40000100, 0x40000005, 0x40000004
    # SelAllDeck searches the public catalogue of main-deck names.
    # Its scope is independent of either player's current recipe.
    extra_types, negate = 0x40 | 0x2000 | 0x800000 | 0x4000000, 0x40000007
    menus = {
        "140": menu("card", [1], lambda c, t: True),
        "141": menu("main", [extra_types, is_type, negate], lambda c, t: not t & extra_types),
        "143": menu("monster", [1, is_type], lambda c, t: t & 1),
        "147": menu("normal", [1, is_type, 16, is_type, original, is_code, either, both],
                    lambda c, t: t & 1 and (t & 16 or c == original)),
    }
    return dict(schema="duelframe.declarations/1", cards=digest, menus=menus, hints=sorted(hints),
                purposes=sorted(purposes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("project", "table", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    result = build(args.project, json.loads(args.table.read_text("utf8")))
    args.output.write_text(json.dumps(result, separators=(",", ":")) + "\n", encoding="utf8")
    print({k: len(v["ids"]) for k, v in result["menus"].items()}, "hints", len(result["hints"]))
