"""A player that chooses at random, for Master Duel's Solo mode:

    python -m duelframe.examples.random_player my.ydk

It is asked by the client's plugin for the rest of the duel. Any function of a frame that returns a row of its menu can take its place.
"""

import random
import sys

import numpy as np

from duelframe import Cards


class RandomPlayer:
    """Seldom takes a row that ends something: a phase, a choice, or the way back out of one."""

    def __init__(self, seed):
        self.rng = random.Random(seed)

    def __call__(self, frame):
        menu = frame.menu
        ends = (menu[:, 1] == 9) | (menu[:, 2] > 0) | (menu[:, 5] > 0)
        rows = ends if ends.all() or ends.any() and self.rng.random() < 0.1 else ~ends
        return self.rng.choice(np.flatnonzero(rows).tolist())


if __name__ == "__main__":
    from duelframe.md.server import main_deck, serve

    serve(RandomPlayer, Cards.load(), main_deck(sys.argv[1]))
