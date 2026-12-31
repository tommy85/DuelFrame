"""One offline duel of Master Duel's own engine with both seats answered from outside, each seeing what a local seat
would see for it. Runs under Wine's Windows Python (standard library only), without the game client and without a network:

    mf_runtime_md_engine.py <game dir> <deck 1 json> <deck 2 json> <engine seed> <answer seed> <True|False: deck 1 first> <out.jsonl.gz>
        [port of a service on this machine that is asked for the answers, using duelframe/room/server.py, - for none]
        [room: each seat is told what a private room's client is told, and what else it has to know a follower finds out (duelframe/shadow)]
        [fixed deal file, for the offline server only. See tools/fixed_openings.md.]

The engine is driven as the release's two-player server drives it: both seats human, the seat asked read from work memory.
Every row of the output is one request of the single-seat frame schema for one seat, with
"seat" and, when that seat was asked, "row", the row answered: at random, or as the service said. "facts" holds what the engine's public calls say
beyond that schema, only of cards the seat can see. "engine" rows are for offline checks alone: never a policy's input.
"""
import gzip
import hashlib
import json
import random
from contextlib import ExitStack, suppress
import sys
import time
from http.client import HTTPConnection
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from duelframe import catalog  # noqa: E402
from duelframe.md_prompts import order_menu  # noqa: E402
from duelframe.cards import Cards  # noqa: E402
from duelframe.traits import WHOLE as RITUAL_LEVEL  # noqa: E402
from duelframe.shadow import AHEAD, alike, coin, needs  # noqa: E402
from duelframe.shadow.client import Process  # noqa: E402
from duelframe.shadow.display import events as display_events  # noqa: E402
from duelframe.shadow.engine import (ASKING, AUTO, COUNTED, DECK, EXTRA, FACTS, HAND, NOTICES, PILES, RESULTS, SCALES, TARGET, VIEWS,  # noqa: E402
                                     Engine, Public, Seat, acknowledge, activation_uid, auto_copy, blind_count, blind_observation, closing_interval, service_frame, submit, unoffered)


def fused(facts):
    """Whether the seat was last told to choose the materials of a Fusion Summon while an effect resolves."""
    said = facts.get("said") or {}
    text = said.get("text", 0)
    return bool(facts.get("resolving")) and (text if text != 1 else next((v for k, v in said.get("mix", ()) if k == 1), 0)) in FUSED


def counted(facts):
    """Whether the seat is asked how a material it has picked counts: as several Link Materials, or as the whole Level of a
    Ritual Summon while the summon's effect resolves. The unified view's seat is not asked that: the answer is yes
    (md/view.py settled())."""
    asking = facts.get("asking") or {}
    text = asking.get("text", 0)
    text = text if text != 1 else next((v for k, v in asking.get("mix", ()) if k == 1), 0)
    return not asking.get("effect") and (text in COUNTED or text == WAY and asking.get("card") in WHOLE and bool(facts.get("resolving")))


def choose(rng, view, kind, rows, again, text=0, materials=False, picked=0, counts=False, forced=()):
    """A row at random, seldom the one that ends a phase or a choice, and any at all where the same is asked over and over.
    Never the way back out of the choice of an attack's target (text: what the seat was last told), nor the one out of the
    choice of the materials of a Fusion Summon an effect performs (materials): the unified view's seat is not offered them
    (md/request.py later()). picked: how many of those materials the seat has picked; where their number varies, the way
    out ends the choice once it has enough (md/request.py pieces()). counts: the seat is asked how a material counts
    (counted()), and the answer is the rule's yes. forced: the rows of effects that have to be activated (Seat.forced)."""
    if view == "RunDialog" and kind in (2, 3) and counts:
        return next(i for i, r in enumerate(rows) if r["args"] == [1])
    targets = [i for i, r in enumerate(rows) if r["api"] == "target"]
    if view == "WaitInput" and kind == 8 and text in ATTACKED and targets:
        return rng.choice(targets)
    cards = [i for i, r in enumerate(rows) if r["api"] != "pass"]
    if view in ("RunList", "WaitInput") and materials and cards:
        # A Fusion Monster of a varying number of materials (text 92): from its second on the way out performs the summon.
        if text == 92 and picked >= 2 and len(cards) < len(rows) and rng.random() < .3:
            return next(i for i, r in enumerate(rows) if r["api"] == "pass")
        return rng.choice(cards)
    due = [i for i, r in enumerate(rows) if r.get("phase_item") in (0, 2, 4) or i in forced]
    if due:  # what the phase has to have done leaves no way out: which comes first is the choice
        return rng.choice([i for i in cards if again <= 5 or i in due])
    if again > 5:
        return rng.randrange(len(rows))
    ends = [i for i, r in enumerate(rows) if r["api"] in ("phase", "pass", "finish")]
    entry = lambda r: r["api"] == "command" and r["args"][1] in PILES and not r["args"][2]  # only opens a list
    acts = [i for i, r in enumerate(rows) if i not in ends and not entry(r)]
    rare = .5 if view == "WaitInput" and kind in (4, 5) else .1
    return rng.choice(ends if ends and (not acts or rng.random() < rare or again > 2) else acts or range(len(rows)))


ATTACKED = 15, 16, 163, 222  # the texts of the choice of an attack's target (md/request.py)
FUSED = 12, 92  # the texts of the choice of a Fusion Summon's materials (md/request.py)
WAY = 226  # "Use the effect of this card?" (md/view.py)
WHOLE = tuple(sorted(mid for mid, code in Cards.load().md.items() if code in RITUAL_LEVEL))
# The rules of the unified view's seat that choose() goes by (view_fields.py LAWS): a recording says them in its head.
LAWS = ("summon_parts/v1", "copies/v1", "deck_order/v1", "field_first/v1", "fusion_materials/v1", "counted/v2", "no_way_back/v1")
QUIET = {"RunDialog", "RunList", "WaitInput", "CardUpdate", "CursorSet", "Noop", "Null", "CpuThinking", "WaitFrame", "FieldChange",
         "MaterialReset", "MaterialSet", "LinkReset", "LinkSet", "TributeReset", "TributeSet", "CardLockon"}


def client_pick(frame, rng):
    """Use the test answer stream for a compulsory anonymous selection."""
    n = blind_count(frame)
    return ["blind", [rng.randrange(n)]] if n else None


def service(port):
    from duelframe.room import access
    def ask(said):
        link = HTTPConnection("127.0.0.1", port, timeout=60)
        try:
            link.request("POST", "/v1/frame", json.dumps(said, separators=(",", ":")),
                         {"Content-Type": "application/json","X-DuelFrame-Tables":catalog.current().id,
                          **access.headers(access.DEFAULT_KEY)})
            response = link.getresponse()
            reply = json.loads(response.read())
            if response.status != 200:
                raise ValueError(f"room refused frame {said['seq']}: {reply}")
        finally:
            link.close()
        if (reply["duel"], reply["seq"]) != (said["duel"], said["seq"]):
            raise ValueError("the reply to another request")
        return reply["index"]
    return ask


def room_request(seat, said, keys):
    # Mirror matches have identical keys. Check the actual observer too.
    side = said["frame"]["board"]["my_player"]
    if type(side) is not int or side not in (0, 1) or side != seat.me:
        raise ValueError("room frame belongs to another seat")
    return dict(said, deck_key=keys[side])


def room_service(ports, decks):
    """Use the desktop handshake, with one unordered local recipe per seat."""
    from duelframe.live.session import Service
    clients = []
    for port, deck in zip(ports, decks, strict=True):
        url = f"http://127.0.0.1:{port}"
        client = Service(url, deck=deck)
        client.prepare(url, deck)
        clients.append(client)

    def ask(said):
        side = said["frame"]["board"]["my_player"]
        if type(side) is not int or side not in (0, 1) or clients[side].deck_key != said.get("deck_key"):
            raise ValueError("unexpected room seat or deck")
        return clients[side](said)

    return ask


def room_decision(query, seat, said, write):
    """Keep the pending frame when a live SDK request fails. Never invent a reply."""
    try:
        choice = query(seat, said)
        if type(choice) is not int or not 0 <= choice < len(said["frame"]["choices"]):
            raise ValueError(f"no valid SDK decision at {said['seq']}")
        return choice
    except Exception as error:
        write(pending=said, seat=seat.me, failed=repr(error))
        raise


class Room:
    """What a private room's client is told of the duel, for one seat. What the client answers by itself is answered here, and what the log had told with it
    is told with the next question. What Master Duel shows only once a choice has begun a follower knows, in a process of its own (duelframe/shadow): the
    engine's own word for it is what that is compared with."""

    def __init__(self, seat, follower, deck, first):
        self.seat, self.deck, self.first, self.log, self.at, self.shut, self.scales = seat, deck, first, [], None, False, False
        self.follower, self.wrong, self.slow = follower, [], 0
        self.opening = None
        self.throws = []
        self.battle_steps = []
        self.pile_refs = []
        self.back_refs = []
        self.inspections = []
        self.level_changes = []
        self.race_changes = []
        self.coin_marks = []
        self.grave_marks = []
        self.deck_resets = []
        self.sent, self.events = 0, []
        self.count = dict.fromkeys(("alone", "looks", "wrong", "unknown", "differs", "behind", "landed", "stood", "mismatch"), 0)

    def forward(self, said):
        """Number only published frames, as the Windows client does.
        An automatic notice may have carried the receipt of an SDK answer."""
        self.sent += 1
        events, self.events = self.events + said["events"], []
        if self.sent == 1:
            said = dict(said, terminal_version=1)
        if any(event["name"] == "Outcome" for event in events):
            # Include the same final public interval as the Windows player.
            # The reference engine's answers and random choices stay local.
            said = dict(said, closing=closing_interval(
                self.seat.told,self.seat.log,self.seat.pile_refs,
                back_refs=self.seat.back_refs,prefix_backs=self.back_refs,
                prefix_at=self.at,prefix=self.log,prefix_refs=self.pile_refs))
        return dict(said, seq=self.sent, events=events)

    def alone(self, said):
        """The row the client takes without asking: a copy of a card, a card that is shown, a window with nothing in it, one it has just shut."""
        view, kind, *rest = said["facts"]["ask"]
        rows, shut, self.shut = said["frame"]["choices"], self.shut, False
        take = lambda args: next((k for k, r in enumerate(rows) if r["args"] == args), 0)
        if view == "RunList" and rest[0] == AUTO or view == "RunDialog" and kind == 2:
            return take([1]) if view == "RunDialog" else 0
        if view == "RunDialog" and kind == 4 and rest[0] == 1 and (rest[1] & 4 and shut or not rest[1] and said["frame"]["board"]["phase"] > 1):
            return take([0])
        return None

    def request(self):
        """Carry public status only over a receipt the room withholds."""
        before = self.seat.coin_source,self.seat.awaiting_coin
        said,row = self.told(self.seat.request(True))
        if row is not None:
            coin.continued(self.seat,before,said["facts"])
        return said,row

    def told(self, said):
        """The question as a room asks it, its facts the engine's word for what is not known yet left out; the row the client takes by itself, or None."""
        facts = said["facts"]
        log, at = self.log + facts["log"], facts["log_at"] if self.at is None else self.at
        row = self.alone(said)
        self.log, self.at = (log, at) if row is not None else ([], None)
        self.count["alone"] += row is not None
        if row is None:
            said = self.forward(said)
        else:
            self.events.extend(said["events"])
        self.real = {k: facts[k] for k in AHEAD if k in facts}
        facts = {k: v for k, v in facts.items() if k not in AHEAD}
        if self.throws or "throws" in facts:
            facts["throws"] = self.throws + facts.get("throws", [])
            self.throws = facts["throws"] if row is not None else []
        if self.battle_steps or "battle_steps" in facts:
            facts["battle_steps"] = self.battle_steps + facts.get("battle_steps", [])
            self.battle_steps = facts["battle_steps"] if row is not None else []
        if self.pile_refs or "pile_refs" in facts:
            facts["pile_refs"] = self.pile_refs + facts.get("pile_refs", [])
            self.pile_refs = facts["pile_refs"] if row is not None else []
        if self.back_refs or "back_refs" in facts:
            facts["back_refs"] = self.back_refs + facts.get("back_refs", [])
            self.back_refs = facts["back_refs"] if row is not None else []
        if self.inspections or "inspections" in facts:
            facts["inspections"] = self.inspections + facts.get("inspections", [])
            self.inspections = facts["inspections"] if row is not None else []
        if self.level_changes or "level_changes" in facts:
            facts["level_changes"] = self.level_changes + facts.get("level_changes", [])
            self.level_changes = facts["level_changes"] if row is not None else []
        if self.race_changes or "race_changes" in facts:
            facts["race_changes"] = self.race_changes + facts.get("race_changes", [])
            self.race_changes = facts["race_changes"] if row is not None else []
        if self.coin_marks or "coin_marks" in facts:
            facts["coin_marks"] = self.coin_marks + facts.get("coin_marks", [])
            self.coin_marks = facts["coin_marks"] if row is not None else []
        if self.deck_resets or "deck_resets" in facts:
            facts["deck_resets"] = self.deck_resets + facts.get("deck_resets", [])
            self.deck_resets = facts["deck_resets"] if row is not None else []
        if self.grave_marks or "grave_marks" in facts:
            facts["grave_marks"] = self.grave_marks + facts.get("grave_marks", [])
            self.grave_marks = facts["grave_marks"] if row is not None else []
        return dict(said, facts=dict(facts, texts=[x[:1] for x in facts["texts"]], log=log, log_at=at)), row

    def look(self, said):
        """The same with what the follower knows of it."""
        if self.deck:
            n = self.opening or said["frame"]["board"]["counts"][1 - self.seat.me]
            self.follower.start(self.deck, self.seat.me, self.first, [n[DECK] + n[HAND], n[EXTRA]])
            self.deck = None
        begun, wants = time.perf_counter(), needs(said, self.scales)
        got = self.follower.question(said)
        if displays := display_events(got):
            said = dict(said, events=[*said["events"], *displays])
        self.slow = max(self.slow, time.perf_counter() - begun)
        for reason in ("differs", "behind", "landed", "stood", "mismatch"):
            if reason in got:
                self.count[reason] += 1
                if not self.wrong:
                    self.wrong.append([said["seq"], reason, got[reason]])
        if not wants:
            if self.real:  # needs() would have missed a question
                self.count["wrong"] += 1
                self.wrong.append([said["seq"], "not looked for", self.real])
            return said
        ahead = got.get("ahead")
        self.count["looks"] += 1
        self.count["unknown"] += ahead is None
        if ahead is not None and any(alike(ahead.get(k)) != alike(self.real.get(k)) for k in AHEAD):
            self.count["wrong"] += 1
            self.wrong.append([said["seq"], ahead, self.real])
        return dict(said, facts=dict(said["facts"], **ahead or {}))

    def answered(self, said, **how):
        row = said["frame"]["choices"][how["row"]] if "row" in how else {}
        self.shut = said["facts"]["ask"][0] == "WaitInput" and said["facts"]["ask"][1] in (4, 5) and row.get("api") == "pass"
        if row.get("api") != "pick":
            self.scales = row.get("api") == "command" and row["args"][1] in SCALES and row["args"][3] == 2
        self.follower.answer(said["seq"], **how)

    def report(self, over):
        result = dict(self.count, slowest=round(self.slow, 3), mistakes=self.wrong)
        try:
            if not over:
                raise ValueError("the reference duel did not reach its end")
            if self.deck:
                n = self.opening
                self.follower.start(self.deck, self.seat.me, self.first, [n[DECK] + n[HAND], n[EXTRA]])
                self.deck = None
            e = self.seat.e
            result["terminal"] = self.seat.terminal(e("DuelGetDuelResult"), e("DuelGetDuelFinish"),
                                                   log=self.log, at=self.at, throws=self.throws, battle_steps=self.battle_steps,
                                                   pile_refs=self.pile_refs, back_refs=self.back_refs, inspections=self.inspections,
                                                   level_changes=self.level_changes, coin_marks=self.coin_marks,
                                                   grave_marks=self.grave_marks, race_changes=self.race_changes,
                                                   deck_resets=self.deck_resets)
            result["tail"] = self.follower.finish(result["terminal"])
        except Exception as err:
            result["tail_error"] = str(err)
        return result


def play(root, deck1, deck2, seed, choices, first, out, ask=None, patience=None, room=False, *, fixed=None):
    if fixed is not None and not room:
        raise ValueError("a fixed deal requires an offline room")
    with ExitStack() as stack:
        followers = [stack.enter_context(Process(root, strict=False)) for _ in range(2)] if room else []
        return _play(root, deck1, deck2, seed, choices, first, out, ask, patience, followers, fixed)


def _play(root, deck1, deck2, seed, choices, first, out, ask, patience, followers, fixed=None):
    if fixed is None:
        e = Engine(root, deck1, deck2, seed, first)
    else:
        from duelframe.opening import server_decks, trace
        ordered = server_decks(fixed, (deck1, deck2), seed, first)
        e = Engine(root, *ordered, seed, first, no_shuffle=True)
    exchanges = [hashlib.sha256(), hashlib.sha256()] if fixed is not None and ask else []
    rng, start = random.Random(choices), time.monotonic()
    public, n, asked, over = Public(e), 0, {}, False
    seats = [Seat(e, public, s, hashlib.sha256(b"%d %d" % (seed, s)).hexdigest()[:32]) for s in (0, 1)]
    rooms = [Room(s, follower, deck, first) for s, follower, deck in zip(seats, followers, (deck1, deck2))]
    if ask and rooms:
        catalogue = Cards.load()
        keys = [catalogue.md_key(deck) for deck in (deck1, deck2)]
    def write(**row):
        if rooms and row.get("facts"):
            # The reference is a recording-only label. Never pass it to the
            # seat or to the child, even when the child was unable to answer.
            row["engine_ahead"] = rooms[row["seat"]].real
        out.write(json.dumps(row, separators=(",", ":")) + "\n")

    def query(seat, said):
        said = service_frame(said)
        if not ask:
            return None
        request = room_request(seat, said, keys) if rooms else said
        reply = ask(request)
        if exchanges:
            trace(exchanges[seat.me], request, reply)
        return reply

    def send(seat, said, **more):
        write(seat=seat.me, **more, **said)
        if not said["armed"] and blind_count(said["frame"]):
            # The private driver journal has the ordinal for replay.
            # Only the observation, including reveals, goes to the service.
            said = blind_observation(said)
        return query(seat, said)

    reports = {}

    def tell(seat, final=False):
        if said := seat.request(False):
            if rooms and rooms[seat.me].opening is None:
                # An effect can be activated and paid for before this seat
                # gets its first prompt. Count the cards on the opening board.
                rooms[seat.me].opening = said["frame"]["board"]["counts"][1 - seat.me]
            if rooms and final:
                report = reports[seat.me] = rooms[seat.me].report(over)
                if displays := display_events(report.get("tail")):
                    said = dict(said, events=[*said["events"],*displays])
            send(seat, rooms[seat.me].forward(said) if rooms else said)

    while not over:
        if patience is not None and time.monotonic() - start >= patience:
            raise TimeoutError("the caller's simulation deadline expired")
        over = e.step() > 0
        new, e.events = e.events, []
        for k, a, b, c, commander, speaker in new:
            view = VIEWS[k]
            who = a if view == "RunList" else speaker if view == "RunDialog" else commander
            public.event(view, a, b, c)
            for seat in seats:
                seat.event(view, a, b, c, who)
            if view not in ASKING.values() and view not in QUIET and not view.startswith("Cutin"):
                asked = {}
        if over:
            break
        waiting = e.waiting
        if not waiting:
            continue
        view, a, b, c, who = waiting
        n += 1
        again = asked[waiting] = asked.get(waiting, -1) + 1
        if not any(s.seq for s in seats):  # the opening hands, before anything is drawn
            if fixed is not None:
                from duelframe.opening import check_deal
                check_deal(e, ordered)
            for seat in seats:
                tell(seat)
        order_event = None
        if view == "RunDialog" and a in NOTICES:
            calls = acknowledge(view, a, b)
        else:
            tell(seats[1 - who])
            seat = seats[who]
            earlier, (placed, row) = seat.earlier(), seat.placed or (0, None)
            seat.prompt, seat.placed = earlier or seat.prompt, None
            while True:
                if (view, a, b) == ("WaitInput", 7, placed):  # its zone was chosen before its position
                    if not e("DuelComGetCommandMask", *row["args"][:3]) & TARGET:
                        raise ValueError("the zone chosen is not offered")
                    calls = submit(e, view, a, row)
                    break
                said, alone = rooms[who].request() if rooms else (seat.request(True),None)
                if rooms:
                    if alone is None:
                        try:
                            said = rooms[who].look(said)
                        except Exception as error:
                            write(pending=said, seat=who, failed=repr(error))
                            raise
                kind, rows = said["frame"]["subtype"], said["frame"]["choices"]
                if not rows:
                    if view == "RunList" and b == AUTO:
                        calls = auto_copy(e)
                    else:
                        calls = acknowledge(view, a, b) if ask is not None else unoffered(e, view, a, b, c, rng)
                    if alone is None:
                        send(seat, said, unoffered=[view, a, b, c], calls=calls, again=again)
                        if rooms:
                            rooms[who].answered(said, unoffered=[view, a, b, c], calls=calls)
                    break
                copies = seat.copies if view == "RunList" and kind < 138 else None
                if alone is None and not copies:
                    copies = client_pick(said["frame"],rng)
                if copies:
                    calls = submit(e, view, kind, dict(api=copies[0], args=copies[1]))
                    send(seat, dict(said, armed=False), copies=copies, again=again)
                    if rooms:
                        rooms[who].answered(said, copies=copies)
                    break
                materials = fused(said["facts"])
                seat.fused = getattr(seat, "fused", 0) if materials else 0
                i, manual = alone, False
                if i is None:
                    i = room_decision(query, seat, said, write) if rooms and ask is not None else query(seat, said)
                if i is None:  # nobody answers for the seat, or the service leaves it to the user
                    i, manual = choose(rng, seat.prompt[0], kind, rows, again, (said["facts"].get("said") or {}).get("text", 0), materials, seat.fused,
                                       counted(said["facts"]), said["facts"].get("forced", ())), ask is not None
                seat.fused += materials and rows[i]["api"] != "pass"
                if alone is None:
                    write(seat=who, row=i, again=again, **said)
                    if rooms:
                        rooms[who].answered(said, row=i)
                if alone is None:
                    seat.events.append(dict(name="ManualInput") if manual else
                                       dict(name="Picked" if rows[i]["api"] == "pick" else "Submitted", choice=i, request=said["seq"]))
                if earlier:
                    seat.prompt, earlier = (view, a, b, c), None
                    if seat.zones:
                        seat.zones, seat.placed = 0, (c & 0xffff, rows[i])
                    elif rows[i]["args"] == [0]:
                        calls = [("DuelDlgSetResult", seat.unused())]
                        break
                    continue
                if rows[i]["api"] != "pick":
                    args = rows[i]["args"]
                    seat.commanded = activation_uid(seat,view,kind,rows[i])
                    seat.scales = rows[i]["api"] == "command" and args[1] in SCALES and args[3] == 2
                    calls = submit(e, view, kind, rows[i])
                    if (alone is None and not manual and view == "RunList" and rows[i]["api"] == "multi"
                            and order_menu(kind, said["facts"].get("said"))):
                        order_event = seat.events[-1]
                    break
                seat.picks.append(rows[i]["args"][0])
        e.respond(waiting, calls)
        if order_event is not None:
            order_event["receipt"] = "matched"
    for seat in seats:
        if over:  # as the plugin tells it: the engine's result is player 0's
            result = e("DuelGetDuelResult")
            seat.events.append(dict(name="Outcome", result=RESULTS.get(result if not seat.me else {1: 2, 2: 1}.get(result, result), "None"), finish=e("DuelGetDuelFinish")))
        seat.events.append(dict(name="Detached"))
        tell(seat, final=True)
    write(end=over, result=e("DuelGetDuelResult"), finish=e("DuelGetDuelFinish"), turn=e("DuelGetTurnNum"), prompts=n,
          lp=[e("DuelGetLP", 0), e("DuelGetLP", 1)], seconds=round(time.monotonic() - start, 2),
          **(dict(rooms=[reports[i] for i in range(2)]) if rooms else {}),
          **(dict(exchanges=[h.hexdigest() for h in exchanges]) if exchanges else {}))


def main(root, deck1, deck2, seed, choices, first, path, port=None, room=None, fixture=None):
    fixed = None
    if fixture is not None:
        if room != "room" or first not in ("True", "False"):
            raise ValueError("expected an offline room and a first player")
        fixed = json.loads(Path(fixture).read_text("utf-8"))
        if not isinstance(fixed, dict):
            raise ValueError("expected a private fixed-deal object")
        from duelframe.opening import fingerprint
    with gzip.open(path, "wt", encoding="utf8", compresslevel=3) as f:
        decks = [Path(x).stem for x in (deck1, deck2)]
        recipes = [json.loads(Path(x).read_text()) for x in (deck1, deck2)]
        if room and port and port != "-":
            if fixed is not None:
                ports = [int(p) for p in port.split(",")]
                if len(set(ports)) != 2 or len(ports) != 2 or not all(0 < p <= 65535 for p in ports):
                    raise ValueError("expected one local service per seat")
            else:
                ports = [int(port)] * 2
            ask = room_service(ports, recipes)
        else:
            ask = service(int(port)) if port and port != "-" else None
        active = {}
        f.write(json.dumps(dict(decks=decks, seed=int(seed), choices=int(choices), first=first == "True",
                                facts=FACTS, laws=list(LAWS), served=ask is not None,
                                table_id=catalog.current().id,table_revision=catalog.current().revision,
                                **(dict(room=True) if room else {}),
                                **(dict(fixed=fingerprint(fixed)) if fixed is not None else {}))) + "\n")

        def post(said):
            if any(event["name"] == "Detached" for event in said["events"]):
                active.pop(said["duel"], None)
            else:
                active[said["duel"]] = said
            return ask(said)

        try:
            play(Path(root), *recipes, int(seed), int(choices), first == "True", f, room=bool(room),
                 ask=post if ask else None, fixed=fixed)
        finally:
            # A failed isolated simulation releases its own seats. Otherwise
            # the next independent game can wait on the unfinished match.
            for last in active.values():
                with suppress(Exception):
                    ask(dict(last, seq=last["seq"] + 1, events=[dict(name="Detached")], armed=False, facts=None))


if __name__ == "__main__":
    main(*sys.argv[1:])
