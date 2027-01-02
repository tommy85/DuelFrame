"""Reveals chosen from two decks do not disclose either deck's order."""
from types import SimpleNamespace
from unittest import TestCase

from duelframe.room import resolution,wire
from duelframe.room.field import Field,Card
from duelframe.room.seat import PublicMove,Seat
from duelframe import Cards
from duelframe.room.tell import ADDED,DESTROYED,DECK,HAND,GRAVE,Teller


class ComparedDecks(TestCase):
    def example(self,me=0,first=0,winner=1):
        t = Teller(SimpleNamespace(md={10:100,11:110,5:50},art={}))
        t.me,t.field,t.out = me,Field(first),[]
        t.resolving = t.applied_link = 1
        t.running_link = (1,7,50)
        t.chain_cards[1] = (*t.running_link,11)
        for p in (0,1):
            t.field.pile(p,DECK).extend([Card(),Card()])
            t.field.pile(p,HAND).append(Card())
        loser = 1-winner
        t.rows = [PublicMove(["CardLockon",p,DECK,2,10+p]) for p in (1,0)]
        t.rows[0].deck_reveal = 1,t.running_link,10+me
        t.rows.extend([["CardMove",ADDED<<16,16414+winner,90+winner,10+winner if winner==me else 0],
                       ["CardMove",DESTROYED<<16,16414+loser,16416+loser,10+loser]])
        return t

    def test_each_seat_sees_only_the_other_confirmation_and_the_two_moves(self):
        for me in (0,1):
            for first in (0,1):
                for winner in (0,1):
                    t = self.example(me,first,winner)
                    t.CardLockon(0,*t.rows[0][1:])
                    self.assertEqual(t.skip,4)
                    viewer,other = me^first,(1-me)^first
                    code = 100+10*(1-me)
                    self.assertEqual(t.out[0],wire.say(wire.CONFIRM_CARDS,"3BI3B",viewer,0,1,code,other,wire.DECK,0))
                    self.assertEqual(t.out[1][0],wire.MOVE)
                    self.assertEqual(t.out[-1][0],wire.MOVE)
                    self.assertEqual(len(t.out),3+(winner!=me))
                    if winner!=me:
                        self.assertEqual(t.out[1][1:5],bytes(4))
                        self.assertEqual(t.out[2],wire.say(wire.CONFIRM_CARDS,"3BI3B",viewer,0,1,code,other,wire.HAND,1))
                    self.assertEqual(t.field.pile(winner,HAND)[1].code,100+10*winner)
                    self.assertEqual(t.field.pile(1-winner,GRAVE)[0].code,110-10*winner)
                    for side in (0,1):
                        self.assertEqual([x.code for x in t.field.pile(side,DECK)],[0])

    def test_both_owners_and_their_destinations_must_match(self):
        for i,j in ((0,1),(0,2),(1,3),(1,4),(2,1),(2,2),(2,3),(2,4),(3,1),(3,2),(3,3),(3,4)):
            t = self.example()
            t.rows[i][j] ^= 1
            self.assertFalse(t.compared_decks(0,t.rows[0].deck_reveal),(i,j))
            self.assertFalse(t.out)
        t = self.example()
        self.assertFalse(t.compared_decks(0,(1,t.running_link,11)))
        t.negated.add(1)
        self.assertFalse(t.compared_decks(0,t.rows[0].deck_reveal))

    def test_requires_an_own_deck_choice_in_the_same_resolution(self):
        t = self.example()
        action = dict(api="list",args=[0],card_id=10,text_id=0,own_deck_candidate=True)
        data = dict(me=0,prompt="RunList",subtype=6,actions=[action],
                    selection=dict(min=1,max=1,count=1,multi=False,picked=[]))
        now = SimpleNamespace(data=data,seen=[0],semantic=[(wire.SELECT_CARD,0,100,None,None,"list",(0,))])
        link = dict(number=1,state=1,player=1,zone=7,card=5,effect=11)
        facts = dict(said=dict(text=59,mix=[]),resolving=1,chain=[link],ask=["RunList",0,6,0],log_at=8,log=[])
        self.assertEqual(resolution.deck_reveal(now,facts,t,0),(8,1,t.running_link,10))
        self.assertIsNone(resolution.deck_reveal(now,dict(facts,resolving=2),t,0))
        self.assertIsNone(resolution.deck_reveal(now,dict(facts,said=None),t,0))
        for key in link:
            other = dict(link)
            other[key] += 1
            self.assertIsNone(resolution.deck_reveal(now,dict(facts,chain=[other]),t,0))
        action["own_deck_candidate"] = False
        self.assertIsNone(resolution.deck_reveal(now,facts,t,0))

    def test_empty_interval_cannot_carry_a_receipt_across_new_input_or_a_gap(self):
        for event in ("ManualInput","Picked","Gap","Stalled","Submitted",None,"skip"):
            seat = Seat(Cards.load(),[])
            seat.standing.deck_reveal = (8,1,(1,7,50),10)
            seat.seq,seat.said = 9,dict(seq=8)
            seat.settle([])
            self.assertEqual(seat.standing.conversion_rows(8,[]),[])
            seat.seq,seat.said = (11 if event=="skip" else 10),dict(seq=9)
            seat.settle([] if event in (None,"skip") else [dict(name=event,request=8,choice=0)])
            rows = [["CardLockon",1,DECK,2,11]]
            out = seat.standing.conversion_rows(8,rows)
            self.assertEqual(bool(getattr(out[0],"deck_reveal",None)),event is None)
            self.assertIsNone(seat.standing.deck_reveal)
