"""python3 -m duelframe.room: see server.py."""

import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

from ..cards import Cards
from . import SDK_CLIENTS, access


def from_game(url, agent, parallel, cache):
    """Run SDK 1.9 seats whose real deck is part of the match assignment.

    Use the normal match runner and its lifecycle. No placeholder YDK,
    deck picker or turn picker is involved in this local service.
    """
    from types import SimpleNamespace
    from ladder_sdk.__main__ import Seats, load, run_slot
    from ladder_sdk._client.netduel.cards import CardPool
    from ladder_sdk.lobby import Lobby

    module = load(agent)
    lobby = Lobby(url)
    cards = CardPool(lobby.card_database(Path(cache)))
    entry = lobby.enter("md", "desktop", "1", [])["entry"]
    slots = list(range(parallel))
    seats = Seats(slots)
    args = SimpleNamespace(name="desktop")
    for slot in slots:
        threading.Thread(target=run_slot, daemon=True,
                         args=(lobby, args, entry, lambda: (None, None), module, cards, slot, seats)).start()
    try:
        seats.over.wait()
        return 1 if seats.stop.is_set() else 0
    finally:
        seats.leave(lambda: lobby.leave(slots))


def participant(url, agent, decks, parallel):
    """Run the original SDK using a fresh, non-production local entry."""
    import ladder_sdk
    if ladder_sdk.__version__ not in SDK_CLIENTS:
        raise RuntimeError("the desktop bridge requires ladder_sdk " + " or ".join(SDK_CLIENTS))
    with tempfile.TemporaryDirectory(prefix="duelframe-") as local:
        if not decks:
            return from_game(url, agent, parallel, local)
        marker = Path(local) / "local.txt"
        marker.write_text("local", encoding="ascii")
        args = [sys.executable, "-B", "-u", "-m", "ladder_sdk", "play", "--server", url, "--ladder", "md",
                "--agent", agent, "--name", "desktop", "--version", "1", "--key-file", str(marker),
                "--parallel", str(parallel)]
        for path in decks:
            args += ["--deck", str(path.resolve(strict=True))]
        env = dict(os.environ, LADDER_CACHE=local, PYTHONDONTWRITEBYTECODE="1")
        with subprocess.Popen(args, env=env) as child:
            try:
                return child.wait()
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()


def main():
    p = argparse.ArgumentParser(prog="duelframe.room", description="Duels of Master Duel for a program written for the agent ladder.")
    p.add_argument("--cards", help="a cards.cdb for the players; not needed where the SDK has played on the ladder before")
    p.add_argument("--port", type=int, help="Master Duel requests (default 19441)")
    p.add_argument("--key-file", type=Path, help="private Room key file, alternatively DUELFRAME_ROOM_KEY")
    p.add_argument("--sdk-port", type=int, default=0, help="local SDK worker port (chosen automatically for keyed servers)")
    p.add_argument("--offline-tables", action="store_true", help="use the last verified local MD tables")
    p.add_argument("--room-port", type=int, default=0, help="of the rooms; any free one without it")
    p.add_argument("--listen", default="127.0.0.1", help="game listener. Non-loopback addresses require a private key")
    p.add_argument("--agent", help="also run this ladder SDK agent module or Python file")
    p.add_argument("--deck", type=Path, action="append", help="register an own YDK for --agent, repeatable")
    p.add_argument("--fixed-decks", action="store_true", help="accept only decks registered by the SDK")
    p.add_argument("--parallel", type=int, default=1, help="number of local SDK seats")
    p.add_argument("--go-on", action="store_true", help="where a question cannot be read or nobody answers, take the row that does nothing, or the first")
    p.add_argument("--record", default="duels", metavar="FOLDER", help="where each duel is put on file, to look into it afterwards (duelframe.room.record); it stays on this machine")
    p.add_argument("--no-record", action="store_true", help="put no duels on file")
    p.add_argument("--most", type=int, default=50, help="how many duels are kept on file, the newest; 0 for all")
    a = p.parse_args()
    try:
        key = access.resolve(a.listen, access.read_key(a.key_file))
    except access.AccessError as exc:
        p.error(str(exc))
    if a.most < 0:
        p.error("--most is a number of files, or 0")
    if a.deck and not a.agent or a.agent and not a.cards:
        p.error("use --agent with --cards, optionally --deck")
    if a.fixed_decks and a.agent and not a.deck:
        p.error("--fixed-decks requires at least one --deck when running an agent")
    if a.parallel < 1:
        p.error("expected a positive number of seats")
    if a.agent and a.go_on:
        p.error("automatic fallback answers are disabled when running a local agent")

    # Check before importing any converter with module-level lookup tables.
    from .. import catalog, table_update
    checked = table_update.check(offline=a.offline_tables)
    os.environ["DUELFRAME_TABLES_ID"] = checked["id"]
    if catalog.current().id != checked["id"]:
        p.error("DuelFrame loaded different tables before the update. Restart the server.")
    print("MD tables",checked["status"],checked["version"],checked["id"],flush=True)
    from ..md.server import PORT
    from .server import first, serve

    def run(url):
        return participant(url, a.agent, a.deck, a.parallel)

    return serve(Cards.load(), a.cards, a.listen, PORT if a.port is None else a.port, a.room_port, first if a.go_on else None,
                 lambda text: print(time.strftime("%H:%M:%S"), text, flush=True), None if a.no_record else a.record,
                 a.most, run if a.agent else None, game_decks=not a.fixed_decks, key=key, sdk_port=a.sdk_port)


if __name__ == "__main__":
    def shutdown(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, shutdown)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
