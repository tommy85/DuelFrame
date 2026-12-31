"""A duel on file, to find out afterwards what went wrong and where.

The server (server.py) keeps one file for each duel: what Master Duel told of it, request by request, the messages the player was
sent, its responses, and the rows Master Duel was told to take. A duel is gone through again from it without Master Duel and
without the player:

    python3 -m duelframe.room.record duels/20261226-135907-1.jsonl.gz
    python3 -m duelframe.room.record duels/20261226-135907-1.jsonl.gz --show 57

It says where a file is broken or breaks off, where this version of the converter does something else than the one that wrote it,
which requests it could not read, which responses were none, and where the duel reckoned from the events was not the one Master Duel showed. Where none of
these is the case, the question to look at is the player's: --show prints one, with all it was sent and what it answered.

A file is lines of JSON, compressed, each with its time: first the duel, then "deck" (a player has come, with this deck),
"request" (as in ../md/server.py), "news" (messages for the player, YGOPro's bytes in hex), "response" and "refused" (why it was
none), "row" (the choice to take, null for none), "failed", "amended" (what was put right by the board), "left", "over". It has the
cards both players were shown and no names. It is written as the duel goes on, so that a duel that broke off can be read, too.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
import zlib
from contextlib import suppress
from pathlib import Path

from .. import __version__, catalog
from ..cards import Cards
from ..seat import Unclear
from . import wire
from .ask import Question
from .seat import Refused, Seat

SCHEMA = "duelframe.room.record/1"
FILE = re.compile(r"\d{8}-\d{6}-\d+\.jsonl\.gz")
TABLES = tuple(catalog.FILES)
SAYS = {getattr(wire, name): name for name in """HINT START WIN UPDATE_DATA SELECT_BATTLECMD SELECT_IDLECMD SELECT_EFFECTYN SELECT_YESNO
        SELECT_OPTION SELECT_CARD SELECT_CHAIN SELECT_PLACE SELECT_POSITION SELECT_TRIBUTE SELECT_DISFIELD SORT_CARD SELECT_UNSELECT_CARD
        CONFIRM_DECKTOP CONFIRM_CARDS SHUFFLE_DECK SHUFFLE_HAND SHUFFLE_SET_CARD NEW_TURN NEW_PHASE MOVE POS_CHANGE SET SWAP SUMMONING
        SUMMONED SPSUMMONING SPSUMMONED FLIPSUMMONING FLIPSUMMONED CHAINING CHAINED CHAIN_SOLVING CHAIN_SOLVED CHAIN_END CHAIN_NEGATED
        CHAIN_DISABLED BECOME_TARGET DRAW DAMAGE RECOVER EQUIP LPUPDATE PAY_LPCOST ADD_COUNTER REMOVE_COUNTER ATTACK BATTLE
        DAMAGE_STEP_START DAMAGE_STEP_END ANNOUNCE_RACE ANNOUNCE_ATTRIB ANNOUNCE_CARD ANNOUNCE_NUMBER""".split()}


class Record:
    """The file of a duel."""

    def __init__(self, folder, match, duel, most=50, log=print, *, require_closing=False):
        """most: so many files are kept there, the newest; 0 for all."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        while True:
            self.path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{match}.jsonl.gz"
            try:
                self.file = self.path.open("xb")
                break
            except FileExistsError:  # of another server that writes there
                time.sleep(.2)
        old = sorted(x for x in folder.iterdir() if FILE.fullmatch(x.name) and x != self.path)
        for x in old[:max(0, len(old) + 1 - most)] if most > 0 else ():
            x.unlink(missing_ok=True)
        self.lock, self.log, self.press = threading.Lock(), log, zlib.compressobj(6, zlib.DEFLATED, 31)
        snapshot = catalog.current()
        self(schema=SCHEMA, version=__version__, match=match, duel=duel, begun=time.strftime("%Y-%m-%d %H:%M:%S %z"),
             terminal_version=int(require_closing), conversion_version=wire.CONVERSION_VERSION,
             table_id=snapshot.id, table_revision=snapshot.revision, tables=snapshot.files)

    def __call__(self, **line):
        with self.lock:
            if self.file.closed:
                return
            text = json.dumps(dict(line, t=round(time.time(), 3)), separators=(",", ":"), ensure_ascii=False) + "\n"
            try:
                self.file.write(self.press.compress(text.encode()) + self.press.flush(zlib.Z_SYNC_FLUSH))
                self.file.flush()
                if "over" in line:
                    self.file.write(self.press.flush())
                    self.file.close()
            except OSError as err:  # the duel goes on without it
                self.log(f"{self.path} breaks off: {err}")
                with suppress(OSError):
                    self.file.close()


def lines(path, broken=None):
    """The lines of a file, as far as they can be read. broken: a list that takes what is wrong with it."""
    broken, press, over = [] if broken is None else broken, zlib.decompressobj(31), False
    try:
        text = press.decompress(Path(path).read_bytes())
    except zlib.error as err:
        return broken.append(f"it cannot be read: {err}")
    *whole, last = text.split(b"\n")
    for n, line in enumerate(whole, 1):
        try:
            x = json.loads(line)
        except ValueError:
            broken.append(f"line {n} cannot be read")
            continue
        over = "over" in x
        yield x
    if last or not over or not press.eof:
        broken.append("it breaks off before the duel's end")


def told(body):
    """A message, by its name."""
    return f"{SAYS.get(body[0], body[0])} {body[1:].hex()}"


def parts(entries):
    """(the request, what was done for it), one after another; (None, [the line]) for what lies between them."""
    now = None
    for x in entries:
        if "request" in x or "deck" in x or "left" in x or "over" in x or "schema" in x:
            if now:
                yield now
            now = (x["request"], []) if "request" in x else None
            if not now:
                yield None, [x]
        elif now:
            now[1].append(x)
        elif "news" in x or "response" in x or "row" in x:
            yield None, [x]
    if now:
        yield now


def once_more(seat, said, done):
    """What the converter does for a request and the player's responses to it: lines as those of the file."""
    responses = iter([bytes.fromhex(x["response"]) for x in done if "response" in x])
    try:
        out = seat.hear(said)
        while isinstance(out, Question):
            if news := seat.news():
                yield dict(news=[x.hex() for x in news])
            while True:
                response = next(responses, None)
                if response is None:
                    return
                yield dict(response=response.hex())
                try:
                    out = seat.answer(response)
                    break
                except Refused:
                    yield dict(refused=True)
        yield dict(row=out)
    except Unclear as err:
        yield dict(failed=str(err))
    except Exception as err:  # the server goes on after it, too
        yield dict(failed=repr(err))


def same(a, b):
    kind = next((k for k in ("news", "response", "refused", "row", "failed") if k in a), None)
    return kind in b and (kind in ("refused", "failed") or a[kind] == b[kind])


def checked_lines(path, broken):
    """Check the entire envelope before a converter can skip metadata rows."""
    for i,row in enumerate(lines(path, broken)):
        if i == 0:
            if "table_id" in row and row.get("schema")!=SCHEMA:
                raise catalog.CatalogError("missing or invalid SDK recording schema")
            version = row.get("conversion_version", 1)
            if (type(version) is not int or version not in (1, wire.CONVERSION_VERSION)
                    or "conversion_version" in row and row.get("schema") != SCHEMA):
                raise catalog.CatalogError("invalid conversion version")
            catalog.verify_recording(row)
        elif any(key in row for key in ("schema","table_id","tables","table_revision","conversion_version")):
            raise catalog.CatalogError("unexpected SDK recording header")
        yield row


def check(path, cards):
    """Goes through a file again: (what was counted, [(number of the request, what is to be said of it)])."""
    seat, notes, broken, count = None, [], [], dict(requests=0, questions=0, refused=0, failed=0, amended=0, otherwise=0, broken=0)
    head = opening = None
    strict, result_sent, outcome, wins = False, False, None, 0
    conversion = 1
    for said, done in parts(checked_lines(path, broken)):
        if said is None:
            x = done[0]
            if "schema" in x:
                strict = x.get("terminal_version") == 1
                conversion = x.get("conversion_version", 1)
            elif "deck" in x:
                seat = Seat(cards, x["deck"]["main"], x["deck"]["extra"])
                seat.teller.conversion_version = conversion
                opening = None
            elif "left" in x:
                seat = None
                notes.append((None, "the player has left"))
            elif "over" in x:
                if outcome is not None and x["over"] != outcome:
                    broken.append("recorded result differs from the terminal frame")
                if strict and x["over"] is not None and not result_sent:
                    broken.append("missing verified SDK result")
            elif strict:
                broken.append("SDK activity outside a request")
            continue
        strict |= said.get("terminal_version") == 1
        if result_sent:
            broken.append("request after SDK result")
        count["requests"] += 1
        for x in done:
            if "news" in x:
                # The SDK answers each prompt independently, even if
                # two byte-identical prompts arrived in one send.
                try:
                    prompts = sum(bytes.fromhex(body)[0] in wire.QUESTIONS for body in x["news"])
                    wins += sum(bytes.fromhex(body)[0] == wire.WIN for body in x["news"])
                except (IndexError, TypeError, ValueError):
                    broken.append(f"invalid SDK message at request {said['seq']}")
                else:
                    count["questions"] += prompts
                    if prompts > 1:
                        broken.append(f"{prompts} prompts before one response at request {said['seq']}")
            for kind in ("refused", "failed", "amended"):
                if kind in x:
                    count[kind] += 1
                    notes.append((said["seq"], f"{kind}: {x[kind] if kind != 'failed' else str(x[kind]).strip().splitlines()[-1]}"))
        if seat is None or head:
            continue
        if any(e["name"] in ("Outcome", "Detached") for e in said["events"]):
            if strict and any(e["name"] == "Outcome" for e in said["events"]) and "closing" not in said:
                broken.append("missing final public interval")
            if "closing" in said:
                try:
                    result, = [e for e in said["events"] if e["name"] == "Outcome"]
                    if strict and (len(done) != 1 or set(done[0]) - {"news", "t"}):
                        raise ValueError("unexpected SDK activity at the result")
                    messages = seat.final_messages(said, result, opening)
                    actual = [msg for x in done for msg in x.get("news", ())]
                    if (actual != [msg.hex() for msg in messages] or wins != 1
                            or not messages or messages[-1][0] != wire.WIN):
                        raise ValueError("different final messages")
                    result_sent, outcome = True, result["result"]
                except Exception as err:
                    notes.append((said["seq"], f"invalid closing interval: {err}"))
                    count["otherwise"] = 1
            continue
        was = [x for x in done if any(k in x for k in ("news", "response", "refused", "row", "failed"))]
        replayed = 0
        for k, now in enumerate(once_more(seat, said, done)):
            replayed += 1
            if k >= len(was) or not same(now, was[k]):
                head = said["seq"]
                count["otherwise"] = 1
                notes.append((head, "this version does something else: %s, and the file has %s" % (short(now), short(was[k]) if k < len(was) else "nothing more")))
                break
        if strict and not head and (replayed != len(was) or not was or "row" not in was[-1]):
            head = said["seq"]
            count["otherwise"] = 1
            notes.append((head, "SDK actions do not match the complete conversion"))
        if not opening and said.get("deck_key") and said["armed"] and seat.teller.field is None:
            opening = seat.opening()
    count["broken"] = len(broken)
    count["sdk_through_end"] = result_sent and not broken and not notes
    return count, [(None, x) for x in broken] + notes


def short(x):
    if "news" in x:
        return "messages " + "; ".join(told(bytes.fromhex(y)) for y in x["news"])
    return ", ".join(f"{k} {v}" for k, v in x.items() if k != "t")


def show(path, seq):
    """One request with all that was done for it, as text."""
    for said, done in parts(lines(path)):
        if not said or said["seq"] != seq:
            continue
        frame, facts = said.get("frame") or {}, said.get("facts") or {}
        board = frame.get("board") or {}
        yield f"request {seq}: {frame.get('window')} {frame.get('subtype')}, turn {board.get('turn')} of player {board.get('turn_player')}, phase {board.get('phase')}"
        yield from (f"  log {row}" for row in facts.get("log", ()))
        yield from (f"  choice {k}: {x}" for k, x in enumerate(frame.get("choices", ())))
        for x in done:
            if "news" in x:
                yield from (f"  sent {told(bytes.fromhex(y))}" for y in x["news"])
            else:
                yield "  " + short(x)


def main():
    p = argparse.ArgumentParser(prog="duelframe.room.record", description="Goes through recorded duels again and says what went otherwise.")
    p.add_argument("files", nargs="+")
    p.add_argument("--show", type=int, help="print the request of this number and all that was done for it")
    p.add_argument("--notes", type=int, default=20, help="how many things to say of a file")
    a, bad = p.parse_args(), False
    cards = None if a.show is not None else Cards.load()
    for path in a.files:
        if a.show is not None:
            print("\n".join(show(path, a.show)) or f"{path}: no such request")
            continue
        try:
            count, notes = check(path, cards)
        except Exception as err:  # what stands in it is no duel's; the next file may be one
            print(path, f"cannot be gone through: {err!r}")
            bad = True
            continue
        bad |= any(count[k] for k in ("otherwise", "failed", "refused", "broken"))
        print(path, ", ".join(f"{v} {k}" for k, v in count.items()))
        for seq, note in notes[:a.notes]:
            print(f"  request {seq}: {note[:600]}" if seq is not None else f"  {note}")
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
