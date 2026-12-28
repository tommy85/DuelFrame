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
        if raw[0] != wire.MISSED_EFFECT:
            yield raw


def public_packets(messages):
    """Use the SDK's training and online filter, including query segment lengths."""
    import ladder_sdk

    if ladder_sdk.__version__ not in SDK_CLIENTS:
        raise ValueError("SDK 1.9 required to produce training messages")
    out = []
    for raw in model_packets(messages):
        pair = ladder_sdk.public_message(raw[0], raw[1:])
        if pair is not None:
            msg, body = pair
            out.append((bytes([msg]) + body).hex())
    return out


def export(path):
    """Return (SDK game, labels) after checking the original response stream."""
    from .record import lines

    broken = []
    rows = list(lines(path, broken))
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
    awaiting = None
    for row in rows:
        for packet in public_packets(bytes.fromhex(m) for m in row.get("news", ())):
            msg = int(packet[:2], 16)
            if awaiting is not None or msg == wire.START and packets or (packets and int(packets[-1][:2], 16) == wire.WIN):
                raise ValueError("out-of-order public packets")
            packets.append(packet)
            if msg in wire.QUESTIONS:
                if len(packet) < 4 or packet[2:4] != packets[0][2:4]:
                    raise ValueError("question for a different seat")
                awaiting = len(packets) - 1
        if "response" in row:
            if awaiting is None or not bytes.fromhex(row["response"]):
                raise ValueError("unmatched response")
            labels.append(dict(message=awaiting, response=row["response"]))
            awaiting = None
    if (awaiting is not None or not packets or int(packets[0][:2], 16) != wire.START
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
