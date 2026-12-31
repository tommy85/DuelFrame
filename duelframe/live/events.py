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
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from .packets import ANSWERS, DATA, LAST, TIME, unpack
from ..room.access import child_environment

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


class IncompleteQueue(ValueError):
    """The client is publishing a new backing array or changing its contents."""


def local_mode(ctx, mode):
    if mode not in (ROOM, SOLO, *RANKED_MODES):
        return False
    engine = ctx.get_class("YgomGame.Duel.Engine").get("s_instance")
    if engine is None:
        return False
    actual = engine.get("gameMode")
    if type(actual) is not int:
        raise ValueError("client event reader could not identify the game mode")
    return actual == mode


def entries(collection):
    """Copy the active portion of an IL2CPP list or circular queue in order."""
    n = collection.get("_size")
    if type(n) is not int or not 0 <= n <= 16384:
        raise ValueError("invalid duel queue size")
    if not n:
        return ()
    try:
        items = collection.get("_items")
    except KeyError:
        items = collection.get("_array")
    else:
        if items is None:
            try:
                items = collection.get("_array")
            except KeyError:
                pass
    if items is None:
        raise IncompleteQueue("duel queue has no backing store yet")
    capacity = items.array_len()
    try:
        first = collection.get("_head")
    except KeyError:
        first = 0
    if not (type(first) is int and type(capacity) is int and 0 <= first < capacity and n <= capacity):
        raise IncompleteQueue("inconsistent duel queue")
    active = [items.at((first + i) % capacity) for i in range(n)]
    if any(ref is None for ref in active):
        raise IncompleteQueue("missing duel queue item")
    return active


def copy_event(ref, outgoing):
    """Copy bytes without interpreting a potentially changing payload."""
    cmd = ref.get("memCmd")
    if not outgoing and cmd == LAST:
        return LAST, b"", None
    if cmd not in ((TIME, *ANSWERS) if outgoing else (DATA,)):
        return None
    body = ref.get("memBody")
    n = body.array_len() if body is not None else 0
    if not 0 <= n <= 1048576:
        raise ValueError("invalid client event length")
    if not n and cmd != TIME:
        raise IncompleteQueue("missing duel event body")
    data = body.c.bytes(body.a + 32, n) if n else b""
    if len(data) != n:
        raise IncompleteQueue("partial duel event body")
    return cmd, data, None if outgoing else ref.get("memSerial")


def read_event(raw, outgoing):
    """Only interpret a snapshot after validating all queues."""
    cmd, data, serial = raw
    if not outgoing:
        return ("last",) if cmd == LAST else ("packet", data, serial)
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
        self.stage = "starting"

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
        from ..windows.il2cpp import SnapshotAddressError

        try:
            return self._poll(ctx)
        except SnapshotAddressError:
            # A scene transition can retire its objects between the
            # static lookup and the instance read. Discard this whole
            # observation before any revision or receipt is committed.
            if getattr(ctx,"invalid_address",False) is not True:
                raise
            self.stage = "unreadable_snapshot"
            ctx.hot = []
            return []

    def _poll(self, ctx):
        ctx.begin_snapshot()
        # Only prefetch the stable, typed queue handles and revisions.
        # The items and their payloads are read afresh on a change.
        ctx.prefetch_hot()
        if not local_mode(ctx, self.mode):
            self.stage = "unreadable_mode" if getattr(ctx,"invalid_address",False) is True else "waiting_mode"
            ctx.hot = []
            return []
        # The game releases this object between the room menu and duel.
        # There is no stream to consume during that transition.
        client = ctx.get_class("YgomSystem.Network.PvP").get("s_refPvP")
        if client is None:
            self.stage = "unreadable_client" if getattr(ctx,"invalid_address",False) is True else "waiting_client"
            ctx.hot = []
            return []
        replaced = self.link != client.a
        outgoing, incoming = [], []
        # A receipt observed in the same poll as the next question belongs
        # to the preceding question.
        queues, receiver = [], False
        for name in ("send_queue", "app_queue", "evlist"):
            values = client.get(name)
            if values is None:
                continue
            receiver |= name != "send_queue"
            version = (values.a, values.get("_version"))
            if not replaced and self.revisions.get(name) == version:
                continue
            queues.append((name, values, version))
        ctx.remember_hot()
        if replaced and not queues:
            self.stage = "waiting_queues"
            ctx.hot = []
            return []
        # A partial read cannot consume the revision of any of the
        # queues. In particular, a receipt and its next question can be
        # published together while the client changes a circular buffer.
        staged = []
        for name, values, version in queues:
            old = set() if replaced else self.previous.get(name, set())
            current = set()
            try:
                refs = entries(values)
            except IncompleteQueue:
                self.stage = "publishing_" + name
                ctx.hot = []
                return []
            records = []
            for ref in refs:
                sent = name == "send_queue"
                identity = ref.a if sent else (ref.a, ref.get("memSerial"))
                current.add(identity)
                if identity in old:
                    continue
                try:
                    item = copy_event(ref, sent)
                except IncompleteQueue:
                    self.stage = "payload_" + name
                    ctx.hot = []
                    return []
                if item is not None:
                    records.append((identity, item))
            staged.append((name, version, current, records))
        if (queues or replaced) and not ctx.validate_snapshot():
            self.stage = "unreadable_snapshot" if getattr(ctx,"invalid_address",False) is True else "changed_snapshot"
            ctx.hot = []
            return []
        decoded = [(name, version, current, [(key, read_event(raw, name == "send_queue")) for key, raw in records])
                   for name, version, current, records in staged]
        if replaced:
            self.revisions.clear()
            self.previous.clear()
            self.handoffs.clear()
            self.link = client.a
        for name, version, current, records in decoded:
            for identity, item in records:
                if item is None:
                    continue
                if name == "send_queue":
                    outgoing.append(item)
                elif self.received(name, identity):
                    incoming.append(item)
            self.revisions[name], self.previous[name] = version, current
        self.stage = ("received" if any(x[0] == "packet" for x in incoming)
                      else "listening" if receiver else "waiting_queues")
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
        self.opening_log = None
        self.opening_stage = None
        self.draining = self.drained = False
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
            env=child_environment(),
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
            if entry[0] == "drained":
                if not self.draining:
                    raise ValueError("unrequested room reader confirmation")
                self.drained = True
                continue
            if entry[0] == "reader":
                _, stage, checks, polls = entry
                self.counts["opening_checks"] = checks
                if self.opening_stage != stage and self.opening_log is not None:
                    self.opening_log("reader state",dict(stage=stage,checks=checks,polls=polls))
                self.opening_stage = stage
                continue
            self.counts[entry[0]] += 1
            if entry[0] == "shown":
                self.shown = True
            else:
                if entry[0] == "packet":
                    self.shown = False
                self.items.append(entry)

    def confirm_empty_result(self):
        """Require a complete child poll begun after the result screen.
        Its acknowledgement follows every message in that poll."""
        if not self.draining:
            self.draining = True
            self.child.stdin.write(b"F")
            self.child.stdin.flush()
        self.pump()
        return self.drained and not any(x[0] == "packet" for x in self.items)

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

    done, confirm = threading.Event(), threading.Event()

    def closed():
        # Never hold Python's buffered stdin lock during interpreter
        # shutdown if the main reader has already reported a failure.
        try:
            while os.read(sys.stdin.fileno(), 1) == b"F":
                confirm.set()
        finally:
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
        opening, checks, phase, report_at = True, 0, None, last
        while not done.is_set():
            requested = confirm.is_set()
            messages = source.poll(reader._ctx)
            now = time.perf_counter()
            if source.link is not None:
                longest = max(longest, now - last)
                polls += 1
            last = now
            if opening:
                checks += 1
                # Diagnostic updates never advance a duel or consume a
                # queue revision. A quiet reader reports progress too.
                if source.stage != phase or now >= report_at:
                    phase = source.stage
                    print(json.dumps((("reader",phase,checks,polls),polls,longest)),flush=True)
                    report_at = now + 1
                opening = phase != "received"
            for event in messages:
                if event[0] == "packet":
                    event = (event[0], base64.b64encode(event[1]).decode("ascii"), event[2])
                print(json.dumps((event, polls, longest), separators=(",", ":")), flush=True)
            if (requested and source.stage in ("listening","received","waiting_queues","waiting_client","waiting_mode")
                    and reader._ctx.validate_snapshot()):
                confirm.clear()
                print(json.dumps((("drained",),polls,longest)),flush=True)
            # Event.wait(0.001) can block for a full frame on Windows.
            time.sleep(0.00025)
    finally:
        reader.close()
