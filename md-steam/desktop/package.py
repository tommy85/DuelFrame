"""Bundle the tested Windows client. Explicit inputs, no game files or account data."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sqlite3
from contextlib import closing
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def card_labels(path, cards):
    """A local display dictionary. Do not change the reader or the SDK card tables."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        names = dict(db.execute("SELECT id, name FROM texts"))
    art = dict(cards["artworks"])
    labels = {}
    for mid, code in cards["md"]:
        name = names.get(code) or names.get(art.get(code))
        if isinstance(name, str) and name.strip():
            labels[mid] = name
    return labels


def package(source, app, plugin, runtime, extra, reader, out, names_zh=None, names_en=None):
    files = {}

    def put(path, data):
        path = PurePosixPath(path)
        if path.is_absolute() or ".." in path.parts or any(c in str(path) for c in ("\\", ":")):
            raise ValueError(path)
        if str(path) in files:
            raise ValueError(f"duplicate {path}")
        files[str(path)] = data

    def binary(name, path):
        data = path.read_bytes()
        if not data.startswith(b"MZ"):
            raise ValueError(f"expected a Windows executable for {name}")
        put(name, data)

    binary("DuelFrame.exe", app)
    binary("Mods/DuelFrame.Desktop.dll", plugin)
    binary("extra-hand/bin/MD.MemoryHost.exe", reader)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        put(name, (source / name).read_bytes())
    desktop = source / "md-steam/desktop"
    for name in ("launch.py", "README.md"):
        put(name, (desktop / name).read_bytes())
    for sub in ("", "live", "shadow", "room", "md"):
        folder = source / "duelframe" / sub
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.suffix in (".py", ".json") and path.name != "learn.py":
                put(path.relative_to(source).as_posix(), path.read_bytes())
    with ZipFile(runtime) as z:
        if not {"python.exe", "python312.dll", "python312.zip", "LICENSE.txt"} <= set(z.namelist()):
            raise ValueError("a Windows Python 3.12 embeddable distribution is required")
        for entry in z.infolist():
            if entry.is_dir():
                continue
            name = entry.filename
            if len(PurePosixPath(name).parts) != 1 or "duel.dll" in name.lower():
                raise ValueError(name)
            put("python/" + name, z.read(entry))
    with ZipFile(extra) as z:
        for entry in z.infolist():
            name = entry.filename
            if not entry.is_dir() and (
                name
                in {
                    "LICENSE",
                    "README.md",
                    "README.zh-CN.md",
                    "fetch_data.py",
                    "data/extra_cids.json",
                    "native/LICENSE.yugioh-md-calculator",
                    "native/MemoryHost.cs",
                }
                or name.startswith("md_mcp/")
                and name.endswith((".py", ".json"))
            ):
                put("extra-hand/" + name, z.read(entry))
    for name in ("extra-hand/LICENSE", "extra-hand/native/LICENSE.yugioh-md-calculator", "extra-hand/md_mcp/deck.py"):
        if name not in files:
            raise ValueError(f"missing {name}")
    cards = json.loads(files["duelframe/cards.json"])
    for lang, db in (("zh", names_zh), ("en", names_en)):
        if db:
            names = card_labels(db, cards)
            print(lang, "display names", len(names), "of", len(cards["md"]))
            put("duelframe/live/names." + lang + ".json", json.dumps(names, ensure_ascii=False).encode())
    put("extra-hand/data/cid_map.json", json.dumps({mid: {"p": code} for mid, code in cards["md"]}).encode())
    put("SHA256SUMS", "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())).encode())
    with ZipFile(out, "x") as z:
        for name, data in sorted(files.items()):
            info = ZipInfo("DuelFrame/" + name)
            info.compress_type = ZIP_DEFLATED
            z.writestr(info, data)
    with ZipFile(out) as z:
        if (broken := z.testzip()) is not None:
            raise ValueError(broken)
    print(len(files), "files", hashlib.sha256(out.read_bytes()).hexdigest(), out.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for lang in ("zh", "en"):
        parser.add_argument("--names-" + lang, type=Path, help="optional local YGOPro CDB to label public actions")
    for name in ("source", "app", "plugin", "runtime", "extra", "reader", "out"):
        parser.add_argument(name, type=Path)
    package(**vars(parser.parse_args()))
