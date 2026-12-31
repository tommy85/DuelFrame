"""Example of a randomized policy for offline frame tests."""

import random
import numpy as np


class RandomPlayer:
    """Seldom takes a row that ends something: a phase, a choice, or the way back out of one."""

    def __init__(self, seed):
        self.rng = random.Random(seed)

    def __call__(self, frame):
        menu = frame.menu
        ends = (menu[:, 1] == 9) | (menu[:, 2] > 0) | (menu[:, 5] > 0)
        rows = ends if ends.all() or ends.any() and self.rng.random() < 0.1 else ~ends
        return self.rng.choice(np.flatnonzero(rows).tolist())
