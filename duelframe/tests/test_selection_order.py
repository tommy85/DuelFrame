"""Compare a selection packet and its reverse mapping to native card order."""
from types import SimpleNamespace
import unittest

from duelframe.room import wire
from duelframe.room.ask import Question, Step
from duelframe.room.field import Card, Field
from duelframe.room.selection import ordered
from duelframe.room.tell import Teller
from duelframe.shadow.engine import GRAVE


class NativeChoices(unittest.TestCase):
    def question(self, cards, me=0, turn=0, first=0, *, multi=False, maximum=1):
        q = Question.__new__(Question)
        n = len(cards)
        q.me = me
        q.tell = SimpleNamespace(player=lambda p: p ^ first, board=dict(turn_player=turn),
                                 cards=SimpleNamespace(art={}, stats={}), code=lambda x:x)
        q.listing = lambda rows: [cards[k] for k in rows]
        q.actions = [dict(api="pick" if multi else "list",args=[k]) for k in range(n)]
        q.now = SimpleNamespace(data=dict(prompt="RunList", selection=dict(min=1,max=maximum,multi=multi)),
                                pendulum=None, chosen=[], before=0,
                                semantic=[(15,0,item[0],None,None,"pick" if multi else "list",(k,))
                                          for k,item in enumerate(cards)])
        q.frame = dict(msg=15, context=[0], aux=[0]*256)
        q.hint = lambda: 0
        q.convert = SimpleNamespace(going=False, limit=False, summon=False, picks=[])
        q.places, q.messages, q.asked = {}, [], False
        q.ops, q.leave, q.finish = [0]*n, None, None
        q.read = q.cards()
        return q

    def test_duplicate_grave_targets_select_the_individual_md_row(self):
        for me in (0,1):
            for forward in (True, False):
                source = [(81, me, wire.GRAVE, i, wire.OPEN) for i in ((0,2) if forward else (2,0))]
                q = self.question(source, me)
                native = bytes([15,me,0,1,1,2]) + b"".join(
                    wire.pack("<I4B",81,me,wire.GRAVE,i,wire.OPEN) for i in (2,0))
                self.assertEqual(q.messages, [native])
                self.assertEqual(q.read(bytes([1,0])), (int(forward),()))
                self.assertEqual(q.read(bytes([1,1])), (int(not forward),()))

    def test_anon_banishment_returns_the_chosen_index_without_naming_it(self):
        for actor in (0,1):
            q = self.question([(0,1-actor,wire.REMOVED,i,wire.CLOSED) for i in range(10)], actor)
            expected = bytes([15,actor,0,1,1,10]) + b"".join(
                wire.pack("<I4B",0,1-actor,wire.REMOVED,i,wire.CLOSED) for i in reversed(range(10)))
            self.assertEqual(q.messages, [expected])
            for i in range(10):
                self.assertEqual(q.read(bytes([1,i])), (9-i,()))

    def test_promoting_a_different_card_preserves_both_grave_arrivals(self):
        for me in (0,1):
            for reverse in (False,True):
                names = [11,12,13,13,14]
                t = Teller(SimpleNamespace(md={v:v+100 for v in names},art={}))
                t.field,t.me,t.moved,t.slots = Field(0),me,[],{}
                pile = t.field.pile(me,GRAVE)
                pile.extend(Card(v+100,wire.OPEN,arrival=16+i) for i,v in enumerate(names))
                if reverse:
                    t.field.promoted[me,wire.GRAVE] = [pile[i] for i in (0,1,3,2,4)]
                # The second card rises to the top. The two copies
                # after it keep their order in the client.
                t.raised_grave(me,[(v,0) for v in (11,13,13,14,12)])
                self.assertIs(t.observed_order(me,GRAVE)[-1],pile[1])
                t.field.take(pile[1])
                shown = [11,13,13,14]
                t.facts = dict(pile_names=[[me,GRAVE,i,c,c] for i,c in enumerate(shown)])
                t.board = dict(cards=[dict(player=me,locate=GRAVE,index=i,face_up=True,card_id=c)
                                      for i,c in enumerate(shown)])
                t.lie(me,GRAVE,[c+100 for c in shown])
                t.pile_identities()
                options = [(113,*t.slots[me,GRAVE,i]) for i in (1,2)]
                q = self.question(options,me)
                # The native packet is identical in either client order.
                self.assertEqual(q.messages[-1][6:],b"".join(
                    wire.pack("<I4B",113,me,wire.GRAVE,i,wire.OPEN) for i in (2,1)))
                for index,arrival in enumerate((19,18)):
                    row,steps = q.read(bytes([1,index]))
                    self.assertEqual((row,steps),(index if reverse else 1-index,()))
                    self.assertEqual(t.field.find(me,GRAVE,row+1,113).arrival,arrival)

    def test_both_piles_and_reversed_player_numbering(self):
        cards = [(54,0,wire.GRAVE,2,wire.OPEN), (0,1,wire.REMOVED,0,wire.CLOSED),
                 (72,0,wire.HAND,3,wire.CLOSED), (42,1,wire.GRAVE,4,wire.OPEN)]
        for first, turn in ((0,1),(1,0)):
            q = self.question(cards, 0, turn, first, multi=True, maximum=3)
            self.assertEqual(q.messages[-1][6:], q.shown([cards[i]for i in (3,1,2,0)]))
            self.assertEqual(q.read(bytes([3,3,0,2])), (0,(Step("list",3),Step("list",2),Step("end"))))
        q = self.question(cards, 0, 1, 1)
        self.assertEqual(q.messages[-1][6:], q.shown([cards[i]for i in (2,0,3,1)]))

    def test_typed_deck_order_has_its_own_anonymous_sequence(self):
        stats = {21:(1,0,0,4),22:(1,0,0,4),23:(1,0,0,1),24:(2,0,0,0),25:(4,0,0,0)}
        cards = [(n,0,wire.DECK,i,8) for i,n in enumerate([21,24,23,22,25,21])]
        cards.insert(0,(21,0,wire.GRAVE,3,wire.OPEN))
        rows, result = ordered(range(len(cards)), cards, 0, 0, stats)
        self.assertEqual(rows, [5,2,3,4,1,6,0])
        self.assertEqual([x[0] for x in result], [25,24,23,22,21,21,21])
        self.assertEqual([x[3] for x in result], [0,1,2,3,4,5,3])
        self.assertEqual(cards[5][3], 4)
        with self.assertRaises(ValueError):
            ordered(range(1), cards, 0, 0, stats)

    def test_overlay_indices_follow_their_hosts_and_never_collapse(self):
        zone = wire.MZONE | wire.OVERLAY
        cards = [(27,0,zone,2,1),(27,0,zone,2,0),(27,0,zone,1,0),
                 (27,0,wire.EXTRA,1,8),(27,0,wire.EXTRA,3,8)]
        rows, result = ordered(range(5), cards, 0, 0, {})
        self.assertEqual(rows, [4,3,2,1,0])
        self.assertEqual(result, cards[::-1])

    def test_unselectable_suffix_preserves_the_already_chosen_copy(self):
        cards = [(77,0,wire.GRAVE,i,wire.OPEN) for i in (0,2)]
        q = self.question(cards, multi=True, maximum=2)
        q.convert.going = True
        q.now.chosen = [(1,(0,16,1),77)]
        q.places[(0,16,1),77] = (0,wire.GRAVE,1,wire.OPEN)
        q.read = q.cards()
        self.assertEqual(q.messages[-1][0],wire.SELECT_UNSELECT_CARD)
        self.assertEqual(q.messages[-1][7:],q.shown(cards[::-1])+bytes([1])+q.shown([(77,0,wire.GRAVE,1,wire.OPEN)]))
        self.assertEqual(q.read(bytes([1,0])),(1,()))

    def test_deck_count_continues_across_the_selected_suffix(self):
        cards = [(55,0,wire.DECK,6,8),(81,0,wire.GRAVE,2,wire.OPEN)]
        q = self.question(cards, multi=True, maximum=2)
        q.convert.going = True
        q.now.chosen = [(0,None,55),(1,(0,16,0),81),(2,None,55)]
        q.places[None,55] = (0,wire.DECK,0,8)
        q.places[(0,16,0),81] = (0,wire.GRAVE,0,wire.OPEN)
        q.read = q.cards()
        available = [(55,0,wire.DECK,0,8),cards[1]]
        selected = [(55,0,wire.DECK,1,8),(81,0,wire.GRAVE,0,wire.OPEN),(55,0,wire.DECK,2,8)]
        self.assertEqual(q.messages[-1][7:],q.shown(available)+bytes([3])+q.shown(selected))

    def test_pendulum_indices_are_inverted_before_applying_group_limits(self):
        extra = [(22,0,wire.EXTRA,0,wire.OPEN),(23,0,wire.EXTRA,2,wire.OPEN)]
        q = self.question(extra, multi=True, maximum=2)
        q.now.semantic.append((15,0,0,None,None,"multi",()))
        q.facts = dict(pendulum=dict(cards=[[42,[0,13,1]]],most=[1,1,0]))
        q.at = lambda slot,code:(0,wire.HAND,1,wire.CLOSED)
        q.read = q.together([0,1])
        self.assertEqual(q.messages[-1][7:-1], q.shown([(42,0,wire.HAND,1,wire.CLOSED),*extra[::-1]]))
        self.assertIsNone(q.read(bytes([1,0])))
        self.assertIsNone(q.read(bytes([1,2])))
        self.assertEqual(q.messages[-1][7:-1], q.shown([(42,0,wire.HAND,1,wire.CLOSED),*extra[::-1]]))
        self.assertIsNone(q.read(bytes([1,1])))
        self.assertEqual(q.read(bytes([1,0])), (1,(Step("end"),Step("then",(0,42)),Step("end"))))
