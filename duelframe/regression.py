"""Generate offline room fixtures and replay them with the current code.

Run from a source checkout. See tools/wine_matrix.md. Data stays local.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from functools import lru_cache
from http.client import HTTPConnection
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "tools" / "mf_runtime_md_engine.py"
FORMAT = "duelframe.wine100/1"
EXTENDED = "duelframe.wine-matrix/2"
PAIRED = "duelframe.wine-pairs/1"
FIRST_SEED = 6_000_000
PAIRED_SEED = 6_100_000
CHOICE_OFFSET = 1753


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def store_json(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        f.write("\n")


def ordered_pairs(size, base=FIRST_SEED):
    """One game in each direction, including the diagonal.

    A block of size games covers each deck once on each side. A
    coprime step visits all opponents before repeating an offset.
    """
    if type(size) is not int or not 1 <= size <= 1000:
        raise ValueError("expected 1 to 1000 decks")
    if type(base) is not int or not 1 <= base <= 2**31 - size*size - CHOICE_OFFSET:
        raise ValueError("invalid starting seed")
    step = 37 if math.gcd(37, size) == 1 else 1
    for ordinal in range(size*size):
        block, a = divmod(ordinal, size)
        b = (a + size//2 + step*block) % size
        yield dict(seed=base+ordinal, decks=[f"d{a:03}", f"d{b:03}"])


def staged_pairs(sizes, base=FIRST_SEED):
    """Keep all existing seeds when appending decks to a local schedule."""
    if (not isinstance(sizes,list) or not sizes or any(type(s) is not int or not 1 <= s <= 1000 for s in sizes)
            or any(a >= b for a,b in zip(sizes,sizes[1:]))):
        raise ValueError("expected increasing matrix sizes")
    previous = 0
    for size in sizes:
        ordinal = previous**2
        for case in ordered_pairs(size,base):
            if previous and all(int(deck[1:]) < previous for deck in case["decks"]):
                continue
            yield dict(seed=base+ordinal,decks=case["decks"])
            ordinal += 1
        previous = size


def ydk_paths(source):
    return sorted((p for p in source.iterdir() if p.is_file() and p.suffix.lower() == ".ydk"),
                  key=lambda p: (p.name.casefold(),p.name))


def one_each(decks,base=PAIRED_SEED):
    """One source game and one opponent game per input, on opposite turns.
    Independent cycles for even and odd sources prevent first-player bias."""
    size = len(decks)
    if size<6 or type(base) is not int or not 1<=base<=2**31-size-CHOICE_OFFSET:
        raise ValueError("two cycles of at least three decks and valid driver seeds are required")
    if (any(not isinstance(d,dict) or not all(isinstance(d.get(k),str) and d[k].strip()
            for k in ("key","sourceID","label")) for d in decks)
            or len({d["sourceID"] for d in decks})!=size):
        raise ValueError("expected one unique sourceID, label and deck key per input")

    def order(i,purpose):
        # Keep the original 6400-game fixture salt independent of size.
        tag = "duelframe.6400.1/"+purpose+"/"+decks[i]["sourceID"]
        return int.from_bytes(hashlib.sha256(tag.encode()).digest(),"big")

    def distinct(i,j):
        return all(decks[i][k]!=decks[j][k] for k in ("key","label"))

    rivals = {}
    for parity in (0,1):
        indices = sorted(range(parity,size,2),key=lambda i:order(i,"cycle"))
        a = indices[0]
        b = next((i for i in indices[1:] if distinct(a,i)),None)
        if b is None:
            raise ValueError("no distinct opponent in the same turn group")
        cycle = [a,b]
        for i in indices[1:]:
            if i==b:
                continue
            offset = order(i,"insert") % len(cycle)
            for delta in range(len(cycle)):
                slot = (offset+delta) % len(cycle)
                if distinct(cycle[slot-1],i) and distinct(cycle[slot],i):
                    cycle.insert(slot,i)
                    break
            else:
                raise ValueError(f"cannot insert deck {i} between two distinct opponents")
        rivals.update(zip(cycle,cycle[1:]+cycle[:1]))
    for i in range(size):
        yield dict(seed=base+i,decks=[f"d{i:04}",f"d{rivals[i]:04}"],first=i%2==0)


def prepare(source, dest, size=100, base=FIRST_SEED, *, previous=None,paired=False,metadata=None):
    from . import catalog
    from .cards import Cards, check_md_sections
    from .live.session import load_recipe

    paths = ydk_paths(source)
    prior, stages = [], []
    if paired:
        if previous is not None:
            raise ValueError("paired schedules do not extend earlier matrices")
        size = len(paths)
        if metadata is None:
            metadata = [dict(sourceID=p.stem,label=p.stem) for p in paths]
        if not isinstance(metadata,list) or len(metadata)!=size:
            raise ValueError("expected one metadata record per YDK in filename order")
    elif previous is None:
        if len(paths) != size:
            raise ValueError(f"expected {size} YDKs in {source}, found {len(paths)}")
    else:
        old = load(previous)
        prior = old["decks"]
        if len(old["cases"]) != len(prior)**2 or not paths:
            raise ValueError("extension needs a complete schedule and new YDKs")
        stages = old.get("stages",[len(prior)])
        base, size = old.get("base",FIRST_SEED),len(prior)+len(paths)
    pairs = [] if paired else list(staged_pairs([*stages,size],base))
    cards = Cards.load()
    known, snapshots, inputs = set(), [], []
    for entry in prior:
        key = entry["id"]
        deck = load_recipe(previous/"ydk"/(key+".ydk"),cards)[0]
        check_md_sections(cards,deck)
        if load_recipe(previous/"library"/(key+".json"))[0] != deck:
            raise ValueError(f"card mapping changed for {key}, prepare a new schedule")
        known.add(cards.md_key(deck))
    for i,path in enumerate(paths):
        snapshots.append(sha(path))
        deck = load_recipe(path,cards)[0]
        check_md_sections(cards,deck)
        if paired:
            tag = metadata[i]
            identity = cards.md_key(deck)
            if (not isinstance(tag,dict) or tag.get("slot",i)!=i or tag.get("id",f"d{i:04}")!=f"d{i:04}"
                    or tag.get("key",identity)!=identity):
                raise ValueError(f"metadata does not match {path.name}")
            inputs.append(dict(key=identity,sourceID=tag.get("sourceID"),label=tag.get("label")))
        if prior:
            identity = cards.md_key(deck)
            if identity in known:
                raise ValueError(f"duplicate deck in extension: {path.name}")
            known.add(identity)
    if paired:
        pairs = list(one_each(inputs,base))
    dest.mkdir(parents=True, exist_ok=False)
    (dest/".gitignore").write_text("*\n",encoding="ascii")
    for sub in ("ydk", "library"):
        (dest/sub).mkdir()
    decks = list(prior)
    for entry in prior:
        for kind,ext in (("library","json"),("ydk","ydk")):
            name = entry["id"]+"."+ext
            shutil.copyfile(previous/kind/name,dest/kind/name)
            if sha(dest/kind/name) != entry[kind]:
                raise ValueError("a previous deck changed during preparation")
    for i, path in enumerate(paths,len(prior)):
        key = f"d{i:04}" if paired else f"d{i:03}"
        ydk, library = dest/"ydk"/(key+".ydk"), dest/"library"/(key+".json")
        shutil.copyfile(path, ydk)
        if sha(ydk) != snapshots[i-len(prior)]:
            raise ValueError("a new deck changed during preparation")
        deck, _ = load_recipe(ydk, cards)
        check_md_sections(cards,deck)
        store_json(library, deck)
        decks.append(dict(id=key, name=path.stem, library=sha(library), ydk=sha(ydk),
                          main=len(deck["m"]["ids"]), extra=len(deck["e"]["ids"])))
        if paired:
            decks[-1].update(inputs[i])
    result = dict(schema=FORMAT, base=base, decks=decks, cases=pairs,
                  environment=dict(cards=catalog.current().files["cards.json"], table_id=catalog.current().id))
    if stages:
        result.update(schema=EXTENDED,stages=[*stages,size])
    elif paired:
        result.update(schema=PAIRED)
    store_json(dest/"matrix.json", result)
    return result


def load(folder, *, replay=False):
    manifest = json.loads((folder/"matrix.json").read_bytes())
    if replay:
        # A paired schedule checks each list against the card catalogue
        # below. Pin the run's snapshot before the first such lookup.
        from . import catalog
        pin_worker(manifest.get("environment",{}).get("table_id",catalog.bootstrap().id))
    size = len(manifest["decks"])
    base = manifest.get("base", FIRST_SEED)
    paired = manifest["schema"]==PAIRED
    if manifest["schema"] == FORMAT and "stages" not in manifest:
        stages = [size]
    elif manifest["schema"] == EXTENDED:
        stages = manifest.get("stages")
        if "base" not in manifest or not isinstance(stages,list) or len(stages) < 2 or stages[-1] != size:
            raise ValueError("incomplete matrix stages")
    elif paired and "base" in manifest and "stages" not in manifest:
        stages = []
    else:
        raise ValueError("unknown matrix schema")
    schedule = one_each(manifest["decks"],base) if paired else staged_pairs(stages,base)
    expected = {case["seed"]:case for case in schedule}
    seen = set()
    for case in manifest["cases"]:
        seed = case["seed"]
        if (type(seed) is not int or seed in seen or seed not in expected or case["decks"]!=expected[seed]["decks"]
                or paired and case.get("first") is not expected[seed]["first"]
                or not paired and case.get("first",True) is not True):
            raise ValueError(f"invalid or duplicate ordered pair at {seed}")
        seen.add(seed)
    if not seen or (manifest.get("subset") is not True and len(seen) != len(expected)):
        raise ValueError("incomplete matrix")
    for i, entry in enumerate(manifest["decks"]):
        key = f"d{i:04}" if paired else f"d{i:03}"
        if entry["id"] != key:
            raise ValueError("deck ordering changed")
        for kind, ext in (("library","json"), ("ydk","ydk")):
            if sha(folder/kind/f"{key}.{ext}") != entry[kind]:
                raise ValueError(f"{kind} changed for {key}")
        if paired and catalogue().md_key(json.loads((folder/"library"/f"{key}.json").read_bytes()))!=entry["key"]:
            raise ValueError(f"paired deck key does not match {key}")
    return manifest


def input_digest(manifest):
    material = [manifest.get("base", FIRST_SEED),
                [(d["id"],d["ydk"],d["library"]) for d in manifest["decks"]]]
    if "stages" in manifest:
        material.append(manifest["stages"])
    if manifest["schema"]==PAIRED:
        material.extend([PAIRED,[(d["sourceID"],d["label"],d["key"]) for d in manifest["decks"]]])
    return hashlib.sha256(json.dumps(material,separators=(",",":")).encode()).hexdigest()


def select(manifest, args):
    cases = manifest["cases"]
    if args.seeds:
        requested = set(args.seeds)
    elif args.failed:
        rows = [json.loads(line) for line in args.failed.read_bytes().splitlines()]
        by_seed = {c["seed"]:c["decks"] for c in cases}
        first = {c["seed"]:c.get("first",True) for c in cases}
        digest = input_digest(manifest)
        if (len({x["seed"] for x in rows}) != len(rows) or any(
                x.get("inputs") != digest or type(x["ok"]) is not bool or type(x["seed"]) is not int
                or x["decks"] != by_seed.get(x["seed"])
                or "first" in x and x["first"] is not first.get(x["seed"]) for x in rows)):
            raise ValueError("report does not match this schedule")
        requested = {r["seed"] for r in rows if r["ok"] is False}
    else:
        requested = None
    if requested is not None:
        missing = requested - {c["seed"] for c in cases}
        if missing:
            raise ValueError(f"unknown seed {min(missing)}")
        cases = [c for c in cases if c["seed"] in requested]
    elif args.pair:
        cases = [c for c in cases if c["decks"] == args.pair]
    elif args.deck:
        cases = [c for c in cases if args.deck in c["decks"]]
    elif getattr(args,"added",False):
        if "stages" not in manifest:
            raise ValueError("--added requires an extended schedule")
        start = manifest["base"] + manifest["stages"][-2]**2
        cases = [c for c in cases if c["seed"] >= start]
    elif args.smoke and manifest["schema"]!=PAIRED:
        base = manifest.get("base",FIRST_SEED)
        first, old = set(), 0
        for size in manifest.get("stages",[len(manifest["decks"])]):
            # The first block offsets by half the field. Omit the
            # old-vs-old pairs already included in the earlier stage.
            first.update(range(base+old**2,base+old**2+min(size,2*(size-old))))
            old = size
        cases = [c for c in cases if c["seed"] in first]
    elif args.history:
        cases = [c for c in cases if c.get("history") or c.get("original_pass") is False]
    if not cases:
        raise ValueError("selection has no cases")
    return sorted(cases, key=lambda c: c["seed"])


def duet(seed, seat):
    return hashlib.sha256(f"{seed} {seat}".encode("ascii")).hexdigest()[:32]


def validate_answer(row):
    """Only one of the three native reply shapes is legal for each prompt."""
    seat = row["seat"]
    if type(seat) is not int or seat not in (0,1) or row["frame"]["board"]["my_player"] != seat:
        raise ValueError("wrong seat")
    keys = [k for k in ("row","unoffered","copies") if row.get(k) is not None]
    if len(keys) != 1 or ("calls" in row) != (keys[0] == "unoffered"):
        raise ValueError("expected exactly one answer")
    choices = row["frame"]["choices"]
    if not isinstance(choices,list):
        raise ValueError("missing menu")
    if keys[0] == "row":
        index = row["row"]
        if type(index) is not int or not 0 <= index < len(choices):
            raise ValueError("answer outside the offered menu")
    elif keys[0] == "unoffered":
        if (choices or not isinstance(row["calls"],list) or row["unoffered"] != row["facts"]["ask"]
                or len(row["unoffered"]) != 4):
            raise ValueError("inconsistent unoffered answer")
    else:
        api,indices = row["copies"]
        menu = row["frame"].get("selection")
        if api == "blind":
            from .shadow.engine import blind_count
            count = blind_count(row["frame"])
            if (row.get("armed") is not False or not count or not isinstance(indices,list)
                    or len(indices) != 1 or type(indices[0]) is not int or not 0 <= indices[0] < count
                    or row["facts"].get("ask") != ["RunList",seat,138,0]):
                raise ValueError("invalid automatic blind selection")
            return
        if (row["frame"]["window"] != "RunList" or not isinstance(menu,dict)
                or menu.get("picked") != [] or type(menu.get("multi")) is not bool
                or any(type(menu.get(k)) is not int for k in ("count","min","max"))
                or not 1 <= menu["min"] <= min(menu["max"],menu["count"]) or menu["count"] < 2
                or api != ("multi" if menu["multi"] else "list")
                or not menu["multi"] and menu["min"] != 1
                or not isinstance(indices,list) or len(indices) != menu["min"]
                or any(type(x) is not int or x != i for i,x in enumerate(indices))
                or not choices):
            raise ValueError("invalid automatic copies")
        required = "pick" if menu["multi"] else "list"
        for index in indices:
            matching = [option for option in choices if option.get("args") == [index]]
            if (len(matching) != 1 or type(matching[0]["args"][0]) is not int
                    or matching[0].get("api") != required):
                raise ValueError("automatic answer was not uniquely offered")


def result_of(path, case, *, generated=False, first=True, fixed=None):
    """The original shadow may have failed. It is not the replay verdict."""
    with gzip.open(path, "rb") as stream:
        header = json.loads(next(stream))
        if (header.get("fixed") != fixed or header.get("seed") != case["seed"] or header.get("decks") != case["decks"]
                or type(first) is not bool or header.get("first") is not first or header.get("room") is not True
                or header.get("choices") != case["seed"] + CHOICE_OFFSET):
            raise ValueError("recording does not match the selected game")
        last = None
        prompts = [0,0]
        sequences, offsets = [0,0], [0,0]
        for line in stream:
            row = json.loads(line)
            if "failed" in row or "pending" in row or "stuck" in row:
                raise ValueError("incomplete driver request")
            if any(e.get("name") in ("ManualInput","Gap","SubmitError") for e in row.get("events",())):
                raise ValueError("unconfirmed or manual input")
            if "seat" in row:
                seat = row["seat"]
                if (type(seat) is not int or seat not in (0,1) or type(row.get("seq")) is not int
                        or row["seq"] != sequences[seat]+1):
                    raise ValueError("discontinuous seat sequence")
                sequences[seat] = row["seq"]
            if row.get("facts") is not None:
                validate_answer(row)
                events = row["facts"]
                if (events.get("lost") or events.get("log_at") != offsets[seat]
                        or not isinstance(events.get("log"),list)):
                    raise ValueError("discontinuous public events")
                offsets[seat] += len(events["log"])
                prompts[seat] += 1
            if last is not None and last.get("end"):
                raise ValueError("data after outcome")
            last = row
    if last is None:
        raise ValueError("empty recording")
    end = last
    if end.get("end") is not True or len(end.get("rooms", ())) != 2:
        raise ValueError("missing two-seat outcome")
    for seat, report in enumerate(end["rooms"]):
        terminal = report["terminal"]
        board = terminal["board"]
        if (not sequences[seat] or terminal["log_at"] != offsets[seat]
                or board["my_player"] != seat or board["turn"] != end["turn"] or board["lp"] != end["lp"]
                or terminal["finish"] != end["finish"] or terminal["result"] != end["result"]):
            raise ValueError(f"inconsistent outcome for seat {seat}")
        if generated:
            tail = report.get("tail") or {}
            if (any(report.get(k) for k in ("wrong","unknown","differs","behind","mismatch","landed","stood",
                                            "mistakes","tail_error"))
                    or not tail.get("through_end") or tail.get("questions") != prompts[seat]
                    or tail.get("rows") != terminal["log_at"] + len(terminal["log"])
                    or any(tail["stats"].get(k) for k in ("landed","stood","requests let differ"))):
                why = report.get("mistakes") or report.get("tail_error") or "incomplete follow"
                raise ValueError(f"seat {seat}: {str(why)[:300]}")
    return {k:end[k] for k in ("turn","lp","result","finish")}


@lru_cache(maxsize=1)
def catalogue():
    from .cards import Cards
    return Cards.load()


def check_sdk(folder, case, *, files_only=False):
    """Re-run the room converter against both recorded SDK conversations."""
    checks = []
    if len(case.get("sdk", [])) != 2:
        raise ValueError("missing two SDK journals")
    for seat, digest in enumerate(case["sdk"]):
        path = folder/"sdk"/f"{case['seed']}-{seat}.jsonl.gz"
        if sha(path) != digest:
            raise ValueError(f"journal changed for seat {seat}")
        with gzip.open(path, "rb") as source:
            header = json.loads(next(source))
            last = None
            for line in source:
                last = line
        if header.get("duel") != duet(case["seed"], seat) or header.get("terminal_version") != 1:
            raise ValueError("wrong SDK journal or no terminal interval")
        expected = "Draw" if case["result"] == 3 else ("Win" if case["result"] == seat+1 else "Lose")
        if not last or json.loads(last).get("over") != expected:
            raise ValueError(f"SDK outcome differs for seat {seat}")
        if files_only:
            continue
        from .room.record import check
        counts, issues = check(path, catalogue())
        if (issues or not counts["sdk_through_end"]
                or any(counts[k] for k in ("refused","amended","failed","broken","otherwise"))):
            issue = next((item for item in issues if item[0] is not None), issues[:1])
            raise ValueError(f"seat {seat} SDK: {str(issue)[:300]} {counts}")
        checks.append(counts["questions"])
    return checks


def local_path(path, wine):
    here = Path(path).resolve()
    return "Z:" + here.as_posix() if wine else str(here)


def command(args):
    if args.wine and not args.python:
        raise ValueError("Wine requires --python pointing to Windows python.exe")
    return ([args.wine] if args.wine else []) + [args.python or sys.executable, "-I", "-B"]


def worker_environment(wine):
    from . import catalog
    from .room.access import child_environment
    return child_environment(DUELFRAME_TABLES_ID=catalog.current().id,
                             DUELFRAME_TABLES_HOME=local_path(catalog.cache_dir(),wine))


def pin_worker(identifier):
    from . import catalog
    catalog.pin(identifier)


def replay_case(args, case):
    folder = args.folder
    game = folder/"games"/f"{case['seed']}.jsonl.gz"
    if not case.get("native") or sha(game) != case["native"]:
        raise ValueError("missing or changed engine recording")
    original = result_of(game, case, first=case.get("first",True))
    if any(case.get(k) != v for k,v in original.items()):
        raise ValueError("recorded terminal does not match manifest")
    if args.check == "files" and "sdk" in case:
        check_sdk(folder,case,files_only=True)
    if args.check in ("sdk", "both"):
        try:
            original["sdk_questions"] = check_sdk(folder, case)
        except (ValueError,OSError,KeyError,TypeError,StopIteration) as error:
            original["sdk_failure"] = str(error) or "empty journal"
    if args.check in ("shadow", "both"):
        boot = "import sys;sys.path.insert(0,sys.argv.pop(1));from duelframe.shadow.audit import main;main()"
        with tempfile.TemporaryDirectory() as tmp:
            win = lambda path: local_path(path,args.wine)
            cmd = command(args) + ["-c",boot,win(ROOT),win(game),"--game",win(args.game),
                                   "--library",win(folder/"library"),"--out",win(tmp)]
            process = subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                                     env=worker_environment(args.wine))
            output = Path(tmp)/"audit.json"
            if not output.exists():
                raise RuntimeError(process.stderr[-400:].decode("utf-8",errors="replace") or "no shadow report")
            report = json.loads(output.read_bytes())
        views = report.get("views", [])
        if (process.returncode or not report["complete"] or [v["seat"] for v in views] != [0,1]
                or any(not v.get("through_end") or not v["complete"] or v["unlabelled"]
                       or v["known"] != v["correct"] for v in views)):
            failure = next((v.get("failure") for v in views if not v["complete"]), None)
            original["shadow_failure"] = report.get("failure") or failure or "missing full shadow outcome"
        original["views"] = views
    failures = [original[k] for k in ("sdk_failure","shadow_failure") if k in original]
    if failures:
        original["failure"] = " / ".join(failures)
    return original


def run_driver(args, case, game, port):
    win = lambda path: local_path(path,args.wine)
    seed = case["seed"]
    a,b = (args.out/"library"/f"{key}.json" for key in case["decks"])
    cmd = command(args) + [win(DRIVER),win(args.game),win(a),win(b),str(seed),str(seed+CHOICE_OFFSET),
                           str(case.get("first",True)),win(game),str(port) if port else "-","room"]
    with (args.out/"logs"/f"{seed}.engine.log").open("xb") as log:
        process = subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,env=worker_environment(args.wine))
    if process.returncode:
        raise RuntimeError(f"engine exited with {process.returncode}, see logs/{seed}.engine.log")


def run_with_agent(args, case, game):
    """Start only the loopback room and two local SDK seats for this case."""
    from .room.server import serve

    seed = case["seed"]
    journals = args.out/"logs"/str(seed)
    journals.mkdir()
    with (args.out/"logs"/f"{seed}.agent.log").open("x",encoding="utf-8") as log:
        def run(url):
            port = urlsplit(url).port
            with tempfile.TemporaryDirectory() as tmp:
                marker = Path(tmp)/"local.txt"
                marker.write_text("local",encoding="ascii")
                cmd = [sys.executable,"-B","-u","-m","ladder_sdk","play","--server",url,"--ladder","md",
                       "--agent",str(args.agent.resolve()),"--name","fixture","--version","1","--key-file",str(marker),
                       "--parallel","2"]
                for deck in sorted(set(case["decks"])):
                    cmd.extend(["--deck",str((args.out/"ydk"/f"{deck}.ydk").resolve())])
                env = dict(worker_environment(False),LADDER_CACHE=tmp,PYTHONDONTWRITEBYTECODE="1")
                with subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,env=env) as child:
                    try:
                        while True:
                            if child.poll() is not None:
                                raise RuntimeError(f"SDK exited before registration, see logs/{seed}.agent.log")
                            link = HTTPConnection("127.0.0.1",port,timeout=10)
                            try:
                                from .room import access
                                link.request("GET","/v1/ready",headers=access.headers(access.DEFAULT_KEY))
                                status = json.loads(link.getresponse().read())
                            finally:
                                link.close()
                            if status.get("ready"):
                                break
                            time.sleep(0.1)
                        run_driver(args,case,game,port)
                    finally:
                        if child.poll() is None:
                            child.terminate()
                            try:
                                child.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                child.kill()

        serve(catalogue(),database=args.cards,address="127.0.0.1",port=0,room=0,run=run,
              log=lambda msg:print(msg,file=log,flush=True),folder=journals,most=0,game_decks=False)
    seats = {duet(seed,seat):seat for seat in (0,1)}
    hashes = [None,None]
    for path in journals.glob("*.gz"):
        with gzip.open(path,"rb") as f:
            seat = seats.pop(json.loads(next(f))["duel"])
        final = args.out/"sdk"/f"{seed}-{seat}.jsonl.gz"
        path.rename(final)
        hashes[seat] = sha(final)
    if seats:
        raise ValueError("not all SDK seats were recorded")
    journals.rmdir()
    return hashes


def generate_case(args, case):
    seed = case["seed"]
    game = args.out/"games"/f"{seed}.jsonl.gz"
    data = {}
    if args.agent:
        data["sdk"] = run_with_agent(args,case,game)
    else:
        run_driver(args,case,game,None)
    data["native"] = sha(game)
    data.update(result_of(game,case,first=case.get("first",True)))
    # Keep a complete failing recording available to the next revision.
    case.update(data)
    if args.agent:
        data["sdk_questions"] = check_sdk(args.out,case)
    result_of(game,case,generated=True,first=case.get("first",True))
    return data


def measure(args, case):
    record = dict(seed=case["seed"],decks=case["decks"],ok=False)
    try:
        if args.action == "generate":
            record.update(generate_case(args,case))
        else:
            record.update(replay_case(args,case))
        record["ok"] = "failure" not in record
    except Exception as error:
        record["failure"] = f"{type(error).__name__}: {error}"[:800]
    return record


def run(args, source, selected):
    from . import catalog
    generate = args.action == "generate"
    report = args.out/"results.jsonl" if generate else args.out
    if generate:
        from .cards import check_md_sections
        from .live.session import load_recipe
        if not DRIVER.is_file():
            raise ValueError("run the generator from a DuelFrame source checkout")
        if args.agent and (not args.agent.is_file() or not args.cards or not args.cards.is_file()):
            raise ValueError("--agent requires a local policy file and --cards database")
        if not args.agent and args.cards:
            raise ValueError("--cards requires --agent")
        args.out.mkdir(parents=True,exist_ok=False)
        (args.out/".gitignore").write_text("*\n",encoding="ascii")
        for kind,ext in (("ydk","ydk"),("library","json")):
            (args.out/kind).mkdir()
            for entry in source["decks"]:
                path = args.folder/kind/(entry["id"]+"."+ext)
                copy = args.out/kind/path.name
                shutil.copyfile(path,copy)
                if sha(copy) != entry[kind]:
                    raise ValueError("a deck changed during preparation")
        for sub in ("games","sdk","logs"):
            (args.out/sub).mkdir()
        # A card table can change between preparing and running a
        # schedule. Recheck the actual ordered cards under this build.
        for entry in source["decks"]:
            key = entry["id"]
            original = load_recipe(args.out/"library"/f"{key}.json")[0]
            check_md_sections(catalogue(),original)
            if load_recipe(args.out/"ydk"/f"{key}.ydk",catalogue())[0] != original:
                raise ValueError(f"card mapping changed for {key}, prepare a new schedule")
        env = dict(driver=sha(DRIVER),policy=sha(args.agent) if args.agent else "random",
                   cards=catalog.current().files["cards.json"],table_id=catalog.current().id,
                   duel_dll=sha(args.game/"masterduel_Data/Plugins/x86_64/duel.dll"))
        if args.agent:
            import ladder_sdk
            env.update(sdk=ladder_sdk.__version__,database=sha(args.cards))
        selected = [dict(seed=c["seed"],decks=c["decks"],history=c.get("history",[]),
                         **({"first":c["first"]} if source["schema"]==PAIRED else {})) for c in selected]
    else:
        if args.check!="files":
            pin_worker(source.get("environment",{}).get("table_id",catalog.bootstrap().id))
        report.parent.mkdir(parents=True,exist_ok=True)
    failed = 0
    inputs = input_digest(source)
    # SDK conversion runs in Python. Give it independent interpreters
    # when requested. The native driver already runs in a subprocess.
    workers = min(args.jobs, len(selected))
    sdk = not generate and args.check in ("sdk","both")
    executor = ProcessPoolExecutor if sdk and workers > 1 else ThreadPoolExecutor
    if executor is ProcessPoolExecutor:
        # A large --seed list has already been applied by select().
        # Do not send the entire filter to each worker for every duel.
        args = argparse.Namespace(**{k:v for k,v in vars(args).items()
                                    if k in ("action","folder","check","game","python","wine")})
    init = dict(initializer=pin_worker,initargs=(catalog.current().id,)) if executor is ProcessPoolExecutor else {}
    with report.open("x",encoding="utf-8") as stream, executor(max_workers=workers,**init) as pool:
        futures = {}
        for case in selected:
            try:
                task = pool.submit(measure,args,case)
            except Exception as error:
                # A dead worker can also prevent later submissions.
                task = Future()
                task.set_exception(error)
            futures[task] = case
        for done, future in enumerate(as_completed(futures),1):
            case = futures[future]
            try:
                result = future.result()
            except Exception as error:
                # Serialization errors and a broken process pool occur
                # outside measure(). Preserve every seed for --failed.
                result = dict(seed=case["seed"],decks=case["decks"],ok=False,
                              failure=f"worker {type(error).__name__}: {error}"[:800])
            result["inputs"] = inputs
            if source["schema"]==PAIRED:
                result["first"] = case["first"]
            if generate:
                case["original_pass"] = result["ok"]
            print(json.dumps(result,separators=(",",":")),file=stream,flush=True)
            if not result["ok"]:
                failed += 1
                print(f"{result['seed']} failed: {result['failure']}",file=sys.stderr,flush=True)
            if done % 100 == 0:
                print(f"{done}/{len(selected)} checked, {failed} failed",flush=True)
    if generate:
        size = len(source["decks"])
        expected = size if source["schema"]==PAIRED else size**2
        output = dict(schema=source["schema"],base=source.get("base",FIRST_SEED),decks=source["decks"],
                      environment=env,cases=selected,subset=len(selected)!=expected)
        if "stages" in source:
            output["stages"] = source["stages"]
        store_json(args.out/"matrix.json",output)
    count = len(selected)
    print(f"{count-failed}/{count} passed, {failed} failed. Report {report}")
    return int(bool(failed))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action",required=True)
    prep = actions.add_parser("prepare",help="convert local YDKs and save a deterministic schedule")
    prep.add_argument("folder",type=Path)
    prep.add_argument("--ydk",required=True,type=Path)
    prep.add_argument("--size",type=int,default=100)
    prep.add_argument("--base",type=int,default=FIRST_SEED)
    paired = actions.add_parser("prepare-pairs",help="one distinct opponent per source, alternating who starts")
    paired.add_argument("folder",type=Path)
    paired.add_argument("--ydk",required=True,type=Path)
    paired.add_argument("--base",type=int,default=PAIRED_SEED)
    paired.add_argument("--metadata",type=Path,help="optional JSON array of sourceID and label per input")
    extend = actions.add_parser("extend",help="append new YDKs without changing earlier seeds")
    extend.add_argument("folder",type=Path)
    extend.add_argument("--from",dest="previous",type=Path,required=True)
    extend.add_argument("--ydk",type=Path,required=True,help="directory of additional decks only")
    for action in ("list","generate","replay"):
        command_parser = actions.add_parser(action)
        command_parser.add_argument("folder",type=Path)
        group = command_parser.add_mutually_exclusive_group()
        group.add_argument("--seed",dest="seeds",type=int,action="append")
        group.add_argument("--pair",nargs=2,metavar=("SOURCE","OPPONENT"))
        group.add_argument("--deck")
        group.add_argument("--history",action="store_true")
        group.add_argument("--smoke",action="store_true")
        group.add_argument("--added",action="store_true",help="only pairs involving decks from the latest extension")
        group.add_argument("--failed",type=Path,help="repeat failed seeds in a previous JSONL report")
        if action == "list":
            continue
        command_parser.add_argument("--out",type=Path,required=True,help="new run directory or replay report file")
        command_parser.add_argument("--game",type=Path,help="local engine assets used by mf_runtime_md_engine.py")
        command_parser.add_argument("--python",type=Path,help="Windows Python executable")
        command_parser.add_argument("--wine",type=Path,help="Wine executable on Linux")
        command_parser.add_argument("--jobs",type=int,default=1)
        if action == "generate":
            engine = command_parser.add_mutually_exclusive_group(required=True)
            engine.add_argument("--agent",type=Path,help="local SDK agent file")
            engine.add_argument("--random",action="store_true",help="seeded driver without SDK journals")
            command_parser.add_argument("--cards",type=Path)
        else:
            command_parser.add_argument("--check",choices=("shadow","sdk","both","files"),default="shadow")
    args = parser.parse_args(argv)
    try:
        if args.action=="prepare-pairs":
            tags = json.loads(args.metadata.read_bytes()) if args.metadata else None
            if args.metadata and not isinstance(tags,list):
                raise ValueError("metadata must be a JSON array")
            plan = prepare(args.ydk,args.folder,base=args.base,paired=True,metadata=tags)
            print(f"{len(plan['decks'])} decks, {len(plan['cases'])} games in {args.folder}")
            return 0
        if args.action in ("prepare","extend"):
            plan = (prepare(args.ydk,args.folder,args.size,args.base) if args.action == "prepare"
                    else prepare(args.ydk,args.folder,previous=args.previous))
            print(f"{len(plan['decks'])} decks, {len(plan['cases'])} games in {args.folder}")
            return 0
        source = load(args.folder,replay=args.action=="replay" and args.check!="files")
        selected = select(source,args)
        if args.action == "list":
            for case in selected:
                print(case["seed"],*case["decks"],case.get("first",True))
            return 0
        if args.jobs < 1:
            raise ValueError("--jobs must be positive")
        if args.action == "generate" or args.check in ("shadow","both"):
            if not args.game or not args.game.is_dir():
                raise ValueError("--game must refer to the local game directory")
            if os.name != "nt" and not args.wine:
                raise ValueError("use Windows Python or specify --wine and --python")
            command(args)
        return run(args,source,selected)
    except (KeyError,ValueError,OSError,TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
