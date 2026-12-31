"""The client-side part of the SDK room. Only this seat's facts cross the HTTP boundary."""

from __future__ import annotations

import collections
from copy import deepcopy
import gzip
from http.client import HTTPConnection, HTTPSConnection
import json
import os
from pathlib import Path
import queue
import threading
import time
from urllib.parse import urlsplit

from ..cards import Cards
from ..room import access
from ..shadow import AHEAD, engine
from ..shadow.client import OutOfSync, Process
from ..ydk import turn_of
from .activity import card_name, decision, prompt, public_event


def load_recipe(path, cards=None):
    """Read the deck and turn preference from one snapshot of the file."""
    path = Path(path)
    text = path.read_text("utf-8-sig")
    turn = "first"
    if path.suffix.lower() == ".ydk":
        turn = turn_of(text)
        cards = cards or Cards.load()
        numbers = {code: cards.original_id(mid) for mid, code in sorted(cards.md.items(), reverse=True)}
        ids = {"m": [], "e": [], "s": []}
        zone = "m"
        for line in text.splitlines():
            line = line.strip()
            zone = {"#main": "m", "#extra": "e", "!side": "s", "#side": "s"}.get(line.lower(), zone)
            if line and zone != "s" and not line.startswith(("#", "!")) and not line.isdecimal():
                raise ValueError(f"invalid YDK line: {line[:60]}")
            if line.isdecimal() and zone != "s":
                code = int(line)
                mid = numbers.get(code) or numbers.get(cards.art.get(code))
                if not mid:
                    raise ValueError(f"no Master Duel ID for passcode {code}")
                ids[zone].append(mid)
    else:
        deck = json.loads(text)
        ids = {zone: deck[zone]["ids"] for zone in ("m", "e")}
    if any(not isinstance(ids[z], list) or any(type(i) is not int or not 0 < i < 65536 for i in ids[z]) for z in ("m", "e")):
        raise ValueError("invalid card IDs")
    if not 1 <= len(ids["m"]) <= 60 or len(ids["e"]) > 15:
        raise ValueError("invalid main or Extra Deck size")
    return {z: {"ids": ids[z] if z != "s" else []} for z in "mes"}, turn


def load_deck(path):
    """Read a player's YDK file or a Master Duel deck with m/e/s ID lists."""
    return load_recipe(path)[0]


def opening_artwork(deck, board, me, cards):
    """Resolve artwork only from cards the owner can actually see. A YDK
    passcode can map to multiple Master Duel illustrations. Never replace
    a different card or infer the other seat's list.
    """
    if me != board["my_player"]:
        raise OutOfSync("the opening board belongs to another player")

    out = {k: dict(ids=list(deck[k]["ids"])) for k in "mes"}
    for part, zone in (("e", engine.EXTRA), ("m", engine.HAND)):
        visible = sorted(
            (x["index"], x["card_id"]) for x in board["cards"] if x["player"] == me and x["locate"] == zone and x["card_id"]
        )
        remaining = list(out[part]["ids"])
        for _, mid in visible:
            match = mid if mid in remaining else next((i for i in remaining if cards.name_code(i) == cards.name_code(mid)), None)
            if match is None:
                raise OutOfSync(f"the selected YDK does not contain a visible {part} card {mid}")
            remaining.remove(match)
        out[part]["ids"] = [mid for _, mid in visible] + remaining
    return out


def _fields(value, size):
    if isinstance(value, dict):
        return value
    return value.as_dict(size) if hasattr(value, "as_dict") else {}


def selected_id(data, mode, *, screen=None):
    """The selected deck belongs to a mode, not to a player profile in general."""
    if mode == "rating":
        # Rating can offer a rental instead of the account's own deck.
        # A rental must not silently use the Standard deck.
        rate = _fields(data.get("RateDuel"), 100)
        info = _fields(rate.get("deck_info"), 20)
        if (not rate or info.get("possession") is False or getattr(screen, "rating_owned", None) is False
                or any(row.get(key) not in (None, 0, "0", -1, "-1") for row in (rate, info)
                       for key in ("rental_idx", "rental_id", "rental_deck_id"))):
            return None
        ids = [row["deck_id"] for row in (rate, info) if "deck_id" in row]
        if ids:
            if any(not str(i).isdecimal() or int(i) <= 0 for i in ids) or len({int(i) for i in ids}) != 1:
                return None
            return int(ids[0])
        # For builds storing a single shared personal selection, require
        # proof of a non-rental selection from the Rate controller and
        # exactly one matching account entry, including its numeric ID.
        if not getattr(screen, "rating_owned", False) or getattr(screen, "queue_kind", None) != "rating":
            return None
        account = _fields(data.get("Deck"), 50)
        selected = account.get("maindeck_id")
        buttons = [b for b in screen.buttons if b.go_path == "TemplateDeckButton/ButtonDeck"]
        if len(buttons) != 1:
            return None
        labels = {v.strip() for v in (*buttons[0].texts, buttons[0].match_label) if v and v.strip()}
        found = []
        for key, item in _fields(account.get("list"), 100).items():
            record = _fields(item, 40)
            if str(record.get("name") or "").strip() in labels:
                if str(record.get("deck_id", key)) != str(key):
                    return None
                found.append(str(key))
        if found != [str(selected)]:
            return None
    elif mode == "ranked":
        selected = _fields(data.get("Deck"), 50).get("maindeck_id")
    elif mode in ("room", "solo"):
        info = _fields(_fields(data.get(mode.title()), 100).get("deck_info"), 20)
        if info.get("possession") is False:
            return None
        selected = info.get("deck_id")
    else:
        return None
    return int(selected) if str(selected).isdecimal() and int(selected) else None


def selected_recipe(data, cached, mode, *, screen=None):
    """Only read the local player's selected deck. Never use an opponent's data."""
    selected = selected_id(data, mode, screen=screen)
    if selected is None:
        return None
    if mode in ("room", "solo"):
        info = _fields(_fields(data.get(mode.title()), 100).get("deck_info"), 20)
        saved = _fields(info.get("deck"), 10)
        if saved.get("m") and saved.get("e"):
            ids = {}
            for k in "me":
                content = _fields(saved[k], 12).get("ids")
                if hasattr(content, "as_list"):
                    content = content.as_list(100)
                if not isinstance(content, list) or not all(type(x) is int and x > 0 for x in content):
                    break
                ids[k] = dict(ids=list(content))
            if len(ids) == 2 and ids["m"]["ids"]:
                return dict(ids, s=dict(ids=[]))
    parts = cached.get(selected)
    if not parts or not parts[0]:
        return None
    return dict(m=dict(ids=list(parts[0])), e=dict(ids=list(parts[1])), s=dict(ids=[]))


class DeckUnavailable(ValueError):
    """The local player has not selected or loaded a complete saved deck."""


def game_deck(reader, actuator, mode, *, display=None, queue=None):
    """Read the selected deck from the game at each launch and each rematch.

    Only the selected mode and this user's saved deck cache are consulted.
    A name or partial opening never decides which list to send to the SDK.
    """
    from ..windows.deck import DeckManager
    from .decks import check_deck

    screen = None
    if mode in ("ranked", "rating"):
        from .series import ranked_lobby

        screen = actuator.read_ui()
        selected = ranked_lobby(screen)
        if (mode == "rating" and selected != mode) or (queue is not None and queue != selected):
            raise DeckUnavailable("the ranked lobby changed during setup")
        mode = selected

    manager = DeckManager(reader, actuator)
    ctx, error = manager._connect_ctx()
    if ctx is None:
        raise ConnectionError(error)
    data = manager._get_s_data(ctx)
    did = selected_id(data, mode, screen=screen)
    if not did:
        raise DeckUnavailable("no selected deck in this mode")
    names = _fields(_fields(data.get("Deck"), 50).get("list"), 100)
    name = _fields(names.get(str(did), names.get(did)), 40).get("name") or ""
    if mode == "rating":
        buttons = [b for b in screen.buttons if b.go_path == "TemplateDeckButton/ButtonDeck"]
        if (len(buttons) != 1 or not name or str(name).strip() not in
                {v.strip() for v in (*buttons[0].texts, buttons[0].match_label) if v}):
            raise DeckUnavailable("the selected Rating deck does not match the current lobby")
    # Room and Solo can provide their own full list even with an empty
    # DeckList. The standard queue uses Deck.maindeck_id.
    recipe = selected_recipe(data, {}, mode, screen=screen)
    if recipe is None:
        recipe = selected_recipe(data, manager._read_deck_list_cache(data), mode, screen=screen)
    if recipe is None:
        raise DeckUnavailable("the selected deck contents have not loaded")
    cards = Cards.load()
    if any(mid not in cards.md for section in "me" for mid in recipe[section]["ids"]):
        raise DeckUnavailable("unknown game card")
    check_deck(recipe, cards)
    if display:
        display(dict(event="active", name=str(name), main=len(recipe["m"]["ids"]), extra=len(recipe["e"]["ids"])))
    return recipe


def active_deck(mode, *, bind_queue=None, on_name=None):
    """Take one read-only snapshot. No deck navigation or input automation."""
    from contextlib import closing
    from ..windows.reader import MasterDuelReader
    from ..windows.actuator import MasterDuelActuator

    with closing(MasterDuelReader()) as reader:
        def display(row):
            if on_name:
                on_name(row["name"])
            print(json.dumps(row, ensure_ascii=False), flush=True)

        driver = MasterDuelActuator(reader)
        if mode == "ranked" and bind_queue is not None:
            from .series import ranked_lobby

            kind = ranked_lobby(driver.read_ui())
            bind_queue(kind)
            return game_deck(reader, driver, mode, display=display, queue=kind)
        return game_deck(reader, driver, mode, display=display)


def compare_recipe(deck, selected, cards):
    if selected is None:
        return False
    if cards.md_key(selected) != cards.md_key(deck):
        actual, expected = ([len(d[k]["ids"]) for k in "me"] for d in (selected, deck))
        raise OutOfSync(
            f"游戏选用的卡组（主 {actual[0]}，额外 {actual[1]}）与 YDK（主 {expected[0]}，额外 {expected[1]}）内容不一致。"
            "请先在当前模式中选择同一副卡组，再开始监听。"
        )
    return True


def local_deck(deck, reader, actuator, mode=None, report=None):
    """Use an exact match from this account's saved decks for MD-specific
    artwork. The YDK, including all multiplicities, is authoritative."""
    from ..windows.deck import DeckManager

    manager = DeckManager(reader, actuator)
    ctx, error = manager._connect_ctx()
    if ctx is None:
        raise ConnectionError(error)
    data = manager._get_s_data(ctx)
    found = manager._read_deck_list_cache(data)
    cards = Cards.load()
    selected = selected_recipe(data, found, mode)
    if compare_recipe(deck, selected, cards):
        if report:
            report("已核对游戏内本方所选卡组，主卡组与额外卡组均匹配。")
        return selected
    if report:
        report("游戏暂未缓存所选卡组的完整内容。请确认游戏内选用同一副 YDK，开局时会再次核对。")
    wanted = cards.md_key(deck)
    exact = {}
    for main, extra in found.values():
        candidate = dict(m=dict(ids=list(main)), e=dict(ids=list(extra)), s=dict(ids=[]))
        if all(mid in cards.md for mid in (*main, *extra)) and cards.md_key(candidate) == wanted:
            exact[tuple(sorted(main)), tuple(sorted(extra))] = candidate
    return next(iter(exact.values())) if len(exact) == 1 else deck


class Journal:
    """One replayable, compressed file per seat and duel, flushed after each decision."""

    def __init__(self, path):
        self.file = gzip.open(path, "xt", encoding="utf8", compresslevel=3)

    def __call__(self, **entry):
        if not self.file.tell():
            from .. import catalog
            entry.update(table_id=catalog.current().id, table_revision=catalog.current().revision)
        self.file.write(json.dumps(entry, separators=(",", ":"), allow_nan=False) + "\n")
        if "frame" in entry or "end" in entry or "failed" in entry:
            self.file.flush()

    def close(self):
        self.file.close()


class Follower:
    """Forward exactly one question and its actual answer to the private engine."""

    def __init__(self, process: Process, deck, journal, say, *, room=True, duel=None):
        self.process, self.deck, self.journal, self.say = process, deck, journal, say
        self.room = room
        self.duel = duel
        self.me = self.open = self.got = None
        self.looks, self.slowest = collections.Counter(), 0.0
        self.final_report = None

    def start(self, me, first, counts):
        self.me = me
        self.opening = first, counts

    def initialise(self, board):
        first, counts = self.opening
        me = self.me
        self.deck = opening_artwork(self.deck, board, me, Cards.load())
        decks = [None, None]
        decks[me] = self.deck
        self.journal(decks=decks, counts={me: counts}, first=first, room=self.room, facts=engine.FACTS, reference=False,
                     receipts=self.room, through_end=True, terminal_pile_refs=1, duel=self.duel)
        self.process.start(self.deck, me, first, counts, room=self.room)
        self.opening = None
        self.say("shadow ready", dict(first=first == (me == 0)))

    def question(self, said):
        if self.opening is not None:
            self.initialise(said["frame"]["board"])
        self.open = said
        began = time.monotonic()
        try:
            self.got = self.process.question(said)
        except Exception:
            self.journal(pending=said)
            raise
        self.slowest = max(self.slowest, time.monotonic() - began)

    def reply(self, said, wanted):
        if said is not self.open or set(self.got.get("needs", ())) != set(wanted):
            raise OutOfSync(f"expected a prediction for {wanted} at {said['seq']}")
        ahead = self.got.get("ahead")
        if ahead is None or set(ahead) - set(AHEAD):
            raise OutOfSync(f"incomplete shadow response at {said['seq']}")
        self.looks.update(wanted)
        self.say("prediction", said["seq"], wanted, ahead)
        return ahead

    def summon(self, said, row):
        if said is not self.open:
            raise OutOfSync("the summon belongs to another question")
        return self.process.summon(said["seq"], row)

    def trigger(self, seq):
        if self.open is not None:
            raise OutOfSync("the trigger has not been submitted")
        return self.process.trigger(seq)

    def answer(self, said, **how):
        if said is not self.open:
            raise OutOfSync("the receipt is for another question")
        self.journal(seat=self.me, **said, **how, prediction=self.got)
        self.process.answer(said["seq"], **how)
        self.open = self.got = None

    def finish(self, terminal=None):
        if self.me is not None and self.opening is not None:
            raise OutOfSync("no observed opening for this duel")
        if terminal is None:
            raise OutOfSync("no terminal observation for this duel")
        # A terminal disclosure must reach the SDK before WIN. The
        # post-game audit consumes the same report, never a second finish.
        if self.final_report is not None:
            previous, report = self.final_report
            if previous != terminal:
                raise OutOfSync("terminal observation changed after verification")
            return deepcopy(report)
        self.journal(terminal=terminal)
        tail = self.process.finish(terminal)
        report = dict(tail, looks=dict(self.looks), slowest=round(self.slowest, 3))
        self.final_report = deepcopy((terminal,report))
        return report


class Service:
    """Ask the local room server for one row. Never substitute a different legal action."""

    def __init__(self, url, timeout=90, deck=None, *, key=None):
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/", "/v1/frame")
        ):
            raise ValueError("expected the URL of the room server")
        self.address = parsed
        self._key = access.client_key(parsed, key)
        self.timeout = timeout
        self.deck_key = Cards.load().md_key(deck) if deck else None
        self.own_deck = None
        self.activity = None
        self.steps = None

    def _post(self, path, body):
        address = self.address
        link = (HTTPSConnection if address.scheme == "https" else HTTPConnection)(
            address.hostname, address.port, timeout=self.timeout
        )
        try:
            from .. import catalog
            headers = {"Content-Type": "application/json", "X-DuelFrame-Tables": catalog.current().id,
                       **access.headers(self._key)}
            if path == "/v1/frame" and body["armed"]:
                headers["X-DuelFrame-Activity"] = "1"
            trace = path == "/v1/frame" and self.steps is not None
            if trace:
                headers["X-DuelFrame-Trace"] = "1"
            link.request("POST", path, json.dumps(body, allow_nan=False, separators=(",", ":")), headers)
            response = link.getresponse()
            if response.status in (401, 403):
                raise access.AccessError("Room key rejected")
            limit = 4 * 1024 * 1024 if trace else 65536
            payload = response.read(limit + 1)
            if response.status == 409:
                raise catalog.CatalogError("DuelFrame table versions differ")
            if response.status != 200 or len(payload) > limit:
                raise OutOfSync(f"room server returned HTTP {response.status} ({len(payload)} bytes)")
            return json.loads(payload)
        finally:
            link.close()

    def prepare(self, url, deck):
        """Offer this duel's unordered local list, with no account metadata."""
        from .diagnose import server

        if urlsplit(url) != self.address:
            raise access.AccessError("Room address changed")
        info = server(url, self.deck_key, allow_game_deck=True, key=self._key)
        if not info.get("game_decks"):
            return
        cards = Cards.load()
        recipe = {name: sorted(cards.deck([cards.md[mid] for mid in deck[part]["ids"]]))
                  for name, part in (("main", "m"), ("extra", "e"))}
        if cards.deck_key(recipe["main"], recipe["extra"]) != self.deck_key:
            raise OutOfSync("local recipe changed")
        result = self._post("/v1/deck", dict(deck_key=self.deck_key, own_deck=recipe))
        if result != dict(accepted=True, deck_key=self.deck_key):
            raise OutOfSync("game deck rejected")
        self.own_deck = recipe

    def __call__(self, said):
        if self.deck_key is not None:
            said = dict(said, deck_key=self.deck_key)
        if self.own_deck is not None and said.get("seq") == 1:
            said = dict(said, own_deck=self.own_deck)
        got = self._post("/v1/frame", said)
        if (
            not isinstance(got, dict)
            or got.get("duel") != said["duel"]
            or type(got.get("seq")) is not int
            or got["seq"] != said["seq"]
        ):
            raise OutOfSync("the room replied to another question")
        k = got.get("index")
        if said["armed"]:
            if type(k) is not int or not 0 <= k < len(said["frame"]["choices"]):
                raise OutOfSync(f"no valid SDK answer to question {said['seq']}")
        elif k is not None:
            raise OutOfSync("unexpected answer to an observation")
        self.activity = got.get("activity")
        return k


class Remote:
    """Keep handling client UI while an SDK agent thinks."""

    def __init__(self, service, hand, journal):
        self.service, self.hand, self.journal = service, hand, journal
        self.questions, self.slowest = 0, 0.0
        self.display = None
        self.sdk_answers = 0
        self.waiting = False
        self.pending = None

    def public(self, row, me):
        if message := public_event(row, me):
            if mid := message.get("card"):
                db = getattr(getattr(self.hand, "reader", None), "db", None)
                message["name"] = card_name(db, mid, os.getenv("DUELFRAME_LANG", "zh"))
            self.hand.say("public", message)

    def __call__(self, said):
        answer = queue.Queue(maxsize=1)
        if said["seq"] == 1 and isinstance(self.service, Service) and self.service.steps is not None:
            said = dict(said, terminal_version=1)
        steps = self.service.steps if isinstance(self.service, Service) else None
        db = getattr(getattr(self.hand, "reader", None), "db", None)
        if steps is not None:
            steps.before(said, self.service, db)

        def post():
            try:
                answer.put((True, self.service(said)))
            except Exception as err:
                answer.put((False, err))

        def ready():
            try:
                return answer.get_nowait()
            except queue.Empty:
                return None

        board = said["frame"]["board"]
        me = board["my_player"]
        display = (board["turn"], board["turn_player"], board["phase"], tuple(board["lp"]))
        if display != self.display:
            self.display = display
            self.hand.say("board", dict(turn=board["turn"] + 1, mine=board["turn_player"] == me,
                                        phase=board["phase"], own=board["lp"][me], other=board["lp"][1-me],
                                        requests=said["seq"], decisions=self.questions))
        if said["armed"]:
            self.waiting = False
            self.hand.say("prompt", prompt(said))
        elif not any(e["name"] in ("Detached", "Outcome") for e in said.get("events", ())):
            self.hand.say("observing", dict(seq=said["seq"], start=not self.waiting))
            self.waiting = True
        self.pending = said["seq"]
        before = time.monotonic()
        threading.Thread(target=post, daemon=True, name="duel-frame").start()
        result = self.hand.hold(ready, self.service.timeout + 1)
        duration = time.monotonic() - before
        self.slowest = max(self.slowest, duration)
        if result is None:
            raise TimeoutError(f"the SDK did not answer question {said['seq']}")
        ok, k = result
        if not ok:
            raise k
        self.pending = None
        if steps is not None:
            steps.after(k, round(duration * 1000), self.service.activity)
        if said["armed"]:
            self.questions += 1
            self.journal(posted=said["seq"], row=k, choice=said["frame"]["choices"][k])
            detail = decision(said, k, round(duration * 1000), getattr(self.service, "activity", None), db)
            if self.sdk_answers is not None:
                self.sdk_answers = self.sdk_answers + detail["answers"] if "answers" in detail else None
            self.hand.say("decision", dict(detail, decisions=self.questions, sdk=self.sdk_answers))
        return k
