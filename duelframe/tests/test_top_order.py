"""The order of exposed cards can constrain our own local pile."""
from types import SimpleNamespace
import unittest

from duelframe.shadow import base, engine
from duelframe.shadow.shadow import Shadow


class Ordering(unittest.TestCase):
    def test_complete_top_order_including_one_and_six_requires_the_local_reveal(self):
        s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor, s.next, s.book = 1, 0, 0, 0, None
        s.public = SimpleNamespace(shown={base.DECK: [{}, {}]})
        s.want, s.stay = [], {}
        s.card, s.first = lambda uid: uid+20, lambda c:c
        s.pile = lambda p,z:deck.copy()
        def exchange(p,z,i,j,point):
            deck[i],deck[j] = deck[j],deck[i]
        s.exchange = exchange
        for count in (1, 6, 8):
            target = list(range(9,9-count,-1))
            for text, kind, expected in ((245,count+6,target),(245,count+7,None),(94,count+6,None),(245,39,None)):
                deck = list(range(1,11))
                choices = [dict(api="pick", args=[i], card_id=s.card(u), own_deck_candidate=True)
                           for i,u in enumerate(target)]
                frame = dict(selection=dict(multi=True,min=count,max=count,count=count,picked=[]),choices=choices)
                s.asked = [dict(ask=["RunList", 1, kind, 0], end=0, said=[dict(frame=frame,facts=dict(said=dict(text=text)))])]
                s.rig(1)
                self.assertEqual(deck[:count], expected or list(range(1,count+1)))

    def test_invalid_order_cannot_partially_move_other_cards(self):
        s = Shadow.__new__(Shadow)
        s.me, s.him, s.cursor, s.next, s.book = 1, 0, 0, 0, None
        s.public = SimpleNamespace(shown={base.DECK: [{}, {}]})
        s.want, s.stay = [], {}
        s.card, s.first = lambda uid: uid+20, lambda c:26 if c==126 else c
        s.pile = lambda p,z:list(range(1,7))
        s.exchange = lambda *args:self.fail("cannot change a partially verified group")
        for k, n, text in ((12,6,245),(8,2,94),(9,3,94),(10,6,245),(11,6,245),(13,7,245)):
            for bad in (None, 0, False, 26, 126) if k == 12 else (21,):
                rows = [dict(api="pick",args=[i],card_id=26-i,own_deck_candidate=True) for i in range(n)]
                if bad is None:
                    rows[-1].pop("card_id")
                else:
                    rows[-1]["card_id"] = bad
                frame = dict(selection=dict(multi=True,min=n,max=n,count=n,picked=[]),choices=rows)
                s.asked = [dict(ask=["RunList",1,k,0], end=0, said=[dict(frame=frame,facts=dict(said=dict(text=text)))])]
                s.rig(1)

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
