"""One seat of a Master Duel duel, by the requests of the client's plugin (server.py) or of the offline driver.

    seat = Seat(cards, main)        # cards: ../cards.py; main: the passcodes of the seat's main deck, of any artwork
    out = seat.hear(request)        # ../seat.py: a Frame; or the row of the request's choices the client is to take, by a rule; or None
    out = seat.answer(row)          # the same, for the player's answer

The client tells with its next request whether it took an answer: not one that came too late, nor where the user was faster.
Until then the seat keeps where it stood before the answer, and goes on from there if it was not taken.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache

from ..layout import MESSAGES
from ..seat import Asking
from .request import LAID, Reader, need
from .view import FACTS, READ, Converter, tables

TAKEN = "Picked", "Submitted"  # events: the client took an answer
OTHER = "ManualInput", "SubmitError"  # the user answered; or whether the client took the answer is not known
lookup = lru_cache(maxsize=1)(tables)


class Standing:
    """What a seat knows of its duel."""

    def __init__(self, cards, late=False):
        effects, ordinary = lookup()
        self.reader = Reader(cards, LAID, *(effects[k] for k in ("summoning", "instead", "materials", "groups")))
        self.convert, self.asking = Converter(cards, effects, ordinary, late), Asking()
        self.late = late  # nothing is known of the duel before the next question
        self.heard, self.lost = None, 0  # rows of the client's log: those heard (-1: one of them could not be read), those it says it lost
        self.told = []  # the rows heard since the last answer that was taken

    def follows(self, facts):
        """Whether the log goes on where the seat has heard it."""
        return self.heard is None or facts.get("log_at", self.heard) <= self.heard and facts.get("lost", 0) == self.lost

    def conversion_rows(self, first, rows):
        return rows

    def hear(self, facts):
        """The facts with the rows of their log that are new to the reader. The client tells rows again where no reply reached it, and
        asks a question again where its answer was not taken: the reader then hears those that came with it once more."""
        log = facts["log"]
        if self.heard is None:
            self.late = self.late or bool(facts.get("log_at")) or all(view != "DuelStart" for view, *_ in log)
            self.heard = facts.get("log_at", 0)
        at = facts.get("log_at", self.heard)
        first, new, self.heard = self.heard, log[self.heard - at:], -1
        self.convert.hear(dict(facts, log=self.conversion_rows(first, new)))
        self.heard, self.lost, self.told = at + len(log), facts.get("lost", 0), self.told + new
        return dict(facts, log=self.told)

    def enter(self):
        """The first question of a duel the seat did not see from its start."""
        self.convert.log.clear()
        self.convert.late, self.late = True, False

    def forget(self):
        """Something was answered that the seat was not asked."""
        self.reader.forget()
        self.convert.forget()
        self.asking.points.root = None


class Seat:
    STAYS = ()  # what an answer may raise that leaves the question as it was

    def __init__(self, cards, main):
        self.cards, self.main = cards, cards.deck(main)
        self.standing, self.open = self.stand(), None  # open: where the seat stands if the client takes its answer
        self.said = self.facts = self.now = self.given = None  # of the open question; given: the request and the row it was answered with
        self.seq = 0  # of the last request
        self.refused, self.unread = 0, None  # questions in a row that could not be read, and the last of them

    def stand(self, late=False):
        return Standing(self.cards, late)

    def hear(self, said):
        need(said.get("facts_version", FACTS) in READ, "a plugin of another version")
        need(said["seq"] > self.seq, "a request out of order")
        self.seq = said["seq"]
        self.settle(said["events"])
        self.said = said
        return self.tried(self.read)

    def answer(self, row):
        """The player's answer to the frame last given: a row of its menu."""
        if not self.open or self.given or not 0 <= row < len(self.open.asking.rows):
            raise ValueError("no frame is open, or this is no row of its menu")
        return self.tried(self.take, row)

    def settle(self, events):
        """What became of the last answer, by what the client tells since. The request that tells it is the next one: where that
        one was lost, the answer is taken to have been."""
        taken, given = self.open, self.given
        self.open = self.given = None
        if given and self.seq > given[0] + 1:
            self.standing, given = taken, None
        for e in events:
            if given and e["name"] in TAKEN and (e["request"], e["choice"]) == given:
                self.standing, given = taken, None
            elif e["name"] in TAKEN or e["name"] in OTHER:
                self.standing.forget()

    def tried(self, step, *args):
        """A question that cannot be read is given up. The seat goes on with what it knew before it; after another one in a row
        with nothing but what it is shown then."""
        try:
            out = step(*args)
        except self.STAYS:
            raise
        except Exception:
            question = {k: v for k, v in self.said["frame"].items() if k != "gate"}  # which tells of the client's screen
            self.refused += self.unread != question  # the client asks the same again while nobody answers it
            self.open, self.unread = None, question
            if self.refused > 1:
                self.standing = self.stand(late=True)
            raise
        if self.open:
            self.refused, self.unread = 0, None
        return out

    def read(self):
        """The request: what the client was told since its last one, and what it is asked."""
        facts = self.said.get("facts")
        if facts is not None:
            if not self.standing.follows(facts):
                self.standing = self.stand(late=True)
            facts = self.standing.hear(facts)
        if not self.said["armed"] or not self.said["frame"]["choices"]:
            self.standing.told = []
            return None
        need(facts is not None, "a question without its facts")
        if self.standing.late:
            self.standing.enter()
        self.facts, self.open = facts, deepcopy(self.standing)
        self.open.told = []
        return self.ask()

    def ask(self):
        """The open question of the request."""
        reader, convert = self.open.reader, self.open.convert
        self.now = now = reader.read(dict(self.said, facts=self.facts), self.main)
        k = convert.settled(now.data, self.facts, MESSAGES[now.menu[0, 0]]) if now.rule is None else now.rule
        if k is not None:
            return self.give(k, own=False)
        return self.open.asking.ask(convert.frame(self.facts, **now.parts())) or self.take()

    def take(self, row=0):
        """Its answer: a row of its frame, or the one row there is to choose."""
        convert, asking = self.open.convert, self.open.asking
        asked, k = asking.frame is not None, asking.take(row)
        (convert.answered if asked else convert.ruled)(self.now.semantic[k])
        return self.give(k)

    def give(self, k, own=True):
        """The request's row that stands for row k of the menu; or what the request asks after it, before the client is answered."""
        row = self.now.seen[k]
        if self.open.reader.answered(row, k, own):
            self.facts = dict(self.facts, log=[])
            return self.ask()
        self.given = self.said["seq"], row
        return row
