"""DuelFrame's immutable MD data snapshots. Loading a table never starts a network request."""

from __future__ import annotations

import hashlib
import io
import json
import os
from functools import lru_cache
from pathlib import Path
import re
import shutil
import threading
from typing import NamedTuple
from uuid import uuid4
from zipfile import ZipFile

SCHEMA = "duelframe.tables/1"
FILES = {
    "cards.json": "duelframe.cards/1",
    "md/pool.json": "duelframe.pool/1",
    "md/declarations.json": "duelframe.declarations/1",
    "md/effects.json": "mirrorforce.md.effects/21",
    "md/order.json": "duelframe.md.order/1",
    "md/traits.json": "duelframe.traits/1",
    "md/hand_limit.json": "mirrorforce_v7_ordinary_hand_limit/v2",
    "room/asks.json": "mirrorforce.room.asks/4",
}
# Offline recovery tables have no claim to a current ladder pool.
STARTER = tuple(name for name in FILES if name!="md/pool.json")
BUILTIN = Path(__file__).resolve().parent
HEX = re.compile("[a-f0-9]{64}")
INDEX_LIMIT = 16384
ARCHIVE_LIMIT = 16 * 1024 * 1024
TABLE_LIMIT = 16 * 1024 * 1024


class CatalogError(ValueError):
    """An incompatible or incomplete data release."""


def require(value, what):
    if not value:
        raise CatalogError(what)


def encode(value):
    return json.dumps(value,sort_keys=True,allow_nan=False,separators=(",",":")).encode("ascii")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs), "duplicate field in JSON")
    return d


def decode(raw):
    def invalid(_):
        raise CatalogError("non-finite JSON number")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=invalid)


def read(path, limit):
    require(not path.is_symlink() and path.is_file(), "missing data file")
    with path.open("rb") as stream:
        data = stream.read(limit+1)
    require(0 < len(data) <= limit, "invalid data size")
    return data


def manifest(raw):
    require(len(raw) <= INDEX_LIMIT, "oversize table manifest")
    data = decode(raw)
    require(isinstance(data,dict) and set(data)=={"schema","environment","revision","id","files","archive","bytes"}
            and data["schema"]==SCHEMA and data["environment"]=="md", "unsupported table manifest")
    require(type(data["revision"]) is int and 0 < data["revision"] < 2**53
            and type(data["bytes"]) is int and 0 < data["bytes"] <= ARCHIVE_LIMIT, "invalid release metadata")
    files = data["files"]
    require(isinstance(files,dict) and files.keys()==FILES.keys() and
            all(isinstance(x,str) and HEX.fullmatch(x) for x in [*files.values(),data["archive"]])
            and data["id"]==sha(encode(files)), "invalid table identity")
    return data


def verify_tables(blobs):
    """Cross-check the independently generated tables before publishing or installing."""
    try:
        return _validate(blobs)
    except CatalogError:
        raise
    except (ValueError,TypeError,AttributeError,KeyError,IndexError,OverflowError,RecursionError) as exc:
        raise CatalogError("malformed table data") from exc


def _validate(blobs):
    require(blobs.keys()==FILES.keys(), "missing tables")
    tables = {}
    for name, schema in FILES.items():
        require(0 < len(blobs[name]) <= TABLE_LIMIT, "invalid table size")
        obj = decode(blobs[name])
        require(isinstance(obj,dict) and obj.get("schema")==schema, "unsupported " + name)
        tables[name] = obj
    cards = tables["cards.json"]
    source = tables["md/effects.json"]["source"]
    require(isinstance(source,dict) and all(isinstance(source.get(k),str) and HEX.fullmatch(source[k])
                                         for k in ("cards","scripts")), "invalid source")
    require(all(tables[name]["source"]==source for name in ("md/traits.json","md/order.json","room/asks.json"))
            and cards["source"]["cards"]==tables["md/declarations.json"]["cards"]==source["cards"]
            and cards["relation_source"]==source["scripts"], "mixed card or script sources")
    require(cards["columns"]==["passcode","type","attribute","race","level","attack","defense"], "card columns")
    for name in ("cards","artworks","md","md_artworks"):
        width = 7 if name=="cards" else 2
        rows = cards[name]
        require(isinstance(rows,list)
                and all(isinstance(r,list) and len(r)==width and all(type(x) is int for x in r)
                        and r[0]>0 for r in rows)
                and len({r[0] for r in rows})==len(rows), "invalid or duplicate "+name)
    codes = {row[0] for row in cards["cards"]}
    art, md = dict(cards["artworks"]),dict(cards["md"])
    require(codes and md and all(v in codes and v!=k for k,v in art.items())
            and all(art.get(v,v) in codes for v in md.values()), "unmapped passcode")
    originals = dict(cards["md_artworks"])
    require(all(k in md and v in md and v not in originals and md[k]==md[v]
                for k,v in originals.items()), "inconsistent alternate artwork")
    check_pool(cards,tables["md/pool.json"])
    # Older snapshots predate the numeric procedure table and replay step by step.
    xyz = tables["room/asks.json"].get("xyz",{})
    ranks = {str(row[0]):row[4] & 255 for row in cards["cards"] if row[1] & 0x800000}
    require(isinstance(xyz,dict) and all(
        code in ranks and isinstance(bounds,list) and len(bounds)==3 and all(type(x) is int for x in bounds)
        and 0 < bounds[0] == ranks[code] and 2 <= bounds[1] <= 7 and bounds[1] <= bounds[2] <= 255
        for code,bounds in xyz.items()), "invalid standard Xyz procedure")
    deferred = tables["room/asks.json"].get("implicit_shuffle", {})
    require(isinstance(deferred, dict) and all(
        code.isascii() and code.isdecimal() and str(int(code)) == code and int(code) in codes
        and isinstance(indices, list) and 1 <= len(indices) <= 16
        and all(type(i) is int and 0 <= i < 16 for i in indices)
        and indices == sorted(set(indices)) for code, indices in deferred.items()),
        "invalid automatic shuffle metadata")
    defaults = tables["room/asks.json"].get("other_target", {})
    require(isinstance(defaults, dict) and all(
        code.isascii() and code.isdecimal() and str(int(code)) == code and int(code) in codes
        and type(index) is int and 0 <= index < 16 for code,index in defaults.items()),
        "invalid battle option metadata")
    selectors = tables["room/asks.json"].get("deck_order", {})
    require(isinstance(selectors, dict) and all(
        code.isascii() and code.isdecimal() and str(int(code)) == code and int(code) in codes
        and rule in ("unchanged", "target", "batch") and (rule != "batch" or code in deferred)
        for code,rule in selectors.items()), "invalid deck ordering evidence")
    groups = tables["room/asks.json"].get("resolution_groups",{})
    require(isinstance(groups,dict), "invalid resolution group table")
    for code,entries in groups.items():
        require(code.isascii() and code.isdecimal() and str(int(code))==code and int(code) in codes
                and isinstance(entries,list) and 1 <= len(entries) <= 32 and all(
                    isinstance(row,list) and len(row)==3 and all(type(x) is int for x in row)
                    and 0<=row[0]<16 and row[1] in (506,519) and 2<=row[2]<=9
                    for row in entries), "invalid resolution group")
        keys = {(effect,purpose) for effect,purpose,_ in entries}
        require(len(keys)==len(entries) and all((effect,519) in keys for effect,_ in keys),
                "ambiguous or incomplete resolution group")
    for name,width in (("materials",2),("material_names",3),("series",2),("references",2),("counter_permits",2)):
        require(isinstance(cards[name],list) and all(isinstance(row,list) and len(row)>=width
                and (name!="materials" or len(row)==2)
                and all(type(x) is int for x in row) for row in cards[name]), "invalid "+name)
    require(isinstance(cards["placements"],list)
            and all(type(a) is int and isinstance(b,str) and type(d) is int for a,b,d in cards["placements"]),
            "invalid placement rules")
    declarations = tables["md/declarations.json"]
    menus = declarations["menus"]
    kinds = {"140":"card","141":"main","143":"monster","147":"normal"}
    require(isinstance(menus,dict) and menus.keys()==kinds.keys()
            and all(isinstance(declarations[key],list) and all(type(x) is int and x>0 for x in declarations[key])
                    for key in ("hints","purposes")), "invalid declaration fields")
    for number, kind in kinds.items():
        menu = menus[number]
        ids, ops = menu["ids"],menu["opcodes"]
        require(menu["kind"]==kind and isinstance(ids,list) and ids and len(ids)==len(set(ids))
                and all(type(x) is int and x in md for x in ids)
                and isinstance(ops,list) and 0<len(ops)<=255 and all(type(x) is int and 0<=x<2**32 for x in ops),
                "invalid declaration catalogue")
    for name, groups in (
        ("md/effects.json", {dict:"cards options unnamed alone ways instead entire purposes",
                             int:"granted lined applied procedures summoning materials",
                             list:"applying levels ends apart told"}),
        ("md/traits.json", {dict:"cards"}),
        ("md/order.json", {dict:"ordered single system contextual",list:"forced"}),
        ("room/asks.json", {list:"asks binary words counters solving"}),
    ):
        for cls, fields in groups.items():
            for key in fields.split():
                items = tables[name][key]
                require(isinstance(items,dict) and all(k.isascii() and k.isdecimal() and type(v) is cls
                        for k,v in items.items()), "invalid "+name+" "+key)
    require(all(isinstance(tables["md/effects.json"][k],list)
                and all(type(x) is int and x>0 for x in tables["md/effects.json"][k])
                for k in ("branches","either","negating","groups","plain")), "missing effect groups")
    limits = tables["md/hand_limit.json"]
    ordinary, omitted = limits["codes"], limits["left_out"]
    # This generator hashes the scripts of canonical names in numeric
    # order. Its digest differs from the effect scanner's source tree.
    require(HEX.fullmatch(limits["scripts_sha256"]) and isinstance(ordinary,list) and isinstance(omitted,list)
            and ordinary and all(type(x) is int and x>0 for x in ordinary)
            and all(type(x) is int and reason in ("EFFECT_HAND_LIMIT","no script") for x,reason in omitted),
            "invalid hand-limit table")
    complete = ordinary + [x for x,_ in omitted]
    require(len(complete)==len(set(complete)) and set(complete)==codes-art.keys(),"incomplete hand limits")
    return len(md)


def series(flags):
    """YGOPro packs up to four full 16-bit set codes into a signed integer."""
    return sorted({flags>>i & 65535 for i in range(0,64,16)}-{0})


def check_pool(cards, policy):
    """The ladder pool is a subset of the IDs that MD may display."""
    require(policy["environment"]=="md" and policy["rules"].startswith("md-")
            and policy["source_database"]==cards["source"]["cards"]
            and all(HEX.fullmatch(policy[k]) for k in ("rules_sha256","database"))
            and policy["columns"]==["passcode","original","name_code","type","attribute","race",
                                    "level","attack","defense","setcode"], "wrong ladder environment")
    pool = set(policy["pool"])
    art, md = dict(cards["artworks"]),dict(cards["md"])
    stats = {code:values for code,*values in cards["cards"]}
    groups = {code:values for code,*values in cards["series"]}
    require(pool and len(pool)==len(policy["pool"]) and all(type(x) is int and x>0 for x in pool)
            and pool<={art.get(x,x) for x in md.values()}
            and set(policy["no_script"])<=pool and all(k.isdecimal() and int(k) in pool
                  and type(v) is int and 0<=v<=2 for k,v in policy["limits"].items()), "unmapped MD pool")
    seen = set()
    for row in policy["cards"]:
        require(isinstance(row,list) and len(row)==10 and all(type(x) is int for x in row),
                "invalid MD ladder row")
        code,original = row[:2]
        require(code not in seen and original in pool and art.get(code,code)==original
                and stats.get(code)==row[3:9] and groups.get(code,[])==series(row[9]),
                "ladder card differs from the conversion data")
        seen.add(code)
    require(pool<=seen, "missing original printings")


def unpack(info, archive):
    require(len(archive)==info["bytes"] and sha(archive)==info["archive"], "archive digest mismatch")
    blobs = {}
    with ZipFile(io.BytesIO(archive)) as z:
        entries = z.infolist()
        require(len(entries)==len(FILES) and {x.filename for x in entries}==FILES.keys(), "unexpected archive paths")
        for item in entries:
            require(item.orig_filename==item.filename and item.compress_type in (0,8)
                    and not (item.flag_bits & 1) and 0<item.file_size<=TABLE_LIMIT, "invalid archive member")
            # The fixed names in FILES are the only paths ever written to disk.
            data = z.read(item)
            require(len(data)==item.file_size and sha(data)==info["files"][item.filename], "table digest mismatch")
            blobs[item.filename] = data
    verify_tables(blobs)
    return blobs


class Snapshot(NamedTuple):
    folder: Path
    revision: int
    id: str
    files: dict


def cache_dir():
    root = os.getenv("DUELFRAME_TABLES_HOME")
    if root:
        return Path(root).expanduser().resolve()
    if os.name=="nt":
        return Path(os.environ["LOCALAPPDATA"]) / "DuelFrame" / "tables"
    return Path(os.environ.get("XDG_DATA_HOME",Path.home()/".local/share")) / "duelframe" / "tables"


@lru_cache(maxsize=1)
def bootstrap():
    files = {name:sha(read(BUILTIN/name,TABLE_LIMIT)) for name in STARTER}
    return Snapshot(BUILTIN,0,sha(encode(files)),files)


def inspect(folder):
    require(not folder.is_symlink(), "invalid snapshot directory")
    info = manifest(read(folder/"index.json",INDEX_LIMIT))
    blobs = {}
    for name, expected in info["files"].items():
        blobs[name] = read(folder/name,TABLE_LIMIT)
        require(sha(blobs[name])==expected, "damaged local table "+name)
    verify_tables(blobs)
    return Snapshot(folder,info["revision"],info["id"],info["files"])


def from_pointer(root, key):
    token = read(root/key,128).decode("ascii")
    require(re.fullmatch("[0-9a-f]{64}-[0-9a-f]{16}",token), "invalid snapshot pointer")
    found = inspect(root/token)
    require(found.id==token[:64], "snapshot pointer mismatch")
    return found


# A failed update leaves the last complete snapshot usable. A pinned worker
# must fail instead of silently joining a game with a different set of tables.
def select(root, pin=None):
    if pin:
        require(isinstance(pin,str) and HEX.fullmatch(pin), "invalid table pin")
    for key in ("current","previous"):
        try:
            found = from_pointer(root,key)
            if not pin or found.id==pin:
                return found
        except (OSError,ValueError,RecursionError):
            pass
    if pin:
        for folder in root.glob(pin+"-????????????????"):
            try:
                found = inspect(folder)
                if found.id==pin:
                    return found
            except (OSError,ValueError,RecursionError):
                pass
    base = bootstrap()
    require(not pin or pin==base.id, "recorded table snapshot not available")
    return base


_snapshot = None
_guard = threading.Lock()


def current():
    """Pin once per process, including all duels of a running listener."""
    global _snapshot
    if _snapshot is None:
        with _guard:
            if _snapshot is None:
                _snapshot = select(cache_dir(),os.getenv("DUELFRAME_TABLES_ID"))
    return _snapshot


def pin(identifier):
    """Select an existing snapshot before conversion, or verify an existing pin."""
    global _snapshot
    require(isinstance(identifier,str) and HEX.fullmatch(identifier), "invalid table pin")
    with _guard:
        if _snapshot is None:
            _snapshot = select(cache_dir(),identifier)
        require(_snapshot.id==identifier, "worker was initialized with a different card catalogue")
    return _snapshot


def path(name):
    if name not in current().files:
        raise KeyError(name)
    return current().folder/name


def pool():
    """Return the deployed MD rules and card pool, or None for an offline starter."""
    if "md/pool.json" in current().files:
        return decode(read(path("md/pool.json"),TABLE_LIMIT))


def compatible(peer_id):
    """Clients predating data releases used the original bootstrap tables."""
    return current().id == (bootstrap().id if peer_id is None else peer_id)


def pin_recording(recording):
    """Call before importing the replay engine in a fresh desktop worker."""
    import gzip
    import lzma
    path = Path(recording)
    with (lzma if path.suffix==".xz" else gzip).open(path,"rb") as stream:
        raw = stream.readline(TABLE_LIMIT+1)
    require(len(raw)<=TABLE_LIMIT, "oversize recording header")
    head = json.loads(raw)
    pin(recording_id(head))
    verify_recording(head)
    os.environ["DUELFRAME_TABLES_ID"] = current().id


def recording_id(head):
    require(isinstance(head,dict), "invalid recording header")
    # Clients predating downloadable tables used their installed seed.
    # Never let a later active pointer silently change an old replay.
    pin = head["table_id"] if "table_id" in head else bootstrap().id
    require(isinstance(pin,str) and HEX.fullmatch(pin), "invalid recording table identifier")
    return pin


def verify_recording(head):
    """All replay entry points check the same snapshot before reading choices."""
    pin = recording_id(head)
    chosen = current()
    require(chosen.id==pin, f"replay requires DUELFRAME_TABLES_ID={pin}")
    if "tables" in head:
        require(isinstance(head["tables"],dict) and all(k in chosen.files and chosen.files[k]==v
                for k,v in head["tables"].items()),
                "recording table manifest does not match")


def atomic(path, raw):
    tmp = path.with_name(path.name+"."+uuid4().hex+".tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def activate(root, info, blobs):
    """Publish immutable files under one new pointer, serialized across updaters."""
    root.mkdir(parents=True,exist_ok=True)
    with (root/"activate.lock").open("a+b") as lock:
        if os.name=="nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX)
        previous = select(root)
        require(info["revision"]>=previous.revision, "older table release")
        if previous.revision==info["revision"]:
            require(previous.id==info["id"], "same revision with different contents")
            atomic(root/"current",previous.folder.name.encode("ascii"))
            return previous
        folder = root/(info["id"]+"-"+uuid4().hex[:16])
        folder.mkdir()
        try:
            for name in FILES:
                target = folder/name
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(blobs[name])
            (folder/"index.json").write_bytes(encode(info))
            snapshot = inspect(folder)
            if previous.revision:
                atomic(root/"previous",previous.folder.name.encode("ascii"))
            atomic(root/"current",folder.name.encode("ascii"))
        except BaseException:
            shutil.rmtree(folder,ignore_errors=True)
            raise
        return snapshot
