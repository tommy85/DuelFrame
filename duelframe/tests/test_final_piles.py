"""Final public movements must identify exact copies in both public piles."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe import Cards
from duelframe.live.player import Frames, Player
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Seat, Standing
from duelframe.room.tell import Teller
from duelframe.room.verify import Observations
from duelframe.shadow.engine import GRAVE, BANISHED, closing_interval


class FinalPiles(unittest.TestCase):
    def test_a_promoted_copy_keeps_its_own_sdk_position_and_status(self):
        for zone, location in ((GRAVE,wire.GRAVE),(BANISHED,wire.REMOVED)):
            with self.subTest(zone=zone):
                table = Cards.load()
                mid = next(iter(table.md))
                code = table.art.get(table.md[mid],table.md[mid])
                state = Standing(table)
                origin = 1<<14 | zone<<1
                state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0],
                     ["CardMove",0,16384,origin,mid],["CardMove",0,16386,origin+64,mid]]))
                state.reader = Mock()
                state.rows = state.heard
                state.convert.events = Mock()
                teller = Teller(table)
                teller.field,teller.me,teller.out = Field(0),0,[]
                first = Card(code,wire.OPEN,arrival=1,status=8)
                second = Card(code,wire.OPEN,arrival=2)
                teller.field.pile(0,zone).extend((first,second))
                lock = ["CardLockon",0,zone | 1<<8,0,0]
                tail = closing_interval(3,[lock,["DuelEnd",1,1,0,0]],[[3,1]])
                payload = dict(armed=False,events=[],frame=dict(board=dict(my_player=0),choices=[]),closing=tail)
                def emit(done, at, facts, board, *, final):
                    self.assertTrue(final)
                    teller.rows,teller.facts = state.convert.log,facts
                    step = next(i for i,row in enumerate(teller.rows) if row[0]=="CardLockon")
                    self.assertEqual(teller.rows[step].target_entry,1)
                    teller.CardLockon(step,*lock[1:])
                    return teller.out
                teller.hear = emit
                actor = SimpleNamespace(standing=state,settle=lambda events:None,unasked=[])
                self.assertEqual(Seat.closing_news(actor,teller,payload,1,1),
                                 [wire.say(wire.BECOME_TARGET,"5B",1,0,location,0,wire.OPEN)])
                self.assertEqual(teller.field.pile(0,zone),[first,second])
                self.assertEqual(teller.observed_order(0,zone),[second,first])
                self.assertEqual((first.status,second.status),(8,0))

    def test_automatic_receipts_and_the_tail_are_joined_once(self):
        first = ["CardLockon",0,GRAVE,0,0]
        second = ["CardLockon",1,BANISHED,0,0]
        terminal = dict(log_at=8,log=[second,["DuelEnd",1,1,0,0]],pile_refs=[[8,3]],
                        throws=[[0,1]],private="not on the wire")
        frames = Frames(lambda message:out.append(message))
        frames.keep(dict(events=[],facts=dict(log=[first],log_at=7,pile_refs=[[7,2]])))
        out = []
        seat = SimpleNamespace(events=[],request=lambda armed:dict(events=[],facts=None))
        table = SimpleNamespace(seat=seat,terminal=lambda:terminal)
        Player.end(SimpleNamespace(t=table,frames=frames,planned=None,zone_receipt=None),"Win",1)
        self.assertEqual(out[0]["closing"],dict(log_at=7,log=[first,*terminal["log"]],pile_refs=[[7,2],[8,3]]))
        self.assertEqual(terminal["pile_refs"],[[8,3]])
        self.assertEqual(closing_interval(7,[first]),dict(log_at=7,log=[first]))

    def test_bad_absolute_references_are_not_accepted(self):
        row = ["CardLockon",0,GRAVE,0,0]
        for refs in ([[6,2]],[[7,1],[7,1]],[[8,2]],[[7,0]],[[7,True]],[[7,2,3]]):
            with self.assertRaises(ValueError):
                closing_interval(7,[row],refs)
        with self.assertRaises(ValueError):
            closing_interval(8,[row],prefix_at=6,prefix=[row])

    def test_tail_verification_distinguishes_old_records_from_missing_receipts(self):
        obs = Observations()
        obs.log = [["CardLockon",0,GRAVE,0,0]]
        obs.pile_refs = {0:2}
        obs.terminal = dict(log_at=1,log=[["CardLockon",1,BANISHED,0,0],["DuelEnd",1,1,0,0]],
                            pile_refs=[[1,1]])
        tail = dict(log_at=0,log=obs.log+obs.terminal["log"])
        obs.compare_tail(tail)
        self.assertIsNone(obs.tail_refs_verified)
        obs.require_tail_refs = True
        with self.assertRaisesRegex(ValueError,"references"):
            obs.compare_tail(tail)
        for refs in ([[1,1]],[[0,2],[1,4]],[[0,2],[1,True]],[[0,2],[0,2],[1,1]]):
            with self.assertRaises(ValueError):
                obs.compare_tail(dict(tail,pile_refs=refs))
        tail["pile_refs"] = [[0,2],[1,1]]
        obs.terminal["pile_refs"] = [[1,True]]
        with self.assertRaises(ValueError):
            obs.compare_tail(tail)
        obs.terminal["pile_refs"] = [[1,1]]
        obs.compare_tail(tail)
        self.assertTrue(obs.tail_refs_verified)

    def test_a_new_client_cannot_be_verified_by_a_legacy_result_without_a_tail(self):
        obs = Observations()
        obs.terminal = dict(log_at=0,log=[["DuelEnd",1,1,0,0]],board=dict(my_player=0))
        request = dict(frame=dict(board=obs.terminal["board"]))
        obs.finish(request,False,False)
        self.assertIsNone(obs.tail_refs_verified)
        obs.require_tail_refs = True
        for complete in (True,False):
            with self.assertRaisesRegex(ValueError,"not verified"):
                obs.finish(request,False,complete)
        request["closing"] = dict(log_at=0,log=obs.terminal["log"])
        with self.assertRaisesRegex(ValueError,"not verified"):
            obs.finish(request,False,False)
        obs.finish(request,False,True)
        self.assertTrue(obs.tail_refs_verified)

    def test_a_hidden_banishment_cannot_supply_a_public_arrival(self):
        state = Standing(Cards.load())
        state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0],["CardMove",0,30,34,0]]))
        closing = dict(log_at=2,log=[["CardLockon",0,BANISHED,0,0],["DuelEnd",1,1,0,0]],
                       pile_refs=[[2,1]])
        payload = dict(armed=False,events=[],frame=dict(board=dict(my_player=0),choices=[]),closing=closing)
        actor = SimpleNamespace(standing=state,settle=lambda events:None,unasked=[])
        with self.assertRaisesRegex(ValueError,"invalid public pile origin"):
            Seat.closing_news(actor,SimpleNamespace(me=0),payload,1,1)
