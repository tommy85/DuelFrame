"""Play on the local Windows client. The user starts the first duel."""

from __future__ import annotations

import argparse
from contextlib import ExitStack, suppress
import json
from pathlib import Path
import time
import uuid

from .activity import failure_code, stop_cause
from .clicks import Clicks
from .events import Events, ONLINE, QUEUES, RoomEnded
from .history import History, default_path
from .player import Frames, Player
from .series import Series, ranked_lobby
from .session import Follower, Journal, Process, Remote, Service, active_deck, compare_recipe, game_deck, load_recipe, local_deck
from .steps import Steps
from .table import RESULTS, Table
from ..room import access


def say(*items):
    line = " ".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str) for x in items)
    print(time.strftime("%H:%M:%S"), line, flush=True)


def play(player, net, series=None, started=None):
    """Only a complete, in-order END event finishes a duel successfully."""
    packets = notices = 0
    while player.t.over is None:
        net.pump(0.025)
        if series is not None and not packets and not net.items:
            if not getattr(net,"draining",False):
                series.toss()
            if (getattr(net,"draining",False) or getattr(series,"room_finished",False)) and net.confirm_empty_result():
                raise RoomEnded("client event reader missed the room opening")
        player.hand.tend()
        while net.items and player.t.over is None:
            entry = net.items.popleft()
            if entry[0] == "packet":
                player.packet(entry[1])
                packets += 1
                if started is not None and player.begun:
                    started()
                    started = None
                if packets == 1 or packets % 10 == 0:
                    player.say(
                        "room",
                        dict(
                            packets=packets,
                            frames=player.frames.seq,
                            seat=player.t.me,
                            stream=dict(net.counts),
                            longest_ms=round(net.slowest * 1000, 2),
                        ),
                    )
            elif entry[0] == "answer":
                notices += 1
            elif entry[0] == "last":
                raise RoomEnded("the room closed without reporting a result")
            else:
                raise ValueError("unrecognised room event")
    if player.owed:
        raise RuntimeError("a submitted decision has not been recorded")
    return dict(
        packets=packets,
        notices=notices,
        changed=player.changed,
        unforeseen=player.unforeseen,
        frames=player.frames.seq,
        client=dict(player.hand.counts),
        outcome=player.t.over,
    )


def bind_ranked(args, queue):
    if queue not in ("ranked", "rating") or getattr(args, "original_queue", queue) != queue:
        raise RuntimeError("排位队列已改变，自动连打已停止。")
    args.original_queue = queue


def room(args, deck, service, again=False, report=say):
    with ExitStack() as stack:
        service.steps = say = stack.enter_context(Steps(args.record, report))
        mode = ONLINE[args.mode]
        net = Events(args.seconds, args.stop, mode)
        stack.callback(net.close)
        hand = Clicks(net, say, mode=mode, simulate=getattr(args, "simulate_output", False))
        stack.callback(hand.reader.close)
        screen = hand.a.read_ui()
        if screen.in_duel:
            raise RuntimeError("游戏已经在对局中。请在匹配前开始监听。")
        queue = args.mode
        if args.mode == "ranked":
            if not args.konami_authorized:
                raise PermissionError("排位测试须先取得 Konami 授权。")
            queue = ranked_lobby(screen)
            bind_ranked(args, queue)
            # The lobby can change during service setup. Capture a fresh
            # binding before either the event stream or the plugin starts.
            from ..cards import Cards

            current = game_deck(hand.reader, hand.a, queue, queue=queue)
            compare_recipe(deck, current, Cards.load())
            deck = current
            service.prepare(args.server, deck)
            net.check()
            bind_ranked(args, ranked_lobby(hand.a.read_ui()))
            compare_recipe(deck, game_deck(hand.reader, hand.a, queue, queue=queue), Cards.load())
            net.mode = hand.mode = QUEUES[queue]
            say("ranked queue", queue)
        elif args.deck:
            deck = local_deck(deck, hand.reader, hand.a, args.mode, say)
        series = Series(hand, say, args.second)
        if args.mode == "ranked":
            series.standard = True
            def verify_deck(reader=hand.reader, actuator=hand.a):
                current = game_deck(reader, actuator, queue, queue=queue)
                compare_recipe(deck, current, Cards.load())
            series.verify_deck = verify_deck
        if again and not args.continuous:
            raise ValueError("automatic rematch was not selected")
        if args.output == "engine":
            from .direct import Direct

            hand = stack.enter_context(Direct(hand, args.link, queue))
        shadow = stack.enter_context(Process(args.game))
        journal = Journal(args.record)
        stack.callback(journal.close)
        follower = Follower(shadow, deck, journal, say, duel=args.duel)
        remote = Remote(service, hand, journal)
        player = Player(Table(args.duel, deck, remote.public), follower, Frames(remote), hand, say)
        net.opening_log = say
        net.start(hand.reader._pid)
        say("waiting for rematch" if again else "waiting for a new private Room duel" if args.mode == "room" else "等待手动进入排位首局",
            args.output, str(args.record))
        recorded = False
        try:
            if again:
                series.start_next()
            def opened():
                args.history.report(args.duel, series.coin)

            result = play(player, net, series, opened)
            if args.mode == "ranked":
                result["queue"] = queue
            result["toss"] = series.coin
            args.history.report(args.duel, series.coin, RESULTS.get(player.t.over[0]))
            recorded = True
            result.update(shadow=follower.finish(player.t.terminal()), decisions=remote.questions, sdk=remote.sdk_answers,
                          sdk_slowest=round(remote.slowest, 3),
                          transport=dict(player.t.transport),
                          stream=dict(net.counts), longest_poll_ms=round(net.slowest * 1000, 2))
            if player.changed or player.unforeseen:
                raise RuntimeError(f"client and SDK diverged: {result}")
            journal(end=True, **result)
            outcome, reason = result["outcome"]
            say("complete", dict(result, outcome=dict(result=RESULTS.get(outcome), finish=reason)))
        except BaseException as error:
            if player.begun and not recorded:
                # A lost follow or an explicit stop is never a loss.
                # Only an actual terminal event supplies the outcome.
                args.history.report(args.duel, series.coin, RESULTS.get(player.t.over[0]) if player.t.over else None)
            stopped = args.stop.exists()
            cause = stop_cause(args.stop) if stopped else failure_code(error)
            say("interrupted", dict(seq=player.frames.seq, question=follower.open and follower.open["seq"],
                                    pending=remote.pending, cause=cause, stopped=stopped, transport=dict(player.t.transport),
                                    reader=net.opening_stage, stream=dict(net.counts)))
            journal(end=False, failed=repr(error), frames=player.frames.seq, client=dict(hand.counts),
                    stream=dict(net.counts), transport=dict(player.t.transport), pending_seq=follower.open and follower.open["seq"])
            if player.begun and player.t.over is None:
                with suppress(Exception):
                    seat = player.t.seat
                    # The service can distinguish an explicit stop from an error
                    # without receiving the user's paths or exception text.
                    seat.events.append(dict(name="Detached", cause=cause, pending=remote.pending))
                    player.frames.ask = service
                    player.frames.post(seat.request(False))
            raise
        if args.continuous:
            journal.close()
            net.close()
            series.leave_result(result)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="duelframe.live", description=__doc__)
    parser.add_argument("--mode", choices=("solo", *ONLINE), default="room")
    parser.add_argument("--continuous", action="store_true", help="after the manual first duel, continue in this mode")
    parser.add_argument("--konami-authorized", action="store_true", help="confirm Konami authorization for this ranked test")
    parser.add_argument("--output", choices=("mouse", "engine"), default="mouse")
    parser.add_argument("--simulate-output", action="store_true",
                        help="vary response timing, idle cursor motion and card click positions")
    parser.add_argument("--server", default="http://127.0.0.1:19441")
    parser.add_argument("--room-key-file", type=Path)
    parser.add_argument("--deck", type=Path, help="CLI fixture override, otherwise use the game's active deck")
    parser.add_argument("--turn", choices=("first", "second"), help="when we win the toss, default first")
    parser.add_argument("--game", type=Path, help="local rule engine directory for Room")
    parser.add_argument("--link", type=Path, help="directory shared with the local desktop plugin")
    parser.add_argument("--out", type=Path, default=Path("duels"))
    parser.add_argument("--history", type=Path, default=default_path(), dest="history_path",
                        help="local per-user duel results database")
    parser.add_argument("--stop", type=Path, help="file whose presence stops this session")
    parser.add_argument("--seconds", type=float, help="optional test duration")
    args = parser.parse_args(argv)
    key = access.read_key(args.room_key_file)
    if args.mode == "ranked" and not args.konami_authorized:
        parser.error("排位测试须先取得 Konami 授权，并明确确认 --konami-authorized。")
    if args.mode == "solo" and args.continuous:
        parser.error("Solo does not support automatic rematches")
    if args.mode in ONLINE and not args.game:
        parser.error("two-player duels require --game")
    args.out.mkdir(parents=True, exist_ok=True)
    args.stop = args.stop or args.out / "stop"
    if args.stop.exists():
        parser.error(f"stop file already present: {args.stop}")
    fixed, turn = load_recipe(args.deck) if args.deck else (None, "first")
    args.second = (args.turn or turn) == "second"
    if args.mode in ONLINE:
        say("turn preference", "second" if args.second else "first")

    again, game = False, 0
    while not args.stop.exists():
        game += 1
        say("opening", dict(game=game, mode=args.mode, output=args.output, continuous=args.continuous))
        names = []
        if fixed is not None:
            deck = fixed
        elif args.mode == "ranked":
            deck = active_deck(args.mode, bind_queue=lambda kind: bind_ranked(args, kind), on_name=names.append)
        else:
            deck = active_deck(args.mode, on_name=names.append)
        service = Service(args.server, deck=deck, key=key)
        args.history = History(args.history_path, args.mode, service.deck_key, names[0] if names else None)
        args.history.report()
        if args.mode != "ranked":
            service.prepare(args.server, deck)
        if args.stop.exists():
            break
        args.duel = uuid.uuid4().hex
        say("prepared", dict(game=game, id=args.duel[:8]))
        args.record = args.out / (time.strftime("%Y%m%d-%H%M%S-") + args.duel + ".jsonl.gz")
        try:
            if args.mode == "solo":
                from .solo import solo

                return solo(args, deck, service, say)
            room(args, deck, service, again)
        except (RoomEnded, InterruptedError):
            if not args.stop.exists():
                raise
            break
        if not args.continuous:
            return
        again = True
    say("已停止。请手动接管游戏。")


if __name__ == "__main__":
    main()
