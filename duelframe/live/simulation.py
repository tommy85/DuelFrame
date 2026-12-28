"""Optional local output timing. Inference, replays and game RNG are independent."""
from __future__ import annotations

from contextlib import contextmanager
import random
import time


class Simulation:
    def __init__(self, rng=None, clock=time.monotonic):
        self.rng = rng if rng is not None else random.Random()
        self.clock = clock
        self.deadline = None
        self.busy = 0
        self.reschedule()

    def reschedule(self):
        self.next_motion = self.clock() + self.rng.uniform(4.0, 10.0)

    def begin(self):
        # Time spent following the duel, asking the model and waiting
        # for the HUD counts towards the same response interval.
        self.deadline = self.clock() + self.rng.randint(200, 500) / 1000

    def wait(self, hand, *, online=True):
        """Consume a single deadline. Return true when callers must re-read the game."""
        end, self.deadline = self.deadline, None
        if end is None:
            return False
        remaining = end - self.clock()
        if remaining <= 0:
            return False
        hand.say("response delay", round(1000 * remaining))
        while (left := end - self.clock()) > 0:
            hand.net.check()
            if online:
                hand.net.pump(min(left, 0.02))
                if hand.net.items:
                    return True
            else:
                time.sleep(min(left, 0.02))
        hand.net.check()
        return True

    def idle_path(self, rect):
        """A short motion within the client, without any button event."""
        if self.busy:
            return ()
        x, y, width, height = rect
        if width < 2 or height < 2:
            return ()
        return tuple((x + int(width * self.rng.uniform(.82, .94)),
                      y + int(height * self.rng.uniform(.23, .37))) for _ in range(2))

    def offset(self):
        # Every non-centre pixel within two pixels of the reference point.
        k = self.rng.randrange(24)
        k += k >= 12
        return k % 5 - 2, k // 5 - 2


def simulation(hand):
    value = getattr(hand, "simulation", None)
    return value if isinstance(value, Simulation) else None


@contextmanager
def mouse_operation(hand):
    """All mouse work runs on the game loop, including nested placement prompts."""
    sim = simulation(hand)
    if sim is not None:
        sim.busy += 1
    try:
        yield
    finally:
        if sim is not None:
            sim.busy -= 1
            if not sim.busy:
                sim.reschedule()
