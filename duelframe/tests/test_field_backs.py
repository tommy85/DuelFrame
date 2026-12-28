"""A public field position does not reveal the opponent's card."""
import struct
from types import SimpleNamespace
import unittest

from duelframe import Cards
from duelframe.md.request import Reader, Unclear, POSITIONS
from duelframe.room.ask import Question
from duelframe.shadow.shadow import Shadow
from duelframe.room.field import Field
from duelframe.room.tell import Teller
from duelframe.room import wire


class FieldBack(unittest.TestCase):
    def setUp(self):
        self.cards = Cards.load()
        self.reader = Reader(self.cards)
        self.board = SimpleNamespace(me=0, refs={(1, 9, 0): 1}, codes={(1, 9, 0): 0},
                                     rows=[[0]*5 + [POSITIONS.index(8)]])
        self.target = dict(api="pick", args=[3], card_id=0, text_id=0, candidate_pile=[1, 9])

    def test_opponent_back_keeps_the_spell_zone_and_anonymous_wire_code(self):
        action, = self.reader.backs([self.target], self.board, set())
        self.assertEqual(action["candidate_slot"], [1, 9, 0])
        self.assertNotIn("candidate_slot", self.target)
        q = Question.__new__(Question)
        q.tell = Teller(self.cards)
        q.tell.field, q.tell.me, q.me = Field(0), 0, 0
        q.tell.slots = {(1, 9, 0): (1, wire.SZONE, 2, wire.CLOSED)}
        q.facts, q.places, q.actions = {}, {}, [action]
        q.now = SimpleNamespace(semantic=[(15, 0, 0, None, tuple(action["candidate_slot"]), "pick", (3,))])
        self.assertEqual(q.shown(q.listing([0])), struct.pack("<I4B", 0, 1, wire.SZONE, 2, wire.CLOSED))

    def test_conflicting_repeated_and_already_selected_locations_are_not_bound(self):
        for rows, taken in (([self.target]*2, set()), ([self.target], {(1, 9, 0)}),
                            ([self.target, dict(self.target, candidate_slot=[1, 9, 0])], set()),
                            ([dict(self.target, candidate_pile=[1, 4])], set())):
            with self.assertRaises(Unclear):
                self.reader.backs(rows, self.board, taken)
        self.board.codes[1, 9, 0] = 77
        with self.assertRaises(Unclear):
            self.reader.backs([self.target], self.board, set())
        self.board.codes[1, 9, 0] = 0
        self.board.rows[0][5] = POSITIONS.index(1)
        with self.assertRaises(Unclear):
            self.reader.backs([self.target], self.board, set())

    def test_a_named_location_is_reserved_before_anonymous_banished_cards(self):
        for i in range(2):
            self.board.refs[1, 17, i] = i + 2
            self.board.rows.append(list(self.board.rows[0]))
            self.board.codes[1, 17, i] = 0
        hidden = dict(self.target, candidate_pile=[1, 17])
        fixed = dict(hidden, candidate_slot=[1, 17, 0])
        for rows in ([fixed, hidden], [hidden, fixed]):
            bound = self.reader.backs(rows, self.board, set())
            self.assertEqual({tuple(row["candidate_slot"]) for row in bound}, {(1, 17, 0), (1, 17, 1)})

    def test_shadow_resolves_my_card_from_the_position_of_the_immediate_exit(self):
        s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor = 1, 0, 0
        s.want = [["CardMove", 0, 19, 91, 17]]
        s.card = lambda uid: 17
        s.uid = lambda p, z, i: 83
        offered = [(17, 43, 3), (0, 83, 9)]
        self.assertEqual(s.chosen(offered, s.want, [83]), [1])
        self.assertEqual(offered[1][0], 0)

    def test_does_not_assign_an_identity_to_a_hand_or_a_deck(self):
        for pile in ([1, 13], [1, 14], [1, 15], [0, 9]):
            row = dict(self.target, candidate_pile=pile)
            self.assertEqual(self.reader.backs([row], self.board, set()), [row])
