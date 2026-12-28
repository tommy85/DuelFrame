"""Read the local player's duel events with the bundled Windows reader.

Only DATA commands, the player's input receipts and input timing signals
belong to this interface. All other messages are ignored before reading
their bodies. It has no connection to a game server.
"""

from __future__ import annotations

import collections
import base64
import io
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from .packets import ANSWERS, DATA, LAST, TIME, unpack

ROOM = 10
SOLO = 9
RANKED = 3
RATING = 19
# Only the two public choices appear on the command line. The client
# resolves the selected ranked lobby before opening a scoped reader.
ONLINE = {"room": ROOM, "ranked": RANKED}
QUEUES = {**ONLINE, "rating": RATING}
RANKED_MODES = (RANKED, RATING)


class RoomEnded(Exception):
    """The client is no longer in the selected duel."""


def local_mode(ctx, mode):
    if mode not in (ROOM, SOLO, *RANKED_MODES):
        return False
    engine = ctx.get_class("YgomGame.Duel.Engine").try_get("s_instance")
    return engine is not None and engine.try_get("gameMode") == mode


def entries(collection):
    """Copy the active portion of an IL2CPP list or circular queue in order."""
    n = collection.get("_size")
    if not n:
        return ()
    if not 0 < n <= 16384:
        raise ValueError("invalid duel queue size")
    items = collection.try_any("_items", "_array")
    capacity = items.array_len()
    first = collection.try_get("_head", 0)
    if not (0 <= first < capacity and n <= capacity):
        raise ValueError("inconsistent duel queue")
    return [items.at((first + i) % capacity) for i in range(n)]


def read_event(ref, outgoing):
    """Decode the same duel message the player is seeing or submitting."""
    cmd = ref.get("memCmd")
    if not outgoing and cmd == LAST:
        return ("last",)
    if cmd not in ((TIME, *ANSWERS) if outgoing else (DATA,)):
        return None
    body = ref.get("memBody")
    n = body.array_len() if body is not None else 0
    if not 0 <= n <= 1048576:
        raise ValueError("invalid client event length")
    data = body.c.bytes(body.a + 32, n) if n else b""
    if not outgoing:
        return ("packet", data, ref.get("memSerial"))
    if not data:
        return None
    value, end = unpack(data)
    if end != len(data):
        raise ValueError("unread bytes after a client reply")
    if cmd == TIME:
        return ("shown",) if isinstance(value, dict) and "start" in value else None
    return ("answer", cmd, value)


class Snapshot:
    """Events can appear in both receive queues in the same frame."""

    def __init__(self, mode=ROOM):
        if mode not in QUEUES.values():
            raise ValueError("expected a live two-player mode")
        self.mode = mode
        self.revisions = {}
        self.previous = {}
        self.handoffs = {}
        self.link = None

    def received(self, name, key):
        """The same object can move from one receive queue to the other
        after a long animation. Pair those observations regardless of time.
        A new enqueue on the same side is a separate delivery."""
        if key in self.handoffs and self.handoffs[key] != name:
            del self.handoffs[key]
            return False
        self.handoffs[key] = name
        return True

    def poll(self, ctx):
        ctx.begin_snapshot()
        # Only prefetch the stable, typed queue handles and revisions.
        # The items and their payloads are read afresh on a change.
        ctx.prefetch_hot()
        if not local_mode(ctx, self.mode):
            ctx.hot = []
            return []
        # The game releases this object between the room menu and duel.
        # There is no stream to consume during that transition.
        client = ctx.get_class("YgomSystem.Network.PvP").try_get("s_refPvP")
        if client is None:
            return []
        if self.link != client.a:
            self.revisions.clear()
            self.previous.clear()
            self.handoffs.clear()
            self.link = client.a
        outgoing, incoming = [], []
        # A receipt observed in the same poll as the next question belongs
        # to the preceding question.
        queues = []
        for name in ("send_queue", "app_queue", "evlist"):
            values = client.get(name)
            if values is None:
                continue
            version = (values.a, values.get("_version"))
            if self.revisions.get(name) == version:
                continue
            queues.append((name, values, version))
        ctx.remember_hot()
        for name, values, version in queues:
            old = self.previous.get(name, set())
            current = set()
            for ref in entries(values):
                if ref is None:
                    continue
                sent = name == "send_queue"
                identity = ref.a if sent else (ref.a, ref.get("memSerial"))
                current.add(identity)
                if identity in old:
                    continue
                item = read_event(ref, sent)
                if item is None:
                    continue
                if sent:
                    outgoing.append(item)
                else:
                    if self.received(name, identity):
                        incoming.append(item)
            self.revisions[name], self.previous[name] = version, current
        return outgoing + incoming


class Events:
    """Keep listening while the client animates or waits for an SDK answer."""

    def __init__(self, seconds, stop, mode=ROOM):
        if mode not in QUEUES.values():
            raise ValueError("expected a live two-player mode")
        self.mode = mode
        self.stop, self.child = stop, None
        self.until = time.monotonic() + seconds if seconds is not None else None
        self.items, self.shown = collections.deque(), False
        self.counts, self.slowest = collections.Counter(), 0.0
        self.pending = queue.Queue()
        self.done = threading.Event()
        self.worker = threading.Thread(target=self.read, name="duel-events", daemon=True)

    def start(self, pid):
        # Capturing a packet must not wait on mouse automation or the
        # interpreter lock of a busy card-list or frame conversion.
        launch = "import sys;sys.path.insert(0,sys.argv[1]);from duelframe.live.events import listen;listen(*map(int,sys.argv[2:]))"
        self.child = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-u",
                "-c",
                launch,
                str(Path(__file__).resolve().parents[2]),
                str(pid),
                str(self.mode),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.worker.start()
        event = self.pending.get(timeout=30)
        if event[0] != "ready":
            raise ConnectionError(f"could not start the client reader: {event}")

    def read(self):
        try:
            for line in self.child.stdout:
                event, polls, slowest = json.loads(line)
                if event[0] == "packet":
                    event[1] = base64.b64decode(event[1], validate=True)
                self.counts["polls"], self.slowest = polls, slowest
                self.pending.put(tuple(event))
            if not self.done.is_set():
                raise ConnectionError("the client event reader exited")
        except Exception as error:
            self.pending.put(("error", error))

    def check(self):
        if self.stop.exists():
            raise RoomEnded("stopped by the user")
        if self.until is not None and time.monotonic() >= self.until:
            raise RoomEnded("the requested test period ended")

    def pump(self, wait=0):
        self.check()
        while True:
            try:
                entry = self.pending.get(timeout=wait) if wait else self.pending.get_nowait()
            except queue.Empty:
                return
            wait = 0
            if entry[0] == "error":
                raise entry[1]
            self.counts[entry[0]] += 1
            if entry[0] == "shown":
                self.shown = True
            else:
                if entry[0] == "packet":
                    self.shown = False
                self.items.append(entry)

    def close(self):
        if self.done.is_set():
            return
        self.done.set()
        if self.child is not None:
            self.child.stdin.close()
            try:
                self.child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.child.terminate()
                self.child.wait(timeout=3)
        if self.worker.is_alive():
            self.worker.join(2)
        if self.child is not None:
            self.child.stdout.close()


def listen(pid, mode=ROOM):
    """Read just the local player's gameplay events, until the parent exits."""
    from ..windows.reader import MasterDuelReader

    done = threading.Event()

    def closed():
        sys.stdin.buffer.read(1)
        done.set()

    threading.Thread(target=closed, name="parent", daemon=True).start()
    reader, source = MasterDuelReader(), Snapshot(mode)
    try:
        connected, why = reader.ensure_connected(pid)
        if not connected or reader._pid != pid:
            raise ConnectionError(why or "the game process changed")
        # The helper's valid messages are ASCII JSON. On older Windows
        # builds diagnostics inside the envelope use the console code page.
        proc = reader._ctx.memory.proc
        proc.stdout = io.TextIOWrapper(proc.stdout.detach(), encoding="utf8", errors="replace")
        print('[["ready"],0,0]', flush=True)
        polls, longest, last = 0, 0, time.perf_counter()
        while not done.is_set():
            messages = source.poll(reader._ctx)
            now = time.perf_counter()
            if source.link is not None:
                longest = max(longest, now - last)
                polls += 1
            last = now
            for event in messages:
                if event[0] == "packet":
                    event = (event[0], base64.b64encode(event[1]).decode("ascii"), event[2])
                print(json.dumps((event, polls, longest), separators=(",", ":")), flush=True)
            # Event.wait(0.001) can block for a full frame on Windows.
            time.sleep(0.00025)
    finally:
        reader.close()
