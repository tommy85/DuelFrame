"""Which rows of a question a seat is offered: those found to give nothing are held back, so that a duel cannot be stalled by
a player that answers the same way whenever it is asked the same.

A rule is read from the seat's own frames and its confirmed answers alone, and what is offered is fixed before the answer is
known. Rows are held back where choosing them was found to give nothing:
- "withdrawn": the client took the choice back (an illegal activation);
- "no_progress": an activation that took place and led back to the same command menu or window of no chain, for the rest of
  the phase; while a link resolves, a row chosen at the same question before;
- "cycle": a row of a command menu or window of no chain that led straight back to it without a public event;
- "returned": an answer to a dialog (yes or no, one of several options) that followed such a row and led straight back to the
  same question without a public event. The row itself stays until every answer has; what a list led to is over at once;
- "laps": nothing proves the row useless, but the loop has to end: the same answers led on to another menu or window LAPS
  times in a row, without a public event and with nothing chosen anywhere that was not chosen before.
A held row is known by what it says, wherever the menu has it. Rows that say the same may still be different choices: each is
known by its place among them while the menu keeps its order, and in another order none of them was tried. The loop
guard may give rows back when nothing else is left. It never restores a withdrawal or a selection backtrack.

    points = Points()
    offer = points.offer(frame)       # offer.scored: the rows to choose from; one alone is no decision
    points.answer(row)                # the row the client confirmed, whoever chose it
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256

from .frame import ANSWERED, BATTLE, CHAIN, CHOICES, EFFECT, IDLE, LINK, OPTION, OWN, PLACE, SORT, YESNO, number
from .layout import BLOCKS

ACTIVATE, LAPS = 8, 8
ROOT, RESOLUTION = "root", "resolution"
NO_BACKTRACK = "no_selection_backtrack/v1"
SELECTIONS = (*CHOICES, PLACE, SORT)


def backtracks(msg, menu, withdrawn=()):
    """Rows that back out of a choice. No/decline (12/13), chain pass (16) and finish stay legal.

    A sole legal reply belongs to the client and never needs a model decision.
    """
    if msg not in SELECTIONS or len(menu) - len(withdrawn) <= 1:
        return ()
    rows = tuple(i for i, op in enumerate(menu[:, 1]) if op == 9 and i not in withdrawn)
    if len(rows) + len(withdrawn) == len(menu):
        raise ValueError("multiple backtrack rows")
    return rows


def under(above, chosen):
    return sha256(above + chosen).digest()


def table():
    """By question or node, then by row, whether it is proven that the row gives nothing."""
    return defaultdict(dict)


def row_keys(frame):
    menu = frame.menu.copy()
    menu[:, 22] = 0
    return [m.tobytes() + x.tobytes() for m, x in zip(menu, frame.menu_aux)]


def question_key(frame, keys):
    """What makes two questions the same: all the seat sees but the events, the receipt of its last answer, the order of the
    rows and how often each effect was activated, which change on every lap of a loop."""
    aux = frame.aux.copy()
    aux[:4] = list((number(aux, 0, 4) & ~(1 << ANSWERED)).to_bytes(4, "big"))
    aux[BLOCKS["receipt"]] = aux[BLOCKS["activations"]] = 0
    activated = {row.tobytes() for row in frame.activations[frame.activations[:, 0] > 0, 1:4]}
    parts = [frame.global_, frame.cards, frame.context, aux, frame.card_aux, frame.public_ids, frame.own_ids]
    out = sha256(str(frame.message).encode())
    for part in [*(x.tobytes() for x in parts), b"".join(sorted(activated)), b"".join(sorted(keys))]:
        out.update(len(part).to_bytes(4, "big") + part)
    return out.digest()


class Heard:
    """The public events a seat has been told, however they were split between its frames and however often each was told: a
    row told again (the state of a link) stands for its last telling alone."""

    def __init__(self):
        self.rows, self.all, self.links, self.resolving = {}, 0, 0, None

    def read(self, frame):
        first = min(frame.turn, int(frame.events[0, 0])) if len(frame.events) else frame.turn
        for e in frame.events:
            if e[4] == OWN:
                continue
            at = int(e[0]), int(e[1])
            fresh, told = at not in self.rows, int.from_bytes(sha256(e.tobytes()).digest()[:16], "big")
            self.all, self.rows[at] = (self.all + told - self.rows.get(at, 0)) % (1 << 128), told
            if e[4] == LINK:
                self.links += fresh and not e[6]
                if e[19] == 1:
                    self.resolving = at
                elif self.resolving == at:
                    self.resolving = None
        # Turns before are told whole. This frame's turns are told again when a rule answers its question.
        self.rows = {at: told for at, told in self.rows.items() if at[0] >= min(first, frame.turn - 1)}


@dataclass
class Offer:
    scored: list  # the rows left
    held: dict  # of the others, why
    given_back: bool = False  # the rows held for giving nothing were all that was left


@dataclass
class Question:
    rows: list  # what each says; where the point has a key, those that say the same are told apart (tell())
    since: tuple  # turn, phase and what the seat had heard
    scope: str | None = None
    dialog: bool = False
    command: bool = False
    key: bytes = b""
    node: bytes = b""  # the question as it was reached by the answers since the root
    left: list = field(default_factory=list)  # except withdrawals and backtracking
    equal: list = field(default_factory=list)  # whether another row says the same
    order: bytes = b""  # of a menu whose rows are told apart by it
    loose: bool = False  # too many orders of the menu are known: nothing more is proven of those rows
    scored: list = ()


@dataclass
class Root:
    """The last answer at a command menu or a window of no chain, and those it led to before any public event."""

    key: bytes
    row: bytes
    since: tuple
    activate: bool
    command: bool
    loose: bool
    links: int  # of the seat's own when it was chosen
    trail: bytes
    path: list = field(default_factory=list)  # node, row, whether it is a dialog's, loose, the rows left there


class Points:
    def __init__(self):
        self.heard, self.open, self.root = Heard(), None, None
        self.phase, self.in_phase = None, table()
        self.link, self.in_link = None, table()
        self.since, self.tried, self.returned, self.walked = None, table(), table(), {}
        self.orders = defaultdict(set)  # of the questions answered, where rows say the same

    def offer(self, frame, withdrawn=()):
        """A question not yet answered may be shown again."""
        count, withdrawn = len(frame.menu), set(withdrawn)
        if not withdrawn <= set(range(count)) or len(withdrawn) == count:
            raise ValueError("withdrawn rows")
        blocked = {i: "withdrawn" for i in withdrawn}
        blocked.update({i: "backtrack" for i in backtracks(frame.message, frame.menu, withdrawn)})
        self.heard.read(frame)
        keys, held = row_keys(frame), {}
        q = Question(keys, (frame.turn, int(frame.global_[5]), self.heard.all))
        if count > 1:  # a client need not show a question with one row
            q.command = frame.message in (IDLE, BATTLE)
            q.dialog = frame.message in (EFFECT, YESNO, OPTION)
            chain = frame.aux[BLOCKS["chain"]][0]
            q.scope = RESOLUTION if self.heard.resolving else ROOT if q.command or frame.message == CHAIN and not chain else None
            follows = q.scope is None and self.root is not None and self.root.since == q.since
            if q.scope or follows:
                q.key = question_key(frame, keys)
            self.expire(q)
            if q.key:
                self.tell(q)
            q.left = [row for i, row in enumerate(q.rows) if i not in blocked]
            if q.scope == ROOT:
                self.back(q)
                held = self.found(q, (self.in_phase, q.key, "no_progress"), (self.tried, q.key, "cycle"))
            elif q.scope == RESOLUTION:
                held = self.found(q, (self.in_link, q.key, "no_progress"))
            elif follows:
                q.node = under(self.root.trail, q.key)
                held = self.found(q, (self.in_phase, q.node, "no_progress"), (self.returned, q.node, "returned"))
        held.update(blocked)
        given_back = len(held) >= count
        if given_back:
            held = blocked
        q.scored = [i for i in range(count) if i not in held]
        self.open = q
        return Offer(q.scored, held, given_back)

    def answer(self, row):
        """Whether the seat was asked, so that the answer is one of its decisions."""
        q, self.open = self.open, None
        if q is None or not 0 <= row < len(q.rows):
            raise ValueError("no question is open, or this is no row of it")
        chosen, loose = q.rows[row], q.loose and q.equal[row]
        if q.order:
            self.orders[q.key].add(q.order)
        if q.scope == ROOT:
            self.root = Root(q.key, chosen, q.since, chosen[1] == ACTIVATE, q.command, loose, self.heard.links, under(q.key, chosen))
        elif q.scope == RESOLUTION:
            self.in_link[q.key][chosen] = self.in_link[q.key].get(chosen, False) or not loose
        elif q.node:
            self.root.path.append((q.node, chosen, q.dialog, loose, q.left))
            self.root.trail = under(q.node, chosen)
        return len(q.scored) > 1 and row in q.scored

    @staticmethod
    def found(q, *tables):
        held = {}
        for table, at, why in tables:
            for i, row in enumerate(q.rows):
                if at in table and row in table[at]:
                    held.setdefault(i, why if table[at][row] else "laps")
        return held

    def tell(self, q):
        """Rows that say the same get their place among them and the order of the whole menu."""
        count = Counter(q.rows)
        if len(count) == len(q.rows):
            return
        q.order, known, place = sha256(b"".join(q.rows)).digest(), self.orders.get(q.key, ()), Counter()
        q.loose = len(known) >= LAPS and q.order not in known
        q.order = b"" if q.loose else q.order
        q.equal, rows = [count[row] > 1 for row in q.rows], []
        for row, equal in zip(q.rows, q.equal):
            rows.append(row + q.order + str(place[row]).encode() if equal else row)
            place[row] += 1
        q.rows = rows

    def back(self, q):
        """The seat is at a question no command is under way at: what the last one led to is known."""
        root, self.root = self.root, None
        if not root:
            return
        same = root.key == q.key
        if same and root.activate and self.heard.links != root.links:
            self.climb(self.in_phase, self.in_phase, root, True)
        if root.since != q.since:
            return
        known, laps = self.walked.setdefault(root.trail, (0, 0))  # how many walks were known then, how often it was taken since
        laps = laps + 1 if known == len(self.walked) else 0
        self.walked[root.trail] = len(self.walked), laps
        if (root.command or root.activate) and (same or laps >= LAPS):
            self.climb(self.returned, self.tried, root, same)

    @staticmethod
    def climb(answers, rows, root, proven):
        """What the last answers led to gave nothing: the last of them is held, a dialog's question above once all of its
        answers are, and so on up to the row of the menu or window."""
        for node, row, dialog, loose, left in reversed(root.path):
            back = answers[node]
            proven = back[row] = back.get(row, False) or proven and not loose
            if dialog:
                if any(other not in back for other in left):
                    return
                proven = proven and all(back[other] for other in left)
        rows[root.key][root.row] = rows[root.key].get(root.row, False) or proven and not root.loose

    def expire(self, q):
        """What was found holds for the turn and phase, the link that resolves, or until a public event."""
        if self.phase != q.since[:2]:
            self.phase, self.in_phase, self.orders = q.since[:2], table(), defaultdict(set)
        if self.link != self.heard.resolving:
            self.link, self.in_link = self.heard.resolving, table()
        if self.since != q.since:
            self.since, self.tried, self.returned, self.walked = q.since, table(), table(), {}
