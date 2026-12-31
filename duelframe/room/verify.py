"""Cross-check one player's Windows journal and SDK record after a private duel."""

import argparse
from collections import Counter, deque
import gzip
import json
from pathlib import Path

from ..cards import Cards
from ..live.session import load_deck
from ..shadow.engine import RESULTS, closing_interval
from .record import check, lines, parts


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Observations:
    """Match the SDK's questions to the client's observations in order.

    Prompts handled by the client alone contribute their log rows to the
    next request. The two streams therefore use different sequence numbers.
    """

    def __init__(self):
        self.questions = deque()
        self.log = []
        self.pile_refs = {}
        self.back_refs = {}
        self.terminal = None
        self.require_tail_refs = False
        self.tail_refs_verified = None
        self.previous = None
        self.matched = self.early = self.predicted = 0

    def observe(self, x):
        start = len(self.log)
        self.log.extend(x["facts"]["log"])
        for key, dest in (("pile_refs",self.pile_refs),("back_refs",self.back_refs)):
            previous = start-1
            for at, serial in x["facts"].get(key, ()):
                require(type(at) is int and type(serial) is int and previous < at < len(self.log)
                        and serial > 0 and (key != "back_refs" or serial <= at), "invalid journal pile reference")
                dest[at], previous = serial, at
        self.questions.append((len(self.log), x))

    def finish(self, request, strict, sdk_complete):
        if strict or self.require_tail_refs:
            require("closing" in request and self.terminal is not None and sdk_complete,
                    "terminal observations were not verified on both sides")
        if self.terminal is not None:
            require(request["frame"]["board"] == self.terminal["board"], "wrong terminal board")
            if "closing" in request:
                self.compare_tail(request["closing"])

    def compare_tail(self, tail):
        """Old clients only sent the final events. New logs also
        pledge the references from any buffered automatic prompts."""
        start = tail.get("log_at")
        require(type(start) is int and 0 <= start <= len(self.log), "wrong terminal offset")
        refs = [[i,serial] for i,serial in self.pile_refs.items() if i >= start]
        backs = [[i,serial] for i,serial in self.back_refs.items() if i >= start]
        expected = closing_interval(self.terminal["log_at"], self.terminal["log"],
                                    self.terminal.get("pile_refs",()),prefix_at=start,
                                    prefix=self.log[start:],prefix_refs=refs,prefix_backs=backs,
                                    back_refs=self.terminal.get("back_refs",()))
        require(tail.get("log") and tail["log"] == expected["log"], "wrong terminal interval")
        if "pile_refs" in tail or "back_refs" in tail:
            require(all(isinstance(tail.get(key,[]),list) for key in ("pile_refs","back_refs")), "invalid terminal references")
            closing_interval(start,tail["log"],tail.get("pile_refs",()),back_refs=tail.get("back_refs",()))
        require(tail.get("back_refs",[]) == expected.get("back_refs",[]), "wrong terminal back references")
        if self.require_tail_refs or "pile_refs" in tail:
            require(tail.get("pile_refs",[]) == expected.get("pile_refs",[]),
                    "wrong terminal public pile references")
            self.tail_refs_verified = True

    def preselected(self, q, row, previous, end):
        """The HUD selects a zone before sending a hand command. An
        intervening cost can change the board before the engine confirms
        placement. Compare the board at issue and the actual zone separately."""
        expected = q["facts"]
        if not previous or expected["ask"][:2] != ["WaitInput", 7] or expected["log"]:
            return False
        old, k = previous
        if (old["seq"] + 1 != q["seq"] or q["events"] != [dict(name="Submitted", request=old["seq"], choice=k)]
                or q["frame"]["board"] != old["frame"]["board"]):
            return False
        source = old["frame"]["choices"][k]
        placing = expected.get("placing")
        if (source["api"] != "command" or not placing or placing["at"] != source["args"][:3]
                or source["card_id"] != placing["card"]):
            return False
        for key in (old["facts"].keys() | expected.keys()) - {
                "log", "log_at", "ask", "texts", "placing", "opens", "forced", "pendulum", "throws",
                "damage_steps", "battle_steps", "pile_refs", "back_refs", "inspections", "level_changes", "race_changes", "coin_marks", "grave_marks", "deck_resets"}:
            require(old["facts"].get(key) == expected.get(key), f"wrong facts before placement at {q['seq']}")
        for pos, x in self.questions:
            if pos < end or x["facts"]["ask"] != expected["ask"]:
                continue
            if x["frame"] == q["frame"] and pos == end:
                return False
            confirm = x["facts"].get("placing")
            require(confirm and confirm["card"] == placing["card"] and confirm["at"][:2] == placing["at"][:2],
                    f"different card placed at {q['seq']}")
            require({k: v for k, v in x["frame"].items() if k != "board"} ==
                    {k: v for k, v in q["frame"].items() if k != "board"} and x.get("row") == row,
                    f"placement menu or answer changed at {q['seq']}")
            # Leave any material or payment prompts in the queue. The
            # server sees them after the preselection, the engine before.
            self.questions.remove((pos, x))
            self.early += 1
            self.matched += 1
            return True
        return False

    def compare(self, q, row):
        seq, expected = q["seq"], q["facts"]
        begin = expected["log_at"]
        end = begin + len(expected["log"])
        require(0 <= begin <= end <= len(self.log) and self.log[begin:end] == expected["log"], f"wrong public log at {seq}")
        interval = {}
        for key, data in (("pile_refs",self.pile_refs),("back_refs",self.back_refs)):
            refs = [[i, data[i]] for i in range(begin, end) if i in data]
            expected_refs = expected.get(key, [])
            require(refs == expected_refs and all(type(x) is int for pair in expected_refs for x in pair),
                    f"wrong public pile references at {seq}")
            if refs:
                interval[key] = refs
        previous, self.previous = self.previous, (q, row)
        if self.preselected(q, row, previous, end):
            return
        while self.questions:
            pos, x = self.questions.popleft()
            facts = x["facts"]
            if x["frame"] != q["frame"] or facts["ask"] != expected["ask"]:
                continue
            observed = {**facts, **x["prediction"].get("ahead", {})}
            observed.pop("level_changes", None)
            observed.pop("race_changes", None)
            observed.pop("coin_marks", None)
            observed.pop("grave_marks", None)
            observed.pop("deck_resets", None)
            if pos != end:
                # A zone chosen on the HUD before sending the command
                # can be confirmed immediately after the activation.
                if (expected["ask"][:2] != ["WaitInput", 7] or pos <= end
                        or any(r[0] != "CardHappen" for r in self.log[end:pos])):
                    continue
                happened = observed["happened"]
                require(happened[:len(expected["happened"])] == expected["happened"]
                        and len(happened) - len(expected["happened"]) == pos - end,
                        f"wrong activation history before placement at {seq}")
                observed.update(happened=expected["happened"], said=expected["said"])
                self.early += 1
            observed.update(log=expected["log"], log_at=begin)
            observed.pop("pile_refs", None)
            observed.pop("back_refs", None)
            observed.update(interval)
            require(observed == expected, f"wrong facts or prediction at {seq}")
            require(all(x.get(k) == q.get(k) for k in ("armed", "gy_command", "ed_command", "attack_targets")),
                    f"wrong commands at {seq}")
            self.predicted += bool(x["prediction"].get("needs"))
            self.matched += 1
            return
        raise ValueError(f"no matching shadow question at {seq}")


def journal(path, cards, observations=None):
    """Validate a one-sided journal, including actions with no visible local receipt."""
    from .. import catalog
    counts, posted = Counter(), {}
    end = terminal = None
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        head = json.loads(next(stream))
        catalog.verify_recording(head)
        decks = head["decks"]
        if observations is not None and "terminal_pile_refs" in head:
            require(type(head["terminal_pile_refs"]) is int and head["terminal_pile_refs"] == 1,
                    "unknown terminal reference version")
            observations.require_tail_refs = True
        require(len(decks) == 2 and decks.count(None) == 1 and head["room"], "expected only our own deck")
        me = 1 - decks.index(None)
        key = cards.md_key(decks[me])
        duel = head.get("duel")
        previous = -1
        for line in stream:
            x = json.loads(line)
            require(end is None, "trailing entries after END")
            require(terminal is None or "end" in x, "entries after terminal observation")
            if "seat" in x:
                if duel is None:
                    duel = x["duel"]
                require(x["seat"] == me and x["duel"] == duel, "mixed duels or seats")
                require(x["seq"] > previous and x["prediction"]["seq"] == x["seq"], "incorrect shadow sequence")
                previous = x["seq"]
                prediction = x["prediction"]
                require(
                    not {"behind", "landed", "stood", "differs", "mismatch", "error", "unasked"} & prediction.keys(),
                    "shadow error at question %d" % previous,
                )
                require(not prediction.get("needs") or "ahead" in prediction, "unanswered advance menu")
                require(x["facts"]["log_at"] == counts["rows"], "missing or duplicate shadow log row")
                counts["rows"] += len(x["facts"]["log"])
                counts["questions"] += 1
                if observations is not None:
                    observations.observe(x)
            elif "terminal" in x:
                terminal = x["terminal"]
                require(terminal["board"]["my_player"] == me, "terminal board belongs to another seat")
                require(terminal["log_at"] == counts["rows"], "missing or duplicate terminal log row")
                require(all(isinstance(terminal.get(key,[]),list) for key in ("pile_refs","back_refs")),
                        "invalid terminal references")
                closing_interval(terminal["log_at"],terminal["log"],terminal.get("pile_refs",()),
                                 back_refs=terminal.get("back_refs",()))
                require(terminal["log"] and terminal["log"][-1][:3] == ["DuelEnd", terminal["result"], terminal["finish"]],
                        "inconsistent terminal event")
                counts["rows"] += len(terminal["log"])
                if observations is not None:
                    observations.terminal = terminal
            elif "receipt" in x:
                r = x["receipt"]
                require(r["matched"] is not False and r["observed"] != r["advanced"], "inconsistent receipt")
                counts["answered" if r["observed"] else "answered unseen"] += 1
            elif "posted" in x:
                seq = x["posted"]
                require(seq not in posted, "duplicate client action")
                posted[seq] = x["row"], x["choice"]
            else:
                require(x.get("end") is True, "failed or incomplete client journal")
                end = x
    require(end and duel, "client journal ended early")
    require(not head.get("through_end") or terminal is not None, "missing terminal observation")
    require(bool(terminal) == bool(end["shadow"].get("through_end")), "shadow omitted the terminal events")
    if terminal:
        result, finish = end["outcome"]
        absolute = 3 - result if me and result in (1, 2) else result
        require((absolute, finish) == (terminal["result"], terminal["finish"]), "client and shadow outcomes differ")
    require(not end["changed"] and not end["unforeseen"], "client and agent diverged")
    require(len(posted) == end["decisions"], "missing client actions")
    require(all(counts[k] == end["shadow"][k] for k in ("questions", "rows")), "incomplete shadow tail")
    stats = end["shadow"]["stats"]
    require(
        not any(stats.get(k) for k in ("landed", "stood", "requests let differ", "the engine failed")), "shadow recovery"
    )
    if head.get("receipts") or counts["answered"] or counts["answered unseen"]:
        for k in ("answered", "answered unseen"):
            require(counts[k] == end["client"].get(k, 0), "receipt count mismatch")
    return me, head["first"], duel, key, posted, end


def verify(client, server, deck=None, cards=None, *, step_log=None):
    """Replay the SDK messages and compare all submitted MD rows with the client side."""
    cards = cards or Cards.load()
    observations = Observations()
    me, first, duel, key, posted, end = journal(client, cards, observations)
    if deck:
        require(cards.md_key(load_deck(deck)) == key, "unexpected starting deck")
    count, notes = check(server, cards)
    require(not notes and count["requests"] == end["frames"], f"SDK record mismatch: {count}")
    registered = done = closed = strict = False
    frame = 0
    result, finish = end["outcome"]
    for q, steps in parts(lines(server)):
        if q is None:
            x = steps[0]
            strict |= x.get("terminal_version") == 1
            if "deck" in x:
                d = x["deck"]
                require(not registered and cards.deck_key(d["main"], d["extra"]) == key, "wrong SDK deck")
                registered = True
            if "over" in x:
                require(done and not closed and x["over"] == RESULTS[result], "wrong SDK result")
                closed = True
            continue
        frame += 1
        strict |= q.get("terminal_version") == 1
        require(not done and registered and q["seq"] == frame and q["duel"] == duel, "wrong SDK session or sequence")
        require(q["deck_key"] == key, "deck changed during play")
        if q["armed"]:
            rows = [x["row"] for x in steps if "row" in x]
            require(
                len(rows) == 1 and type(rows[0]) is int and 0 <= rows[0] < len(q["frame"]["choices"]),
                f"invalid action at {frame}",
            )
            row = rows[0]
            require(posted.pop(frame, None) == (row, q["frame"]["choices"][row]), f"action mismatch at {frame}")
            observations.compare(q, row)
        for event in q["events"]:
            if event["name"] == "Outcome":
                require(not done and (event["result"], event["finish"]) == (RESULTS[result], finish), "wrong outcome")
                observations.finish(q,strict,count.get("sdk_through_end"))
                done = True
    require(done and closed and not posted, "missing result or unconfirmed decisions")
    details = {}
    if step_log is not None:
        from .step_check import verify_steps
        details["steps"] = verify_steps(step_log, client, server, end, cards)
    return dict(
        seat=me,
        first=first == (me == 0),
        key=key,
        frames=frame,
        questions=count["questions"],
        decisions=end["decisions"],
        matched_questions=observations.matched,
        early_placements=observations.early,
        matched_predictions=observations.predicted,
        packets=end["packets"],
        outcome=end["outcome"],
        shadow_questions=end["shadow"]["questions"],
        shadow_rows=end["shadow"]["rows"],
        # Older journals have no counters. Only a fresh replay can
        # measure its own search, not the original execution.
        **{k: end["shadow"]["stats"].get(k, 0) if "decision_points" in end["shadow"]["stats"] else None
           for k in ("decision_points", "branched_points", "alternate_responses")},
        through_end=observations.terminal is not None,
        sdk_through_end=bool(count.get("sdk_through_end")),
        terminal_pile_refs_verified=observations.tail_refs_verified,
        terminal_rows=len(observations.terminal["log"]) if observations.terminal else 0,
        observed=end["client"].get("answered", 0),
        advanced=end["client"].get("answered unseen", 0),
        **details,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path)
    parser.add_argument("server", type=Path)
    parser.add_argument("--deck", type=Path)
    parser.add_argument("--steps", type=Path, help="also compare the local .steps.jsonl with the journal and SDK")
    args = parser.parse_args()
    print(json.dumps(verify(args.client, args.server, args.deck, step_log=args.steps), indent=2))
