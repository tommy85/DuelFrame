"""The service that the Solo plugin asks: each request of a duel is a POST to /v1/frame, and the reply names the row of its
choices that the client is to take, or none.

    serve(player, Cards.load(), main_deck("my.ydk"))        # player(duel): who plays it, a function of a frame: a row of its menu

It listens on this machine alone. The plugin waits eight seconds for a reply. An answer that takes longer is not taken: the
question comes again, and the player is asked it once more. A question that cannot be read is written to the log and left to
the user, or to "otherwise", a function of the request that returns one of its rows.
"""

from __future__ import annotations

import json
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from ..seat import Unclear, play
from .seat import Seat

SCHEMA, PORT = "mirrorforce.md/1", 19441
LARGEST = 1 << 20  # bytes of a request
KEPT = 64  # duels: a client that was closed in the middle of one never says that it is over


def main_deck(path):
    """The main deck of a YDK file, as passcodes."""
    main = Path(path).read_text(encoding="utf-8-sig").split("#main")[-1].split("#extra")[0]
    return [int(line) for line in main.split() if line.isdecimal()]


class Service:
    def __init__(self, player, cards, deck, otherwise=None, log=print):
        """deck: the main deck of the seat; or a function of a duel's name, where the duels have several."""
        self.player, self.cards, self.otherwise, self.log = player, cards, otherwise, log
        self.deck = deck if callable(deck) else cards.deck(deck)
        self.duels, self.lock = {}, Lock()

    def duel(self, name):
        with self.lock:
            if name in self.duels:
                self.duels[name] = self.duels.pop(name)  # the last to go
            else:
                deck = self.deck(name) if callable(self.deck) else self.deck
                self.duels[name] = Lock(), Seat(self.cards, deck), self.player(name)
                if len(self.duels) > KEPT:
                    oldest = next(iter(self.duels))
                    del self.duels[oldest]
                    self.log(f"{oldest} forgotten: more than {KEPT} duels that nobody ended")
            return self.duels[name]

    def index(self, said):
        """The row of the request's choices to take, None for none."""
        try:
            lock, seat, choose = self.duel(said["duel"])
            with lock:
                return play(seat, said, choose)
        except Unclear as err:
            self.log(f"{said['duel']} {said['seq']}: not read, {err}")
        except Exception:
            self.log(f"{said['duel']} {said['seq']}: {traceback.format_exc()}")
        asked = said["armed"] and said["frame"]["choices"]
        return self.otherwise(said) if asked and self.otherwise else None

    def reply(self, body):
        said = json.loads(body)
        if said["schema"] != SCHEMA:
            raise ValueError("schema")
        out, over = dict(duel=said["duel"], seq=said["seq"]), any(e["name"] == "Detached" for e in said["events"])
        out["index"] = self.index(said)
        if over:
            with self.lock:
                self.duels.pop(said["duel"], None)
        return out


def server(service, port=PORT):
    class Handler(BaseHTTPRequestHandler):
        protocol_version, timeout = "HTTP/1.1", 10

        def handle(self):
            try:
                super().handle()
            except ConnectionError as err:
                service.log(f"the connection broke, perhaps before the reply was there: {err!r}")

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if self.path != "/v1/frame" or not size.isdecimal() or int(size) > LARGEST:
                return self.send_error(400)
            try:
                body = json.dumps(service.reply(self.rfile.read(int(size)))).encode()
            except (ValueError, KeyError, TypeError) as err:
                service.log(f"no request of the plugin's: {err!r}")
                return self.send_error(400)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    out = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    out.daemon_threads = True
    return out


def serve(player, cards, deck, port=PORT, **options):
    server(Service(player, cards, deck, **options), port).serve_forever()
