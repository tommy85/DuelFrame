"""One synchronous, bounded JSON channel to an isolated copy of the duel engine."""

from __future__ import annotations

import json
from pathlib import Path
import queue
import subprocess
import sys
import threading

from . import AHEAD, visible_board
from .. import catalog
from ..room.access import child_environment

BOOT = "import sys;sys.path.insert(0,sys.argv[1]);from duelframe.shadow.__main__ import serve;serve(sys.argv[2])"
FAILURES = ("error", "behind", "landed", "stood", "mismatch", "differs")


class OutOfSync(RuntimeError):
    """No decision should be made with this response."""


class Process:
    """Start one engine for one seat. The executable may be a Windows Python under Wine.

    A single reader drains stdout and only one request may be in flight.
    The child never receives an opponent's deck or a precomputed menu.
    """

    def __init__(self, game, *, python=None, package=None, timeout=10, stderr=None, strict=True):
        if timeout <= 0:
            raise ValueError("expected a positive engine timeout")
        executable = [sys.executable] if python is None else list(python)
        folder = Path(__file__).resolve().parents[2] if package is None else package
        self.process = subprocess.Popen(
            [*executable, "-I", "-B", "-u", "-c", BOOT, str(folder), str(game)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=child_environment(PYTHONDONTWRITEBYTECODE="1", DUELFRAME_TABLES_ID=catalog.current().id),
        )
        self.inbox = queue.Queue()
        self.timeout = timeout
        self.strict = strict
        self.closed = False
        self.questions = self.rows = 0
        self.pending = self.last = None
        self.started = self.finished = False
        self.reader = threading.Thread(target=self._read, name="duel-shadow", daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                self.inbox.put(line)
        finally:
            self.inbox.put(None)

    def _exchange(self, op, **message):
        if self.closed:
            raise OutOfSync("the shadow process has closed")
        try:
            data = json.dumps(dict(op=op, **message), separators=(",", ":"), allow_nan=False)
            self.process.stdin.write(data.encode("ascii") + b"\n")
            self.process.stdin.flush()
            line = self.inbox.get(timeout=self.timeout)
            if line is None:
                raise OutOfSync(f"the shadow process exited at {op}")
            result = json.loads(line)
            if not isinstance(result, dict) or result.get("error"):
                raise OutOfSync(f"shadow {op}: {result}")
            return result
        except (OSError, ValueError, queue.Empty, OutOfSync) as error:
            self.close()
            if isinstance(error, OutOfSync):
                raise
            raise OutOfSync(f"shadow {op} failed: {error!r}") from error

    def start(self, deck, me, first, counts, room=True):
        if self.started:
            raise ValueError("use a separate shadow process for each seat and game")
        if (
            type(me) is not int
            or me not in (0, 1)
            or not isinstance(counts, (list, tuple))
            or len(counts) != 2
            or any(type(i) is not int or not 0 <= i <= 255 for i in counts)
        ):
            raise ValueError("expected a seat and the opponent's two public card counts")
        mine = {part: dict(ids=list(deck[part]["ids"])) for part in ("m", "e")}
        mine["s"] = dict(ids=[])
        if any(type(i) is not int or not 0 < i < 65536 for z in "me" for i in mine[z]["ids"]):
            raise ValueError("invalid card in local deck")
        if not self._exchange("start", deck=mine, me=me, first=bool(first), counts=counts, room=bool(room)).get("started"):
            raise OutOfSync("the engine did not start")
        self.started, self.me = True, me

    def question(self, q):
        if not self.started or self.finished or self.pending is not None:
            raise ValueError("the shadow process is not ready for a question")
        seq = q["seq"]
        if type(seq) is not int or self.last is not None and seq <= self.last:
            raise ValueError("expected a new question")
        visible_board(q["frame"]["board"], self.me)
        msg = {key: q[key] for key in ("seq", "frame", "facts")}
        if q.get("events"):
            from .display import blind_markers
            if markers := [e for e in blind_markers(q) if e["player"]==self.me]:
                msg["events"] = markers
        if any(k in msg["facts"] for k in AHEAD):
            raise ValueError("a real engine answer was included in the input")
        result = self._exchange("question", q=msg)
        if result.get("seq") != seq:
            self.close()
            raise OutOfSync(f"shadow returned another question's response at {seq}")
        self.questions += 1
        self.rows += len(q["facts"]["log"])
        self.pending = seq
        self.summon_steps = 0
        if self.strict and (any(k in result for k in FAILURES) or result.get("needs") and "ahead" not in result):
            self.close()
            raise OutOfSync(f"shadow mismatch at {seq}: {result}")
        return result

    def summon(self, seq, row):
        """Advance a single committed command or payment in the private view."""
        if self.pending is None or self.pending != seq:
            raise ValueError("expected the pending hand summon")
        got = self._exchange("summon", seq=seq, row=row)
        self.summon_steps += 1
        if got.get("seq") != seq or got.get("step") != self.summon_steps:
            raise OutOfSync("incorrect summon step")
        q = got["request"]
        if q is not None:
            visible_board(q["frame"]["board"], self.me)
        return q

    def answer(self, seq, **how):
        if self.pending is None or seq != self.pending:
            raise ValueError("no such pending question")
        msg = self._exchange("answer", seq=seq, ack=True, **how)
        if msg.get("answered") != seq:
            self.close()
            raise OutOfSync(f"answer not acknowledged at {seq}")
        self.last, self.pending = seq, None

    def trigger(self, seq):
        if self.pending is not None or seq != self.last or self.finished:
            raise OutOfSync("no matching submitted trigger")
        result = self._exchange("trigger",seq=seq)
        if result.get("seq") != seq:
            raise OutOfSync("the trigger belongs to another answer")
        return result.get("rows")

    def finish(self, terminal=None):
        if not self.started or self.finished or self.pending is not None:
            raise ValueError("cannot finish with a pending question or outside a duel")
        if terminal is not None:
            visible_board(terminal["board"], self.me)
        result = self._exchange("finish", terminal=terminal)
        if terminal is not None:
            self.rows += len(terminal["log"])
            if result.get("through_end") is not True:
                raise OutOfSync("the shadow did not reach the final result")
        if result.get("questions") != self.questions or result.get("rows") != self.rows:
            raise OutOfSync(f"expected {self.questions} questions and {self.rows} rows, got {result}")
        if self.strict and any(result["stats"].get(k) for k in ("landed", "stood", "requests let differ")):
            raise OutOfSync(f"shadow did not follow the entire log: {result}")
        self.finished = True
        return result

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            try:
                self.process.stdin.close()
            except OSError:
                pass
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        finally:
            self.reader.join(timeout=1)
            self.process.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
