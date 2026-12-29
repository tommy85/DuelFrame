"""Manage our mod in an existing, compatible Windows installation.

No process writes, loader installation, Steam configuration or game binaries.
Only a manual request can modify Mods. The receipt lives with this user's
settings, so an unrelated DLL in the game's directory is never an upgrade.
"""

from contextlib import contextmanager
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from .constants import SUPPORTED_LAYOUTS
from ..shadow.engine import DLL_SHA256

PLUGIN = "DuelFrame.Desktop.dll"
LEGACY = ("MirrorForce.MD.dll", "MirrorForce.MD.Offline.dll",
          "MirrorForce.MD.Decks.dll", "MirrorForce.MD.Probe.dll")
DISABLED = ".duelframe-disabled"
DIGEST = re.compile(r"[0-9a-f]{64}")


class Unavailable(Exception):
    """A short code translated by the desktop application."""


def local(path):
    """Reject redirections, including an absent file below a junction."""
    if (not path.is_absolute() or ".." in path.parts or path.anchor.startswith("\\\\")
            or any(":" in part or part.endswith((" ", ".")) for part in path.parts[1:])):
        raise Unavailable("path")
    for item in (*reversed(path.parents), path):
        try:
            entry = item.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(entry.st_mode) or
                getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise Unavailable("path")
    return path


def digest(path):
    local(path)
    if not path.exists():
        return None
    if not path.is_file():
        raise Unavailable("path")
    with path.open("rb") as src:
        result = hashlib.sha256()
        for block in iter(lambda: src.read(1024*1024), b""):
            result.update(block)
        return result.hexdigest()


def running():
    """Ask Windows only if the game is running. Fail closed on error."""
    if os.name != "nt":
        raise Unavailable("windows")
    tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
    result = subprocess.run([str(tasklist), "/FO", "CSV", "/NH"], creationflags=subprocess.CREATE_NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if result.returncode or b'.exe"' not in result.stdout.lower():
        raise Unavailable("process")
    return any(row.lower().startswith(b'"masterduel.exe",') for row in result.stdout.splitlines())


@contextmanager
def exclusive(path):
    """Per-install lock, automatically released on process exit."""
    local(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Unavailable("busy") from exc
        yield


def write_file(path, content, previous=None):
    """Stage beside the final file. Never expose a partial DLL to the loader."""
    local(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".duelframe-", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if digest(path) != previous:
            raise Unavailable("changed")
        if previous is None:
            tmp.rename(path)
        else:
            tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class Deployment:
    def __init__(self, game, app, store):
        self.root = local(game)
        self.app = app
        self.mods = local(game / "Mods")
        self.output = self.mods / PLUGIN
        key = hashlib.sha256(os.fsencode(os.path.normcase(str(game)))).hexdigest()
        self.receipt = local(store / "plugins" / (key + ".json"))

    def read(self):
        if not self.receipt.exists():
            return [], {}
        try:
            data = json.loads(self.receipt.read_bytes())
            versions, paused = data["versions"], data["paused"]
            if (data["schema"] != 1 or not isinstance(versions, list) or not 1 <= len(versions) <= 2
                    or not isinstance(paused, dict) or not paused.keys() <= set(LEGACY)
                    or not all(DIGEST.fullmatch(v) for v in [*versions, *paused.values()])):
                raise ValueError()
        except (KeyError, TypeError, ValueError) as exc:
            raise Unavailable("receipt") from exc
        return versions, paused

    def payload(self):
        """Allow only the packaged, checksummed desktop component."""
        manifest, file = local(self.app / "SHA256SUMS"), self.app / "Mods" / PLUGIN
        if not manifest.is_file() or not (actual := digest(file)):
            raise Unavailable("bundle")
        expected = [line[:64] for line in manifest.read_text("utf8").splitlines()
                    if line[64:] == "  Mods/" + PLUGIN]
        if expected != [actual]:
            raise Unavailable("bundle")
        data = file.read_bytes()
        if not data.startswith(b"MZ") or hashlib.sha256(data).hexdigest() != actual:
            raise Unavailable("bundle")
        return data, actual

    def compatible(self):
        if (digest(self.root / "GameAssembly.dll") not in SUPPORTED_LAYOUTS or
                digest(self.root / "masterduel_Data/Plugins/x86_64/duel.dll") != DLL_SHA256):
            raise Unavailable("unsupported")
        return bool(digest(self.root / "MelonLoader/net6/MelonLoader.dll"))

    def legacy(self, paused):
        changes = {}
        for name in LEGACY:
            active, backup = self.mods / name, self.mods / (name + DISABLED)
            before, saved = digest(active), digest(backup)
            if name in paused:
                if (before, saved) not in ((paused[name], None), (None, paused[name])):
                    raise Unavailable("conflict")
                if before:
                    # A rollback may have restored the original. Moving
                    # it again needs the same confirmation as a new mod.
                    changes[name] = before
            elif saved:
                raise Unavailable("conflict")
            elif before:
                changes[name] = before
        return changes

    def transfer(self, files, restore):
        for name, value in files.items():
            a, b = self.mods / name, self.mods / (name + DISABLED)
            src, dest = (b, a) if restore else (a, b)
            if digest(dest) == value and not digest(src):
                continue
            if digest(src) != value or digest(dest) is not None:
                raise Unavailable("conflict")
            src.rename(dest)

    def run(self, action, *, pause=False):
        if action not in ("check", "install", "remove"):
            raise ValueError("unknown plugin action")
        if not local(self.root / "masterduel.exe").is_file():
            raise Unavailable("game")
        if action == "check":
            return self.apply(action, pause)
        with exclusive(self.receipt.with_suffix(".lock")):
            if running():
                raise Unavailable("running")
            return self.apply(action, pause)

    def apply(self, action, pause):
        original = digest(self.receipt)
        versions, paused = self.read()
        current = digest(self.output)
        if current and current not in versions:
            raise Unavailable("foreign")
        # Removal still works when the game has updated or the loader is gone.
        if action == "remove":
            if not versions:
                return "absent"
            self.legacy(paused)
            if running():
                raise Unavailable("running")
            if digest(self.receipt) != original or digest(self.output) != current:
                raise Unavailable("changed")
            if current:
                self.output.unlink()
            self.transfer(paused, True)
            if digest(self.receipt) != original:
                raise Unavailable("changed")
            self.receipt.unlink()
            return "removed"
        loader = self.compatible()
        payload, wanted = self.payload()
        changes = self.legacy(paused)
        if changes and not pause:
            raise Unavailable("legacy")
        if action == "check":
            if not loader:
                return "needs-loader" if current == wanted else "loader"
            return "present" if current == wanted else "repair" if versions else "ready"
        # Record both sides first. After an interruption either file is
        # recognisable and the next explicit request can finish or undo it.
        managed = [current, wanted] if current and current != wanted else [wanted]
        record = dict(schema=1, versions=managed, paused={**paused, **changes})
        if running():
            raise Unavailable("running")
        if digest(self.receipt) != original or digest(self.output) != current:
            raise Unavailable("changed")
        local(self.mods)
        self.mods.mkdir(exist_ok=True)
        pending = json.dumps(record).encode()
        write_file(self.receipt, pending, original)
        try:
            self.transfer(changes, False)
            if current != wanted:
                write_file(self.output, payload, current)
        except BaseException:
            self.transfer(changes, True)
            raise
        if digest(self.output) != wanted:
            raise Unavailable("changed")
        if len(managed) > 1:
            record["versions"] = [wanted]
            write_file(self.receipt, json.dumps(record).encode(), hashlib.sha256(pending).hexdigest())
        return "installed" if loader else "needs-loader"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "install", "remove"))
    parser.add_argument("game", type=Path)
    parser.add_argument("--pause-legacy", action="store_true")
    args = parser.parse_args(argv)
    try:
        store = Path(os.environ["LOCALAPPDATA"]) / "DuelFrame"
        app = Path(__file__).resolve().parents[2]
        answer = Deployment(args.game, app, store).run(args.action, pause=args.pause_legacy)
    except Unavailable as exc:
        answer = str(exc)
    except PermissionError:
        answer = "denied"
    except OSError:
        answer = "io"
    print(answer)
