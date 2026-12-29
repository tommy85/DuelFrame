"""Consume frames from the Solo bridge and keep the action transport local."""

from __future__ import annotations

from contextlib import ExitStack, suppress
from secrets import randbelow
from types import SimpleNamespace
import time

from .activity import failure_code, stop_cause
from .clicks import Clicks, PendingClick
from .direct import draw_progress
from .simulation import mouse_operation, simulation
from .events import SOLO, RoomEnded
from .focus import Suspended, active, now
from .link import Link
from .session import Follower, Journal, Remote
from .steps import Steps
from ..shadow import engine
from ..shadow import display
from ..shadow.client import OutOfSync, Process


class Controls:
    def __init__(self, stop, seconds):
        self.stop, self.end = stop, time.monotonic() + seconds if seconds is not None else None

    def check(self):
        if self.stop.exists() or self.end is not None and time.monotonic() >= self.end:
            raise RoomEnded("Solo session stopped")


def pointer(hand, data):
    """A multi-pick or a synthetic zone can span several SDK decisions.
    The plugin emits a single physical action after the full plan exists."""
    row, view, kind = data["row"], data["view"], data["kind"]
    if row["api"] == "draw":
        return  # the draw animation itself gates the click
    ask = (view, hand.room.me, kind, 0) if view == "RunList" else (view, kind, 0, 0)
    hand.rows = [row]
    deadline = now(hand) + hand.patience
    declaring = None
    binding, attempts = None, 0
    while now(hand) < deadline:
        if not active(hand):
            time.sleep(0.05)
            continue
        hand.tend()
        prompt = hand.prompt()
        if prompt and binding and not binding.same(prompt, attempts):
            raise OutOfSync("the pending Solo control changed while suspended")
        if prompt and not hand.agree(prompt) and (move := hand.move(prompt, ask, [row])) is not None:
            if "declare_cid" in move:
                source = prompt.raw_data.get("declaration_source")
                if not source or declaring is not None and source != declaring:
                    raise OutOfSync("Solo card declaration window changed")
                declaring = source
            hand.ours()
            if simulation(hand) and not binding:
                binding = PendingClick(prompt, move, attempts)
            attempts += 1
            try:
                result = hand.execute(prompt, move)
            except Suspended:
                continue
            if not result.ok:
                raise OutOfSync(result.message)
            hand.counts["clicked"] += 1
            return
        time.sleep(0.025)
    raise TimeoutError(f"no matching Solo prompt for {view}/{kind}")


def public_choices(frame):
    """Drop managed defaults on both Solo paths, keeping meaningful empty slots."""
    rows = []
    for item in frame["choices"]:
        row = dict(item)
        if row["api"] not in ("list", "pick", "blind") or frame.get("subtype", 0) >= 140:
            if not row.get("own_deck_candidate"):
                row.pop("own_deck_candidate", None)
            if row.get("candidate_slot") is None and "phase_item" not in row:
                row.pop("candidate_slot", None)
        rows.append(row)
    return rows


class SoloShadow:
    """Keep one private engine on the Solo HUD's public event stream.
    The application can see unarmed animation frames between a decision
    and its receipt. Only a confirmed decision advances this follower."""

    def __init__(self, process, deck, journal, say):
        self.seat = Follower(process, deck, journal, say, room=False)

    def observe(self, said, local=None):
        frame = said["frame"]
        board = frame["board"]
        me = board["my_player"]
        if self.seat.me is None:
            mine, other = board["counts"][me], board["counts"][1 - me]
            deck = self.seat.deck
            if (
                other[engine.HAND] + other[engine.DECK]
                and mine[engine.HAND] + mine[engine.DECK] == len(deck["m"]["ids"])
                and mine[engine.EXTRA] == len(deck["e"]["ids"])
                and board["turn"] == 0
            ):
                self.seat.start(
                    me, board["turn_player"] == 0, (other[engine.HAND] + other[engine.DECK], other[engine.EXTRA])
                )
                self.seat.initialise(board)
        facts = said.get("facts")
        if facts is None:
            if said["armed"]:
                raise OutOfSync("missing facts for a Solo decision")
            return said
        if self.seat.me != me or facts.get("lost") or said.get("facts_version") != engine.FACTS:
            raise OutOfSync("expected a complete Solo opening and current desktop plugin")
        if self.seat.open is not None:
            raise OutOfSync("the previous Solo decision has no receipt")
        visible = dict(said, frame=dict(frame, gate=None, choices=public_choices(frame)))
        self.seat.question(visible)
        displays = display.events(self.seat.got)
        wanted = self.seat.got.get("needs", ())
        ahead = self.seat.reply(visible, wanted) if wanted else {}
        if not said["armed"]:
            if local is not None and local["api"] in ("multi", "list"):
                self.seat.answer(visible, copies=[local["api"], local["args"]])
            elif frame["window"] == "RunList" and frame["subtype"] == engine.AUTO:
                self.seat.answer(visible, copies=["list", [0]])
            else:
                raise OutOfSync(f"unrecognised automatic Solo action {facts.get('ask')}")
        if displays:
            visible = dict(visible, events=[*visible["events"], *displays])
        return dict(visible, facts={**facts, **ahead})

    def confirm(self, seq, row):
        if self.seat.open is None or self.seat.open["seq"] != seq:
            raise OutOfSync("the Solo receipt belongs to a different question")
        self.seat.answer(self.seat.open, row=row)

    def finish(self, terminal, board, outcome):
        """Check the final engine events without forwarding the plugin's
        local record to the SDK. The event log uses absolute player order."""
        if not terminal or terminal.get("lost") or not terminal.get("log"):
            raise OutOfSync("missing Solo terminal events")
        event, result, finish, *_ = terminal["log"][-1]
        me = board["my_player"]
        local = 3 - result if me and result in (1, 2) else result
        if (self.seat.me != me or event != "DuelEnd" or local not in engine.RESULTS
                or outcome["result"] != engine.RESULTS[local] or outcome["finish"] != finish):
            raise OutOfSync("the Solo result differs from the final event")
        end = dict(board=board, result=result, finish=finish, log=terminal["log"],
                   log_at=terminal["log_at"], throws=terminal["throws"])
        for key in ("damage_steps", "battle_steps", "pile_refs", "back_refs", "inspections", "coin_marks", "level_changes", "race_changes", "grave_marks"):
            if terminal.get(key):
                end[key] = terminal[key]
        return self.seat.finish(end)


def terminal_result(events, terminal, me):
    """A local game outcome is independent of subsequent SDK and audit work."""
    reports = [e for e in events if e["name"] == "Outcome"]
    if len(reports) != 1 or not any(e["name"] == "Detached" for e in events):
        return None
    report = reports[0]
    if report.get("result") not in engine.RESULTS.values():
        return None
    if not terminal or terminal.get("lost") or not terminal.get("log"):
        return None
    row = terminal["log"][-1]
    if not isinstance(row, (list, tuple)) or len(row) < 3:
        return None
    event, result, finish = row[:3]
    local = 3 - result if me and result in (1, 2) else result
    if event != "DuelEnd" or engine.RESULTS.get(local) != report["result"] or report.get("finish") != finish:
        return None
    return report["result"]


def exchange(link, hand, service, journal, output, say, shadow=None, on_result=None):
    remote = Remote(service, hand, journal)
    seq = mouse = draw = 1
    duel, last = None, None
    pending = None
    local_blind = None
    try:
        while True:
            hand.net.check()
            link.check()
            if hand.room is None:
                if (ready := link.read("ready")) is None:
                    time.sleep(0.05)
                    continue
                if ready.get("mode") != "solo" or ready.get("me") not in (0, 1):
                    raise OutOfSync("not a Solo seat")
                hand.room = SimpleNamespace(me=ready["me"])
                say("attached", "solo", output)
            if hand.engine is True:
                draw = draw_progress(link, hand, draw)
            hand.tend()
            if output == "mouse" and (action := link.read(f"mouse-{mouse}")) is not None:
                with mouse_operation(hand):
                    pointer(hand, action)
                journal(mouse=mouse, action=action)
                say("solo click", mouse)
                mouse += 1
            said = link.read(f"frame-{seq}")
            if said is None:
                time.sleep(0.01)
                continue
            timing = simulation(hand)
            if timing and said.get("armed") and timing.deadline is None:
                timing.begin()
            if not duel:
                duel = said["duel"]
            if said["duel"] != duel or said["seq"] != seq or said["frame"]["board"]["my_player"] != hand.room.me:
                raise OutOfSync("out-of-order Solo frame")
            events = said["events"]
            forwarded = []
            if any(e["name"] in ("Gap", "SubmitError", "Stalled", "ManualInput") for e in events):
                raise OutOfSync(f"Solo input failed at {seq}")
            for event in events:
                if event["name"] in ("Submitted", "Picked"):
                    if (type(event.get("request")) is not int or type(event.get("choice")) is not int
                            or pending != (event["request"],event["choice"])):
                        raise OutOfSync("the Solo client applied a different decision")
                    if local_blind is not None and (event["name"] != "Submitted" or pending != local_blind):
                        raise OutOfSync("unexpected blind selection receipt")
                    if shadow is not None:
                        shadow.confirm(*pending)
                    say("receipt", dict(seq=pending[0], status="picked" if event["name"] == "Picked" else "submitted"))
                    pending = None
                    if local_blind is not None:
                        local_blind = None
                        continue
                forwarded.append(event)
            if pending and said["armed"]:
                raise OutOfSync("a Solo decision has no receipt")
            local = said.pop("local", None)
            terminal = said.pop("terminal", None)
            if terminal is not None and not any(e["name"] == "Detached" for e in events):
                raise OutOfSync("unexpected terminal observation during play")
            if on_result and not pending and not said["armed"]:
                outcome = terminal_result(events, terminal, hand.room.me)
                if outcome:
                    on_result(outcome)
            if shadow is not None:
                # Filter local receipts before adding the independently
                # verified display. Keep private ordinals out of the SDK.
                said = shadow.observe(dict(said,events=forwarded), local)
            else:
                frame = said["frame"]
                said = dict(said, frame=dict(frame, choices=public_choices(frame)))
            final_report = None
            if terminal is not None and not terminal.get("lost") and terminal.get("log"):
                if shadow is not None and display.at_end(terminal):
                    outcome = next((e for e in events if e["name"] == "Outcome"),None)
                    if pending or said["armed"] or not outcome:
                        raise OutOfSync("cannot verify an incomplete terminal display")
                    final_report = shadow.finish(terminal,said["frame"]["board"],outcome)
                    said = dict(said,events=[*said["events"],*display.events(final_report)])
                said = dict(said, closing=engine.closing_interval(
                    terminal["log_at"],terminal["log"],terminal.get("pile_refs",()),back_refs=terminal.get("back_refs",())))
            for row in (said.get("facts") or said.get("closing") or {}).get("log", ()):
                remote.public(row, hand.room.me)
            last = said
            if shadow is None:
                journal(request=said)
            visible = said if shadow is not None else dict(said,events=forwarded)
            count = engine.blind_count(said["frame"]) if said["armed"] else 0
            if count:
                # Keep the public observations in order, but the SDK
                # receives no question and no synthetic submission.
                snapshot = engine.blind_observation(visible)
                if remote(engine.service_frame(snapshot)) is not None:
                    raise OutOfSync("unexpected decision for a blind observation")
                index = randbelow(count)
                local_blind = seq,index
                say("local blind selection",dict(count=count,index=index))
            else:
                index = remote(engine.service_frame(visible))
            if index is not None:
                if timing:
                    api = said["frame"]["choices"][index]["api"]
                    if api == "draw":
                        timing.deadline = None
                    elif api != "pick":
                        timing.wait(hand, online=False)
                        hand.net.check()
                        link.check()
                pending = seq, index
            link.send(f"reply-{seq}", dict(duel=duel, seq=seq, index=index))
            seq += 1
            if any(e["name"] == "Detached" for e in events):
                result = next((e for e in events if e["name"] == "Outcome"), None)
                if not result or pending:
                    raise OutOfSync("the Solo client left before the duel was complete")
                result = dict(outcome=result, frames=seq - 1, decisions=remote.questions, sdk=remote.sdk_answers,
                              client=dict(hand.counts))
                if shadow is not None:
                    result["shadow"] = (final_report if final_report is not None else
                                        shadow.finish(terminal,said["frame"]["board"],result["outcome"]))
                return result
    except BaseException as error:
        if last and not any(e["name"] == "Detached" for e in last["events"]):
            with suppress(Exception):
                stopped = hand.net.stop.exists()
                event = dict(name="Detached", cause=stop_cause(hand.net.stop) if stopped else failure_code(error),
                             pending=remote.pending)
                service(dict(last, seq=last["seq"] + 1, armed=False, facts=None, events=[event]))
        raise


def solo(args, deck, service, say):
    with ExitStack() as stack:
        service.steps = say = stack.enter_context(Steps(args.record, say))
        controls = Controls(args.stop, args.seconds)
        hand = Clicks(controls, say, mode=SOLO, simulate=getattr(args, "simulate_output", False))
        hand.engine = args.output == "engine"
        stack.callback(hand.reader.close)
        link = stack.enter_context(Link(hand.reader._pid, "solo", args.output, args.link))
        link.connect(controls.check)
        journal = Journal(args.record)
        stack.callback(journal.close)
        journal(mode="solo", own=deck, output=args.output)
        shadow = SoloShadow(stack.enter_context(Process(args.game)), deck, journal, say) if args.game else None
        if shadow is None:
            say("Solo without a local rule engine. Advance menus and shadow audit are unavailable.")
        say("waiting for a new Solo duel", args.output, str(args.record))
        try:
            result = exchange(link, hand, service, journal, args.output, say, shadow,
                              on_result=lambda outcome: args.history.report(args.duel, result=outcome))
        except BaseException as error:
            journal(end=False, failed=repr(error))
            raise
        journal(end=True, **result)
        say("complete", result)
