"""Master Duel's duels as rooms of a YGOPro server, and the lobby where a program written for the agent ladder is given them.

    python3 -m duelframe.room --cards cards.cdb
    python3 -m ladder_sdk play --server http://127.0.0.1:19441 --ladder md --agent my_agent --name me --version 1 --deck my.ydk

What plays in Master Duel, its plugin or a program that reads the client, posts each request of a duel to /v1/frame, and the reply names the row to take. A duel that asks its first question is given to a player that waits in the
lobby, as a match of one game: the address of its room, and which of the player's decks Master Duel plays. In the room the player
hears the duel as from YGOPro's server (seat.py). A request waits for its player until the next request of that duel comes.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import secrets
import socket
import socketserver
import struct
import threading
import time
import traceback
from collections import Counter, deque
from contextlib import ExitStack, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import catalog
from ..cards import check_sections
from ..md.server import LARGEST, PORT, SCHEMA
from ..seat import Unclear
from . import SDK_CLIENTS, SDK_VERSIONS, access, wire
from .ask import Question
from .record import Record
from .samples import model_packets, public_packets, seat_history
from .seat import WON, Refused, Seat

QUESTIONS = wire.QUESTIONS
# The packets of a room (network.h): those of the player, and the server's.
RESPONSE, UPDATE_DECK, JOIN, LEAVE, SURRENDER, READY = 0x01, 0x02, 0x12, 0x13, 0x14, 0x22
GAME, ERROR, JOINED, PLACE, STARTED, ENDED, CHANGED = 0x01, 0x02, 0x12, 0x13, 0x15, 0x16, 0x21
HOST = struct.pack("<I5B3xi2BH", 0, 5, 0, 5, 1, 0, 8000, 5, 1, 0)  # HostInfo: a single duel by the rules of 2020, without a clock
HERE = 9  # of a change of the first place: its player is ready
RETRY = 1  # the message that a response was none
HAND, EXTRA_DECK = 13, 14
HOLD = 25  # seconds a slot waits in one call
COME = 40  # seconds a player has to come into the room of the duel it was given
AWAY = 90  # seconds after which a program that has not asked for a duel, and plays none, is gone
SILENT = 900  # seconds after which a duel the client says nothing of any more is over for it
SLOW = 20  # seconds a player may take to read what it is sent


class Gone(Exception):
    """The player has left the room, or the client does not wait for this request any more."""


class InvalidEnding(ValueError):
    """The public final interval could not be delivered to this seat."""


def trace_batch(report, messages, response=None, *, history=None, legacy=False):
    """A diagnostic copy of SDK traffic for the requesting seat only."""
    tracing = report is not None and "batches" in report
    if not tracing and history is None:
        return
    try:
        packets = public_packets(messages, history=history, legacy=legacy)
    except (ImportError, AttributeError, ValueError, IndexError, struct.error):
        # A standalone room can run without a local SDK installation.
        # Do not substitute unprojected messages in a client trace.
        if tracing:
            del report["batches"]
        return
    if tracing:
        report["batches"].append(dict(messages=packets, response=response.hex() if response is not None else None))


def deck_of(ydk):
    """{main, extra} of a YDK file's text."""
    out, part = dict(main=[], extra=[]), "main"
    for line in map(str.strip, ydk.splitlines()):
        part = {"#main": "main", "#extra": "extra", "!side": ""}.get(line, part)
        if line.isdecimal() and part:
            out[part].append(int(line))
    return out


class Duel:
    """A duel of Master Duel's and its player."""

    def __init__(self, name, number, cards, log, record=None):
        """record: a function that puts lines on file (record.py)."""
        self.name, self.number, self.cards, self.log, self.code = name, number, cards, log, secrets.token_hex(8)
        self.record = record or (lambda **line: None)
        self.turn = threading.Lock()  # one request at a time
        self.change = threading.Condition()  # of the fields below
        self.latest, self.heard = 0, time.monotonic()  # the last request that came, and when
        self.seat = self.deck = None  # the player's deck, once it is known which it is
        self.client_entry = None  # a custom deck is scoped to this duel and one SDK program
        self.opening = None
        self.require_closing = False
        self.history = self.projection = None
        self.open = self.over = self.told = False  # it waits for a player to come; it has ended; nobody has a deck for it, and that was said
        self.slot, self.since = None, 0.0  # who was given it, and when
        self.stream, self.backlog, self.owed, self.responses = None, [], 0, deque()
        self.hang = None  # ends the player's connection

    # The player's side -----------------------------------------------------------------------------------------------
    def observer(self, sdk, observation):
        """The wait request identifies the participant that accepted the
        match. The server's installed SDK alone cannot identify that seat."""
        self.history = self.projection = None
        if sdk == "1.9" and observation is None:
            self.projection = 2
        elif ((sdk == "1.9.1" and observation in ("3","4")) or (sdk == "1.9.2" and observation == "5")):
            self.history = seat_history(int(observation))
            if self.history is not None:
                self.projection = int(observation)

    def trace(self, activity, messages, response=None):
        if self.projection is None:
            if activity is not None:
                activity.pop("batches",None)
                activity.pop("projection",None)
            return
        if activity is not None and "batches" in activity:
            activity["projection"] = self.projection
        trace_batch(activity, messages, response, history=self.history, legacy=self.projection == 2)

    def send(self, messages):
        if messages:
            self.record(news=[body.hex() for body in messages])
        with self.change:
            for body in model_packets(messages):
                self.owed += body[0] in QUESTIONS
                self.backlog.append(body)
            if any(body[0] in QUESTIONS for body in messages):
                self.responses.clear()  # what is there answers an older question
            self.flush()

    def flush(self):
        while self.stream and self.backlog:
            try:
                self.stream(GAME, self.backlog[0])
            except OSError:
                self.leave(self.stream)
                with suppress(OSError):  # it may be gone altogether
                    self.hang()  # else it would wait for the rest of a message
                return
            self.backlog.pop(0)

    def free(self):
        """The program that has the deck is gone before it came into the room: another one may play on."""
        with self.change:
            if not self.stream and self.seat and not self.over:
                self.seat, self.open, self.slot, self.owed, self.backlog = None, False, None, 0, []
                self.opening = None
                self.responses.clear()
                self.change.notify_all()

    def enter(self, stream, hang):
        """The player is in the room."""
        with self.change:
            if self.over:
                with suppress(OSError):
                    hang()
                return
            self.stream, self.hang, self.open = stream, hang, False
            self.flush()
            self.change.notify_all()

    def leave(self, stream):
        """It is out of it: the duel goes on for a player that comes later as one it did not see from its start."""
        with self.change:
            if self.stream == stream and not self.over:
                self.log(f"match {self.number}: the player has left")
                self.record(left=True)
                self.stream, self.seat, self.owed, self.backlog = None, None, 0, []
                self.opening = None
                self.responses.clear()
                self.change.notify_all()

    def respond(self, response):
        with self.change:
            self.owed = max(0, self.owed - 1)
            if not self.owed:  # else to a question another one has come after
                self.responses.append(response)
                self.change.notify_all()

    def response(self, seq, seat):
        with self.change:
            while not self.responses:
                if self.latest > seq or self.seat is not seat:
                    raise Gone
                self.change.wait(5)
            return self.responses.popleft()

    # Master Duel's side ----------------------------------------------------------------------------------------------
    def came(self, seq):
        """Another request: the client waits for the earlier ones no more."""
        with self.change:
            self.latest, self.heard = max(self.latest, seq), time.monotonic()
            self.change.notify_all()

    def index(self, said, activity=None):
        """The row of the request's choices to take, None for none."""
        with self.turn:
            self.record(request=said)
            seat = self.seat
            if seat is None:
                return None
            try:
                out = self.row(said, seat, activity)
            except (Gone, Refused):
                raise
            except Exception as err:
                self.record(failed=str(err) if isinstance(err, Unclear) else traceback.format_exc())
                raise
            finally:
                if seat.teller.amended:
                    self.record(amended=seat.teller.amended)
                    seat.teller.amended = []
            self.record(row=out)
            return out

    def row(self, said, seat, activity=None):
        """The same, as the player is asked."""
        seat.observe_time(said["frame"].get("board"))
        out = seat.hear(said)
        # A first-turn win can leave the other seat without a decision.
        # Register the seat as soon as its own confirmed opening is known.
        if (not isinstance(out, Question) and said.get("deck_key") and said["armed"]
                and not self.opening and seat.teller.field is None and not self.stream):
            opening = seat.opening()
            if opening is not None:
                with self.change:
                    self.opening, self.open = opening, True
                    self.change.notify_all()
        while isinstance(out, Question):
            messages = seat.news()
            self.send(messages)
            if not self.stream and not self.open:
                with self.change:
                    self.open = True
                    self.change.notify_all()
            started = time.monotonic()
            response = self.response(said["seq"], seat)
            if activity is not None:
                activity["answers"] += 1
                activity["wait_ms"] += round((time.monotonic() - started) * 1000)
            self.trace(activity, messages, response)
            self.record(response=response.hex())
            try:
                out = seat.answer(response)
            except Refused as err:
                self.log(f"match {self.number}: no answer to the question: {err}")
                self.record(refused=str(err))
                with self.change:
                    self.owed += 1
                    self.backlog.append(bytes([RETRY]))
                    self.flush()
        return out

    def end(self, said, activity=None):
        """The duel is over, or the client has left it."""
        with self.turn, self.change:
            if self.over:
                return
            self.record(request=said)
            seat = self.seat
            result = next((e for e in said["events"] if e["name"] == "Outcome"), {})
            finish = result.get("result") in WON
            if finish and (self.require_closing or "closing" in said or seat and (seat.teller.field or self.opening)):
                try:
                    if self.require_closing and "closing" not in said:
                        raise ValueError("missing final public interval")
                    if seat is None:
                        raise ValueError("no SDK seat accepted the opening")
                    messages = seat.final_messages(said, result, self.opening)
                    if not self.stream:
                        # The host may finish a turn before an SDK slot
                        # has joined, even before the first scored choice.
                        # Remain assignable while waiting for READY.
                        self.open = True
                        self.change.notify_all()
                        self.change.wait_for(lambda: self.stream is not None or self.seat is not seat, timeout=COME)
                    if self.stream is None or self.seat is not seat or self.backlog or self.owed:
                        raise ValueError("SDK seat was not ready for the result")
                    # Terminal writes cannot be deferred. Record success
                    # only once all packets including WIN were sent.
                    for message in model_packets(messages):
                        self.stream(GAME, message)
                    self.stream(ENDED)
                    self.record(news=[message.hex() for message in messages])
                    self.trace(activity, messages)
                except Exception as exc:
                    # A rejected final interval must not strand the SDK
                    # waiting forever for a result that will never arrive.
                    self.over, self.open = True, False
                    self.record(failed=str(exc) or type(exc).__name__)
                    self.record(over=None)
                    if self.stream and self.hang:
                        with suppress(OSError):
                            self.hang()
                    self.change.notify_all()
                    raise InvalidEnding("invalid terminal observation") from exc
            elif self.stream:
                try:
                    self.stream(ENDED)
                    if not result:
                        self.hang()  # the player would wait for the result, and there is none
                except OSError:
                    pass
            self.over, self.open = True, False
            self.log(f"match {self.number} is over: {result.get('result', 'the client left it')}")
            self.record(over=result.get("result"))
            self.change.notify_all()


class Host:
    """The lobby and the duels."""

    def __init__(self, cards, database=None, otherwise=None, log=print, folder=None, most=50, game_decks=True):
        """database: a cards.cdb for the players; without one a player goes on with the one it has.
        otherwise: a function of a request that returns one of its rows, for questions nobody answers.
        folder: where each duel is put on file (record.py), most: how many of them are kept."""
        self.cards, self.otherwise, self.log, self.folder, self.most = cards, otherwise, log, folder, most
        self.game_decks = game_decks
        self.lock, self.news = threading.Lock(), threading.Condition()
        self.duels, self.entries, self.number, self.port = {}, {}, 0, 0  # port: the rooms'
        self.seen, self.slots = {}, {}  # when a program last asked for a duel, by its entry; the entry of each slot
        self.database = gzip.compress(Path(database).read_bytes(), 6) if database else None

    # Master Duel's side ----------------------------------------------------------------------------------------------
    def ready(self, selected=None):
        with self.news:
            active = [entry for entry in self.entries if self.there(entry)]
            registered = selected is None or any(
                self.cards.deck_key(deck["main"], deck["extra"]) == selected
                for entry in active for deck in self.entries[entry].values())
            return dict(service="duelframe.room", sdk=SDK_VERSIONS[0], sdks=SDK_VERSIONS,
                        table_id=catalog.current().id, table_revision=catalog.current().revision,
                        ready=bool(active) and registered, game_decks=self.game_decks and len(active) == 1)

    def client_recipe(self, key, recipe):
        """Accept one complete local deck. It never enters the model's shared list."""
        if not self.game_decks:
            raise ValueError("this service only accepts registered decks")
        if not isinstance(recipe, dict) or recipe.keys() != {"main", "extra"}:
            raise ValueError("expected only a main and extra deck")
        main, extra = recipe["main"], recipe["extra"]
        if (not isinstance(main, list) or not isinstance(extra, list) or not 40 <= len(main) <= 60 or len(extra) > 15
                or any(type(x) is not int or not 0 < x < 2**32 for x in main + extra) or self.unknown(recipe)):
            raise ValueError("invalid or unknown game deck")
        if self.cards.deck_key(main, extra) != key:
            raise ValueError("the game deck does not have the requested identity")
        check_sections(self.cards, main, extra)
        with self.news:
            active = [entry for entry in self.entries if self.there(entry)]
            if len(active) != 1:
                raise ValueError("game deck requires one unambiguous SDK program")
        return active[0], dict(name="MD-" + key[:12], main=sorted(main), extra=sorted(extra))

    def frame(self, said, *, activity=False, trace=False):
        if said["schema"] != SCHEMA:
            raise ValueError("schema")
        assigned = None
        if "own_deck" in said:
            if said["seq"] != 1:
                raise ValueError("the local recipe is accepted only at the start")
            said = dict(said)
            assigned = self.client_recipe(said.get("deck_key"), said.pop("own_deck"))
        with self.lock:
            duel = self.duels.get(said["duel"])
            if duel and assigned:
                raise ValueError("a duel cannot change its local recipe")
            if not duel:
                self.number += 1
                duel = self.duels[said["duel"]] = Duel(said["duel"], self.number, self.cards, self.log, self.file(said))
                duel.require_closing = said.get("terminal_version") == 1
                if assigned:
                    duel.client_entry, duel.deck = assigned
        duel.came(said["seq"])
        key = said.get("deck_key")
        if key is not None:
            if not isinstance(key, str) or len(key) != 64 or any(x not in "0123456789abcdef" for x in key):
                raise ValueError("invalid deck key")
            if duel.deck and self.cards.deck_key(duel.deck["main"], duel.deck["extra"]) != key:
                raise ValueError("the deck changed during play")
        if duel.seat is None and not duel.over:
            self.fit(duel, said)
        self.sweep()
        out, index = dict(duel=said["duel"], seq=said["seq"]), None
        report = dict(answers=0, wait_ms=0, batches=[]) if trace else (
            dict(answers=0, wait_ms=0) if activity and said["armed"] else None)
        over = any(e["name"] == "Detached" for e in said["events"])
        try:
            if any(e["name"] == "Outcome" for e in said["events"]) or over:
                duel.end(said, report)
            else:
                index = duel.index(said, report)
        except Gone:
            return dict(out, index=None)
        except InvalidEnding:
            with self.lock:
                self.duels.pop(said["duel"], None)
            raise
        except Unclear as err:
            self.log(f"match {duel.number}, request {said['seq']}: not read, {err}")
        except Exception:
            self.log(f"match {duel.number}, request {said['seq']}: {traceback.format_exc()}")
        if over:
            with self.lock:
                self.duels.pop(said["duel"], None)
        if index is None and said["armed"] and said["frame"]["choices"] and self.otherwise:
            index = self.otherwise(said)
        if report is not None and (index is not None or trace):
            # The desktop can distinguish a fresh SDK exchange from a
            # previously planned step. This never changes the SDK messages.
            out["activity"] = report
        return dict(out, index=index)

    def file(self, said):
        """What puts the duel on file, None where that is not to be, or cannot be."""
        if not self.folder:
            return None
        try:
            out = Record(self.folder, self.number, said["duel"], self.most, self.log,
                         require_closing=said.get("terminal_version") == 1)
        except OSError as err:
            return self.log(f"match {self.number} is not put on file: {err}")
        self.log(f"match {self.number} is put on file: {out.path}")
        return out

    def fit(self, duel, said):
        """Which of the decks entered the duel is played with: the one with the Extra Deck that Master Duel shows its owner, and with the
        cards of the player's hand. In a duel that has gone on for a while, one that has these cards."""
        board, code = said["frame"]["board"], lambda x: self.cards.art.get(x, x)
        if getattr(duel, "client_entry", None) is not None:
            decks = [duel.deck]
        else:
            with self.news:
                decks = [deck for entry, some in self.entries.items() if self.there(entry) for deck in some.values()]
        if not decks or not board or not board.get("cards"):
            return
        if "deck_key" in said:
            decks = [d for d in decks if self.cards.deck_key(d["main"], d["extra"]) == said["deck_key"]]
            if not decks:
                raise ValueError("the selected deck is not registered with this room")
        me, whole = board["my_player"], lambda codes: Counter(map(code, codes))
        extra, hand = (whole(self.cards.md[x["card_id"]] for x in board["cards"] if (x["player"], x["locate"]) == (me, zone) and x["card_id"] in self.cards.md)
                       for zone in (EXTRA_DECK, HAND))
        fits = [deck for deck in decks if not extra - whole(deck["extra"]) and not hand - whole(deck["main"])]
        same = [deck for deck in fits if extra == whole(deck["extra"])]
        if fits:
            candidates = same or fits
            if len({self.cards.deck_key(d["main"], d["extra"]) for d in candidates}) != 1:
                if not duel.told:
                    self.log(f"match {duel.number}: ambiguous opening, specify the player's deck or register a single deck")
                    duel.told = True
                return
            duel.deck = candidates[0]
            duel.seat = Seat(self.cards, duel.deck["main"], duel.deck["extra"])
            duel.record(deck=dict(duel.deck))
            if not same and not board["turn"]:
                self.log(f"match {duel.number}: {duel.deck['name']} is not quite the deck Master Duel plays")
        elif not duel.told:
            duel.told = True
            self.log(f"match {duel.number}: Master Duel plays none of the decks entered; its Extra Deck has {sorted(extra.elements())}")

    def eligible(self, duel, entry):
        if duel.client_entry is not None:
            return duel.client_entry == entry
        return duel.deck in self.entries.get(entry, {}).values()

    def there(self, entry):
        """Whether the program that entered is still there: it has just asked for a duel, or it plays one."""
        return time.monotonic() < self.seen.get(entry, 0) + AWAY or any(
            x.stream and self.eligible(x, entry) for x in list(self.duels.values()))

    def sweep(self):
        """Ends the duels that the client says nothing of any more, and lets go of those whose program is gone."""
        with self.lock:
            duels = list(self.duels.items())
        for name, duel in duels:
            if time.monotonic() > duel.heard + SILENT:
                self.log(f"match {duel.number}: nothing was heard of it for {SILENT} s")
                with duel.change:  # a request that still waits for the player is let go of
                    duel.latest += 1
                    duel.change.notify_all()
                duel.end(dict(events=[dict(name="Detached")], seq=duel.latest, frame={}))
                with self.lock:
                    self.duels.pop(name, None)
            elif duel.seat and not duel.stream and not any(
                    self.eligible(duel, entry) and self.there(entry) for entry in list(self.entries)):
                duel.free()

    def unknown(self, deck):
        """The cards of a deck that are not in the package's table."""
        return sorted({x for x in (*deck["main"], *deck["extra"]) if self.cards.art.get(x, x) not in self.cards.stats})

    # The lobby ---------------------------------------------------------------------------------------------------------
    def call(self, path, said, host, *, sdk=None, observation=None):
        """The reply to one of the ladder's calls (ladder_sdk/lobby.py)."""
        if path == "/v1/deck":
            self.client_recipe(said.get("deck_key"), said.get("own_deck"))
            return dict(accepted=True, deck_key=said["deck_key"])
        if path == "/api/register":
            return dict(key=secrets.token_hex(16), id=1, status="approved")
        if path == "/api/check":
            out = []
            for x in said["decks"]:
                deck = deck_of(x["ydk"])
                wrong = [f"no card {code} is known here" for code in self.unknown(deck)]
                if not wrong:
                    try:
                        check_sections(self.cards,deck["main"],deck["extra"])
                    except ValueError as error:
                        wrong.append(str(error))
                out.append(dict(name=x["name"], ok=not wrong, kind=None, problems=[dict(zh=text, en=text, ja=text) for text in wrong]))
            return dict(decks=out)
        if path == "/api/enter":
            decks = {}
            for x in said["decks"]:
                digest = hashlib.sha256(x["ydk"].encode()).hexdigest()
                deck = decks[digest] = dict(name=x["name"], **deck_of(x["ydk"]))
                if wrong := self.unknown(deck):
                    self.log(f"{said['agent']} {said['version']} cannot play {x['name']}: no card {', '.join(map(str, wrong))} is known here")
                    raise ValueError(f"{x['name']}: unknown cards {wrong}")
                check_sections(self.cards,deck["main"],deck["extra"])
            entry = hashlib.sha256("|".join((said["agent"], said["version"], *decks)).encode()).hexdigest()[:16]
            with self.news:
                self.entries[entry], self.seen[entry] = decks, time.monotonic()
                self.news.notify_all()
            self.log(f"{said['agent']} {said['version']} waits for a duel with {', '.join(x['name'] for x in decks.values())}")
            return dict(entry=entry, season=0, decks=[dict(name=x["name"], digest=k) for k, x in decks.items()])
        if path == "/api/wait":
            return self.wait(said, host, sdk=sdk, observation=observation)
        if path == "/api/leave":
            with self.news:
                gone = {self.slots.pop(slot, None) for slot in said.get("slots", ())} - {None}
                for entry in gone - set(self.slots.values()):
                    self.seen[entry] = 0
            self.sweep()
            return {}
        raise LookupError(path)

    def wait(self, said, host, *, sdk=None, observation=None):
        until, begun, slot, entry, duels = time.monotonic() + HOLD, time.monotonic(), said["slot"], said["entry"], []
        if entry not in self.entries:  # this server was started after the program
            raise ValueError("this entry is not known here: enter anew")
        with self.news:
            self.slots[slot] = entry
        self.sweep()
        while time.monotonic() < until:
            with self.news:
                if self.slots.get(slot) != entry:  # it has left meanwhile
                    break
                self.seen[entry] = time.monotonic()
            with self.lock:
                duels = list(self.duels.values())
            for duel in duels:
                with duel.change:
                    free = duel.slot in (None, slot) or time.monotonic() > duel.since + COME
                    if duel.open and not duel.over and free and self.eligible(duel, entry):
                        duel.observer(sdk,observation)
                        duel.slot, duel.since = slot, time.monotonic()
                        tell = duel.seat.teller if duel.seat.teller.field else duel.opening[0]
                        first = not tell.player(tell.me)
                        self.log(f"match {duel.number}: duel {duel.name[:8]} with {duel.deck['name']}, going {'first' if first else 'second'}")
                        return dict(match=dict(id=duel.number, deck=dict(duel.deck), rated=False, host=host, port=self.port, code=duel.code,
                                               played=0, games=1, goes_first=first, first=[first]))
            time.sleep(.05)
        queue = dict(paused=False, others=0, sparring=False, busy=False, waited=int(time.monotonic() - begun), playing=sum(x.stream is not None for x in duels))
        return dict(match=None, season="open", queue=queue)


def rooms(host, address="127.0.0.1", port=0):
    """The server of the rooms, by YGOPro's protocol: packets of a length, a kind and what it says."""
    if not access.loopback(address):
        raise ValueError("SDK room sockets must be local")

    class Player(socketserver.StreamRequestHandler):
        disable_nagle_algorithm = True

        def setup(self):
            super().setup()
            wait = struct.pack("I", 1000 * SLOW) if os.name == "nt" else struct.pack("ll", SLOW, 0)
            self.request.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, wait)

        def packet(self):
            size = self.rfile.read(2)
            if len(size) < 2:
                raise ConnectionError("the connection ended")
            body = self.rfile.read(int.from_bytes(size, "little"))
            if not body:
                raise ConnectionError("the connection ended")
            return body[0], body[1:]

        def say(self, kind, body=b""):
            self.request.sendall(struct.pack("<HB", 1 + len(body), kind) + body)

        def hang(self):
            self.request.shutdown(socket.SHUT_RDWR)

        def handle(self):
            duel = None
            try:
                while True:
                    kind, body = self.packet()
                    if kind == JOIN:
                        code = body[8:].decode("utf-16-le", "replace").partition("\0")[0]
                        with host.lock:
                            duel = next((x for x in host.duels.values() if x.code == code and x.open), None)
                        if duel is None:
                            return self.say(ERROR, struct.pack("<B3xI", 1, 0))
                        self.say(JOINED, HOST)
                    elif duel is None:
                        continue  # the player's name
                    elif kind == UPDATE_DECK:
                        self.say(PLACE, bytes([0]))
                    elif kind == READY:
                        self.say(CHANGED, bytes([HERE]))
                        self.say(STARTED)
                        duel.enter(self.say, self.hang)
                    elif kind == RESPONSE:
                        duel.respond(body)
                    elif kind in (SURRENDER, LEAVE):
                        return
            except (ConnectionError, OSError):
                pass
            finally:
                if duel:
                    duel.leave(self.say)

    class Rooms(socketserver.ThreadingTCPServer):
        allow_reuse_address = daemon_threads = True

    out = Rooms((address, port), Player)
    host.port = out.server_address[1]
    return out


def lobby(host, address="127.0.0.1", port=PORT, *, key=None, sdk_only=False, game_only=False):
    """Serve game calls with a key. Keep SDK registration and card files local."""
    local = access.loopback(address)
    if sdk_only and (game_only or not local or key is not None):
        raise ValueError("The SDK lobby must be local and separate from the Room key")
    expected = None if sdk_only else access.resolve(address, key)
    sdk_allowed = sdk_only or local and not game_only and expected == access.DEFAULT_KEY

    class Handler(BaseHTTPRequestHandler):
        protocol_version, timeout = "HTTP/1.1", 120

        def handle(self):
            try:
                super().handle()
            except ConnectionError:  # the client did not wait for the reply
                pass

        def reply(self, code, body, kind="application/json", **headers):
            self.send_response(code)
            for name, value in {"Content-Type": kind, "Content-Length": len(body), **headers}.items():
                self.send_header(name, str(value))
            self.end_headers()
            self.wfile.write(body)

        def refuse(self, code, words):
            self.reply(code, json.dumps(dict(error=dict(zh=words, en=words, ja=words))).encode())

        def allowed(self):
            game = self.path in ("/v1/ready", "/v1/deck", "/v1/frame")
            if not game and sdk_allowed:
                return True
            if not sdk_only and not access.accepts(self.headers.get_all("Authorization", []), expected):
                self.close_connection = True
                self.reply(401, b'{"error":"Room key required"}',
                           **{"WWW-Authenticate": 'Bearer realm="DuelFrame"', "Connection": "close"})
                return False
            if not game or sdk_only:
                self.close_connection = True
                self.refuse(404, "No such endpoint")
                return False
            return True

        def handle_expect_100(self):
            return self.allowed() and super().handle_expect_100()

        def do_POST(self):
            if not self.allowed():
                return
            if self.path in ("/v1/deck", "/v1/frame") and not catalog.compatible(self.headers.get("X-DuelFrame-Tables")):
                self.close_connection = True
                return self.refuse(409, "DuelFrame table versions differ")
            if self.path in ("/api/enter", "/api/wait") and self.headers.get("X-Ladder-SDK") not in SDK_CLIENTS:
                return self.refuse(400, "DuelFrame requires ladder_sdk 1.9")
            size = self.headers.get("Content-Length", "")
            if not size.isdecimal() or int(size) > LARGEST:
                return self.refuse(400, "a request of no length, or too long")
            try:
                said = json.loads(self.rfile.read(int(size)))
                if self.path == "/v1/frame":
                    out = host.frame(said, activity=self.headers.get("X-DuelFrame-Activity") == "1",
                                     trace=self.headers.get("X-DuelFrame-Trace") == "1")
                else:
                    out = host.call(self.path, said, "127.0.0.1",
                                    sdk=self.headers.get("X-Ladder-SDK"), observation=self.headers.get("X-Ladder-Observation"))
            except LookupError as err:
                return self.refuse(404, f"no such thing: {err}")
            except (ValueError, TypeError) as err:
                return self.refuse(400, f"not to be read: {err!r}")
            self.reply(200, json.dumps(out).encode())

        def do_GET(self):
            if not self.allowed():
                return
            if self.path in ("/v1/ready", "/api/ready"):
                selected = self.headers.get("X-DuelFrame-Deck")
                return self.reply(200, json.dumps(host.ready(selected)).encode())
            tag = self.headers.get("If-None-Match")
            if self.path != "/files/cards.cdb.gz":
                return self.refuse(404, "no such file")
            mine = host.database and '"%s"' % hashlib.sha256(host.database).hexdigest()[:32]
            if tag and tag == (mine or tag):
                self.send_response(304)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if not mine:
                return self.refuse(404, "no card database: start duelframe.room with --cards cards.cdb")
            self.reply(200, host.database, "application/gzip", ETag=mine)

        def log_message(self, *args):
            pass

    out = ThreadingHTTPServer((address, port), Handler)
    out.daemon_threads = True
    return out


def first(said):
    """A row for a question nobody answers: the one that does nothing where there is one, else the first."""
    rows = said["frame"]["choices"]
    return next((k for k, x in enumerate(rows) if x["api"] in ("pass", "finish")), None if not rows else 0)


def serve(cards, database=None, address="127.0.0.1", port=PORT, room=0, otherwise=None, log=print, folder=None, most=50, run=None,
          game_decks=True, *, key=None, sdk_port=0):
    """With a custom key, give the local SDK worker a dedicated listener."""
    key = access.resolve(address, key)
    separate = key != access.DEFAULT_KEY or bool(sdk_port)
    host = Host(cards, database, otherwise, log, folder, most, game_decks)
    closed = threading.Event()
    def watch():
        while not closed.wait(30):
            host.sweep()

    with ExitStack() as stack:
        tcp = stack.enter_context(rooms(host, port=room))
        http = stack.enter_context(lobby(host, address, port, key=key, game_only=separate))
        sdk = stack.enter_context(lobby(host, port=sdk_port, sdk_only=True)) if separate else http
        port = http.server_address[1]
        url = f"http://{sdk.server_address[0]}:{sdk.server_address[1]}"
        servers = [tcp, http] + ([sdk] if separate else [])
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=watch, daemon=True).start()
        log(f"waiting for Master Duel at http://{address}:{port}/v1/frame, and for players at {url}")
        try:
            if run:
                return run(url)
            while not closed.wait(1):
                pass
        finally:
            closed.set()
            for server in reversed(servers):
                server.shutdown()
            for duel in list(host.duels.values()):
                duel.came(duel.latest + 1)
                duel.end(dict(events=[dict(name="Detached")], seq=duel.latest, frame={}))
