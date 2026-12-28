"""The order of exposed cards can constrain our own local pile."""
from types import SimpleNamespace
import unittest

from duelframe.shadow import base, engine
from duelframe.shadow.shadow import Shadow


class Ordering(unittest.TestCase):
    def test_extra_deck_inspection_cannot_submit_an_input(self):
        s = engine.Seat.__new__(engine.Seat)
        items = dict(min=0, max=0, multi=False, items=[[11, 99, base.EXTRA, 0, 34832, 0]])
        s.e = SimpleNamespace(list=lambda: items)
        self.assertIsNone(s.list(1, self.fail))
        self.assertEqual(engine.acknowledge("RunList", 1, 1), [])
        e = engine.Engine.__new__(engine.Engine)
        e.list = s.e.list
        e.waiting = ("RunList", 1, 1, 0, 1)
        for k in ("min", "max", "multi"):
            items[k] = 1
            with self.assertRaisesRegex(ValueError, "selectable"):
                s.list(1, self.fail)
            with self.assertRaisesRegex(ValueError, "selectable"):
                e.respond(e.waiting, [])
            self.assertIsNotNone(e.waiting)
            items[k] = 0
        e.respond(e.waiting, [])
        self.assertIsNone(e.waiting)

    def test_ordering_a_private_excavation_is_evidence_only_for_our_own_top_cards(self):
        s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor, s.next, s.book = 0, 1, 0, 0, None
        s.public = SimpleNamespace(shown={base.DECK: [{}, {}]})
        s.want, s.stay = [], {}
        s.card, s.first = lambda uid: uid + 100, lambda c: c
        s.pile = lambda p, z: deck.copy()
        def exchange(p, z, i, j, point):
            deck[i], deck[j] = deck[j], deck[i]
        s.exchange = exchange
        for player, text, own, seat, picked, expected in (
                (0, 245, True, 0, [], [3, 1]), (1, 245, True, 0, [], [1, 2]),
                (0, 9, True, 0, [], [1, 2]), (0, 245, False, 0, [], [1, 2]),
                (0, 245, True, 1, [], [1, 2]), (0, 245, True, 0, [0], [1, 2])):
            deck = [1, 2, 3, 4]
            frame = dict(choices=[dict(api="pick", args=[i], card_id=k, own_deck_candidate=own)
                                  for i, k in enumerate((103, 101), len(picked))],
                         selection=dict(multi=True, min=2, max=2, count=2+len(picked), picked=picked))
            for kind in (10, 11):
                deck[:] = [1, 2, 3, 4]
                s.asked = [dict(ask=["RunList", seat, kind, 0], end=0,
                                said=[dict(frame=frame, facts=dict(said=dict(text=text)))])]
                s.rig(player)
                self.assertEqual(deck[:2], expected)
