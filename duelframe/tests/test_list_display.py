"""Read-only inspections must reach the seat before the next choice."""
from collections import Counter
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
from duelframe.shadow import engine, extra
from duelframe.shadow.base import Lost


class Displays(unittest.TestCase):
    def setUp(self):
        self.cards = Cards.load()
        s = self.s = engine.Seat.__new__(engine.Seat)
        s.inspections = []
        s.public = SimpleNamespace(resolving=1, chain=[dict(player=0, number=1, state=1, card=18196)])
        s.told, s.log, s.me, s.events = 5, [["ChainStep", 0, 8, 0, 18196]], 0, []
        s.e = Mock(return_value=3)
        self.group = s.e.list.return_value = dict(min=0, max=0, multi=False,
            items=[[m, 101+2*i, engine.EXTRA, 0, 0x8810, 0] for i, m in enumerate((11263, 4386, 11263))])

    def test_visible_full_group_only_and_no_instance_numbers(self):
        self.s.displayed_list(1, 1)
        self.assertEqual(self.s.events, [dict(name="CardsShown", player=1, zone=engine.EXTRA, link=1,
                                             cards=[4386, 11263, 11263], log_at=6)])
        self.assertEqual(self.s.inspections, [[6, 1, 1, [4386,11263,11263]]])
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
        self.assertFalse(self.s.inspections)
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

    def inspection(self):
        s = self.s
        s.displayed_list(1, 1)
        s.cursor, s.him = 6, 1
        s.public.shown = {engine.EXTRA: ({},{})}
        s.waiting = ("RunList", 1, engine.FUSION_DISPLAY, 0, 1)
        s.e.return_value = 0
        s.pile = lambda p,z:[105,101,103]
        s.names = {101:4386,103:9601,105:9601}
        s.shown, s.held = {101:4386}, set()
        s.stay, s.excluded = {}, {}
        s.real = lambda u:0
        s.card, s.name = s.names.get, s.names.__setitem__
        s.stats = Counter()
        s.asked, s.next, s.seat = [], 0, SimpleNamespace(verified_inspections=set())
        s.received, s.inspections = s.inspections, {}
        extra.register(s, s.received, 3, 6)
        return s

    def test_complete_disclosure_precedes_the_next_dialog_without_using_extra_order(self):
        s = self.inspection()
        extra.inspected(s)
        self.assertEqual(s.names, {101:4386,103:11263,105:11263})
        self.assertEqual(s.shown, s.names)
        self.assertEqual(s.pile(1,engine.EXTRA), [105,101,103])
        self.assertEqual(s.stats["public Extra Deck inspections"],1)

    def test_skipping_the_display_or_reusing_another_receipt_is_rejected(self):
        s = self.inspection()
        question = dict(said=[dict(facts=dict(inspections=s.received))])
        with self.assertRaises(Lost):
            extra.verify(s,question)
        extra.inspected(s)
        extra.verify(s,question)
        s.next = 1
        with self.assertRaises(Lost):
            extra.verify(s,question)
        s.next = 0
        s.seat.verified_inspections.clear()
        with self.assertRaises(Lost):
            extra.verify(s,question)
        extra.inspected(s)
        extra.verify(s,question)

    def test_reserved_slots_prevent_any_changes_even_if_seen_last(self):
        for record in ("stay", "excluded", "held"):
            with self.subTest(record=record):
                self.setUp()
                s = self.inspection()
                if record == "stay":
                    s.stay[103] = s.cursor
                elif record == "excluded":
                    s.excluded[s.cursor,103] = {11263}
                else:
                    s.held.add(103)
                names, shown = s.names.copy(), s.shown.copy()
                with self.assertRaises(Lost):
                    extra.inspected(s)
                self.assertEqual((s.names, s.shown), (names, shown))

    def test_missing_disclosure_or_wrong_display_cannot_name_anonymous_slots(self):
        s = self.inspection()
        saved = s.names.copy()
        s.cursor = 5
        extra.inspected(s)
        self.assertEqual(s.names, saved)
        s.cursor = 6
        for obj,key,value in ((s.public.chain[0],"state",0), (s.public.chain[0],"player",1),
                              (self.group,"max",1), (self.group["items"][1],1,101), (self.group["items"][1],0,0),
                              (self.group["items"][1],2,engine.DECK), (s.shown,101,99),
                              (s.inspections,(0,6,1),(4386,11263))):
            with self.subTest(key=key,value=value):
                old, obj[key] = obj[key], value
                with self.assertRaises(Lost):
                    extra.inspected(s)
                self.assertEqual(s.names,saved)
                obj[key] = old
        for row in ([2,1,1,[4386]], [7,1,1,[4386]], [5,0,1,[4386]], [6,1,1,[11263]],
                    [5,1,1,[11263,4386]], [5,1,True,[4386]], [5,1,1,[0]], [5,1,1,[]]):
            with self.assertRaises(ValueError):
                extra.register(s,[row],3,6)
