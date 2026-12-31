"""A returned prefix must not leave the old top pegged to its original slots."""

from types import SimpleNamespace as Obj
import struct
import unittest

from duelframe import Cards
from duelframe.md.view import DECK
from duelframe.md_prompts import ORDER
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.deck_order import DeckOrder
from duelframe.room.field import Card, Field
from duelframe.room.seat import Seat
from duelframe.room.tell import Teller
from duelframe.shadow import deck_order, display


class TestDeckOrder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()
        cls.ids = list(cls.cards.md)[:8]

    def sample(self, n=4, owner=0):
        # Two of the visible cards have the same printing.
        ids = self.ids[:n-1] + self.ids[:1]
        t = Teller(self.cards)
        t.me, t.field, t.out = owner, Field(1), []
        t.chain_cards[1] = (owner, 0, t.code(self.ids[-1]), 13)
        t.ChainRun(0, 257*owner, 0, 1, self.ids[-1])
        t.ChainStep(1, 257*owner, 0, 0, self.ids[-1])
        t.out.clear()
        self.rest = [Card(t.code(self.ids[-2]), 8), Card(0, 8)]
        self.top = [Card(t.code(mid), 8) for mid in ids]
        t.field.pile(owner, DECK).extend(self.rest + self.top[::-1])
        items = [dict(api="pick", args=[i], card_id=mid, own_deck_candidate=True)
                 for i, mid in enumerate(ids)]
        counts = [[0]*18 for _ in (0, 1)]
        counts[owner][DECK] = n + len(self.rest)
        counts[1-owner][DECK] = 40
        kind = n+6
        facts = dict(log_at=91, log=[], resolving=1, said=dict(text=ORDER, mix=[]),
                     ask=["RunList", owner, kind, 0])
        data = dict(me=owner, prompt="RunList", subtype=kind, counts=counts, actions=items,
                    selection=dict(min=n, max=n, count=n, multi=True, picked=[]))
        seat = Seat(self.cards, [])
        seat.teller, seat.facts, seat.now = t, facts, Obj(data=data)
        seat.standing.heard = 91
        self.seat = seat
        self.q = q = Question.__new__(Question)
        q.tell, q.now, q.facts, q.me = t, seat.now, facts, t.player(owner)
        q.actions, q.ops, q.messages = items, [0]*n, []
        q.leave = q.finish = None
        q.now.semantic = [(25, 0, t.code(mid), None, None, "pick", (i,)) for i, mid in enumerate(ids)]
        self.items = items
        self.codes = tuple(c.code for c in self.top)
        self.order = [*range(1, n), 0]
        self.marker = dict(name="DeckBottom", log_at=91, link=1, player=owner, count=n, size=n+2)
        return q

    def receipt(self, i, *, fault=None):
        s = self.seat
        prefix = self.order[:i]
        last = i == len(self.order)
        items = ([dict(api="multi", args=prefix)] if last else
                 [a for a in self.items if a["args"][0] not in prefix])
        k = 0 if last else next(j for j, v in enumerate(items) if v["args"] == [self.order[i]])
        s.now.data["selection"]["picked"] = prefix
        s.said = dict(seq=i+1, frame=dict(choices=items))
        s.seq, s.given, s.open = i+2, (i+1, k), s.standing
        event = dict(name="Submitted" if last else "Picked", request=i+1, choice=k)
        if last:
            event["receipt"] = "matched"
        if fault:
            fault(s, event)
        s.settle([event])

    def submit(self, *, fault=None):
        read = self.q.order()
        read(bytes(self.order.index(i) for i in range(len(self.order))))
        self.seat.deck_order = self.q.deck_order
        for i in range(len(self.order)+1):
            self.receipt(i, fault=fault if i == len(self.order) else None)

    def test_sort_and_confirmed_bottom_have_core_addresses_and_move_the_actual_instances(self):
        for n, owner in ((2, 0), (4, 1), (6, 0)):
            with self.subTest(n=n, owner=owner):
                q = self.sample(n, owner)
                self.submit()
                top = n+1
                expected = bytes([wire.SORT_CARD, q.me, n]) + b"".join(
                    struct.pack("<I3B", code, q.me, wire.DECK, top-i)
                    for i, code in enumerate(self.codes))
                self.assertEqual(q.messages, [expected])
                self.assertFalse(any(x.code for x in self.top))
                self.assertTrue(self.rest[0].code)
                self.seat.settle([self.marker])
                moves = self.seat.news()
                self.assertEqual(len(moves), 2*n)
                for i, index in enumerate(self.order):
                    old = (q.me, wire.DECK, top-i, 8)
                    self.assertEqual(moves[i], wire.say(wire.MOVE, "I4B4BI", 0, *old, *old, 0))
                    self.assertEqual(moves[i+n], wire.say(wire.MOVE, "I4B4BI", self.codes[index],
                                                         q.me, wire.DECK, top, 8, q.me, wire.DECK, 0, 8, 0))
                self.assertEqual(q.tell.field.pile(owner, DECK), [self.top[i] for i in reversed(self.order)] + self.rest)
                self.assertEqual(tuple(x.code for x in self.top), self.codes)
                self.seat.settle([self.marker])
                self.assertFalse(self.seat.news())

    def test_no_cross_seat_or_unproved_top(self):
        for issue in ("other", "incomplete", "changed", "moved", "partial", "text", "new link", "disabled"):
            with self.subTest(issue=issue):
                q = self.sample()
                if issue == "other": q.actions[0]["own_deck_candidate"] = False
                if issue == "incomplete": self.top[0].code = 0
                if issue == "changed": q.actions[0]["card_id"] = self.ids[-2]
                if issue == "moved": q.tell.field.pile(0, DECK).pop(0)
                if issue == "partial": q.now.data["selection"]["picked"] = [1]
                if issue == "text": q.facts["said"]["text"] += 1
                if issue == "new link": q.facts["resolving"] += 1
                if issue == "disabled": q.tell.disabled.add(1)
                self.assertIsNone(DeckOrder.read(q, list(range(4))))

    def test_no_partial_or_unacknowledged_sort_can_change_positions(self):
        for fault in (lambda s,e:e.update(name="ManualInput"), lambda s,e:e.update(choice=1),
                      lambda s,e:e.update(request=3), lambda s,e:e.update(request=True),
                      lambda s,e:s.facts.update(log_at=92),
                      lambda s,e:s.said["frame"]["choices"][0].update(args=[0, 1, 2, 3])):
            self.sample()
            self.submit(fault=fault)
            self.seat.settle([self.marker])
            self.assertEqual(tuple(x.code for x in self.top), self.codes)
            self.assertFalse(self.seat.news())

    def test_bottom_requires_same_chain_and_entire_confirmed_prefix(self):
        for key, value in (("count", 3), ("player", 1), ("link", True), ("size", 7), ("log_at", 92)):
            q = self.sample()
            self.submit()
            self.seat.news()
            with self.assertRaises(ValueError):
                self.seat.settle([dict(self.marker, **{key:value})])
            self.assertEqual(q.tell.field.pile(0, DECK), self.rest + self.top[::-1])
            self.assertFalse(self.seat.news())

    def test_shadow_proof_checks_the_permutation_and_exports_no_ids(self):
        q = self.sample()
        deck = (40, 42, 44, 46, 48, 50)
        prefix = 6, 91, 1, deck, tuple(deck[i] for i in self.order)
        physical = deck[4:] + prefix[-1]
        owner = Obj(bottom_order=None)
        events = [("DeckReset", 0, DECK, 0)]*4
        s = Obj(me=0, seat=owner, cursor=91, trail=events)
        for wrong in (deck, physical[::-1], physical[1:], physical[:2]+physical[3:]+physical[2:3]):
            s.pile = lambda *_: wrong
            deck_order.observe(s, prefix)
            self.assertIsNone(owner.bottom_order)
        s.pile = lambda *_: physical
        s.trail = events[:-1]
        deck_order.observe(s, prefix)
        self.assertIsNone(owner.bottom_order)
        s.trail = events
        deck_order.observe(s, prefix)
        self.assertEqual(display.events(dict(deck_bottom=owner.bottom_order[1:])), [self.marker])
        self.assertFalse(display.events(dict(deck_bottom=owner.bottom_order[1:], behind="unverified")))

    def test_missing_list_receipt_never_certifies_the_planned_order(self):
        self.sample()
        self.submit(fault=lambda s, e: e.pop("receipt"))
        self.seat.settle([self.marker])
        self.assertFalse(self.seat.news())
        self.assertFalse(any(x.code for x in self.top))

    def test_conflicting_control_or_invalid_evidence_cannot_be_retried(self):
        for conflict in ("Gap", "ManualInput", "SubmitError", "Stalled", "bad", "duplicate"):
            with self.subTest(conflict=conflict):
                self.sample()
                self.submit()
                self.seat.news()
                if conflict in ("bad", "duplicate"):
                    with self.assertRaises(ValueError):
                        self.seat.settle([dict(self.marker, count=5)] if conflict == "bad" else [self.marker]*2)
                else:
                    self.seat.settle([dict(name=conflict)])
                self.seat.settle([self.marker])
                self.assertFalse(self.seat.news())
                self.assertFalse(any(x.code for x in self.top))

    def test_skip_response_keeps_the_client_order_without_sort_moves(self):
        for proved in (False, True):
            q = self.sample()
            self.order = list(range(4))
            q.order()(bytes([255]))
            self.seat.deck_order = q.deck_order
            for i in range(5):
                self.receipt(i)
            self.assertFalse(self.seat.news())
            self.seat.settle([dict(name="CardUpdate")])
            if proved:
                self.seat.settle([self.marker])
                self.assertEqual(len(self.seat.news()), 4)
                self.assertEqual(q.tell.field.pile(0, DECK), self.top[::-1] + self.rest)
            else:
                self.assertFalse(any(x.code for x in self.top))

    def test_real_multi_receipt_and_terminal_delivery(self):
        from unittest.mock import Mock
        from duelframe.live.player import Frames, Player, sends
        from duelframe.live.packets import LIST

        for actual in ("matched", "advanced", "different"):
            with self.subTest(actual=actual):
                q = self.sample()
                terminal = dict(log_at=91, log=[["ChainEnd",0,0,1,self.ids[-1]], ["DuelEnd",1,1,0,0]])
                seat = Obj(events=[dict(name="Submitted", request=10, choice=0)])
                seat.request = lambda _: dict(events=list(seat.events), facts=None)
                table = Obj(seat=seat, me=0, terminal=lambda:terminal)
                plan = [dict(api="multi", args=self.order)]
                desired = sends("RunList", 10, plan[0])
                got = (desired if actual == "matched" else () if actual == "advanced"
                       else (LIST, dict(multi=True,res=list(range(4)))))
                hand = Obj(do=lambda *_:got)
                answer = Obj(answer=Mock(), finish=Mock(return_value=dict(
                    through_end=True, deck_bottom=[91,0,1,4,6])))
                out = []
                player = Player(table,answer,Frames(out.append),hand,lambda *_:None)
                request = dict(frame=dict(choices=plan,subtype=10),facts=q.facts)
                player.owed = [("answer",request,dict(row=0))]
                player.submitting = [10]
                if actual == "different":
                    player.real = lambda *_:dict(calls=[])
                player.done(("RunList",0,10,0),plan,plan,desired)
                observed = actual == "matched"
                self.assertEqual(player.order_observed, observed)
                self.assertEqual(any(e.get("receipt")=="matched" for e in seat.events), observed)
                player.end("Win",1)
                self.assertEqual(self.marker in out[0]["events"], observed)
                self.assertEqual(answer.finish.call_count, int(observed))
                self.assertEqual(out[0]["closing"],terminal)

    def test_final_receipt_precedes_a_single_result(self):
        from unittest.mock import Mock
        from duelframe.live.player import Player, Frames

        q = self.sample()
        s = self.seat
        q.order()(bytes(self.order.index(i) for i in range(4)))
        s.deck_order = q.deck_order
        for i in range(4):
            self.receipt(i)
        s.now.data["selection"]["picked"] = list(self.order)
        s.said = dict(seq=5, frame=dict(choices=[dict(api="multi", args=self.order)]))
        s.seq, s.given, s.open = 6, (5, 0), s.standing
        s.teller.lp = [8000, 0]
        s.standing.hear = Mock()
        s.standing.reader = Mock()
        s.standing.convert = Mock()
        end = wire.say(wire.CHAIN_END)
        s.teller.hear = Mock(return_value=[end])
        terminal = dict(log_at=91, log=[["ChainEnd",0,0,1,self.ids[-1]], ["DuelEnd",1,1,0,0]])
        seat = Obj(events=[dict(name="Submitted", request=5, choice=0, receipt="matched")])
        seat.request = lambda _: dict(events=list(seat.events), facts=None, armed=False,
                                       frame=dict(board=dict(my_player=0, lp=[8000, 0]), choices=[]))
        out = []
        follower = Obj(finish=Mock(return_value=dict(through_end=True,deck_bottom=[91,0,1,4,6])))
        player = Player(Obj(seat=seat, terminal=lambda:terminal),follower,Frames(out.append),Mock())
        player.order_observed = True
        player.end("Win",1)
        final, = out
        outcome, = [e for e in final["events"] if e["name"] == "Outcome"]
        messages = s.final_messages(final, outcome)
        self.assertEqual([m[0] for m in messages], [wire.MOVE]*8 + [wire.CHAIN_END,wire.WIN])
        self.assertEqual([struct.unpack_from("<I", m, 1)[0] for m in messages[4:8]],
                         [self.codes[i] for i in self.order])
        self.assertFalse(s.news())
        follower.finish.assert_called_once_with(terminal)
