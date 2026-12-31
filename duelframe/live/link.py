"""Local, single-use exchange with the optional Windows desktop plugin."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
from uuid import UUID, uuid4

from .. import catalog


def publish(path, message):
    # A Windows rename can become visible while the writer still owns a
    # delete handle. Signal separately, only after the payload was closed.
    data = json.dumps(message, separators=(",", ":"), allow_nan=False).encode()
    with path.open("xb") as f:
        f.write(data)
    path.with_suffix(".ready").touch(exist_ok=False)


class Link:
    def __init__(self, pid, mode, output, root=None):
        if (mode, output) not in {("room", "engine"), ("ranked", "engine"), ("rating", "engine"),
                                   ("solo", "mouse"), ("solo", "engine"),
                                   ("check", "none")}:
            raise ValueError("unsupported plugin mode")
        root = Path(root) if root else Path(os.environ["LOCALAPPDATA"]) / "DuelFrame" / "links"
        token = os.environ.get("DUELFRAME_SESSION")
        # A consecutive match gets a fresh plugin lease and starts its
        # own sequence at one. F8 still stops the entire app invocation.
        self.pid, self.id = pid, uuid4().hex
        control = UUID(token).hex if token else self.id
        self.stop = root.parent / "stops" / control
        self.folder = root / self.id
        self.active = root / f"{pid}.json"
        self.config = dict(pid=pid, session=self.id, mode=mode, output=output, channel=2,
                           declarations=catalog.current().files["md/declarations.json"])
        self.commands = 0
        if token:
            self.config["control"] = control
        self.done = threading.Event()
        self.heartbeat = threading.Thread(target=self.pulse, name="duel-lease", daemon=True)

    def __enter__(self):
        self.folder.mkdir(parents=True)
        try:
            if self.active.exists():
                if time.time() - self.active.stat().st_mtime < 8:
                    raise RuntimeError("a desktop session is already using this client")
                self.active.unlink()
            # Transfer only the verified public declaration table. A lease
            # carries a digest, never a path supplied by another process.
            raw = catalog.read(catalog.path("md/declarations.json"),catalog.TABLE_LIMIT)
            catalog.require(catalog.sha(raw)==self.config["declarations"], "changed declaration catalogue")
            (self.folder/"declarations.json").write_bytes(raw)
            with self.active.open("x", encoding="utf8") as f:
                json.dump(self.config, f)
            self.heartbeat.start()
            return self
        except BaseException:
            (self.folder/"declarations.json").unlink(missing_ok=True)
            self.folder.rmdir()
            raise

    def read(self, name):
        if name == "command":
            name = f"command-{self.commands}"
        path = self.folder / (name + ".json")
        signal = path.with_suffix(".ready")
        if not signal.exists():
            return None
        if path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("plugin message is too large")
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        signal.unlink()
        path.unlink()
        return value

    def send(self, name, value):
        self.check()
        if name == "command":
            self.commands += 1
            name = f"command-{self.commands}"
        publish(self.folder / (name + ".json"), value)

    def pulse(self):
        while not self.done.wait(1):
            try:
                if json.loads(self.active.read_text("utf8")) != self.config:
                    break
                os.utime(self.active, None)
            except (ValueError, OSError):
                break
        self.done.set()

    def check(self):
        if self.stop.exists():
            raise InterruptedError("desktop output stopped")
        if self.done.is_set():
            raise RuntimeError("the desktop session was closed")
        if (failure := self.read("error")) is not None:
            raise RuntimeError(f"desktop plugin: {failure}")

    def connect(self, stop, timeout=8):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.check()
            stop()
            if (reply := self.read("listening")) is not None:
                if isinstance(reply,dict) and "declarations" not in reply:
                    raise RuntimeError("update the desktop plugin for versioned card declarations")
                if reply != self.config:
                    raise RuntimeError("the plugin acknowledged another client")
                self.check()
                stop()
                (self.folder / "connected.ready").touch(exist_ok=False)
                return
            time.sleep(0.05)
        raise ConnectionError("DuelFrame.Desktop.dll did not acknowledge this game window")

    def __exit__(self, kind=None, value=None, trace=None):
        self.done.set()
        self.heartbeat.join(2)
        try:
            if self.active.exists() and json.loads(self.active.read_text("utf8")) == self.config:
                self.active.unlink()
            # Retire the one-use namespace before enumerating it. A late
            # publication can no longer insert a file behind the cleanup.
            retired = self.folder.with_suffix(".closed")
            self.folder.rename(retired)
            for p in retired.iterdir():
                if p.suffix in (".json", ".part", ".tmp", ".ready"):
                    p.unlink(missing_ok=True)
            retired.rmdir()
        except (OSError, ValueError) as error:
            if value is None:
                raise
            if hasattr(value, "add_note"):
                value.add_note(f"desktop session cleanup failed: {error}")
