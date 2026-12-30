"""Keep different playable forms of a name separate from alternate artwork.

Run from the project root with the supported offline game and a local deck,
or use the catalogue recorded there to regenerate the same passcodes.

python -m tools.mf_runtime_card_forms inspect GAME DECK.json forms.json
python -m tools.mf_runtime_card_forms build cards.cdb forms.json output.json
"""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from duelframe.cards import TABLE
from tools.mf_runtime_card_relations import render


def inspect(game, deck, ids):
    from duelframe.live.session import load_recipe
    from duelframe.shadow.engine import Engine
    local,_ = load_recipe(deck)
    engine = Engine(game,local,local,1,True)
    functions = [getattr(engine.d,"DLL_CardGet"+name)
                 for name in ("Kind","Icon","Level","OriginalID","AlterID")]
    return {mid:[read(mid) for read in functions] for mid in ids}


def align(table, profiles, aliases):
    """Derive each kind from independent, unambiguous printed cards.
    Change a collision only if the entire family has one exact solution."""
    printed = {code:tuple(row) for code,*row in table["cards"]}
    art,ids,variants = map(dict,(table["artworks"],table["md"],table["md_artworks"]))
    if set(profiles)!=set(ids) or any(
            len(row)!=5 or any(type(v) is not int for v in row) for row in profiles.values()):
        raise ValueError("expected a complete set of card properties")
    groups = defaultdict(list)
    for mid,code in ids.items():
        if mid not in variants:
            if profiles[mid][3:]!=[mid,0]:
                raise ValueError("unverified original in name group")
            groups[code].append(mid)
    evidence = defaultdict(set)
    for code,mids in groups.items():
        if len(mids)==1 and code in printed and code not in art:
            evidence[printed[code][0]].add(profiles[mids[0]][0])
    occupied = set(groups)
    for code,mids in groups.items():
        if len({profiles[m][0] for m in mids})<2:
            continue
        if code not in printed:
            raise ValueError("unverified original in name group")
        family = {code} | {c for c,alias in aliases.items()
                           if alias==code and c in printed and c not in art
                           and printed[c][1:]==printed[code][1:]}
        mapped = {}
        for mid in mids:
            kind,_,level,_,_ = profiles[mid]
            choices = [c for c in family if evidence[printed[c][0]]=={kind}
                       and printed[c][3]==level]
            if (len(choices)!=1 or choices[0] in mapped.values()
                    or choices[0]!=code and choices[0] in occupied):
                raise ValueError("ambiguous card type in name group")
            mapped[mid] = choices[0]
        if code not in mapped.values():
            raise ValueError("name group lost its original")
        ids.update(mapped)
        occupied.update(mapped.values())
    seen = set()
    for alternate,original in variants.items():
        if (alternate not in profiles or original not in profiles or original in variants
                or profiles[alternate][3]!=original or profiles[alternate][:3]!=profiles[original][:3]
                or not 0<profiles[alternate][4]<=255 or (original,profiles[alternate][4]) in seen):
            raise ValueError("printing does not agree with its original")
        seen.add((original,profiles[alternate][4]))
        ids[alternate] = ids[original]
    return dict(table,md=[[mid,ids[mid]]for mid,_ in table["md"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="mode",required=True)
    sample = command.add_parser("inspect")
    sample.add_argument("game",type=Path)
    sample.add_argument("deck",type=Path)
    build = command.add_parser("build")
    build.add_argument("database",type=Path)
    build.add_argument("forms",type=Path)
    for sub in (sample,build):
        sub.add_argument("output",type=Path)
        sub.add_argument("--table",type=Path,default=TABLE)
    args = parser.parse_args()
    data = json.loads(args.table.read_bytes())
    if args.mode=="inspect":
        output = json.dumps(inspect(args.game,args.deck,dict(data["md"])))
    else:
        if sha256(args.database.read_bytes()).hexdigest()!=data["source"]["cards"]:
            raise ValueError("wrong card database")
        with sqlite3.connect(args.database.resolve().as_uri()+"?mode=ro&immutable=1",uri=True) as db:
            aliases = dict(db.execute("select id,alias from datas where alias<>0"))
        properties = {int(mid):row for mid,row in json.loads(args.forms.read_bytes()).items()}
        output = render(align(data,properties,aliases))
    with args.output.open("x",encoding="utf8",newline="\n") as f:
        f.write(output)


if __name__=="__main__":
    main()
