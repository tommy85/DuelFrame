"""A displayed missed trigger belongs to exactly one seat and does not ask for input."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Seat, Standing
from duelframe.room.tell import Teller
from duelframe.shadow.engine import Seat as Capture, GRAVE, BANISHED


class Visible:
    def __init__(self, me, cards):
        self.me, self.cards = me, cards

    def __call__(self, name, player, zone, i=None):
        assert player == self.me and (zone < 13 or zone in (GRAVE, BANISHED))
        group = self.cards.get(zone, [])
        if name == "DuelGetCardNum":
            return len(group)
        if name == "DuelGetCardUniqueID":
            assert group[i][1]
            return group[i][0]
        if name == "DuelGetCardFace":
            return int(group[i][1])
        raise AssertionError(name)

    def card(self, uid):
        return 7788


class MissedEffect(unittest.TestCase):
    def notice(self, me, who, cards, text=263):
        public = SimpleNamespace(told=[], said=dict(text=1, mix=[[1, text], [5, 7788]]))
        seat = Capture(Visible(me, cards), public, me, "fixture")
        seat.pile_entry = {80: 1, 90: 2}
        seat.event("RunDialog", 0, 1, 0, who)
        return [e for e in seat.events if e["name"] == "MissedEffect"]

    def test_public_arrival_no_uid_no_opponent_information(self):
        for me in (0, 1):
            notice = self.notice(me, me, {GRAVE: [(80, True)]})
            self.assertEqual(notice, [dict(name="MissedEffect", card_id=7788, entry=1, log_at=0)])
            self.assertFalse(self.notice(me, 1-me, {GRAVE: [(80, True)]}))
            self.assertFalse(self.notice(me, me, {GRAVE: [(80, True)]}, text=264))
            self.assertFalse(self.notice(me, me, {GRAVE: [(80, True), (90, True)]}))
            self.assertFalse(self.notice(me, me, {BANISHED: [(80, False)]}))
            self.assertFalse(self.notice(me, me, {GRAVE: [(70, True)]}))

    def test_unarmed_frame_retains_the_notice_for_the_next_decision(self):
        seat = Seat(Cards.load(), [89631139]*40)
        notice = self.notice(0, 0, {GRAVE: [(80, True)]})
        self.assertIsNone(seat.hear(dict(seq=1, armed=False, events=notice, facts=None)))
        self.assertEqual(seat.standing.pending_notices, {(0, 1): 7788})
        self.assertEqual(seat.news(), [])
        with self.assertRaises(ValueError):
            seat.settle([dict(notice[0], card_id=3801)])

    def test_location_is_verified_and_a_repeated_dialog_is_not_another_notice(self):
        for me in (0, 1):
            t = Teller(Cards.load())
            t.field, t.turn, t.phase = Field(0), 0, 4
            t.field.pile(me, GRAVE).append(Card(46239604, wire.OPEN, arrival=1))
            board = dict(my_player=me)
            t.refresh = t.early = Mock()
            facts = dict(hand=[], extra=[], field=[], resolving=0)
            t.out, t.me = [], me
            t.MissedEffect(0, 0, 1, 0, 3801)
            self.assertEqual(t.out, [])
            row = (["MissedEffect", 0, 1, 0, 7788], None)
            self.assertEqual(t.hear([row], 0, facts, dict(my_player=1-me)), [])
            self.assertEqual(t.hear([row], 1, facts, board),
                             [bytes.fromhex("78" + ("01" if me else "00") + "100005748fc102")])
            self.assertEqual(t.hear([row], 1, facts, board), [])

    def test_move_and_notice_in_one_interval_use_the_move_address(self):
        t = Teller(Cards.load())
        t.field, t.turn, t.phase = Field(0), 0, 4
        t.field.zones[0, wire.MZONE, 2] = Card(46239604, 1)
        row = ["CardMove", 8 << 16, 1 << 14 | 2 << 1, 1 << 14 | GRAVE << 1, 7788]
        out = t.hear([(row, None), (["MissedEffect", 0, 1, 0, 7788], None)], 0, {}, dict(my_player=0), final=True)
        self.assertEqual([m[0] for m in out], [wire.MOVE, wire.MISSED_EFFECT])
        self.assertEqual(out[-1].hex(), "7800100005748fc102")

    def test_public_boundary_after_an_exit_and_separate_notices_for_the_same_arrival(self):
        cards = Cards.load()
        s = Standing(cards)
        t = Teller(cards)
        t.field = Field(0)
        t.field.pile(0, GRAVE).extend([Card(89631139, wire.OPEN, arrival=1),
                                      Card(46239604, wire.OPEN, arrival=2)])
        move = ["CardMove", 0, 1 << 14 | GRAVE << 1, 1 << 14 | BANISHED << 1, 3801]
        event = dict(log_at=11, entry=2, card_id=7788)
        s.missed(event)
        s.missed(event)
        s.missed(dict(event, log_at=12))
        log = s.conversion_rows(10, [move, ["ChainStep", 0, 0, 0, 0]])
        self.assertEqual([r[0] for r in log], ["CardMove", "MissedEffect", "ChainStep", "MissedEffect"])
        out = t.hear([(r, None) for r in log], 0, {}, dict(my_player=0), final=True)
        self.assertEqual([m[0] for m in out], [wire.MOVE, wire.MISSED_EFFECT, wire.MISSED_EFFECT])
        self.assertEqual(out[-1], out[-2])
        self.assertEqual(out[-1].hex(), "7800100005748fc102")
        s.missed(event)
        self.assertEqual(s.conversion_rows(12, []), [])
