"""Recognise an exposed deck prefix and the public exits before a return."""


def remainder(rows, end, owner):
    """Only cards whose display and departure are both visible count.
    Return log positions, never the private permutation of the survivors.
    """
    if not 0 <= end < len(rows):
        return None
    kind, player, zone, link, actor = rows[end]
    if (kind != "ChainEnd" or owner not in (0, 1) or player != 257 * owner
            or not 0 < link < 256 or not actor):
        return None
    first = end
    while first and rows[first-1][0] in ("CardLockon", "CardMove", "RunSpSummon", "CutinSuccess"):
        first -= 1
    if (first < 2 or list(rows[first-2]) != ["ChainRun", player, zone, link, actor]
            or list(rows[first-1]) != ["ChainStep", player, zone, 0, actor]):
        return None
    moved = []
    i = first
    while i < end and rows[i][0] == "CardLockon":
        if list(rows[i][:4]) != ["CardLockon", owner, (i-first) << 8 | 15, 2] or not rows[i][4]:
            return None
        i += 1
    shown = range(first, i)
    while i < end:
        if i+3 > end:
            return None
        move, flags, src, dst, code = rows[i]
        if (move != "CardMove" or flags != 3 << 16 or src != 15 << 1 | owner
                or (dst & 1) != owner or (dst >> 1 & 31) >= 7 or dst >> 6 & 255 or dst >> 14 not in (1, 3)
                or not code or list(rows[i+1]) != ["RunSpSummon", dst, 0, 0, code]
                or list(rows[i+2]) != ["CutinSuccess", owner, 0, 132, code]):
            return None
        moved.append(i)
        i += 3
    if 2 <= len(shown) - len(moved) <= 32:
        return link, shown, moved
