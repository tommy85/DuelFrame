"""What the cards' scripts say that Master Duel does not (asks.json, made by tools/mf_runtime_room_asks.py)."""

import json
from functools import lru_cache

from .. import catalog


@lru_cache(maxsize=1)
def scripts():
    return json.loads(catalog.path("room/asks.json").read_text("utf8"))
