"""Strict offline replay. A failed or incomplete session is never scored as a win."""

from __future__ import annotations

import argparse
import gzip
import json
import lzma
from pathlib import Path

from . import AHEAD, Follower, alike, question_evidence


def evidence(frame, seat=None):
    """Accept the original one-argument form used by offline replay tools."""
    if seat is None:
        seat = frame["frame"].get("board", {}).get("my_player")
    return question_evidence(frame, seat, recorded=True)


def audit_seat(root, deck, seat, first, counts, room, frames, reference, stopped, terminal=None):
    result = dict(seat=seat, complete=False, questions=0, rows=0, known=0, correct=0, unlabelled=0)
    try:
        follower = Follower(root, deck, seat, first, counts, room=room)
        for k, row in enumerate(frames):
            if stopped():
                raise InterruptedError("replay stopped")
            result["at"] = row["seq"]
            q = evidence(row, seat)
            if q["facts"]["log_at"] != result["rows"]:
                raise ValueError("gap or duplication in the public log")
            got = follower.question(q, terminal is None and k == len(frames) - 1)
            for why in ("behind", "stood", "landed", "differs", "mismatch", "error"):
                if why in got:
                    raise ValueError(f"{why}: {str(got[why])[:360]}")
            wanted = got.get("needs", [])
            if wanted and "ahead" not in got:
                raise ValueError("incomplete advance menu")
            if reference:
                expected = row.get("engine_ahead", {a: row["facts"][a] for a in AHEAD if a in row["facts"]})
                if wanted or expected:
                    result["known"] += 1
                    if set(expected) - set(wanted) or any(
                        alike(got.get("ahead", {}).get(a)) != alike(expected.get(a)) for a in AHEAD
                    ):
                        raise ValueError("the advance menu differs from the independent engine")
                    result["correct"] += 1
            elif wanted:
                result["unlabelled"] += 1
                recorded = row.get("prediction", {})
                if "ahead" in recorded and got.get("ahead") != recorded["ahead"]:
                    raise ValueError("the advance menu differs from the recorded prediction")
            q.update({a: row[a] for a in ("row", "calls", "unoffered", "copies") if a in row})
            follower.answer(q)
            result["questions"] += 1
            result["rows"] += len(q["facts"]["log"])
        tail = follower.finish(terminal)
        if terminal is not None:
            result["terminal_rows"] = len(terminal["log"])
            result["rows"] += result["terminal_rows"]
            if not tail["through_end"]:
                raise ValueError("the engine did not reach its outcome")
        result["through_end"] = terminal is not None
        if (not frames and terminal is None) or (tail["questions"], tail["rows"]) != (result["questions"], result["rows"]):
            raise ValueError("incomplete tail")
        if any(tail["stats"].get(k) for k in ("landed", "stood", "requests let differ")):
            raise ValueError("a board was reconstructed or a mismatch was accepted")
        for key in ("decision_points", "branched_points", "alternate_responses"):
            result[key] = tail["stats"].get(key, 0)
        result.pop("at", None)
        result["complete"] = True
    except Exception as e:
        result["failure"] = str(e)
    return result


def endings(rows):
    """Read final events in either a two-seat fixture or a one-seat journal."""
    out = {}
    for r in rows:
        if "terminal" in r:
            terminal = r["terminal"]
            me = terminal["board"]["my_player"]
            if me in out:
                raise ValueError("duplicate final observation")
            out[me] = terminal
        for seat, room in enumerate(r.get("rooms", ())):
            if "terminal" in room:
                if seat in out or room["terminal"]["board"]["my_player"] != seat:
                    raise ValueError("misplaced final observation")
                out[seat] = room["terminal"]
    return out


def audit(root, path, library=None, stopped=lambda: False):
    path = Path(path)
    report = dict(file=path.name, complete=False, views=[])
    try:
        with (lzma if path.suffix == ".xz" else gzip).open(path, "rt", encoding="utf8") as f:
            head, *rows = map(json.loads, f)
        from .. import catalog
        catalog.verify_recording(head)
        report["table_id"] = catalog.current().id
        if head.get("mode") == "solo":
            starts = [row for row in rows if "decks" in row]
            if len(starts) != 1 or starts[0].get("room") is not False:
                raise ValueError("this Solo journal has no shadow, use the SDK room record")
            head = starts[0]
        seats = [i for i, d in enumerate(head["decks"]) if d is not None]
        if not seats or not rows:
            raise ValueError("no seat to replay")
        reference = head.get("reference", bool(head.get("seed")))
        final = endings(rows)
        if (final or head.get("through_end")) and set(final) != set(seats):
            raise ValueError("missing terminal observation")
        receipts = [row["receipt"] for row in rows if "receipt" in row]
        if receipts:
            report["receipts"] = dict(observed=sum(bool(a["observed"]) for a in receipts),
                                      advanced=sum(bool(a["advanced"]) for a in receipts))
            if any(r["matched"] is False for r in receipts):
                raise ValueError("one of the observed answers differs from the SDK choice")
        for seat in seats:
            deck = head["decks"][seat]
            if isinstance(deck, str):
                if not library or Path(deck).name != deck:
                    raise ValueError("the offline deck library is required")
                deck = json.loads((Path(library) / (deck + ".json")).read_text("utf8"))
            frames = [
                r
                for r in rows
                if r.get("seat") == seat
                and r.get("facts")
                and any(r.get(key) is not None for key in ("row", "copies", "unoffered"))
            ]
            if not frames and seat not in final:
                raise ValueError(f"no answered questions for seat {seat}")
            counts = head.get("counts", {}).get(str(seat))
            if not counts:
                board = next(r["frame"]["board"] for r in rows if r.get("seat") == seat and "frame" in r)
                n = board["counts"][1 - seat]
                counts = n[15] + n[13], n[14]
            report["views"].append(
                audit_seat(Path(root), deck, seat, head["first"], counts, bool(head.get("room")), frames, reference, stopped,
                           terminal=final.get(seat))
            )
        end = rows[-1]
        for row in rows:
            if "pending" in row or "failed" in row or "stuck" in row:
                report["at"] = row.get("pending", {}).get("seq", row.get("stuck"))
                raise ValueError(str(row.get("failed", "unfinished client decision"))[:500])
        if end.get("end") is not True or end.get("changed") or end.get("unforeseen"):
            raise ValueError("client did not finish cleanly")
        if any(x.get("name") in ("Gap", "ManualInput", "SubmitError") for r in rows for x in r.get("events", ())):
            raise ValueError("the session contains unconfirmed or manual input")
        if any(
            any(room.get(k) for k in ("wrong", "unknown", "behind", "landed", "stood", "mismatch", "differs", "tail_error"))
            for room in end.get("rooms", ())
        ):
            report["original_failure"] = True
        report["complete"] = all(r["complete"] for r in report["views"])
    except Exception as error:
        report["failure"] = str(error)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--library", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--stop", type=Path)
    args = parser.parse_args(argv)
    report = audit(args.game, args.recording, args.library, lambda: args.stop is not None and args.stop.exists())
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "audit.json").write_text(text, encoding="utf8")
    print(text)
    if not report["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
