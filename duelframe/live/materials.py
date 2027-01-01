"""Bind public overlay addresses to the current local list without transmitting UIDs."""
from ..shadow.client import OutOfSync
from .roomstate import MULTI


def selected(plan):
    """Return the chosen material indices, host addresses, depths and MD numbers."""
    marked = [a for a in plan if "material_slot" in a]
    if not marked:
        return []
    action = plan[-1]
    if action.get("api") == "multi":
        rows = plan[:-1]
        if (any(r.get("api") != "pick" or len(r["args"]) != 1 for r in rows)
                or [r["args"][0] for r in rows] != action.get("args") or "material_slot" in action):
            raise OutOfSync("changed material selection order")
    elif action.get("api") != "list" or len(plan) != 1:
        raise OutOfSync("unexpected material action")
    result = []
    for row in marked:
        at, args, mid = row["material_slot"], row.get("args"), row.get("card_id")
        if (not isinstance(at,(tuple,list)) or len(at) != 3 or any(type(x) is not int for x in at)
                or at[0] not in (0,1) or not 0 <= at[1] < 7 or not 0 < at[2] <= 255
                or type(mid) is not int or mid <= 0 or row.get("candidate_slot") is not None
                or not isinstance(args,(tuple,list)) or len(args) != 1
                or type(args[0]) is not int or not 0 <= args[0] < 256):
            raise OutOfSync("invalid material position")
        result.append([args[0],*at,mid])
    if len({i for i,*_ in result}) != len(result) or len({tuple(v[1:4]) for v in result}) != len(result):
        raise OutOfSync("duplicate material selection")
    return result


def current(room, markers, ask, api, indices):
    """Verify the server's current list and the public stack before delivery."""
    panel = room.names or {}
    ids = panel.get("itemUids") or ()
    low, high, count = (panel.get(key) for key in ("selMin","selMax","itemMax"))
    if (ask[0] != "RunList" or ask[1] != room.me or ask[2] != panel.get("listType")
            or not 6 <= ask[2] < 138 or api != ("multi" if ask[2] in MULTI else "list")
            or any(type(i) is not int for i in (low,high,count)) or not 0 <= low <= len(indices) <= high
            or not 0 < count == len(ids) <= 256 or not len(set(indices)) == len(indices)
            or any(type(i) is not int or not 0 <= i < count for i in indices)
            or any(m[0] not in indices for m in markers)):
        raise OutOfSync("different material list or selection bounds")
    for i,p,z,depth,mid in markers:
        if (type(ids[i]) is not int or ids[i] <= 0 or ids.count(ids[i]) != 1
                or not room.DuelGetCardFace(p,z,depth)
                or (not room.DuelGetCardFace(p,z,0) and (p!=room.me
                    or len(panel.get("itemIds") or ())!=count or panel["itemIds"][i]!=mid))
                or depth > room.DuelGetThisCardOverlayNum(p,z)
                or room.at(p,z,depth) != ids[i] or room.card(ids[i]) != mid):
            raise OutOfSync("selected material no longer matches the current list")


def visible_indices(room, options, indices, markers, ask, api):
    """Rows can be displayed in a different order than the engine menu."""
    current(room,markers,ask,api,indices)
    if len(options) != room.names["itemMax"]:
        return None
    bound = {i:(p,z,d,mid) for i,p,z,d,mid in markers}
    ids = room.names["itemUids"]
    hits = []
    for i in indices:
        if not 0 <= i < len(ids):
            return None
        if i in bound:
            p,z,depth,mid = bound[i]
            choices = []
            for o in options:
                binding = o.meta.get("button_binding")
                if not binding or o.cid != mid:
                    continue
                uid, link, position = binding
                if (uid and uid != ids[i] or link is not None and link != i
                        or position is not None and position != (p,z,depth)
                        or o.meta.get("eng_idx") not in (None,-1,i)
                        or o.meta.get("field_at") not in (None,(p,z,depth))
                        or o.uid and o.uid != ids[i]):
                    continue
                if uid == ids[i] or link == i or position == (p,z,depth):
                    choices.append(o.index)
        else:
            choices = [o.index for o in options if o.meta.get("eng_idx")==i]
        if len(choices)!=1 or choices[0] in hits:
            return None
        hits.extend(choices)
    return hits
