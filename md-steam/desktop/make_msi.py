"""Build a per-user Windows Installer from a verified DuelFrame portable bundle.

    py -3.12-64 make_msi.py DuelFrame-Windows-x64.zip DuelFrame-x64.msi 1.9.23 --server DuelFrame-Server.zip

No custom actions, services, credentials, game files, or administrator login.
Only the build machine needs Python 3.12 x64 and its msilib module.
"""

import argparse
import hashlib
import re
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath


UPGRADE = uuid.UUID("f731df52-329a-46c0-a0bd-a46c6119e954")
REQUIRED = frozenset({
    "DuelFrame.exe", "DuelFrame.Reader.exe", "LICENSE", "THIRD_PARTY_NOTICES.md", "LICENSE.reader.txt",
    "launch.py", "duelframe/cards.json", "duelframe/windows/LICENSE", "duelframe/windows/reader.py",
    "duelframe/windows/il2cpp.py", "duelframe/windows/deck.py", "duelframe/windows/actuator.py",
    "duelframe/windows/locales/en.json", "duelframe/windows/locales/zh.json", "duelframe/windows/plugin.py",
    "python/python.exe", "python/python312.zip", "python/python312.dll", "python/python312._pth",
    "python/LICENSE.txt", "python/vcruntime140.dll", "python/_sqlite3.pyd", "python/sqlite3.dll",
})


def guid(name):
    return "{" + str(uuid.uuid5(UPGRADE, name)).upper() + "}"


def unpack(bundle, folder):
    """Require a clean, fully checksummed tree before building a cabinet."""
    files = {}
    with zipfile.ZipFile(bundle) as archive:
        for entry in archive.infolist():
            name = entry.filename
            path = PurePosixPath(name)
            if (not name.startswith("DuelFrame/") or name != str(path) or ".." in path.parts
                    or any(c in name for c in "\\:|") or name.casefold() in files):
                raise ValueError(f"unexpected package entry {name}")
            files[name.casefold()] = name
        names = set(files.values())
        listing = archive.read("DuelFrame/SHA256SUMS").decode("utf8")
        expected = {name: digest for digest, name in (row.split("  ", 1) for row in listing.splitlines())}
        if names != {"DuelFrame/" + name for name in (*expected, "SHA256SUMS")}:
            raise ValueError("the manifest does not describe this application")
        if REQUIRED - expected.keys():
            raise ValueError(f"missing client dependencies: {sorted(REQUIRED - expected.keys())}")
        if any(n.lower().endswith((".cdb", ".ydk", ".bytes", "/duel.dll")) or
               n.lower() == "duel.dll" or n.startswith("extra-hand/") for n in expected):
            raise ValueError("unexpected external files in Windows application")
        for name in names:
            raw = archive.read(name)
            rel = name[len("DuelFrame/"):]
            if rel in expected and hashlib.sha256(raw).hexdigest() != expected[rel]:
                raise ValueError(f"corrupt file {rel}")
            path = folder / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
    return sorted((*expected, "SHA256SUMS"))


def check_server(folder, path):
    """Verify all shared runtime modules and numeric tables before packaging."""
    def shared(name):
        p = PurePosixPath(name)
        return (p.parent.as_posix() in {"duelframe", "duelframe/live", "duelframe/room",
                                       "duelframe/md", "duelframe/shadow",
                                       "duelframe/windows", "duelframe/windows/locales"}
                and p.suffix in (".py", ".json") and name not in (
                    "duelframe/shadow/learn.py", "duelframe/live/names.zh.json", "duelframe/live/names.en.json"))

    local = {p.relative_to(folder).as_posix() for p in (folder / "duelframe").rglob("*") if p.is_file()}
    with zipfile.ZipFile(path) as server:
        marker = "duelframe/__init__.py"
        roots = [n[:-len(marker)] for n in server.namelist() if n == marker or n.endswith("/" + marker)]
        if len(roots) != 1:
            raise ValueError("expected one server package")
        root = roots[0]
        files = [n[len(root):] for n in server.namelist() if n.startswith(root) and shared(n[len(root):])]
        if len(files) != len(set(files)) or set(files) != {name for name in local if shared(name)}:
            raise ValueError("client and server have different runtime files")
        for name in files:
            if server.read(root + name) != (folder / name).read_bytes():
                raise ValueError(f"client and server differ in {name}")
    return len(files)


def build(bundle, output, version, server=None):
    import msilib as msi
    from msilib import schema, sequence

    if not msi.Win64 or output.exists() or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("use Python 3.12 x64, a fresh MSI path and a three-part version")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        names = unpack(bundle, folder)
        if server is not None:
            print("Verified shared client and server files", check_server(folder, server))
        db = msi.init_database(str(output), schema, "DuelFrame", guid("product/" + version), version, "DuelFrame")
        # Word count 2 (compressed files) + 8 (per-user, no elevation).
        summary = db.GetSummaryInformation(1)
        summary.SetProperty(15, 10)
        summary.Persist()
        del summary
        def add(table, data):
            msi.add_data(db, table, data)

        add("Property", [
            ("UpgradeCode", "{" + str(UPGRADE).upper() + "}"), ("INSTALLLEVEL", "1"),
            ("ARPNOMODIFY", "1"), ("ARPPRODUCTICON", "DuelFrame.exe"),
            # Windows costs existing versioned binaries before removing the
            # old product. Always copy our complete, verified runtime during
            # that transaction. User data lives outside the program tree.
            ("REINSTALLMODE", "amus"),
            ("SecureCustomProperties", "DF_PREVIOUS;DF_NEWER"),
        ])
        add("Upgrade", [
            ("{" + str(UPGRADE).upper() + "}", None, version, None, 0, None, "DF_PREVIOUS"),
            ("{" + str(UPGRADE).upper() + "}", version, None, None, 2, None, "DF_NEWER"),
        ])
        add("LaunchCondition", [
            ("VersionNT64", "DuelFrame requires 64-bit Windows."),
            ("NOT DF_NEWER OR Installed", "A newer version of DuelFrame is installed."),
        ])
        add("Directory", [
            ("TARGETDIR", None, "SourceDir"), ("LocalAppDataFolder", "TARGETDIR", "."),
            ("AppPrograms", "LocalAppDataFolder", "Programs"),
            ("INSTALLDIR", "AppPrograms", "DUELFRAM|DuelFrame"),
            ("DesktopFolder", "TARGETDIR", "."), ("ProgramMenuFolder", "TARGETDIR", "."),
        ])
        for tab in ("InstallUISequence", "InstallExecuteSequence"):
            # The standard MSI actions manage rollback, repair and removal.
            steps = []
            for action, condition, seq in getattr(sequence, tab):
                if seq < 0 or action.endswith("Dlg") or action in ("SelectDirectory", "PrepareDlg"):
                    continue
                if tab == "InstallUISequence" and action not in (
                        "FindRelatedProducts", "LaunchConditions", "CostInitialize",
                        "FileCost", "CostFinalize", "ExecuteAction"):
                    continue
                steps.append((action, condition, {"FindRelatedProducts": 50, "RemoveExistingProducts": 1510}.get(action, seq)))
            add(tab, steps)
        msi.Feature(db, "Application", "DuelFrame", "DuelFrame desktop client", 1)
        cab = msi.CAB("DuelFrame.cab")
        folders = {Path("."): "INSTALLDIR"}
        for name in names:
            path = Path(name)
            for d in reversed(path.parents):
                if d not in folders:
                    ident = "D" + uuid.uuid5(UPGRADE, d.as_posix()).hex
                    add("Directory", [(ident, folders[d.parent], f"D{len(folders):07d}|{d.name}")])
                    folders[d] = ident
            ident = uuid.uuid5(UPGRADE, name).hex
            component, file = "C" + ident, "F" + ident
            location = folder / name
            number, key = cab.append(str(location), path.name, file)
            if key != file:
                raise ValueError("changed cabinet key")
            add("Component", [(component, guid("component/" + name), folders[path.parent], 256, None, file)])
            add("FeatureComponents", [("Application", component)])
            add("File", [(file, component, f"F{number:07d}|{path.name}", location.stat().st_size, None, None, 512, number)])
            if name == "DuelFrame.exe":
                add("Icon", [(name, msi.Binary(str(location)))])
                for target in ("DesktopFolder", "ProgramMenuFolder"):
                    add("Shortcut", [("Open" + target, target, "DUELFRAM|DuelFrame", component,
                                      "[#" + file + "]", None, "DuelFrame", None, name, 0, 1, "INSTALLDIR")])
        cab.commit(db)
        db.Commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("msi", type=Path)
    parser.add_argument("version")
    parser.add_argument("--server", type=Path, help="compare shared runtime files with this server source ZIP")
    args = parser.parse_args()
    build(args.archive, args.msi, args.version, server=args.server)
    print(args.msi.name, hashlib.sha256(args.msi.read_bytes()).hexdigest())
