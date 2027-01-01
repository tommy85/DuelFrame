"""Connect an SDK-only Python environment to a private DuelFrame room.

Run the room first with --cards and without --agent. The SDK participant loads
its own model once and gets the actual deck from each match assignment.
"""
from __future__ import annotations

import argparse
import os
import signal
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
from urllib.parse import urlsplit

import ladder_sdk
from ladder_sdk.__main__ import Seats, load, run_slot
from ladder_sdk._client.netduel.cards import CardPool
from ladder_sdk.lobby import Lobby


def check_room(lobby):
    info = lobby.call("/api/ready", timeout=8)
    if (info.get("service") != "duelframe.room" or info.get("sdk") != "1.9"
            or ladder_sdk.__version__ not in ("1.9", "1.9.1", "1.9.2")):
        raise ValueError("Expected a private DuelFrame room and a compatible Agent Ladder SDK")
    return info


def serve(url, path, cache, parallel):
    # This process only joins the local SDK lobby. Never expose a game key to the agent.
    os.environ.pop("DUELFRAME_ROOM_KEY", None)
    endpoint = urlsplit(url)
    if (endpoint.scheme != "http" or endpoint.hostname not in ("127.0.0.1", "localhost") or endpoint.path not in ("", "/")
            or endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment):
        raise ValueError("Use the local SDK lobby URL printed by duelframe.room")
    if type(parallel) is not int or parallel < 1:
        raise ValueError("Expected a positive seat count")
    lobby = Lobby(url)
    info = check_room(lobby)
    # Finish loading the policy before registering a seat. Registration
    # uses no ladder key. This client has no Master Duel process handle.
    module = load(path)
    cards = CardPool(lobby.card_database(cache))
    entry = lobby.enter("md", "desktop", "1", [])["entry"]
    slots = list(range(parallel))
    seats = Seats(slots)
    try:
        for index in slots:
            args = SimpleNamespace(name="desktop")
            threading.Thread(target=run_slot, daemon=True,
                args=(lobby, args, entry, lambda: (None, None), module, cards, index, seats)).start()
        print("SDK", ladder_sdk.__version__, "registered", parallel, "seat(s), MD tables",
              info.get("table_revision", "local"), flush=True)
        seats.over.wait()
        return int(seats.stop.is_set())
    finally:
        seats.leave(lambda: lobby.leave(slots))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="http://127.0.0.1:19441")
    parser.add_argument("--agent", required=True, help="Python module name or path")
    parser.add_argument("--cache", type=Path, help="optional persistent SDK card database cache")
    parser.add_argument("--parallel", type=int, default=1)
    args = parser.parse_args()
    if args.cache:
        return serve(args.server, args.agent, args.cache, args.parallel)
    with tempfile.TemporaryDirectory(prefix="df-sdk-") as directory:
        return serve(args.server, args.agent, Path(directory), args.parallel)


if __name__ == "__main__":
    def stop(*_args):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
