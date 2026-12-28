"""Read-only inspections must reach the seat before the next choice."""
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Field, Card
from duelframe.room.seat import Standing
from duelframe.room.tell import Teller
from duelframe.shadow import engine


class Displays(unittest.TestCase):
    def setUp(self):
        self.cards = Cards.load()
        s = self.s = engine.Seat.__new__(engine.Seat)
        s.public = SimpleNamespace(resolving=1, chain=[dict(player=0, number=1, state=1, card=18196)])
        s.told, s.log, s.me, s.events = 5, [["ChainStep", 0, 8, 0, 18196]], 0, []
        s.e = Mock(return_value=3)
        self.group = s.e.list.return_value = dict(min=0, max=0, multi=False,
            items=[[m, 101+2*i, engine.EXTRA, 0, 0x8810, 0] for i, m in enumerate((11263, 4386, 11263))])

    def test_visible_full_group_only_and_no_instance_numbers(self):
        self.s.displayed_list(1, 1)
        self.assertEqual(self.s.events, [dict(name="CardsShown", player=1, zone=engine.EXTRA, link=1,
                                             cards=[4386, 11263, 11263], log_at=6)])
        self.s.e.card.assert_not_called()
        self.s.e.assert_called_once_with("DuelGetCardNum", 1, engine.EXTRA)
        self.s.events = []
        for i, v in ((0, 0), (1, 101), (1, 102), (2, engine.HAND), (4, 0x8011)):
            item = self.group["items"][1]
            old, item[i] = item[i], v
            self.s.displayed_list(1, 1)
            item[i] = old
        self.group["max"] = 1
        self.s.displayed_list(1, 1)
        self.group["max"] = 0
        self.s.e.return_value = 4
        self.s.displayed_list(1, 1)
        self.assertFalse(self.s.events)

    def test_main_deck_list_is_private_and_has_no_top_card(self):
        self.group["items"] = [[m, 2*i+2, engine.DECK, 0, 0x804, 0]
                              for i, m in enumerate((7788, 4028, 7788))]
        self.s.me = 1
        self.s.displayed_list(0, 5)
        self.s.e.list.assert_not_called()
        self.s.me = 0
        self.s.displayed_list(0, 5)
        self.assertEqual(self.s.events[0]["cards"], [4028, 7788, 7788])
        for viewer in [0, 1]:
            t, rows = self.teller(viewer, engine.DECK)
            t.ListDisplay(1, *rows[1][1:])
            self.assertEqual([m[0] for m in t.out], [] if viewer else [wire.CONFIRM_CARDS])
            self.assertEqual([c.code for c in t.field.pile(0, engine.DECK)], [0]*3)

    def teller(self, viewer, zone):
        state = Standing(self.cards)
        state.displayed(self.s.events[0])
        state.displayed(self.s.events[0])
        rows = state.conversion_rows(5, [*self.s.log, ["ChainEnd", 0, 8, 1, 18196]])
        self.assertEqual([r[0] for r in rows], ["ChainStep", "ListDisplay", "ListDisplay", "ListDisplay", "ChainEnd"])
        state.displayed(self.s.events[0])
        self.assertEqual(state.conversion_rows(7, []), [])
        t = Teller(self.cards)
        t.me, t.field, t.out, t.rows = viewer, Field(0), [], rows
        t.resolving, t.running_link = 1, (0, 8, t.code(18196))
        t.field.pile(int(zone == engine.EXTRA), zone).extend(Card() for _ in range(3))
        return t, rows

    def test_extra_list_precedes_choice_without_repeating_for_the_candidates(self):
        self.s.displayed_list(1, 1)
        t, rows = self.teller(0, engine.EXTRA)
        t.ListDisplay(1, *rows[1][1:])
        self.assertEqual(t.out[0][:4], bytes([31, 0, 0, 3]))
        shown = list(struct.iter_unpack("<I3B", t.out[0][4:]))
        self.assertEqual([item[0] for item in shown], sorted(t.code(c) for c in self.s.events[0]["cards"]))
        self.assertEqual([x.code for x in t.field.pile(1, engine.EXTRA)], [c[0] for c in shown])
        q = SimpleNamespace(tell=t, me=0, say=Mock())
        Question.confirm(q, [(*item, 8) for item in shown[:2]])
        q.say.assert_not_called()
        t.resolving = 2
        Question.confirm(q, [(*shown[0], 8)])
        q.say.assert_called_once()

    def test_displays_and_notices_keep_arrival_order_at_the_same_offset(self):
        self.s.displayed_list(1, 1)
        for first in (False, True):
            s = Standing(self.cards)
            event = dict(log_at=6, entry=7, card_id=11263)
            if first:
                s.missed(event)
            s.displayed(self.s.events[0])
            s.missed(event)
            rows = s.conversion_rows(6, [])
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0 if first else -1][0], "MissedEffect")
            self.assertEqual([r[4] for r in rows if r[0]=="ListDisplay"], [4386, 11263, 11263])

    def test_wrong_recipient_or_unresolved_chain_cannot_disclose_a_list(self):
        for player, state in ((1, 1), (0, 0), (0, 2)):
            self.s.public.chain[0].update(player=player, state=state)
            self.s.displayed_list(1, 1)
        self.assertFalse(self.s.events)
        self.s.e.list.assert_not_called()
