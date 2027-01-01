"""Single-seat test participant. Only this seat's plan is available here."""
import json
from pathlib import Path


def new_game(info):
    global plan
    plan = json.loads(Path(__file__).with_suffix(".json").read_text("utf-8"))


def choose(s):
    def first(predicate):
        return next((i for i, a in enumerate(s.actions) if predicate(i, a)), None)

    def phase(name):
        return first(lambda _, a: a.phase.name == name)

    def matches(i, spec):
        return (spec.get("turn", s.turn) == s.turn and spec.get("msg", s.msg) == s.msg
                and ("card" not in spec or spec["card"] == s.public_code(i)))

    if s.msg == 11:
        actions = plan["commands"]
        if actions and actions[0].get("turn", s.turn) <= s.turn:
            cmd = actions.pop(0)
            index = first(lambda i, a: a.act.name == cmd.get("act", "ACTIVATE") and matches(i, cmd))
            if index is None:
                raise ValueError(f"Missing planned command {cmd} on turn {s.turn}")
            return index
        battle = phase("BATTLE")
        return battle if battle is not None and s.turn >= plan.get("battle", 3) else phase("END")
    if s.msg == 10:
        attack = first(lambda _, a: a.act.name in ("ATTACK", "DIRECT_ATTACK"))
        if attack is not None:
            return attack
        end = phase("END")
        return end if end is not None else phase("MAIN2")
    if s.msg == 14 and plan.get("options"):
        return plan["options"].pop(0)
    if s.msg in (12, 13, 14, 16):
        for spec in plan.get("yes", []):
            index = first(lambda i, a: a.act.name == "ACTIVATE" and matches(i, spec))
            if index is not None:
                plan["yes"].remove(spec)
                return index
        index = first(lambda _, a: a.act.name == "CANCEL")
        if index is not None:
            return index
    if s.msg in (15, 20, 23, 26):
        if s.phase == 512 and all(a.spec.startswith("h") for a in s.actions):
            return 0
        for card in plan.get("picks", []):
            index = first(lambda i, a: (a.spec == card if isinstance(card, str) else s.public_code(i) == card)
                          and not a.finish and a.act.name != "CANCEL")
            if index is not None:
                plan["picks"].remove(card)
                return index
        index = first(lambda _, a: a.finish)
        if index is not None:
            return index
        if all(a.spec.startswith("om") for a in s.actions):
            return 0
    if s.msg == 18:
        for place in plan.get("places", []):
            index = first(lambda _, a: a.place == place)
            if index is not None:
                plan["places"].remove(place)
                return index
        return 0
    if s.msg == 19:
        return first(lambda _, a: a.position == 1) or 0
    if len(s.actions) == 1:
        return 0
    raise ValueError(f"Unplanned prompt {s.msg} on turn {s.turn}")
