"""One seat of one duel: what its player is asked, and what the client is to be given for an answer. A source has such a seat,
with two calls:

    seat = md.Seat(...)
    out = seat.hear(said)                    # what the client was sent: of Master Duel's a request of its plugin
    while isinstance(out, Frame):
        out = seat.answer(choose(out))       # the player's answer: a row of the frame's menu
    # out: what the client is to answer with, None for nothing

or in one, out = play(seat, said, choose). A question a rule answers comes back answered at once, and its events with the next
frame. A question that cannot be read raises Unclear: the player is not asked, and nothing is guessed; whoever plays on answers
it in the client.

A player with a memory goes by Frame.number, how many frames of the seat were answered before this one: a frame with the
number of an earlier one takes its place. The client did not take that one's answer, and it is as if it had not been asked.
"""

from __future__ import annotations

from .frame import Frame, answer, make, narrow
from .points import Points


class Unclear(ValueError):
    """What the client said cannot be read, or does not fit what it said before."""


class Asking:
    """What the player is asked of the questions a source reads: the rows that are worth choosing from (points.py), and nothing
    where that is one row."""

    def __init__(self):
        self.points, self.receipt, self.count = Points(), None, 0  # count: the frames answered
        self.rows, self.frame = (), None  # of the open question

    def ask(self, facts, withdrawn=()):
        """The frame of a question, by the facts of frame.py make(). None: its one row is its answer, which take() has."""
        whole = make(facts, self.receipt)
        self.rows = self.points.offer(whole, withdrawn).scored
        if len(self.rows) < 2:
            self.frame = None
        else:
            self.frame = whole if len(self.rows) == len(whole.menu) else make(narrow(facts, self.rows), self.receipt)
            self.frame.number = self.count
        return self.frame

    def take(self, row=0):
        """The question's row that a row of its frame stands for, or the one of a question without a frame."""
        if self.frame is not None:
            self.receipt, self.count = answer(self.frame, row), self.count + 1
        row, self.rows, self.frame = self.rows[row], (), None
        self.points.answer(row)
        return row


def play(seat, said, choose):
    out = seat.hear(said)
    while isinstance(out, Frame):
        out = seat.answer(choose(out))
    return out
