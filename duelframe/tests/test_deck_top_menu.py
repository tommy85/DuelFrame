"""Deck-top selection is ordered, even when two revealed names match."""

from types import SimpleNamespace
import struct
import unittest
from unittest.mock import patch

from duelframe import Cards
from duelframe.md.view import BANISHED,DECK
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Card,Field
from duelframe.room.selection import TopMenu
from duelframe.room.seat import Seat
from duelframe.room.tell import Teller


class OrderedTop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def scene(self, me=0, owner=1, first=0):
        t = Teller(self.cards)
        t.me,t.field,t.out = me,Field(first),[]
        t.board = dict(counts=[[0]*18 for _ in (0,1)],turn_player=1-owner,my_player=me)
        t.board["counts"][owner][DECK] = 7
        t.field.pile(owner,DECK).extend(Card(0,8) for _ in range(7))
        ids = [14927,19049,11851,19049]
        names = [t.code(i) for i in ids]
        self.assertTrue(all(names))
        self.actor = (1-owner)*257
        t.chain_cards[1] = (1-owner,0,t.code(17770),13)
        t.ChainRun(0,self.actor,0,1,17770)
        t.ChainStep(1,self.actor,0,0,17770)
        t.out.clear()
        self.locks = [["CardLockon",owner,i<<8|DECK,2,mid] for i,mid in enumerate(ids)]
        self.top = tuple(reversed(t.field.pile(owner,DECK)))[:4]
        side = t.player(owner)
        self.shown = bytes([wire.CONFIRM_DECKTOP,side,4])+b"".join(
            struct.pack("<I3B",code,side,wire.DECK,6-i) for i,code in enumerate(names))
        self.menu = bytes([wire.SELECT_CARD,1-side,0,1,1,4])+b"".join(
            struct.pack("<I4B",0,side,wire.DECK,6-i,8) for i in range(4))
        q = Question.__new__(Question)
        q.tell,q.me,q.messages,q.places = t,t.player(me),[],{}
        q.frame = dict(context=[0],aux=[0]*256,msg=15)
        q.facts = dict(ask=["RunList",me,6,0],resolving=1)
        q.actions = [dict(api="list",args=[i],own_deck_candidate=False) for i in range(4)]
        q.ops,q.finish,q.leave = [0]*4,None,None
        q.convert = SimpleNamespace(going=False,limit=False)
        q.now = SimpleNamespace(pendulum=False,
            data=dict(selection=dict(count=4,min=1,max=1,picked=[],multi=False)),
            semantic=[(15,0,c,None,None,"list",(i,)) for i,c in enumerate(names)])
        q.hint = lambda:503
        if me != owner:
            t.rows = self.locks[:]
            t.CardLockon(0,*t.rows[0][1:])
            self.assertEqual(t.out,[self.shown])
        return t,q

    def outcome(self,t,i):
        owner = self.locks[0][1]
        card = self.locks[i][4] if t.me == owner else 0
        return [self.locks[i],["CardMove",0,1 << 14|DECK << 1|owner,BANISHED << 1|owner,card],
                ["ChainEnd",self.actor,0,1,17770]]

    def submit(self,q,i,events=None):
        seat = Seat(self.cards,[])
        q.read = q.cards()
        seat.teller,seat.open,seat.asked = q.tell,seat.stand(),q
        seat.said = dict(seq=195,frame=dict(choices=q.actions))
        def take(k):
            seat.given = 195,k
            return k
        seat.take = take
        self.assertEqual(seat.answered(bytes([1,i])),i)
        self.assertIsNone(q.tell.top_choice)
        seat.seq = 196
        seat.settle([dict(name="Submitted",request=195,choice=i)] if events is None else events)
        return seat

    def test_one_display_choices_in_draw_order_and_one_positioned_move(self):
        for owner in (0,1):
            for first in (0,1):
                for i in range(4):
                    for me in (owner,1-owner):
                        with self.subTest(owner=owner,first=first,index=i,me=me):
                            t,q = self.scene(me,owner,first)
                            if me != owner:
                                self.submit(q,i)
                                self.assertEqual(q.messages,[wire.say(wire.HINT,"2BI",3,q.me,503),self.menu])
                                self.assertEqual(t.top_choice,i)
                            t.rows = (self.locks if me == owner else [])+self.outcome(t,i)
                            t.CardLockon(0,*t.rows[0][1:])
                            self.assertEqual(t.skip,len(t.rows)-1)
                            self.assertEqual([m[0] for m in t.out],[wire.CONFIRM_DECKTOP,wire.MOVE])
                            self.assertEqual(t.out[0],self.shown)
                            self.assertIs(t.field.pile(owner,BANISHED)[0],self.top[i])
                            side = t.player(owner)
                            code = self.top[i].code if me == owner else 0
                            expected = struct.pack("<BI4B4B",wire.MOVE,code,side,wire.DECK,6-i,8,
                                                   side,wire.REMOVED,0,wire.CLOSED)
                            self.assertEqual(t.out[1][:-4],expected)

    def test_returned_card_in_ordered_top_display_keeps_its_position(self):
        for me in (0,1):
            for selected in (0,3):
                with self.subTest(me=me,selected=selected):
                    t,q = self.scene(me,0)
                    self.top[0].position = wire.CLOSED
                    if me:
                        self.submit(q,selected)
                        self.assertEqual(q.messages[-1],self.menu[:13]+bytes([wire.CLOSED])+self.menu[14:])
                    t.rows = ([] if me else self.locks)+self.outcome(t,selected)
                    t.CardLockon(0,*t.rows[0][1:])
                    self.assertIs(t.field.pile(0,BANISHED)[0],self.top[selected])
                    self.assertEqual([m[0] for m in t.out],[wire.CONFIRM_DECKTOP,wire.MOVE])
                    self.assertEqual(t.out[1][8],wire.CLOSED if selected == 0 else 8)

    def test_face_up_or_invalid_card_cannot_bind_a_hidden_top_selection(self):
        for position in (0,1,4,5,9):
            t,q = self.scene()
            self.top[0].position = position
            self.assertIsNone(TopMenu.read(q,range(4),q.now.data["selection"]))

    def test_neither_an_unordered_group_nor_a_partial_menu_can_name_a_position(self):
        for issue in ("ordinary","other zone","other seat","missing","same slot","order","prior move",
                      "masked","count","already chosen","own","disabled","later","ambiguous","other link"):
            with self.subTest(issue=issue):
                t,q = self.scene()
                if issue == "ordinary": t.out[-1] = bytes([wire.CONFIRM_CARDS])+self.shown[1:]
                if issue == "other zone": q.actions[0]["candidate_pile"] = [1,14]
                if issue == "other seat": q.facts["ask"][1] = 1
                if issue == "missing": t.rows.pop()
                if issue == "same slot": t.rows[1][2] = t.rows[3][2]
                if issue == "order": q.now.semantic.reverse()
                if issue == "prior move": t.field.pile(1,DECK).pop()
                if issue == "masked": t.rows[0][4] = 0
                if issue == "count": q.now.data["selection"]["count"] = 3
                if issue == "already chosen":q.now.data["selection"]["picked"] = [2]
                if issue == "own": q.actions[0]["own_deck_candidate"] = True
                if issue == "disabled": t.disabled.add(1)
                if issue == "later": t.out.append(bytes([wire.SHUFFLE_DECK,1]))
                if issue == "ambiguous": q.actions[1]["args"] = [3]
                if issue == "other link": t.applied_link = 2
                self.assertIsNone(TopMenu.read(q,range(4),q.now.data["selection"]))

    def test_only_an_immediate_matching_public_mark_can_bind_the_exit(self):
        for issue in ("wrong copy","wrong source","different card","other link","zone","uncovered",
                      "no link","shuffle","old order","no menu","different action","negated"):
            with self.subTest(issue=issue):
                t,q = self.scene()
                self.submit(q,1)
                t.rows = self.outcome(t,1)
                k = 0
                if issue == "wrong copy": t.rows[0][2] = 4 << 8 | DECK
                if issue == "wrong source": t.rows[-1][4] = 19049
                if issue == "different card": t.rows[0][4] = 11851
                if issue == "other link": t.rows[-1][3] = 2
                if issue == "zone": t.rows[1][3] ^= 2
                if issue == "uncovered": t.rows[1][3] |= 1 << 14
                if issue == "no link": t.rows.pop()
                if issue == "shuffle":
                    t.rows.insert(0,["DeckShuffle",1,0,0,0])
                    k = 1
                if issue == "old order":
                    pile = t.field.pile(1,DECK)
                    pile[3],pile[5] = pile[5],pile[3]
                if issue == "no menu": t.top_menu = None
                if issue == "different action": t.rows[1][1] = 1 << 16
                if issue == "negated": t.negated.add(1)
                if issue == "no menu":
                    self.assertIsNone(TopMenu.departure(t,k,[t.rows[k]]))
                    continue
                with self.assertRaisesRegex(ValueError,"deck-top"):
                    t.CardLockon(k,*t.rows[k][1:])
                self.assertEqual(t.out,[self.shown])
                self.assertFalse(t.field.pile(1,BANISHED))

    def test_a_same_name_at_another_valid_depth_is_not_the_receipt(self):
        for evidence in (None, [], [dict(name="ManualInput")],
                         [dict(name="Submitted",request=195,choice=3)],
                         [dict(name="Picked",request=195,choice=1)]):
            t,q = self.scene()
            self.submit(q,1,evidence)
            t.rows = self.outcome(t,3 if evidence is None else 1)
            with self.assertRaisesRegex(ValueError,"deck-top"):
                t.CardLockon(0,*t.rows[0][1:])
            self.assertEqual(t.out,[self.shown])
            self.assertEqual(tuple(reversed(t.field.pile(1,DECK)))[:4],self.top)
            self.assertFalse(t.field.pile(1,BANISHED))

    def test_independent_display_of_the_other_deck_ends_the_old_binding(self):
        t,q = self.scene()
        self.submit(q,1)
        t.field.pile(0,DECK).append(Card(0,8))
        t.rows = [["CardLockon",0,DECK,2,11851]]
        t.CardLockon(0,*t.rows[0][1:])
        self.assertIsNone(t.top_menu)
        self.assertIsNone(t.top_choice)
        self.assertEqual(t.out,[self.shown,wire.say(wire.CONFIRM_DECKTOP,"2BI3B",0,1,t.code(11851),0,1,0)])
        self.assertFalse(t.field.pile(1,BANISHED))
        self.assertEqual(tuple(reversed(t.field.pile(1,DECK)))[:4],self.top)

    def test_idle_retransmission_preserves_only_the_open_selection(self):
        for idle in ([],[(("Idle",0,0,0,0),None)]):
            for accepted in (False,True):
                t,q = self.scene()
                self.submit(q,1,None if accepted else [])
                with patch.object(t,"early"),patch.object(t,"refresh"):
                    t.hear(idle,0,q.facts,t.board)
                self.assertEqual(t.out,[])
                if accepted:
                    self.assertIsNone(TopMenu.read(q,range(4),q.now.data["selection"]))
                else:
                    q.messages.clear()
                    q.cards()
                    self.assertEqual(q.messages,[wire.say(wire.HINT,"2BI",3,q.me,503),self.menu])
                    with patch.dict(q.facts,resolving=2):
                        self.assertIsNone(TopMenu.read(q,range(4),q.now.data["selection"]))
