"""A public random pool carries names and multiplicities, not deck order."""
from types import SimpleNamespace as Obj
import struct
import unittest
from unittest.mock import Mock, patch

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Standing
from duelframe.room.tell import Teller
from duelframe.shadow.engine import Seat, DECK, blind_observation
from duelframe.shadow.display import blind_markers
from duelframe.shadow import question_evidence
from duelframe.shadow.audit import audit_seat, evidence


class BlindDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def setUp(self):
        first,second = sorted(self.cards.md)[:2]
        names = [first,second,first]
        self.rows = [["CardLockon",1,DECK | i << 8,2,c] for i,c in enumerate(names)]
        self.choices = [dict(api="blind", args=[i], card_id=0) for i in range(3)]
        self.frame = dict(window="RunList",subtype=138,board=dict(my_player=0),
                          choices=self.choices,selection=dict(min=1,max=1,multi=False,count=3,picked=[]))
        self.facts = dict(ask=["RunList",0,138,0],resolving=1,log_at=5,log=self.rows,
                          chain=[dict(number=1,player=1,state=1)])
        self.request = dict(events=[],facts=self.facts,frame=self.frame,armed=True)
        self.event = dict(name="BlindDisplay",player=1,link=1,count=3,log_at=5)

    def test_observation_does_not_publish_a_blind_button_or_its_index(self):
        result = blind_observation(self.request)
        self.assertFalse(result["armed"])
        self.assertEqual(result["events"],[self.event])
        self.assertIsNone(result["frame"]["selection"])
        self.assertFalse(result["frame"]["choices"])
        self.assertEqual(self.request["events"],[])
        self.assertEqual(len(self.frame["choices"]),3)
        for fields in (dict(ask=["RunList",1,138,0]),dict(resolving=2),dict(chain=[]),
                       dict(log=self.rows[1:]), dict(log=self.rows[::-1])):
            other = dict(self.request,facts=dict(self.facts,**fields))
            self.assertEqual(blind_observation(other)["events"],[])

    def test_follower_can_prove_a_blind_range_without_raw_events(self):
        self.assertEqual(blind_markers(dict(frame=self.frame,facts=self.facts)),[self.event])
        owner = dict(frame=dict(board=dict(my_player=1)),facts=dict(log_at=5,log=self.rows))
        events = [dict(name="TurnChange",private=True),dict(self.event,index=1,private=[1234])]
        self.assertEqual(blind_markers(dict(owner,events=events)),[self.event])
        self.assertEqual(blind_markers(owner),[])
        for fields in (dict(log_at=4),dict(player=0),dict(count=1),dict(count=4),dict(link=True)):
            self.assertEqual(blind_markers(dict(owner,events=[dict(self.event,**fields)])),[])
        owner["facts"]["log"] = self.rows[::-1]
        self.assertEqual(blind_markers(dict(owner,events=events)),[])

    def test_desktop_audit_matches_live_public_display_before_answer(self):
        event = dict(self.event, log_at=0)
        live = dict(seq=9, frame=dict(board=dict(my_player=1)), facts=dict(log_at=0, log=self.rows),
                    events=[dict(name="Picked", choice=2), dict(event, index=2, private=[1234])])
        recording = dict(live, facts=dict(live["facts"], opens={"0": [1]}),
                         row=0, engine_ahead={}, prediction=dict(played=1))
        expected = dict(live, events=[event])
        self.assertEqual(question_evidence(live, 1), expected)
        self.assertEqual(evidence(recording), expected)
        self.assertEqual(question_evidence(recording, 1, recorded=True), expected)
        with self.assertRaisesRegex(ValueError, "engine answer"):
            question_evidence(recording, 1)
        observed = []
        with patch("duelframe.shadow.audit.Follower") as factory:
            follower = factory.return_value
            follower.question.side_effect = lambda q, final: observed.append(q.copy()) or {}
            follower.finish.return_value = dict(questions=1, rows=3, stats={})
            result = audit_seat(".", {}, 1, True, (40, 15), True, [recording], True, lambda: False)
        self.assertTrue(result["complete"], result)
        self.assertEqual(observed, [expected])
        self.assertEqual(follower.answer.call_args.args[0], dict(expected, row=0))
        self.assertIn("opens", recording["facts"])

    def test_audit_ignores_unproven_ranges_and_other_seats_events(self):
        owner = dict(seq=5, frame=dict(board=dict(my_player=1)),
                     facts=dict(log_at=5, log=self.rows))
        for changes in (dict(player=0), dict(log_at=4), dict(count=4), dict(link=False)):
            self.assertEqual(evidence(dict(owner, events=[dict(self.event, **changes)])), owner)
        self.assertEqual(evidence(dict(owner, events=[self.event]), 0), owner)
        # The viewer's marker is reconstructed from the visible prompt inside the follower.
        viewer = dict(seq=5, frame=self.frame, facts=self.facts)
        self.assertEqual(evidence(dict(viewer, events=[self.event]), 0), viewer)

    def test_owner_observes_only_the_previous_reveal_without_reading_a_menu(self):
        s = Seat.__new__(Seat)
        s.public = Obj(resolving=1,chain=self.facts["chain"])
        s.told,s.log,s.me,s.events,s.e,s.deck_group = 5,[],1,[],Mock(),None
        for row in self.rows:
            s.observe_deck_reveal(row)
            s.told += 1
        s.offered_group()
        s.offered_group()
        self.assertEqual(s.events,[self.event])
        self.assertFalse(s.e.mock_calls)
        s.events.clear()
        self.rows[0][-1]=0
        for row in self.rows:
            s.observe_deck_reveal(row)
            s.told += 1
        s.offered_group()
        self.assertFalse(s.events)

    def fixture(self,me,first):
        state = Standing(self.cards)
        state.blind_display(self.event)
        state.blind_display(self.event)
        rows = state.conversion_rows(5,self.rows)
        t = Teller(self.cards)
        t.rows,t.field,t.out,t.me = rows,Field(first),[],me
        t.resolving = t.applied_link = 1
        t.running_link = (1,10,77)
        t.field.pile(1,DECK).extend(Card(0) for _ in range(8))
        return t

    def test_viewer_alone_receives_the_group_with_both_copies(self):
        for first in (0,1):
            for me in (0,1):
                t = self.fixture(me,first)
                t.CardLockon(0,*self.rows[0][1:])
                self.assertEqual(t.skip,3)
                self.assertEqual([x.code for x in t.field.pile(1,DECK)],[0]*8)
                if me==1:
                    self.assertEqual(t.out,[])
                else:
                    msg, = t.out
                    self.assertEqual(msg[:4],bytes([wire.CONFIRM_CARDS,first,0,3]))
                    self.assertEqual(list(struct.iter_unpack("<I3B",msg[4:])),
                                     [(t.code(row[4]),1-first,wire.DECK,i) for i,row in enumerate(self.rows)])

    def test_bad_references_never_relabel_another_reveal(self):
        for key,value in (("log_at",True),("count",1),("player",2),("link",0)):
            with self.assertRaises(ValueError):
                Standing(self.cards).blind_display(dict(self.event,**{key:value}))
        s = Standing(self.cards)
        s.blind_display(self.event)
        with self.assertRaises(ValueError):
            s.blind_display(dict(self.event,count=2))
        for rows in (self.rows[:2],self.rows[::-1],self.rows[:2]+[["CardLockon",1,DECK | 512,2,0]]):
            with self.assertRaises(ValueError):
                s.conversion_rows(5,rows)
        t = self.fixture(0,0)
        t.resolving = 2
        with self.assertRaises(ValueError):
            t.CardLockon(0,*self.rows[0][1:])
        self.assertEqual(t.out,[])

    def test_unmarked_actual_top_reveal_keeps_the_decktop_message(self):
        t = self.fixture(0,0)
        t.rows = self.rows
        t.CardLockon(0,*self.rows[0][1:])
        self.assertEqual(t.out[0][0],wire.CONFIRM_DECKTOP)

    def test_group_repeated_at_the_end_is_broadcast_only_once_to_the_viewer(self):
        for me in (0,1):
            s = Standing(self.cards)
            event = dict(self.event,log_at=0)
            s.blind_display(event)
            s.hear(dict(log=self.rows,log_at=0))
            s.blind_display(event)
            s.hear(dict(log=[*self.rows,["DuelEnd",1,1,0,0]],log_at=0))
            self.assertEqual(len(s.convert.log),4)
            self.assertFalse(s.blind_groups)
            teller = self.fixture(me,0)
            board = dict(my_player=me)
            done = [(row,None) for row in s.convert.log]
            output = teller.hear(done,0,{},board,final=True)
            self.assertEqual([m[0] for m in output],[] if me else [wire.CONFIRM_CARDS])
            self.assertEqual(teller.hear(done,0,{},board,final=True),[])

    def test_a_marker_after_one_or_all_reveals_binds_only_unpublished_rows(self):
        for split in (1,2,3):
            for me in (0,1):
                s = Standing(self.cards)
                s.hear(dict(log=self.rows[:split],log_at=0))
                event = dict(self.event,log_at=0)
                s.blind_display(event)
                s.blind_display(event)
                s.hear(dict(log=self.rows[split:]+[["DuelEnd",1,1,0,0]],log_at=split))
                self.assertEqual(len(s.convert.log),4)
                self.assertFalse(s.blind_groups)
                t = self.fixture(me,0)
                news = t.hear([(r,None) for r in s.convert.log],0,{},dict(my_player=me),final=True)
                self.assertEqual([x[0] for x in news],[] if me else [wire.CONFIRM_CARDS])
                self.assertTrue(all(type(r) is list for r in self.rows))

    def test_already_converted_rows_cannot_be_reclassified(self):
        s = Standing(self.cards)
        s.hear(dict(log=self.rows,log_at=0))
        first = s.convert.log.pop(0)
        with self.assertRaisesRegex(ValueError,"late"):
            s.blind_display(dict(self.event,log_at=0))
        self.assertIsNone(first.blind_display)
        self.assertTrue(all(not r.blind_display for r in s.convert.log))
        self.assertFalse(s.received_groups)
        s.convert.log.insert(0,first)
        with self.assertRaises(ValueError):
            s.blind_display(dict(self.event,log_at=0,player=0))
        s.blind_display(dict(self.event,log_at=0))
        with self.assertRaisesRegex(ValueError,"overlap"):
            s.blind_display(dict(self.event,log_at=1,count=2))

    def test_owner_mark_is_not_carried_across_an_intervening_event(self):
        s = Seat.__new__(Seat)
        s.public = Obj(resolving=1,chain=self.facts["chain"])
        s.told,s.log,s.me,s.events,s.deck_group = 5,[],1,[],None
        for row in self.rows:
            s.observe_deck_reveal(row)
            s.log.append(row)
        s.log.append(["DeckShuffle",1,0,0,0])
        s.offered_group()
        self.assertFalse(s.events)
