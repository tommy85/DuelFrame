"""What Master Duel shows a player only once a choice has begun, known before it: an engine of our own follows the duel one seat sees.

    f = Follower(root, deck, me, first, counts)   # root: the game's directory, whose duel.dll is the user's own copy; deck: by Master Duel's numbers
    f.question(request)                           # {"ahead": {"opens", "forced", "pendulum", "cost_slots"}}, or {"behind": why} where the duel is not followed
    f.answer(request)                             # what was answered: its "row", or "unoffered" and "calls", or "copies"
    f.finish()                                    # apply the tail of the log and check that no question is pending

needs() tells which of these a request leaves open. As a process of its own (python -m duelframe.shadow <game dir>) it takes lines of JSON and
answers each question with a line. It needs Windows or Wine and the standard library alone; it writes to no other process and has no network.
"""

from pathlib import Path

from . import engine as d, display
from .base import AHEAD, alike, goes_on
from .shadow import Shadow

__all__ = ["AHEAD", "Follower", "alike", "needs"]


def question_evidence(q, seat, *, recorded=False):
    """Use the same public interval for live play and both replay paths."""
    facts = q["facts"]
    if recorded:
        facts = {k: v for k, v in facts.items() if k not in AHEAD}
    elif any(k in facts for k in AHEAD):
        raise ValueError("a real engine answer was included in the input")
    msg = dict(seq=q["seq"], frame=q["frame"], facts=facts)
    if q.get("events"):
        # The owner sees the public range, never the other seat's menu.
        # Derive the viewer's marker later from their own blind prompt.
        markers = display.blind_markers(dict(msg, events=q["events"]))
        if own := [e for e in markers if e["player"] == seat]:
            msg["events"] = own
    return msg


def visible_board(board, me):
    """Screen the fixed public board schema before sending it to a shadow.
    The command list and explicit reveal events carry any visible exceptions.
    Neither player's main deck belongs in the board's card list."""
    if board["my_player"] != me:
        raise ValueError("the question belongs to another seat")
    if board.keys() - {"my_player", "turn", "turn_player", "phase", "lp", "counts", "cards"}:
        raise ValueError("unexpected board data")
    for c in board.get("cards", ()):
        if c["locate"] == d.DECK or c["player"] != me and (
                c["locate"] in (d.HAND, d.EXTRA) or c["card_id"] and not c.get("face_up")):
            raise ValueError("a private card was included in the board")


def needs(q, scales=False):
    """What a request leaves unsaid that YGOPro says at once: the effects of a card that has several, by the lack of a text; which effects of this
    time have to be activated; the second list of a Pendulum Summon (scales: one has just been commanded); the ordinary payment slots behind an alternative cost."""
    frame, facts = q["frame"], q["facts"]
    rows, out = frame["choices"], []
    if facts.get("cost_prompt") is True and d.cost_prompt(frame,facts):
        out.append("cost_slots")
    if frame["window"] == "WaitInput" and frame["subtype"] <= 5:
        if any(
            r["api"] == "command" and r["args"][3] == 3 and not facts["texts"][k][0] and (r["args"][1] not in d.PILES or r["args"][2])
            for k, r in enumerate(rows)
        ):
            out.append("opens")
        if any(r.get("phase_item") == 1 for r in rows) and any(r["api"] == "pass" for r in rows):
            out.append("forced")
    if frame["window"] == "RunList" and scales and frame["selection"] and not frame["selection"]["picked"]:
        out.append("pendulum")
    return out


class Follower:
    """The duel is followed as far as the log has said how it went on; where a request needs what only the engine knows, the rest of the way to it is
    gone aside and forgotten again. So nothing the other player has not shown yet is ever taken for settled."""

    def __init__(self, root, deck, me, first, counts, room=True, *, reconstruct=False):
        self.shadow, self.last = Shadow(Path(root), deck, me, first, counts, room), None
        self.shadow.reconstruct = reconstruct
        self.scales = False  # a Pendulum Summon has just been commanded
        self.other = None
        self.pending = False
        self.passed = None  # the window the seat has just passed

    def question(self, q, final=False):
        """The seat's next request, without its answer. final: it is looked at although nothing is needed for it. Of what is needed ("needs") "ahead"
        has what is known: a list or a row it does not name is not known, and is not said not to be."""
        if self.pending:
            raise ValueError("a question is still waiting for its answer")
        if self.last is not None and q["seq"] <= self.last["seq"]:
            raise ValueError("out-of-order question")
        if any(key in q for key in ("row", "unoffered", "calls", "copies", "engine_ahead", "prediction", "decks")) or any(
            key in q["facts"] for key in AHEAD
        ):
            raise ValueError("a shadow request cannot include the answer or the engine's prediction")
        visible_board(q["frame"]["board"], self.shadow.me)
        offset = q["facts"].get("log_at")
        if q["facts"].get("lost") or offset != len(self.shadow.want):
            raise ValueError(f"expected the public log to continue at row {len(self.shadow.want)}, got {offset}")
        self.pending = True
        if self.last is None:  # with another deck all would be followed, and wrong
            mine, own = self.shadow.me, set(map(self.shadow.first, self.shadow.own))
            hand = [c["card_id"] for c in q["frame"]["board"]["cards"] if (c["player"], c["locate"]) == (mine, d.HAND)]
            other = [x for x in hand if self.shadow.first(x) not in own]
            self.other = "the deck is not the one of this duel: it has no %s" % other if other else None
        if self.other:
            self.last = q
            return dict(behind=self.other, needs=needs(q, self.scales))
        on, self.last = self.last is not None and goes_on(self.last, q), q
        wants = needs(q, self.scales)
        got = self.shadow.come(q, on, bool(wants) or final)
        if self.shadow.reconstruct and wants == ["forced"] and "ahead" not in got:
            if self.passed and not q["facts"]["log"] and self.passed == q["frame"]["choices"]:  # the same window after a pass: there is no way out
                got["ahead"], got["by"] = {"forced": [k for k, r in enumerate(self.passed) if r.get("phase_item") == 1]}, "the window"
        return dict(got, needs=wants) if wants or "behind" in got else got

    def answer(self, q):
        """What the seat answered: the request once more with it, the very object question() was given: it is read when the duel is followed past
        it."""
        if not self.pending or q is not self.last:
            raise ValueError("the answer is not for the pending question")
        if sum(q.get(k) is not None for k in ("row", "unoffered", "copies")) != 1:
            raise ValueError("expected exactly one answer")
        if q.get("row") is not None and (type(q["row"]) is not int or not 0 <= q["row"] < len(q["frame"]["choices"])):
            raise ValueError("invalid row")
        self.pending = False
        row = q["frame"]["choices"][q["row"]] if q.get("row") is not None else {}
        self.passed = q["frame"]["choices"] if row.get("api") == "pass" else None
        if row.get("api") != "pick":
            self.scales = row.get("api") == "command" and row["args"][1] in d.SCALES and row["args"][3] == 2

    def finish(self, terminal=None):
        """Consume the last public events and verify the private engine's
        result. Older recordings end at the last question."""
        if self.pending or self.other:
            raise ValueError(self.other or "the last question was not answered")
        s = self.shadow
        if s.adrift:
            raise ValueError("the engine is behind at the end")
        if s.landing:
            s.depart()
        if terminal is not None:
            if terminal.keys() - {"damage_steps", "battle_steps", "pile_refs", "back_refs", "inspections", "level_changes", "race_changes", "coin_marks", "grave_marks", "deck_resets"} != {"log_at", "log", "throws", "board", "result", "finish"}:
                raise ValueError("expected only the terminal public observation")
            visible_board(terminal["board"], s.me)
            if terminal["log_at"] != len(s.want):
                raise ValueError("terminal observation is from another seat or log offset")
            if not terminal["log"] or terminal["log"][-1][0] != "DuelEnd":
                raise ValueError("missing public DuelEnd event")
            # This is a boundary for the log, never a menu sent to the agent.
            q = dict(frame=dict(window="DuelEnd", subtype=0, choices=[], selection=None, board=terminal["board"]),
                     facts=dict(ask=["DuelEnd", terminal["result"], terminal["finish"], 0], hand=[], field=[], chain=[],
                                log=terminal["log"], log_at=terminal["log_at"], throws=terminal["throws"],
                                damage_steps=terminal.get("damage_steps", ()), battle_steps=terminal.get("battle_steps", ()),
                                pile_refs=terminal.get("pile_refs", ()), inspections=terminal.get("inspections", ()),
                                back_refs=terminal.get("back_refs", ()),
                                coin_marks=terminal.get("coin_marks", ()),
                                race_changes=terminal.get("race_changes", ()),
                                grave_marks=terminal.get("grave_marks", ()),
                                level_changes=terminal.get("level_changes", ())))
            s.tell(q)
            s.follow(q, goal=len(s.asked) - 1)
            s.asked.pop()
        elif s.next < len(s.asked):
            s.catch(len(s.asked) - 1)
        if s.next != len(s.asked) or s.cursor != len(s.want):
            raise ValueError(f"pending questions or rows: {s.next}/{len(s.asked)}, {s.cursor}/{len(s.want)}")
        report = dict(questions=sum(len(x["said"]) for x in s.asked), rows=s.cursor, stats=dict(s.stats),
                      through_end=terminal is not None)
        if terminal is not None:
            groups = [*display.candidates(s.want,terminal["log_at"]),
                      *display.mixed_candidates(s.want,terminal["log_at"])]
            display.confirmed(s,groups,report)
            from . import deck_order
            deck_order.report(s, len(s.asked)-1, report)
            deck_order.report_public(s, terminal, report)
        return report
