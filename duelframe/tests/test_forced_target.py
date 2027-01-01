"""Raw SDK responses to explicit single-target selections in the client."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from duelframe.layout import MESSAGES
from duelframe.md.request import Read
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.seat import Seat, attack_target, one_target


class SingleTarget(unittest.TestCase):
    def test_attack_declaration_needs_exactly_one_opposing_zone(self):
        for p in (0,1):
            target = dict(api="target",args=[1-p,6,0,12],card_id=0)
            counts = [[0]*18,[0]*18]
            counts[p][4] = counts[1-p][6] = 1
            cards = [dict(player=p,locate=4,index=0,face_up=True,card_id=222),
                     dict(player=1-p,locate=6,index=0,face_up=False,card_id=0)]
            data = dict(me=p,turn_player=p,prompt="WaitInput",subtype=8,actions=[target],
                        cards=cards,counts=counts)
            attack = ["BattleAttack",p | 4<<8,1-p,-1,0]
            facts = dict(said=dict(text=222),log=[attack],ask=["WaitInput",8,49,2])
            self.assertTrue(attack_target(data,facts,3))
            self.assertFalse(attack_target(data,facts,4))
            for change in (dict(ask=None),dict(log=[]),dict(log=[attack,["CardMove",0,0,0,0]]),
                           dict(log=[["BattleAttack",p,1-p,6,0]]),dict(said=dict(text=163)),
                           dict(resolving=1)):
                self.assertFalse(attack_target(data,{**facts,**change},3))
            for change in (dict(cards=[]),dict(joined=True),dict(actions=[target,target]),dict(turn_player=1-p),
                           dict(actions=[dict(target,args=[p,6,0,12])])):
                self.assertFalse(attack_target({**data,**change},facts,3))

    def scene(self,p=0):
        self.facts = dict(ask=["RunList",p,6,0], locked=[], resolving=None,
                          activating=dict(player=p, zone=2, now=[p,2,0], card=27, effect=9))
        self.action = dict(api="list", args=[0], card_id=0, text_id=0, candidate_slot=(1-p,17,0),
                           candidate_pile=[1-p,17])
        self.card = dict(player=1-p, locate=17, index=0, face_up=False, card_id=0)
        counts = [[0]*18 for _ in range(2)]
        counts[1-p][17] = 1
        self.data = dict(me=p, prompt="RunList", subtype=6, counts=counts, cards=[self.card], actions=[self.action],
                         selection=dict(count=1, min=1, max=1, multi=False, picked=[]))

    def test_anonymous_back_and_named_grave_card_reach_the_wire(self):
        for p in (0,1):
            self.scene(p)
            self.assertTrue(one_target(self.data,self.facts))
            self.assertEqual(self.action["card_id"],0)
            self.card.update(player=p,locate=16,face_up=True,card_id=42)
            self.data["counts"][p][16] = 1
            self.action.update(candidate_slot=[p,16,0],card_id=42,candidate_pile=None)
            self.assertTrue(one_target(self.data,self.facts))
            self.action["candidate_pile"] = [p,17]
            self.assertFalse(one_target(self.data,self.facts))
            self.action["candidate_pile"] = None
            self.card["face_up"] = False
            self.assertFalse(one_target(self.data,self.facts))
            self.card["face_up"] = True
            self.action["candidate_slot"][2] = 1
            self.assertFalse(one_target(self.data,self.facts))

    def test_no_optional_repeat_or_automatic_notices(self):
        self.scene()
        for change in (dict(goes_on=True),dict(joined=[]),dict(subtype=139),
                       dict(actions=[self.action]*2),dict(prompt="WaitInput")):
            self.assertFalse(one_target(dict(self.data,**change),self.facts))
        for change in (dict(count=2),dict(picked=[0]),dict(min=0),dict(multi=True)):
            data = dict(self.data,selection=dict(self.data["selection"],**change))
            self.assertFalse(one_target(data,self.facts))
        for change in (dict(activating=None),dict(activating=dict(player=1)),dict(locked=[[1,17,0]]),
                       dict(resolving=1),dict(ask=["RunList",0,1,0])):
            self.assertFalse(one_target(self.data,dict(self.facts,**change)))

    def test_anonymous_back_never_gets_an_unverified_address_or_card_id(self):
        self.scene()
        for change in (dict(candidate_slot=None),dict(candidate_pile=[1,16]),dict(card_id=71),
                       dict(api="multi"),dict(text_id=56),dict(args=[1])):
            self.assertFalse(one_target(dict(self.data,actions=[dict(self.action,**change)]),self.facts))
        for change in (dict(face_up=True),dict(index=1),dict(locate=16),dict(card_id=19)):
            self.assertFalse(one_target(dict(self.data,cards=[dict(self.card,**change)]),self.facts))
        self.assertFalse(one_target(dict(self.data,cards=[self.card]*2),self.facts))

    def test_a_sole_anonymous_candidate_may_not_take_the_first_of_several_backs(self):
        self.scene()
        self.data["counts"][1][17] = 2
        self.assertFalse(one_target(self.data,self.facts))
        second = dict(self.card,index=1)
        self.data["cards"].append(second)
        self.assertFalse(one_target(self.data,self.facts))
        second.update(card_id=8,face_up=True)
        self.assertTrue(one_target(self.data,self.facts))
        for bad in (-1,False,2,3):
            self.action["candidate_slot"] = [1,17,bad]
            self.assertFalse(one_target(self.data,self.facts))

    def field(self, p=0):
        self.scene(p)
        self.facts.update(ask=["WaitInput",9,59,0],said=dict(text=101,mix=[]),
                          activating=dict(player=p,zone=16,now=[p,16,0],card=18801,effect=12))
        self.card.update(player=1-p,locate=3,face_up=True,card_id=14801)
        self.data.update(prompt="WaitInput",subtype=9,selection=None,
                         actions=[dict(api="target",args=[1-p,3,0,12],card_id=14801,text_id=0)])
        self.data["cards"].append(dict(player=p,locate=16,index=0,face_up=True,card_id=18801))
        counts = [[0]*18 for _ in range(2)]
        counts[1-p][3] = counts[p][16] = 1
        self.data["counts"] = counts

    def test_first_visible_field_target_of_an_activation(self):
        for p in (0,1):
            self.field(p)
            self.assertTrue(one_target(self.data,self.facts))
            self.facts.update(ask=["WaitInput",9,18801,0],said=None)
            self.assertTrue(one_target(self.data,self.facts))
            for issue in ("occupied","hidden","moved","again","different source","unknown source",
                          "extra row","pass","wrong command","wrong target","cancelable","locked",
                          "resolving","wrong effect","another hint","deck","slot","missing",
                          "own deck","other zone"):
                with self.subTest(p=p,issue=issue):
                    self.field(p)
                    fs, data = self.facts, self.data
                    row = data["actions"][0]
                    if issue == "occupied": data["cards"].append(self.card.copy())
                    if issue == "hidden": self.card["face_up"] = False
                    if issue == "moved": fs["activating"]["now"][2] = 1
                    if issue == "again": data["goes_on"] = True
                    if issue == "different source": fs["activating"]["card"] += 1
                    if issue == "unknown source": fs["activating"].pop("now")
                    if issue == "extra row": data["actions"].append(row.copy())
                    if issue == "pass": row["api"] = "pass"
                    if issue == "wrong command": row["args"][3] = 3
                    if issue == "wrong target": row["card_id"] += 1
                    if issue == "cancelable": fs["ask"][3] = -1
                    if issue == "locked": fs["locked"] = [[p,3,0]]
                    if issue == "resolving": fs["resolving"] = 1
                    if issue == "wrong effect": fs["ask"][2] = 42
                    if issue == "another hint": fs["said"]["text"] = 58
                    if issue == "deck": row["args"][1] = 15
                    if issue == "slot": row["args"][2] = 1
                    if issue == "missing": data["counts"][1-p][3] = 0
                    if issue == "own deck": row["own_deck_candidate"] = True
                    if issue == "other zone": row["origin"] = 16
                    self.assertFalse(one_target(data,fs))

    def test_equipment_target_matches_native_hint_and_select_card(self):
        self.field()
        self.card["player"] = self.data["actions"][0]["args"][0] = 0
        self.data["counts"][1][3],self.data["counts"][0][3] = 0,1
        self.check_row((0,3,0),22091647,"target",(0,3,0,12),(0,wire.MZONE,3,1),
                       ["02030006020000","0f00000101017f17510100040301"],518)

    def test_seat_writes_one_target_and_returns_its_original_row(self):
        self.scene()
        self.check_row((1,17,0),0,"list",(0,),(1,wire.REMOVED,0,wire.CLOSED),
                       ["0f0000010101000000000120000a"])

    def check_row(self, slot, code, api, args, at, expected, purpose=0):
        self.facts["field"] = []
        seat = Seat.__new__(Seat)
        seat.given, seat.asked, seat.main, seat.facts = None, None, [], self.facts
        seat.waiting, seat.again, seat.replies, seat.unasked = [], [], [], []
        seat.said = dict(seq=12)
        menu = np.zeros((1,6),dtype=np.uint8)
        menu[0,0] = MESSAGES.index(15)
        semantic = [(15,0,code,None,slot,api,args)]
        now = Read(self.data, None, menu, None, semantic, [], [0])
        reader = SimpleNamespace(read=Mock(return_value=now), raw={}, answered=Mock(return_value=False))
        frame = dict(menu_aux=[[]], msg=15, context=[0]*8, aux=[0]*400)
        if purpose:
            frame["context"][2:5] = [1,purpose >> 8,purpose & 255]
        convert = SimpleNamespace(frame=Mock(return_value=frame), done=[], going=False, summon=False,
                                  limit=False, attachments=Mock(return_value=()), answered=Mock())
        seat.open = SimpleNamespace(reader=reader,convert=convert,rows=0,places={},plan=())
        seat.teller = SimpleNamespace(me=0, player=lambda x:x, hear=Mock(return_value=[]), told=0,
                                      board=dict(turn_player=1), cards=SimpleNamespace(art={},stats={}),
                                      slots={slot:at})
        seat.cards = seat.teller.cards
        self.assertIsInstance(seat.ask(),Question)
        self.assertEqual(seat.news(), list(map(bytes.fromhex,expected)))
        self.assertEqual(seat.answer(bytes([1,0])),0)
        self.assertEqual(seat.given,(12,0))
        self.assertEqual(seat.news(),[])
        reader.answered.assert_called_once_with(0,0,True)
