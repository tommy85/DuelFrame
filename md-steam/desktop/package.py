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
    for _, code in cards["md"]:
        for key in (code, art.get(code)):
            name = names.get(key)
            if isinstance(name, str) and name.strip():
                labels[key] = name.strip()
    return labels


def package(source, app, reader, runtime, out, plugin=None, names_zh=None, names_en=None):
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
    binary("DuelFrame.Reader.exe", reader)
    if plugin:
        binary("Mods/DuelFrame.Desktop.dll", plugin)
    put("LICENSE.reader.txt", (source / "md-steam/desktop-reader/LICENSE").read_bytes())
    put("duelframe/windows/LICENSE", (source / "duelframe/windows/LICENSE").read_bytes())
    notices = source if (source / "THIRD_PARTY_NOTICES.md").is_file() else source / "duelframe"
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        put(name, (notices / name).read_bytes())
    desktop = source / "md-steam/desktop"
    for name in ("launch.py", "README.md"):
        put(name, (desktop / name).read_bytes())
    for sub in ("", "live", "shadow", "room", "md", "windows", "windows/locales"):
        folder = source / "duelframe" / sub
        for path in sorted(folder.iterdir()):
            if (path.is_file() and path.suffix in (".py", ".json")
                    and path.name not in ("learn.py", "names.zh.json", "names.en.json")):
                put(path.relative_to(source).as_posix(), path.read_bytes())
    for name in ("reader.py", "deck.py", "actuator.py", "il2cpp.py", "locales/zh.json", "locales/en.json"):
        if "duelframe/windows/" + name not in files:
            raise ValueError(f"missing Windows client module {name}")
    # The embeddable distribution has its own standard library, SQLite,
    # VC runtime, license and isolated import path. Never consult PATH.
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3":
        raise ValueError("expected the official python-3.12.10-embed-amd64.zip")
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
    cards = json.loads(files["duelframe/cards.json"])
    for lang, db in (("zh", names_zh), ("en", names_en)):
        if db:
            names = card_labels(db, cards)
            if not names:
                raise ValueError(f"empty {lang} display name table")
            print(lang, "display names", len(names))
            data = {"schema": "duelframe.display-names/1", "names": names}
            put("duelframe/live/names." + lang + ".json", json.dumps(data, ensure_ascii=False, sort_keys=True).encode())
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
    parser.add_argument("--plugin", type=Path, help="optional authorized test-client plugin")
    for name in ("source", "app", "reader", "runtime", "out"):
        parser.add_argument(name, type=Path)
    package(**vars(parser.parse_args()))
