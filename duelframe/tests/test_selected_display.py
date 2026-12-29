"""A selected reveal is a group, a true excavation retains its order."""
import struct
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch
from collections import Counter

from duelframe import Cards
from duelframe.live.decks import encode
from duelframe.live.player import Player, Frames
from duelframe.live.session import Follower
from duelframe.live.solo import SoloShadow, exchange
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Standing
from duelframe.room.tell import Teller
from duelframe.shadow import Follower as ShadowFollower, display
from duelframe.shadow.client import OutOfSync
from duelframe.shadow.engine import HAND, DECK


class SelectedDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def setUp(self):
        self.run_rows = [["ChainRun",257,7,1,20232],["ChainStep",257,7,0,20232]]
        self.rows = [["CardLockon",1,DECK,2,4027],["CardLockon",1,HAND,2,4024],
                     ["CardLockon",1,DECK|256,2,4027]]
        self.marker = 2,1,1,3
        self.calls = [("DuelListSetCardExData",i,k) for k,i in enumerate([9,3,0],1)] + [("DuelListSetIndex",3)]
        self.point = Obj(cursor=2,n=1,waiting=("RunList",1,11,0,1),ways=[self.calls])
        self.event = dict(name="SelectedDisplay",log_at=2,player=1,link=1,count=3)

    def test_evidence_is_the_consumed_selection_and_the_public_group(self):
        for first in (0,2):
            groups = list(display.candidates(self.run_rows+self.rows,first))
            self.assertEqual(groups,[self.marker])
            proof = display.selected([self.point],5,groups)
            self.assertEqual(proof,[[2,1,1,3]])
            self.assertEqual(display.events(dict(selected_displays=proof,ahead={"private":1})),[self.event])
            for reason in ("behind","error","mismatch","differs","stood","landed"):
                self.assertEqual(display.events(dict(selected_displays=proof,**{reason:"failed"})),[])
            self.assertFalse(display.selected([self.point],4,groups))
            self.assertFalse(display.selected([self.point,self.point],5,groups))
            blind = Obj(cursor=5,waiting=("RunList",0,138,0,0),n=1)
            self.assertFalse(display.selected([self.point,blind],5,groups))
        self.assertFalse(list(display.candidates(self.run_rows+self.rows,3)))
        for bad in (dict(cursor=3),dict(n=0),dict(waiting=("RunList",1,6,0,1)),
                    dict(ways=[self.calls[:-1]]),dict(ways=[[self.calls[0],*self.calls]]),
                    dict(ways=[[self.calls[0],("DuelListSetCardExData",9,2),*self.calls[2:]]])):
            p = Obj(**{**vars(self.point),**bad})
            self.assertFalse(display.selected([p],5,groups))

    def test_only_the_hand_gets_a_real_slot_and_the_original_top_is_unchanged(self):
        for first in (0,1):
            for me in (0,1):
                state = Standing(self.cards)
                state.hear(dict(log_at=0,log=self.run_rows))
                state.selected_display(self.event)
                state.selected_display(self.event)
                state.hear(dict(log_at=2,log=self.rows))
                t = Teller(self.cards)
                t.rows,t.me,t.field,t.out = state.convert.log,me,Field(first),[]
                t.running_link = (1,7,t.code(20232))
                t.resolving = t.applied_link = 1
                pile = t.field.pile(1,DECK)
                pile.extend([Card(),Card(),Card(37)])
                hand = t.field.pile(1,HAND)
                hand.append(Card())
                t.CardLockon(2,*self.rows[0][1:])
                self.assertEqual(t.out[0][:4],bytes([31,first^me,0,3]))
                cards = list(struct.iter_unpack("<I3B",t.out[0][4:]))
                self.assertEqual(cards,[(t.code(4027),1-first,wire.DECK,i) for i in (0,1)]
                                  + [(t.code(4024),1-first,wire.HAND,0)])
                self.assertEqual([x.code for x in pile],[0,0,37])
                self.assertEqual(hand[0].code,t.code(4024))
                self.assertTrue(all(type(r) is list for r in self.rows))
                t.resolving = 2
                with self.assertRaisesRegex(ValueError,"resolving"):
                    t.CardLockon(2,*self.rows[0][1:])

    def test_hand_copy_uses_the_last_verified_order_and_reserves_each_name_once(self):
        for positions in ((2,), (0,2), (2,0)):
            t = Teller(self.cards)
            t.me,t.field,t.out,t.slots = 1,Field(0),[],{}
            t.resolving = t.applied_link = 1
            t.running_link = (1,7,t.code(20232))
            t.field.pile(1,DECK).append(Card())
            pile = t.field.pile(1,HAND)
            a,b = t.code(4024),t.code(4027)
            pile.extend([Card(a),Card(a),Card(b)])
            t.lie(1,HAND,[a,b,a])
            rows = [self.rows[0]] + [["CardLockon",1,HAND | i<<8,2,4024] for i in positions]
            t.confirm_selected((2,1,1,len(rows)),rows)
            self.assertEqual([r[3] for r in struct.iter_unpack("<I3B",t.out[-1][4:]) if r[2]==wire.HAND],
                             [int(i==2) for i in positions])
            t.HandShuffle(0,1,0,0,0)
            self.assertNotIn(1,t.hand_order)
            t.confirm_selected((2,1,1,len(rows)),rows)
            slots = [r[3] for r in struct.iter_unpack("<I3B",t.out[-1][4:]) if r[2]==wire.HAND]
            self.assertEqual(len(set(slots)),len(positions))
            self.assertTrue(all(pile[i].code==a for i in slots))
            self.assertEqual([x.code for x in pile],[a,a,b])

    def test_earlier_public_hand_positions_survive_a_partially_hidden_refresh(self):
        t = Teller(self.cards)
        t.me,t.field,t.out,t.slots = 0,Field(0),[],{}
        t.resolving = t.applied_link = 1
        t.running_link = (1,7,t.code(20232))
        t.field.pile(1,DECK).append(Card())
        pile = t.field.pile(1,HAND)
        a,b = t.code(4024),t.code(4027)
        pile.extend([Card(a),Card(a),Card(b),Card()])
        t.lie(1,HAND,[a,b,a,0])
        t.lie(1,HAND,[0,0,a,0])
        self.assertEqual(t.hand_order[1],{0:pile[0],1:pile[2],2:pile[1]})
        t.confirm_selected((2,1,1,2),[self.rows[0],["CardLockon",1,HAND|512,2,4024]])
        self.assertEqual(t.out[-1][-1],1)
        self.assertEqual(pile[3].code,0)
        with self.assertRaisesRegex(ValueError,"conflicting"):
            t.confirm_selected((2,1,1,2),[self.rows[0],["CardLockon",1,HAND|512,2,4027]])
        self.assertEqual(len(t.out),1)
        t.confirm_selected((2,1,1,2),[self.rows[0],["CardLockon",1,HAND|768,2,4024]])
        self.assertEqual(t.out[-1][-1],3)
        self.assertIs(t.hand_order[1][3],pile[3])

    def test_no_late_selection_or_contradictory_group(self):
        for change in (dict(count=True),dict(log_at=1),dict(link=256),dict(player=2)):
            with self.assertRaisesRegex(ValueError,"selected"):
                Standing(self.cards).selected_display(dict(self.event,**change))
        for head,group in ((self.run_rows,self.rows[:-1]), (self.run_rows,self.rows+self.rows[:1]),
                           (self.run_rows,[self.rows[0]]*3), (self.run_rows,self.rows[:2]+[["CardLockon",1,271,2,0]]),
                           (self.run_rows[::-1],self.rows)):
            s = Standing(self.cards)
            s.selected_display(self.event)
            with self.assertRaisesRegex(ValueError,"complete"):
                s.hear(dict(log_at=0,log=head+group))
        s = Standing(self.cards)
        s.hear(dict(log_at=0,log=self.run_rows+self.rows))
        with self.assertRaisesRegex(ValueError,"late"):
            s.selected_display(self.event)
        s = Standing(self.cards)
        s.selected_display(self.event)
        with self.assertRaisesRegex(ValueError,"overlap"):
            s.blind_display(dict(self.event,name="BlindDisplay"))

    def test_solo_forwards_confirmations_for_automatic_and_armed_frames(self):
        for armed in (False,True):
            process, journal = Mock(),Mock()
            process.question.return_value = dict(seq=1,selected_displays=[self.marker])
            process.finish.return_value = dict(through_end=True)
            local = next(iter(self.cards.md))
            mine,other = [0]*18,[0]*18
            mine[13],other[13],other[15] = 1,5,35
            board = dict(my_player=0,turn=0,turn_player=0,counts=[mine,other],
                         cards=[dict(player=0,locate=13,card_id=local,index=0)])
            shadow = SoloShadow(process,encode([local],[]),journal,Mock())
            frame = dict(board=board,window="RunList",subtype=6,choices=[dict(api="list",args=[0])])
            first = dict(duel="d",seq=1,facts_version=9,frame=frame,armed=armed,events=[],
                         facts=dict(log=self.run_rows+self.rows,log_at=0,ask=["RunList",0,6,0]))
            if not armed:
                first["local"] = frame["choices"][0]
            receipt = [dict(name="Submitted",request=1,choice=0)] if armed else []
            last = dict(duel="d",seq=2,armed=False,frame=dict(board=board,choices=[]),
                        terminal=dict(log_at=5,log=[["DuelEnd",1,1,0,0]],throws=[]),
                        events=receipt+[dict(name="Outcome",result="Win",finish=1),dict(name="Detached")])
            link, hand = Mock(),Mock(counts=Counter())
            hand.room.me = 0
            link.read.side_effect = [first,last]
            with patch("duelframe.live.solo.Remote") as endpoint:
                remote = endpoint.return_value
                remote.side_effect = [0 if armed else None,None]
                exchange(link,hand,Mock(),journal,"engine",Mock(),shadow)
            a,b = [c.args[0] for c in remote.call_args_list]
            self.assertEqual(a["events"],[self.event])
            self.assertEqual(a["armed"],armed)
            self.assertEqual(b["events"],last["events"])
            self.assertEqual(process.question.call_args.args[0]["events"],[])
            self.assertEqual(process.answer.call_count,1)

    def test_shadow_finish_proves_only_the_new_disclosure_after_the_last_question(self):
        f = ShadowFollower.__new__(ShadowFollower)
        f.pending,f.other = False,None
        past = self.run_rows+self.rows+[["ChainEnd",257,7,1,20232]]+self.run_rows
        newest = Obj(**{**vars(self.point),"cursor":len(past)})
        s = f.shadow = Obj(adrift=False,landing=None,me=0,want=list(past),
                           stack=[self.point,newest],stats={},next=1,asked=[dict(said=[{}])])
        def tell(q):
            s.want.extend(q["facts"]["log"])
            s.asked.append(dict(said=[q]))
        def follow(q,goal):
            self.assertEqual(goal,1)
            s.cursor = len(s.want)
        s.tell,s.follow = tell,follow
        terminal = dict(log_at=len(past),log=self.rows+[["DuelEnd",1,1,0,0]],throws=[],
                        board=dict(my_player=0),result=1,finish=1)
        report = f.finish(terminal)
        self.assertEqual(report["selected_displays"],[[len(past),1,1,3]])
        self.assertEqual(report["questions"],1)
        self.assertTrue(report["through_end"])

    def test_terminal_group_uses_the_finished_seat_and_reuses_only_that_result(self):
        terminal = dict(log_at=0,log=self.run_rows+self.rows+[["DuelEnd",1,1,0,0]])
        process, journal = Mock(),Mock()
        process.finish.return_value = dict(questions=0,rows=6,through_end=True,selected_displays=[self.marker])
        follower = Follower(process,{},journal,Mock())
        seat = Obj(events=[])
        seat.request = lambda _: dict(events=list(seat.events),facts=None)
        table = Obj(terminal=lambda:terminal,seat=seat)
        sent = []
        p = Player(table,follower,Frames(sent.append),Mock())
        p.end("Win",1)
        self.assertIn(self.event,sent[0]["events"])
        self.assertEqual(sent[0]["closing"],terminal)
        follower.finish(terminal)["selected_displays"].clear()
        self.assertEqual(follower.finish(terminal)["selected_displays"],[self.marker])
        with self.assertRaisesRegex(OutOfSync,"changed"):
            follower.finish(dict(terminal,log_at=1))
        journal.assert_called_once_with(terminal=terminal)
        process.finish.assert_called_once_with(terminal)

    def test_solo_last_interval_is_verified_before_forwarding_win(self):
        board = dict(my_player=0)
        outcome = dict(name="Outcome",result="Win",finish=1)
        terminal = dict(log_at=0,log=self.run_rows+self.rows+[["DuelEnd",1,1,0,0]],throws=[])
        last = dict(duel="d",seq=1,armed=False,frame=dict(board=board,choices=[]),facts=None,
                    terminal=terminal,events=[outcome,dict(name="Detached")])
        shadow,link,hand = Mock(),Mock(),Mock(counts=Counter())
        shadow.observe.side_effect = lambda said,local:said
        shadow.finish.return_value = dict(through_end=True,selected_displays=[self.marker])
        hand.room.me = 0
        link.read.side_effect = [last]
        with patch("duelframe.live.solo.Remote") as endpoint:
            remote = endpoint.return_value
            remote.return_value = None
            result = exchange(link,hand,Mock(),Mock(),"engine",Mock(),shadow)
        shadow.finish.assert_called_once_with(terminal,board,outcome)
        self.assertEqual(result["shadow"],shadow.finish.return_value)
        self.assertIn(self.event,remote.call_args.args[0]["events"])
        self.assertFalse(display.events(dict(through_end=False,selected_displays=[self.marker])))
