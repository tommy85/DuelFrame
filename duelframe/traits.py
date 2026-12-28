"""Prompt semantics inferred from the installed script catalogue, without runtime Lua or NumPy."""

import json
from pathlib import Path

_data = json.loads((Path(__file__).parent / "md" / "traits.json").read_text(encoding="utf8"))
if _data.get("schema") != "duelframe.traits/1":
    raise ValueError("unsupported script traits")
SOURCE = _data["source"]


def _feature(name):
    return {int(code): features[name] for code, features in _data["cards"].items() if name in features}


def _labels(name):
    return {code: {int(k): v for k, v in items.items()} for code, items in _feature(name).items()}


HALVES = frozenset(_feature("sequential"))
TYPED = _feature("same_type")
GROUP_HINT = _feature("group_hint")
NEGATE_ACTIVATION = _feature("negate_activation")
INSPECT_EXTRA = _labels("inspect_extra")
LAID = frozenset(_feature("face_down"))
WHOLE = tuple(sorted(_feature("ritual_level")))
PAID = _labels("amounts")
SPOKEN = _labels("ignition")
SHOWN = {code: (what, tuple(counts)) for code, (what, counts) in _feature("activation").items()}
OPTIONS = _labels("options")
OPTION_LINES = _labels("option_lines")
SCRIPTED = {}
for _code, _texts in OPTIONS.items():
    for _label, _index in _texts.items():
        SCRIPTED.setdefault(_label, {})[_code] = _index
