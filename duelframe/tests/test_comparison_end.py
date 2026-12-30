"""The observed end of a private comparison must not add another question."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from duelframe.shadow.base import CARD_TYPES,DECK,GRAVE,MONSTER,TRAP
from duelframe.shadow.eligibility import comparison_over, empty_deck_check


class EndOfInspection(unittest.TestCase):
    def setUp(self):
        table = patch.dict(CARD_TYPES,{43:1,64:1,72:2})
        table.start()
        self.addCleanup(table.stop)

    def example(self,damage=True,both=True):
        link = dict(player=0,zone=11,number=1,state=1,card=71,uid=8,targets=[])
        public = Obj(chain=[link],resolving=1,activating=None,locked=[],shown={DECK:[{},{}]})
        rows = [["CardLockon",0,15,2,43],["CardLockon",1,15,2,64],
                ["CardMove",11<<16,16414,26,43],["CardMove",6<<16,16415,16417,64]]
        if damage:
            rows.extend([["LifeDamage",1,-50,1,0],["LifeDamage",1,-50,0,0]])
        at = len(rows)
        rows.append(["DeckShuffle",0,0,0,0])
        if both:
            rows.append(["DeckShuffle",1,0,0,0])
        rows.append(["ChainEnd",0,11,1,71])
        s = Obj(me=0,him=1,public=public,want=rows,e=lambda *args:1,
                uids=[12,15,12,15],card={12:43,15:64}.get)
        return s,at,len(rows)

    def test_damage_can_be_prevented_and_a_single_card_deck_need_not_shuffle(self):
        for damage in (True,False):
            for both in (True,False):
                s,at,end = self.example(damage,both)
                self.assertTrue(comparison_over(s,at,end))
                self.assertFalse(comparison_over(s,at,end-1))
                if not both:
                    s.e = lambda *args:2
                    self.assertFalse(comparison_over(s,at,end))

    def test_both_reveals_and_distinct_exits_must_survive(self):
        for index,field in ((0,1),(0,4),(1,2),(2,2),(2,3),(3,4),(4,1),(5,3),(6,1),(7,1),(8,4)):
            s,at,end = self.example()
            s.want[index][field] ^= 1
            self.assertFalse(comparison_over(s,at,end))
        s,at,end = self.example(False)
        s.want[3] = ["CardMove",11<<16,16415,27,64]
        self.assertFalse(comparison_over(s,at,end))

    def test_anonymous_hand_move_needs_the_same_revealed_instance_and_monster_type(self):
        s,at,end = self.example(False)
        s.want[2][4] = 0
        self.assertTrue(comparison_over(s,at,end))
        s.uids[2] = 14
        s.card = {12:43,14:43,15:64}.get
        self.assertFalse(comparison_over(s,at,end))
        s.uids[2] = 12
        s.card = {12:72,15:64}.get
        s.want[0][4] = s.want[2][4] = 72
        self.assertFalse(comparison_over(s,at,end))

    def empty(self):
        s,_,_ = self.example()
        s.want = [["ChainSet",0,11,1,71],["ChainRun",0,11,1,71],
                  ["ChainStep",0,11,0,71],["ChainEnd",0,11,1,71],
                  ["CardMove",12<<16,16406,16416,71]]
        s.uids,s.next,s.cursor = [8,8,0,0,0],0,3
        s.uid = lambda *args:8
        s.card = lambda u:71 if u==8 else MONSTER
        s.pile = lambda *args:[11,13]
        s.e = lambda op,*args: (0 if op == "DuelWhichTurnNow" or op == "DuelGetCardNum" and args[-1]==GRAVE
                                else 1 if op == "DuelGetCardFace" else 2)
        s.way,s.loose = lambda u:0,lambda u:True
        s.excluded,s.seat = set(),Obj(stays={},visible={})
        counts = [[0]*18 for _ in range(2)]
        counts[1][DECK] = 2
        counts[0][GRAVE] = 1
        ask = ["RunDialog",4,1,1]
        self.packet = dict(facts=dict(ask=ask,said=dict(text=13,mix=[]),resolving=None,chain=[],locked=[],hand=[],
                                      log_at=1,log=[r.copy() for r in s.want[1:]]),
                           frame=dict(board=dict(turn=2,my_player=0,counts=counts,turn_player=0,phase=2,
                                  cards=[dict(player=0,locate=GRAVE,index=0,face_up=True,card_id=71)])))
        s.asked = [dict(ask=ask,end=5,said=[self.packet])]
        return s

    def test_only_fully_anonymous_placeholders_have_a_temporary_role(self):
        s = self.empty()
        self.assertEqual(empty_deck_check(s,3,5),{11:TRAP,13:TRAP})
        self.assertEqual(s.card(11),MONSTER)
        for fault in ("link","target","notice","previous","hidden","visible","reserved","later","different",
                      "active","turn_player","phase","missing","unmoved","prior","known","grave","way"):
            s = self.empty()
            board = self.packet["frame"]["board"]
            if fault=="link":
                s.uids[1] += 2
            elif fault=="target":
                s.public.chain[0]["targets"] = [[1,3,0]]
            elif fault=="notice":
                self.packet["facts"]["said"]["text"] += 1
            elif fault=="previous":
                self.packet["facts"]["log_at"] = 0
            elif fault=="hidden":
                s.loose = lambda u:u!=11
            elif fault=="visible":
                s.public.shown[DECK][1][11] = 0
            elif fault=="reserved":
                s.excluded.add((3,11))
            elif fault=="later":
                s.want[3] = ["DeckShuffle",0,0,0,0]
            elif fault=="active":
                self.packet["facts"]["activating"] = {}
            elif fault in ("turn_player","phase"):
                board[fault] += 1
            elif fault=="missing":
                board["cards"].clear()
            elif fault=="unmoved":
                board["counts"][0][11] = 1
            elif fault=="prior":
                s.seat.stays[11] = 1
            elif fault=="known":
                s.seat.visible[11] = 1
            elif fault=="grave":
                board["counts"][0][GRAVE] -= 1
            elif fault=="way":
                s.way = lambda u:1
                s.book = Obj(must=lambda w:0,never={},ways={1:[]})
            else:
                s.want[4][4] += 1
            with self.subTest(fault=fault):
                self.assertEqual(empty_deck_check(s,3,5),{})
