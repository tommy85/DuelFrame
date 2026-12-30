"""Add printed set membership and literal name references to the common card table.

python tools/mf_runtime_card_relations.py PROJECT duelframe/cards.json duelframe/md/effects.json OUTPUT

These are properties of the public card catalogue. There are no deck
lists, activation rules or assignments of hidden identities in this data.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3


def initial_declarations(script):
    """Read the unconditional prefix of the initial card declaration."""
    cleaned = re.sub(r'''--\[(=*)\[.*?\]\1\]|--[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\[(=*)\[.*?\]\2\]''',
                     " ", script, flags=re.S)
    definition = re.search(r"(?m)^\s*function\s+\w+\.initial_effect\(c\)\s*$", cleaned)
    if not definition:
        return
    for line in cleaned[definition.end():].splitlines():
        if re.search(r"\b(if|do|function|repeat|end|return)\b", line):
            break
        yield line


def references(script):
    """Read literal names registered for the printed card."""
    found = set()
    for line in initial_declarations(script):
        listed = re.fullmatch(r"\s*aux\.AddCodeList\(\s*c\s*,\s*([0-9]+(?:\s*,\s*[0-9]+)*)\s*\)\s*;?\s*", line)
        if listed:
            found.update(int(code) for code in listed[1].split(","))
    return sorted(found)


def counter_permits(script):
    """The types of counters this printing permits, without script execution."""
    found = set()
    for line in initial_declarations(script):
        if re.search(r"\bc\b\s*(?:,\s*\w+\s*)*=(?!=)",line):
            break
        permit = re.fullmatch(
            r"\s*c:EnableCounterPermit\(\s*(0[xX][\da-fA-F]+|[1-9]\d*)\s*"
            r"(?:,\s*LOCATION_[A-Z]+(?:\s*[+|]\s*LOCATION_[A-Z]+)*\s*)?\)\s*;?\s*",line)
        if permit and 0 < (kind := int(permit[1],0)) <= 0xffff:
            found.add(kind)
    return sorted(found)


def generate(project, data, source):
    db = project / "cards.cdb"
    if sha256(db.read_bytes()).hexdigest() != data["source"]["cards"] or source["cards"] != data["source"]["cards"]:
        raise ValueError("different card database")
    known = {row[0] for row in data["cards"]}
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as con:
        sets = {code: sorted({v for i in range(0, 64, 16) if (v := flags >> i & 0xffff)})
                for code, flags in con.execute("SELECT id,setcode FROM datas WHERE setcode <> 0") if code in known}
    scripts, names, permits = sha256(), {}, {}
    for path in sorted((project / "script").glob("c*.lua")):
        raw = path.read_bytes()
        scripts.update(path.name.encode() + sha256(raw).digest())
        if path.stem[1:].isdecimal() and (code := int(path.stem[1:])) in known:
            script = raw.decode("utf-8", "replace")
            names[code] = [x for x in references(script) if x in known]
            if "EnableCounterPermit" in script:
                permits[code] = counter_permits(script)
    if scripts.hexdigest() != source["scripts"]:
        raise ValueError("different script catalogue")
    return dict(data, series=[[code,*v] for code,v in sorted(sets.items()) if v],
                counter_permits=[[code,*v] for code,v in sorted(permits.items()) if v],
                references=[[code,*v] for code,v in sorted(names.items()) if v], relation_source=scripts.hexdigest())


def illustrations(data, path):
    """Use the client's original printing map even when both artworks
    share one passcode, or the alternative has the larger game ID."""
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != data["source"]["md"]["md-alt-art-links.json"]:
        raise ValueError("alternate printing table differs from this catalogue")
    art = json.loads(raw)
    fields = [art["columns"].index(x) for x in ("alt_md_id", "GetOriginalID", "base_passcode")]
    ids, out = dict(data["md"]), {}
    for row in art["rows"]:
        alternate, base, code = (row[i] for i in fields)
        if alternate not in ids and base not in ids:
            continue
        if (alternate == base or alternate in out or base in out or alternate in out.values()
                or ids.get(alternate) != code or ids.get(base) != code):
            raise ValueError("inconsistent MD printing or missing original")
        out[alternate] = base
    return sorted(out.items())


def render(data):
    keys = {"cards", "artworks", "md", "materials", "material_names", "placements", "series", "references", "md_artworks",
            "counter_permits"}
    def field(k,v):
        if k not in keys:
            return json.dumps(v)
        return "[\n  " + ",\n  ".join(json.dumps(x,separators=(",",":")) for x in v) + "\n ]"
    return "{\n " + ",\n ".join(f'"{k}": {field(k,v)}' for k,v in data.items()) + "\n}\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("project", "table", "effects", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--artworks", type=Path, help="md-alt-art-links.json from the same public card catalogue")
    args = parser.parse_args()
    contents = generate(args.project, json.loads(args.table.read_bytes()), json.loads(args.effects.read_bytes())["source"])
    if args.artworks:
        contents["md_artworks"] = illustrations(contents, args.artworks)
    args.output.write_text(render(contents), encoding="utf8")
