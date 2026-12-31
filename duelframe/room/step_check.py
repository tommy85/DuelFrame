"""Cross-check a detailed Windows trace with its seat journal and SDK log."""
from __future__ import annotations

from collections import Counter
import gzip
import json
from pathlib import Path

from ..live.activity import decision
from ..live.player import fits, sends
from ..shadow.engine import RESULTS
from . import wire
from .record import lines, parts
from .samples import public_packets, seat_history


def require(ok, message):
    if not ok:
        raise ValueError(message)


def batches(steps, *, original=False, history=None):
    """The SDK wire format seen by the model, including the final message batch."""
    result = []
    for step in steps:
        if "news" in step:
            packets = public_packets((bytes.fromhex(x) for x in step["news"]), history=history,
                                     legacy=history is None)
            if original:
                # Diagnostics from the first 1.9 build contained the
                # original notice. Reconstruct it only for comparison.
                for i, text in enumerate(step["news"]):
                    raw = bytes.fromhex(text)
                    if raw[0] == wire.MISSED_EFFECT:
                        require(len(raw) == 9, "invalid archived missed effect")
                        packets.insert(i, raw.hex())
            result.append(dict(messages=packets, response=None))
        if "response" in step:
            require(result and result[-1]["response"] is None, "unpaired SDK response")
            result[-1]["response"] = step["response"]
    return result


def check_options(request, reported):
    rows = request["frame"]["choices"] if request["armed"] else []
    require(len(rows) == len(reported), "wrong number of options")
    for i, item in enumerate(reported):
        # The language and the user's display dictionary are local.
        item = dict(item)
        item.pop("name", None)
        wanted = decision(request, i, 0)
        wanted.pop("name", None)
        require(item == wanted, f"wrong option {i} at frame {request['seq']}")


def check_receipt(entry, receipt, pending):
    data, frames = entry["data"], entry["frames"]
    require(receipt is not None and receipt["frame"] == entry["seq"] == data["seq"], "unpaired client receipt")
    require(len(frames) == len(set(frames)) and set(frames) <= pending.keys(), "receipt for an unsubmitted frame")
    grouped = "frames" in receipt or "frames" in data
    if grouped:
        require(frames == data.get("frames") == receipt.get("frames"), "wrong submission group")
        require(entry["seq"] == (frames[-1] if frames else 0), "wrong submission frame")
    else:
        # Before per-command grouping the recorder flushed *all* pending
        # decisions in order, including a following receipt with no frames.
        require(frames == sorted(pending), "wrong legacy submission group")
    actual = data["actual"]
    require(receipt["command"] == (actual[0] if actual else None), "wrong receipt command")
    if "actual" in receipt or "expected" in receipt:
        require("actual" in receipt and "expected" in receipt
                and actual == receipt["actual"] and data["expected"] == receipt["expected"], "different receipt payload")
    if data["status"] == "advanced":
        require(not actual and receipt["advanced"] and not receipt["observed"], "unexpected local receipt")
    elif data["status"] == "automatic":
        require(data["expected"] is None and receipt["matched"] is None and receipt["observed"], "unexpected choice")
    else:
        expected = data["expected"]
        if expected == [None, None] and not grouped and "actual" not in receipt:
            # Early logs did not encode the expected command for passing
            # a list. Recover it only from one unambiguous posted choice.
            require(frames == [entry["seq"]], "unclear legacy selection")
            request, index = pending[entry["seq"]]
            frame, ask = request["frame"], request["facts"]["ask"]
            row = frame["choices"][index]
            require(ask == receipt["ask"] and ask[0] == frame["window"] == "RunList"
                    and ask[2] == frame["subtype"] and row["api"] in ("pass", "multi") and row["args"] == [],
                    "invalid legacy selection")
            expected = sends("RunList", ask[2], row)
        ask = None
        if len(frames)==1 and actual and expected != actual and receipt.get("ask",[])[:1] == ["RunList"]:
            request,index = pending[frames[0]]
            frame = request["frame"]
            shown = request["facts"]["ask"]
            if (shown == receipt.get("ask") and shown[0] == frame["window"] == "RunList"
                    and shown[2] == frame["subtype"] and frame["choices"][index]["api"] == "list"):
                command,value = sends("RunList",shown[2],frame["choices"][index])
                if expected == [command,value]:
                    ask = shown
        require(data["status"] == "matched" and receipt["matched"] is True and receipt["observed"]
                and actual and fits(expected, actual, ask), "unconfirmed client input")
    for seq in frames:
        del pending[seq]
    return "actual" in receipt and receipt["observed"]


def compare(entries, requests, receipts, end, cards):
    """Consume the three logs in order. No model or game process is involved."""
    counts, pending = Counter(payloads_checked=0), {}
    current, complete = None, False
    projection, history = None, None
    for entry in entries:
        kind, seq = entry["event"], entry["seq"]
        if complete:
            # In a continuous session the client dismisses the verified
            # result before closing this trace and opening the next one.
            action = entry.get("action")
            result = (action in ("button pressed", "button still pending", "window paused", "window resumed")
                      or action == "对局操作" and entry.get("data") in ("确认本局结果", "确认结算页面"))
            require(kind == "control" and seq == end["frames"] and entry.get("frames") == []
                    and result, "activity after completion")
            counts["result_controls"] += 1
            continue
        if kind == "input":
            pair = next(requests, None)
            require(current is None and pair and seq == counts["inputs"] + 1, "out-of-order input")
            request, current = pair
            actual = dict(entry["request"])
            if "own_deck" in actual:
                own = actual.pop("own_deck")
                require(seq == 1 and set(own) == {"main", "extra"}
                        and cards.deck_key(own["main"], own["extra"]) == request["deck_key"], "wrong local deck")
            require(seq == request["seq"] and actual == request, f"input mismatch at frame {seq}")
            check_options(request, entry["options"])
            counts["inputs"] += 1
        elif kind == "output":
            require(current is not None and seq == counts["inputs"], "unpaired output")
            row = next((s["row"] for s in current if "row" in s), None)
            require(type(row) is type(entry["index"]) and row == entry["index"], f"choice mismatch at frame {seq}")
            if request["armed"]:
                pending[seq] = request, row
            sdk = entry.get("sdk") or {}
            version = sdk.get("projection", 1)
            require(type(version) is int and (version in (2,3,4) or "projection" not in sdk),
                    "unsupported SDK exchange projection")
            if projection is None and any("news" in step for step in current):
                projection = version
                if version in (3,4):
                    history = seat_history(version)
                    require(history is not None, f"SDK 1.9.1 history projection {version} required for this trace")
            require(not any("news" in step for step in current) or version == projection
                    or version in (1,2) and projection in (1,2),
                    "SDK exchange projection changed during game")
            expected = batches(current, original=version == 1, history=history)
            answers = sum(b["response"] is not None for b in expected)
            require(sdk.get("batches") == expected and sdk.get("answers") == answers,
                    f"SDK exchange mismatch at frame {seq}")
            counts.update(outputs=1, messages=sum(len(b["messages"]) for b in expected), answers=answers)
            current = None
        elif kind == "receipt":
            counts["payloads_checked"] += int(check_receipt(entry, next(receipts, None), pending))
            counts[entry["data"]["status"]] += 1
        elif kind == "complete":
            require(not pending and not entry["pending"] and current is None, "unfinished submission")
            require(seq == end["frames"] == counts["inputs"] == counts["outputs"]
                    and end["sdk"] == counts["answers"], "incomplete step log")
            require(next(requests, None) is None and next(receipts, None) is None, "missing request or receipt")
            result, finish = end["outcome"]
            expected = dict(end, outcome=dict(result=RESULTS[result], finish=finish))
            expected.pop("end")
            require(expected == entry["data"], "different final client report")
            complete = True
        else:
            require(kind == "control", "interrupted or unknown step")
    require(complete, "missing end of step log")
    require(history is None or not history.finish(), "undelivered SDK messages")
    return dict(counts)


def verify_steps(path, client, server, end, cards):
    """Verify trace contents after the main journal and server checks."""
    with Path(path).open(encoding="utf-8") as trace, gzip.open(client, "rt", encoding="utf-8") as journal:
        receipts = (row["receipt"] for row in map(json.loads, journal) if "receipt" in row)
        requests = ((q, steps) for q, steps in parts(lines(server)) if q is not None)
        return compare(map(json.loads, trace), requests, receipts, end, cards)
