"""What the cards' scripts say that Master Duel does not (asks.json, made by tools/mf_runtime_room_asks.py)."""

import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def scripts():
    return json.loads((Path(__file__).parent / "asks.json").read_text("utf8"))
