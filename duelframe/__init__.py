"""Yu-Gi-Oh! duels as frames: what one seat is told of each question, the same from YGOPro and from Master Duel."""

try:
    from .cards import Cards
    from .check import check
    from .frame import Frame
    from .seat import Unclear, play
except ModuleNotFoundError as missing:  # what follows a duel (shadow/) runs without numpy
    if missing.name != "numpy":
        raise

__version__ = "1.1"  # of the frame too: what it says of a duel

__all__ = ["Cards", "Frame", "Unclear", "check", "play"]
