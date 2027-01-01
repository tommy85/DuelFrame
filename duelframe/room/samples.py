"""Export a single seat in the SDK's recorded-game format.

    python -m duelframe.room.samples GAME.jsonl.gz --out seat.json.gz

Only SDK packets and this seat's deck go into the replay. Action labels
can be saved separately, never alongside the agent's input messages.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from . import SDK_CLIENTS, wire


def model_packets(messages):
    """Keep diagnostics in the source journal, outside even a legacy 1.9 client."""
    for raw in messages:
        if raw[0] not in (wire.MISSED_EFFECT, wire.RANDOM_SELECTED):
            yield raw


def seat_history(projection=None):
    """Use the installed SDK for new samples, or the exact recorded format for an audit."""
    try:
        import ladder_sdk
    except ImportError:
        return None
    factory = getattr(ladder_sdk, "SeatHistory", None)
    if getattr(ladder_sdk,"__version__",None) not in SDK_CLIENTS or not factory:
        return None
    if projection is None:
        return factory()
    if type(projection) is not int or projection not in (3,4,5):
        return None
    if hasattr(factory,"for_trace"):
        if projection > getattr(factory,"projection",0):
            return None
        return factory.for_trace(projection)
    # An intermediate, unpublished build changed packets before adding
    # the marker. Test a fresh stream before labelling an unmarked SDK.
    if projection == 3 and not hasattr(factory,"projection"):
        probe = factory()
        packets = [(wire.HINT,bytes([2,0,1,0,0,0])),
                   (wire.SELECT_CHAIN,bytes([0,0,0,1,0,0,0,2,0,0,0]))]
        if [x for msg,body in packets for x in probe.feed(msg,body)] == packets and not probe.finish():
            return factory()


def public_packets(messages, *, history=None, legacy=False):
    """Use the SDK's training and online filter, including query segment lengths."""
    import ladder_sdk

    if ladder_sdk.__version__ not in SDK_CLIENTS:
        raise ValueError("SDK 1.9 required to produce training messages")
    if history is not None:
        return [(bytes([msg])+body).hex() for raw in messages for msg,body in history.feed(raw[0],raw[1:])]
    if not legacy and hasattr(ladder_sdk,"SeatHistory"):
        return [(bytes([msg])+body).hex()
                for msg,body in ladder_sdk.public_messages((r[0],r[1:]) for r in messages)]
    out = []
    for raw in model_packets(messages):
        if legacy and raw[0] not in (wire.MOVE, wire.UPDATE_DATA, wire.UPDATE_CARD):
            # The 1.9 client only masked movement and query reasons. Keep
            # the original timing words, hints, menu flags and display slots.
            out.append(raw.hex())
            continue
        pair = ladder_sdk.public_message(raw[0], raw[1:])
        if pair is not None:
            msg, body = pair
            out.append((bytes([msg]) + body).hex())
    return out


def export(path):
    """Return (SDK game, labels) after checking the original response stream."""
    from .record import checked_lines

    broken = []
    rows = list(checked_lines(path, broken))
    if broken or not rows or rows[-1].get("over") not in ("Win", "Lose", "Draw"):
        raise ValueError("a complete game is required")
    if any(k in row for row in rows for k in ("failed", "amended", "refused", "left")):
        raise ValueError("a clean, uninterrupted seat is required")
    events = [e for row in rows for e in row.get("request", {}).get("events", ())]
    if any(e["name"] in {"ManualInput", "Gap", "SubmitError", "Stalled"} for e in events):
        raise ValueError("client actions were not confirmed")
    strict = any(row.get("terminal_version") == 1 or row.get("request", {}).get("terminal_version") == 1
                 for row in rows)
    if strict:
        from ..cards import Cards
        from .record import check

        counts, issues = check(path, Cards.load())
        if issues or not counts.get("sdk_through_end"):
            raise ValueError("a verified final interval is required")
    deck, = [row["deck"] for row in rows if "deck" in row]
    packets, labels = [], []
    history = seat_history()
    awaiting = None
    for row in rows:
        raw = list(model_packets(bytes.fromhex(m) for m in row.get("news", ())))
        # A pending shuffle can be delayed in model history. Check the
        # original order before buffering it, including a separate news row.
        if raw and (awaiting is not None or packets and int(packets[-1][:2],16) == wire.WIN
                    or any(m[0] in wire.QUESTIONS or m[0] == wire.WIN for m in raw[:-1])):
            raise ValueError("out-of-order public packets")
        for packet in public_packets(raw, history=history):
            msg = int(packet[:2], 16)
            if awaiting is not None or msg == wire.START and packets or (packets and int(packets[-1][:2], 16) == wire.WIN):
                raise ValueError("out-of-order public packets")
            packets.append(packet)
            if msg in wire.QUESTIONS:
                if len(packet) < 4 or packet[2:4] != packets[0][2:4]:
                    raise ValueError("question for a different seat")
                awaiting = len(packets) - 1
        if "response" in row:
            answer = bytes.fromhex(row["response"])
            if awaiting is None or not answer:
                raise ValueError("unmatched response")
            if answer.startswith(b"\xff"*4):
                question = bytes.fromhex(packets[awaiting])
                if question[0] == wire.SELECT_CARD and len(question) >= 3 and question[2] == 0:
                    raise ValueError("cancel is not a legal label for this card selection")
            labels.append(dict(message=awaiting, response=row["response"]))
            awaiting = None
    if (history is not None and history.finish() or awaiting is not None or not packets or int(packets[0][:2], 16) != wire.START
            or int(packets[-1][:2], 16) != wire.WIN or len(packets[0]) != 38 or len(packets[-1]) != 6):
        raise ValueError("missing seat opening, answer or result")
    first = int(packets[0][2:4], 16)
    if first not in (0, 1):
        raise ValueError("not a playing seat")
    from .seat import REASONS

    result, = [e for e in events if e["name"] == "Outcome"]
    winner = {"Win": first, "Lose": 1 - first, "Draw": 2}[rows[-1]["over"]]
    if (result["result"] != rows[-1]["over"]
            or bytes.fromhex(packets[-1])[1:] != bytes((winner, REASONS.get(result.get("finish"), 0x10)))):
        raise ValueError("WIN does not match the observed result")
    return dict(goes_first=first == 0, deck=dict(main=deck["main"], extra=deck["extra"], side=[]),
                messages=packets), labels


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels", type=Path)
    args = parser.parse_args(argv)
    if args.labels and (args.labels.exists() or args.labels.resolve() == args.out.resolve()):
        parser.error("select a separate new labels file")
    games, labels = zip(*(export(p) for p in args.record))
    for path, data in ((args.out, games), (args.labels, labels)):
        if path:
            with path.open("xb") as f:
                f.write(gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0))


if __name__ == "__main__":
    main()
