"""Optional local output timing. Inference, replays and game RNG are independent."""
from __future__ import annotations

from contextlib import contextmanager
import random
import time


class Simulation:
    QUIET_MS = 1500
    STEP_SECONDS = 0.065

    def __init__(self, rng=None, clock=time.monotonic):
        self.rng = rng if rng is not None else random.Random()
        self.clock = clock
        self.deadline = None
        self.busy = 0
        self.pause_until = 0.
        self.reschedule()

    def reschedule(self):
        self.path, self.origin, self.expected = (), None, None
        self.next_motion = self.clock() + self.rng.uniform(4.0, 10.0)

    def begin(self):
        if self.path:
            self.reschedule()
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

    def idle_path(self, rect, position):
        """At most nine one-pixel steps from the current cursor, never a jump."""
        if self.busy:
            return ()
        left, top, width, height = rect
        x, y = position
        if width < 24 or height < 24 or not (left <= x < left+width and top <= y < top+height):
            return ()
        length = self.rng.randint(4, 9)
        horizontal = self.rng.randint(0, length)
        dx, dy = self.rng.choice((-1, 1)), self.rng.choice((-1, 1))
        if not left <= x + dx*horizontal < left+width:
            dx = -dx
        if not top <= y + dy*(length-horizontal) < top+height:
            dy = -dy
        path = []
        for i in range(1, length+1):
            a = round(i * horizontal / length)
            path.append((x + dx*a, y + dy*(i-a)))
        return tuple(path)

    def yield_pointer(self):
        """Forget the old destination. Only idle motion is paused."""
        self.path, self.origin, self.expected = (), None, None
        self.pause_until = self.clock() + self.QUIET_MS / 1000
        self.next_motion = self.pause_until

    def step(self, hand, hwnd, *, required=False):
        """One non-blocking step, interrupted by user input or a new window."""
        now = self.clock()
        if (self.busy or now < self.pause_until or now < self.next_motion and (self.path or not required)):
            return False
        win = hand.a.win
        position, stamp, idle_ms, pressed = win.pointer_sample()
        if pressed or (self.path and (position, stamp) != self.expected):
            self.yield_pointer()
            return False
        if not self.path and idle_ms < self.QUIET_MS:
            self.pause_until = now + (self.QUIET_MS-idle_ms) / 1000
            self.next_motion = self.pause_until
            return False
        rect = win.get_client_geometry(hwnd)
        if not self.path:
            self.origin = hwnd, rect
            self.path = self.idle_path(rect, position)
            if not self.path:
                self.reschedule()
                return False
        if self.origin != (hwnd, rect):
            self.yield_pointer()
            return False
        hand.ours()
        point = self.path[0]
        if not win.idle_move(hwnd, rect, (position, stamp), point):
            self.yield_pointer()
            return False
        current, stamp, _, pressed = win.pointer_sample()
        if current != point or pressed:
            self.yield_pointer()
            return False
        self.expected = point, stamp
        self.path = self.path[1:]
        if self.path:
            self.next_motion = self.clock() + self.STEP_SECONDS
            return False
        self.reschedule()
        return True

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
