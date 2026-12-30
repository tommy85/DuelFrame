"""Use the public, post-resolution face only while answering that link."""
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from duelframe.live.player import Frames
from duelframe.live.roomstate import FACE, Room
from duelframe.shadow import coin, engine
from duelframe.shadow.shadow import Shadow


class CoinStatus(unittest.TestCase):
    def setUp(self):
        e = self.e = Room(1)
        self.actor = actor = dict(player=0,zone=3,uid=84,card=71,number=1,state=1,effect=12,targets=[])
        for uid,z,mid in ((84,3,71),(66,12,72)):
            e.s.cards.append(dict(uid=uid,id=mid,flags=FACE))
            e.s.order.append(dict(pos=z<<8,uid=uid))
            e.s.place[0,z].update(count=1,effect=0,param=0)
        self.public = SimpleNamespace(told=[],resolving=1,chain=[actor])
        s = self.seat = engine.Seat(e,self.public,1,"test")
        s.told = 11
        s.log = [["ChainStep",0,3,0,71]]
        self.mark = [13,0,3,1,71,1,2]
        self.status = e.s.place[0,3]
        s.board = Mock(return_value=dict(my_player=1))
        s.menu = Mock(return_value=(1,[],None))
        s.facts = Mock(return_value={})
        s.ahead = Mock(return_value={})
        s.prompt = ("WaitInput",1,0,0)

    def begin(self):
        self.seat.note("CardHappen",24,72,66)

    def end(self):
        self.seat.note("ChainEnd",0,3,84<<16|1)

    def test_room_reports_one_resolution_without_exposing_object_handles_to_the_agent(self):
        self.begin()
        self.status.update(effect=1,param=2)
        self.end()
        self.assertEqual(self.seat.coin_marks,[self.mark])
        self.seat.request(False)
        self.seat.note("TurnChange",1,0,0)
        asked = self.seat.request(True)
        self.assertEqual(asked["facts"]["coin_marks"],[self.mark])
        self.assertFalse(self.seat.coin_marks)
        posted = Frames(lambda q:q).post(asked)
        self.assertNotIn("coin_marks",posted["facts"])
        self.assertEqual(asked["facts"]["coin_marks"],[self.mark])
        self.assertNotIn(84,self.mark)
        self.assertNotIn(66,self.mark)

    def test_delayed_room_state_after_chain_end_or_final_prompt(self):
        self.begin()
        self.end()
        self.assertFalse(self.seat.coin_marks)
        self.status.update(effect=2,param=1)
        terminal = self.seat.terminal(1,1)
        self.assertEqual(terminal["coin_marks"],[[*self.mark[:5],2,1]])
        self.assertEqual(self.seat.terminal(1,1)["coin_marks"],terminal["coin_marks"])
        self.assertFalse(self.seat.awaiting_coin)

    def driver(self):
        from tools.mf_runtime_md_engine import Room as Driver
        self.seat.menu.return_value = (1,[dict(args=[1])],None)
        self.seat.facts.side_effect = lambda *args:dict(ask=list(self.seat.prompt),texts=[[0,0]])
        return Driver(self.seat,None,[],False)

    def test_automatic_receipts_in_both_gaps_preserve_one_public_mark(self):
        room = self.driver()
        self.seat.prompt = ("RunDialog",2,1,66)
        self.assertEqual(room.request()[1],0)
        self.begin()
        self.assertEqual(room.request()[1],0)
        self.seat.request(False)
        self.status.update(effect=1,param=2)
        self.end()
        self.assertEqual(room.request()[1],0)
        self.seat.prompt = ("RunDialog",4,1,1)
        sent,auto = room.request()
        self.assertIsNone(auto)
        facts = sent["facts"]
        self.assertEqual((facts["log_at"],len(facts["log"])),(11,3))
        self.assertEqual(facts["coin_marks"],[self.mark])
        self.assertEqual(coin.read(facts["log"],11,facts["coin_marks"],0),{13:(0,3,1,71,1)})
        self.assertNotIn("coin_marks",engine.service_frame(sent)["facts"])
        self.assertNotIn("coin_marks",room.request()[0]["facts"])

    def test_real_question_or_toss_cuts_the_automatic_context(self):
        for reason in ("real","toss","dice","move"):
            with self.subTest(reason=reason):
                self.setUp()
                room = self.driver()
                self.begin()
                self.seat.prompt = ("RunDialog",3 if reason=="real" else 2,1,66)
                if reason in ("toss","dice"):
                    self.seat.event("RunCoin" if reason=="toss" else "RunDice",0,0,1,None)
                room.request()
                if reason=="move":
                    self.seat.log.append(["CardMove",0,16390,16416,71])
                self.status.update(effect=1,param=2)
                self.end()
                self.seat.prompt = ("RunDialog",4,1,1)
                self.assertNotIn("coin_marks",room.request()[0]["facts"])

    def test_status_delayed_past_ack_is_observed_once(self):
        room = self.driver()
        self.begin()
        self.end()
        self.seat.prompt = ("RunDialog",2,1,66)
        self.assertEqual(room.request()[1],0)
        self.status.update(effect=2,param=1)
        self.assertEqual(room.request()[1],0)
        self.seat.prompt = ("RunDialog",4,1,1)
        facts = room.request()[0]["facts"]
        self.assertEqual(facts["coin_marks"],[[*self.mark[:5],2,1]])
        self.assertFalse(self.seat.awaiting_coin)

    def test_receipt_never_restores_an_interrupted_source_or_result(self):
        for complete in (False,True):
            for pos in (0,1):
                for reason in ("hidden","changed"):
                    with self.subTest(complete=complete,pos=pos,reason=reason):
                        self.setUp()
                        room = self.driver()
                        self.begin()
                        if complete:
                            self.end()
                        self.seat.prompt = ("RunDialog",2,1,66)
                        cell = self.e.s.order[pos]
                        card = self.e.s.cards[pos]
                        if reason=="hidden":
                            card["flags"] = 0
                        else:
                            before,cell["uid"] = cell["uid"],44
                            self.e.s.cards.append(dict(uid=44,id=card["id"],flags=FACE))
                            self.e.changed()
                        self.assertEqual(room.request()[1],0)
                        self.assertFalse(self.seat.coin_source)
                        self.assertFalse(self.seat.awaiting_coin)
                        if reason=="hidden":
                            card["flags"] = FACE
                        else:
                            cell["uid"] = before
                            self.e.changed()
                        self.status.update(effect=1,param=2)
                        if not complete:
                            self.end()
                        self.seat.prompt = ("RunDialog",4,1,1)
                        self.assertNotIn("coin_marks",room.request()[0]["facts"])

    def test_no_sample_from_hidden_replaced_unrelated_or_previously_marked_source(self):
        for reason in ("hidden","different","field","stale","incomplete","moved","unrelated","other","later"):
            with self.subTest(reason=reason):
                self.setUp()
                if reason=="stale":
                    self.status.update(effect=1,param=2)
                if reason=="field":
                    self.e.s.cards[1]["flags"] = 0
                if reason=="unrelated":
                    self.actor["number"] = 2
                if reason=="other":
                    self.seat.me = 0
                self.begin()
                if reason=="hidden":
                    self.e.s.cards[0]["flags"] = 0
                if reason=="different":
                    self.e.s.order[0]["uid"] = 44
                    self.e.s.cards.append(dict(uid=44,id=71,flags=FACE))
                    self.e.changed()
                if reason=="moved":
                    self.seat.log.append(["CardMove",0,16390,16416,71])
                if reason!="later":
                    self.status.update(effect=1,param=1 if reason=="incomplete" else 2)
                self.end()
                self.seat.note("TurnChange",1,0,0)
                self.status.update(effect=1,param=2)
                self.assertNotIn("coin_marks",self.seat.request(True)["facts"])

    def test_roll_in_either_gap_of_the_resolution_precludes_a_replacement(self):
        for view in ("RunCoin","RunDice"):
            for at in (11,12,13):
                with self.subTest(view=view,at=at):
                    self.setUp()
                    if at == 11:
                        self.seat.throws.append([at,view,1])
                    if at == 12:
                        self.seat.event(view,0,0,1,None)
                    self.begin()
                    if at == 13:
                        self.seat.event(view,0,0,1,None)
                    self.status.update(effect=1,param=2)
                    self.end()
                    self.assertEqual(self.seat.throws,[[at,view,1]])
                    self.assertEqual(self.seat.coin_marks,[self.mark] if at == 11 else [])
                    self.assertIsNone(self.seat.awaiting_coin)

    def test_marks_are_in_order_unique_and_in_this_interval(self):
        self.begin()
        self.end()
        log = self.seat.log
        self.assertEqual(coin.read(log,11,[self.mark],0),{13:(0,3,1,71,1)})
        self.assertEqual(coin.read(log,11,[[*self.mark[:5],2,1]],0),{13:(0,3,1,71,0)})
        for wrong in ([self.mark,self.mark],[[13,0,3,1,71,True,2]],
                      [[*self.mark[:5],1,1]],[[*self.mark[:5],0,3]],[[13,0,3,2,71,1,2]],
                      [[14,*self.mark[1:]]],[[12,*self.mark[1:]]],[[13,0,3,1,74,1,2]],None):
            with self.assertRaises(ValueError):
                coin.read(log,11,wrong,0)
        with self.assertRaises(ValueError):
            coin.read(log,11,[self.mark],1)
        with self.assertRaises(ValueError):
            coin.read(log[1:],12,[self.mark],0)

    def test_field_card_must_remain_the_same_visible_instance_until_observed(self):
        for delayed in (False,True):
            for action in ("cover","replace","change","empty_field","empty_monster"):
                with self.subTest(delayed=delayed,action=action):
                    self.setUp()
                    self.begin()
                    if delayed:
                        self.end()
                    self.status.update(effect=1,param=2)
                    if action == "cover":
                        self.e.s.cards[1]["flags"] = 0
                    elif action == "replace":
                        self.e.s.cards.append(dict(uid=68,id=72,flags=FACE))
                        self.e.s.order[1]["uid"] = 68
                        self.e.changed()
                    elif action == "empty_field":
                        self.e.s.place[0,12]["count"] = 0
                    elif action == "empty_monster":
                        self.status["count"] = 0
                    else:
                        self.e.s.cards[1]["id"] = 73
                    if not delayed:
                        self.end()
                    self.assertNotIn("coin_marks",self.seat.request(True)["facts"])

    def test_exact_face_binds_only_the_corresponding_dialog(self):
        self.begin()
        self.end()
        s = Shadow.__new__(Shadow)
        s.cursor,s.him,s.me,s.next,s.e,s.public = 13,0,1,0,self.e,self.public
        s.waiting = ("RunDialog",11,56,0,0)
        s.throws,s.stats = {},Counter()
        s.want = [None]*11+self.seat.log
        s.uids = [0]*12+[66,0]
        q = dict(end=14,coin_marks=coin.read(self.seat.log,11,[self.mark],0))
        s.asked = [q]
        self.assertEqual(coin.choice(s),1)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        q["coin_marks"] = coin.read(self.seat.log,11,[[*self.mark[:5],2,1]],0)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
        for entry,change in ((self.actor,dict(uid=86)),(self.actor,dict(zone=4)),
                             (self.actor,dict(state=0)), (q,dict(end=13)), (q,dict(coin_marks={})),
                             (self.status,dict(effect=2)), (self.status,dict(count=0)),
                             (self.e.s.place[0,12],dict(count=0)), (s.throws,{13:[("RunCoin",1)]})):
            with patch.dict(entry,change):
                self.assertIsNone(coin.choice(s),change)
        s.waiting = ("RunDialog",11,57,0,0)
        self.assertIsNone(coin.choice(s))
        s.waiting = ("RunDialog",11,56,0,0)
        s.uids[12] = 44
        self.assertIsNone(coin.choice(s))
