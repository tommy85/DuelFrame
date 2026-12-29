"""One append-only local trace per duel. Keep it separate from the shadow replay."""
from __future__ import annotations

import json
from pathlib import Path
import time

from .activity import decision, failure_code


class Steps:
    """Log a request before waiting. A stopped request has no invented answer.

    A selection can take several SDK exchanges and several desktop frames.
    A single input receipt may cover all those frames.
    """

    def __init__(self, replay, say):
        self.path = Path(replay).with_suffix("").with_suffix(".steps.jsonl")
        self.say, self.seq, self.pending, self.closed = say, 0, [], False
        self.dispatch = None
        self.file = self.path.open("x", encoding="utf-8", buffering=1)

    def __enter__(self):
        return self

    def __exit__(self, kind, error, tb):
        try:
            if error is not None and not self.closed:
                self.write("interrupted", cause=failure_code(error), pending=self.pending)
        finally:
            self.file.close()

    def write(self, event, **data):
        row = dict(event=event, seq=data.pop("seq", self.seq), time_ns=time.time_ns(), **data)
        self.file.write(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")

    def before(self, request, service, db):
        self.seq = request["seq"]
        if request["armed"]:
            self.pending.append(self.seq)
        # Do not include account identifiers, device handles, paths, other
        # saved decks or the contents of the local shadow's work buffer.
        value = dict(request, deck_key=service.deck_key)
        if self.seq == 1 and service.own_deck is not None:
            value["own_deck"] = service.own_deck
        choices = request["frame"]["choices"]
        options = [decision(request, i, 0, database=db) for i in range(len(choices))] if request["armed"] else []
        self.write("input", request=value, options=options)

    def after(self, index, elapsed_ms, activity):
        self.write("output", index=index, ms=elapsed_ms, sdk=activity)

    def __call__(self, name, *args):
        if name == "dispatch":
            self.dispatch = list(args[0]["frames"])
        elif name == "receipt":
            receipt = args[0]
            frames = receipt.get("frames", [receipt["seq"]])
            self.write("receipt", seq=receipt["seq"], frames=frames, data=receipt)
            self.pending = [n for n in self.pending if n not in frames]
            self.dispatch = None
        elif name in ("complete", "interrupted"):
            self.write(name, data=args[0], pending=self.pending)
            self.closed = True
        elif name in ("public", "click", "button pressed", "button still pending", "list confirmation", "window paused",
                      "window resumed", "engine issued", "engine waiting", "engine accepted",
                      "solo click", "draw", "engine draw", "client already answered timing",
                      "client already answered blind list", "local blind selection",
                      "on the screen is something else", "shadow ready", "match screen", "对局操作", "toss",
                      "simulation enabled", "response delay", "pointer moved", "input state", "reader state",
                      "early placement receipt", "notice issued", "notice pending", "notice closed"):
            # Only describe the transport here. The actual choices and
            # visible names are recorded once on the input row.
            if name == "click":
                data = {k: args[0].get(k) for k in ("kind", "dialog", "list", "ok", "tries", "move", "s")}
            elif name == "on the screen is something else":
                data = None
            else:
                data = args[0] if args else None
            frames = self.pending if self.dispatch is None else self.dispatch
            self.write("control", seq=frames[-1] if frames else self.seq, action=name, data=data, frames=list(frames))
        self.say(name, *args)
