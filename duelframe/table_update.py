"""Build, publish locally or check a DuelFrame table release. No SDK or game required."""

from __future__ import annotations

import argparse
from contextlib import closing
from http.client import HTTPSConnection, HTTPException
import io
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo
import zlib

from . import catalog as c

# Public Agent Ladder. An operator can point a whole installation at a staging
# feed with DUELFRAME_TABLE_URL. No match, account or deck data is sent.
DEFAULT_FEED = "https://120.53.0.49/static/duelframe/md/v1"
VERSION_LIMIT = 1024


def release_version(info):
    return dict(environment=info["environment"],version=info["revision"],
                id=info["id"],manifest=c.sha(c.encode(info)))


def read_version(raw):
    c.require(0<len(raw)<=VERSION_LIMIT,"invalid version file size")
    item = c.decode(raw)
    c.require(isinstance(item,dict) and item.keys()=={"environment","version","id","manifest"}
              and item["environment"]=="md" and type(item["version"]) is int and 0<item["version"]<2**53
              and all(isinstance(item[k],str) and c.HEX.fullmatch(item[k]) for k in ("id","manifest")),
              "expected the MD version file")
    return item


def package(source, revision, pool=None):
    blobs = {name:c.read(source/name,c.TABLE_LIMIT) for name in c.STARTER}
    blobs["md/pool.json"] = c.read(pool or source/"md/pool.json",c.TABLE_LIMIT)
    cards = c.decode(blobs["cards.json"])
    policy = c.decode(blobs["md/pool.json"])
    # Carry the installed database's set codes for every eligible printing.
    # Keep other public display objects and tokens for private games.
    groups = {code:values for code,*values in cards["series"]}
    for row in policy["cards"]:
        groups[row[0]] = c.series(row[9])
    cards["series"] = [[code,*v] for code,v in sorted(groups.items()) if v]
    blobs["cards.json"] = c.encode(cards)
    c.verify_tables(blobs)
    files = {name:c.sha(data) for name,data in blobs.items()}
    output = io.BytesIO()
    with ZipFile(output,"w") as z:
        for name,data in sorted(blobs.items()):
            entry = ZipInfo(name,(2026,1,1,0,0,0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry,data,compress_type=ZIP_DEFLATED)
    archive = output.getvalue()
    info = dict(schema=c.SCHEMA,environment="md",revision=revision,id=c.sha(c.encode(files)),
                files=files,archive=c.sha(archive),bytes=len(archive))
    c.unpack(c.manifest(c.encode(info)),archive)
    return info,archive


def publish(folder, info, archive):
    """The small version file becomes visible after both immutable downloads."""
    c.unpack(c.manifest(c.encode(info)),archive)
    folder.mkdir(parents=True,exist_ok=True)
    index = folder/"index.json"
    if index.exists():
        previous = c.manifest(c.read(index,c.INDEX_LIMIT))
        c.require(info["revision"]>previous["revision"] or info==previous,"release number already used")
    path = folder/(info["archive"]+".zip")
    if path.exists():
        c.require(c.read(path,c.ARCHIVE_LIMIT)==archive, "published archive changed")
    else:
        c.atomic(path,archive)
    version = release_version(info)
    c.atomic(folder/(version["manifest"]+".json"),c.encode(info))
    c.atomic(index,c.encode(info))
    c.atomic(folder/"version.json",c.encode(version))


def download(base, name, limit):
    url = urlsplit(base)
    c.require(url.scheme=="https" and url.hostname and url.username is None and url.password is None
              and not url.query and not url.fragment, "expected an HTTPS catalogue directory")
    with closing(HTTPSConnection(url.hostname,url.port,timeout=8)) as connection:
        connection.request("GET",url.path.rstrip("/")+"/"+name,headers={
            "User-Agent":"DuelFrame-data/1","Accept-Encoding":"identity","Cache-Control":"no-cache"})
        response = connection.getresponse()
        if response.status != 200:
            raise HTTPException(f"catalogue HTTP {response.status}")
        c.require(response.length is None or 0<response.length<=limit, "invalid download length")
        raw = response.read(limit+1)
        c.require(0<len(raw)<=limit, "oversize release file")
        return raw


def update(root, base, *, fetch=download):
    version = read_version(fetch(base,"version.json",VERSION_LIMIT))
    previous = c.select(root)
    if previous.revision > version["version"]:
        raise c.CatalogError("remote version older than installed release")
    if previous.revision == version["version"]:
        c.require(previous.id==version["id"], "ambiguous release number")
        return previous,False
    raw = fetch(base,version["manifest"]+".json",c.INDEX_LIMIT)
    c.require(c.sha(raw)==version["manifest"],"manifest digest mismatch")
    info = c.manifest(raw)
    c.require(info["environment"]==version["environment"] and info["revision"]==version["version"]
              and info["id"]==version["id"],"release changed during download")
    archive = fetch(base,info["archive"]+".zip",info["bytes"])
    return c.activate(root,info,c.unpack(info,archive)),True


def check(*, base=None, offline=False):
    """Run only at an explicit process boundary. Existing sessions stay pinned."""
    root = c.cache_dir()
    pin = os.getenv("DUELFRAME_TABLES_ID")
    error = None
    if offline or pin or os.getenv("DUELFRAME_TABLES_OFFLINE")=="1":
        snapshot,status = c.select(root,pin),"pinned" if pin else "local"
    else:
        try:
            snapshot,changed = update(root,base or os.getenv("DUELFRAME_TABLE_URL") or DEFAULT_FEED)
            status = "updated" if changed else "current"
        except (OSError,HTTPException) as exc:
            snapshot,status,error = c.select(root),"offline",type(exc).__name__
        except (ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,
                BadZipFile,NotImplementedError,zlib.error) as exc:
            snapshot,status,error = c.select(root),"rejected",type(exc).__name__
    return dict(event="tables",environment="md",version=snapshot.revision,id=snapshot.id,status=status,error=error)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command",required=True)
    build = actions.add_parser("build",help="validate generated JSON and create an independent release")
    build.add_argument("--source",type=Path,default=c.BUILTIN)
    build.add_argument("--pool",type=Path,help="MD pool.json built from the deployed ladder environment")
    build.add_argument("--out",type=Path,required=True)
    build.add_argument("--revision",type=int,required=True)
    query = actions.add_parser("check",help="download and activate verified updates")
    query.add_argument("--url")
    actions.add_parser("status",help="show the current local version without networking")
    args = parser.parse_args(argv)
    if args.command=="build":
        info,archive = package(args.source,args.revision,args.pool)
        publish(args.out,info,archive)
        print(json.dumps(info,sort_keys=True))
        return 0
    state = check(base=getattr(args,"url",None),offline=args.command=="status")
    print(json.dumps(state,sort_keys=True))
    return int(state["status"] in ("offline","rejected"))


if __name__=="__main__":
    raise SystemExit(main())
