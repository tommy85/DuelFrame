"""A phase effect can have left the pile before the next prompt."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from duelframe.shadow import engine as d, piles
from duelframe.shadow.rules import Rules


class PhasePickup(unittest.TestCase):
    def setUp(self):
        s = self.s = Rules()
        s.him,s.me,s.next,s.cursor = 1,0,0,0
        s.waiting = ("WaitInput",4,0,2,1)
        s.public = SimpleNamespace(resolving=None,activating=None,locked=[],chain=[])
        self.items = [[90,u,d.GRAVE,11<<16|90,1<<16|8,0] for u in (3,5,7)]
        s.items = lambda:self.items
        s.first = lambda n:n
        self.zones = {d.GRAVE:[3,5,7],d.HAND:[9]}
        s.pile = lambda p,z:self.zones[z]
        s.card = lambda u:90
        s.seat = SimpleNamespace(stays={3:(1,1,d.GRAVE,90),5:(2,1,d.GRAVE,90),7:(3,1,d.GRAVE,90)})
        s.arrivals = SimpleNamespace(by_row={0:s.seat.stays[5],4:s.seat.stays[5]})
        s.want = [["CardHappen",16545,90,12<<16,90],["ChainSet",257,d.GRAVE,1,90],
                  ["ChainRun",257,d.GRAVE,1,90],["ChainStep",257,d.GRAVE,0,90],
                  ["CardMove",0,16545,91,90],["CardLockon",1,269,2,90],
                  ["ChainEnd",257,d.GRAVE,1,90],["HandShuffle",1,0,0,0],
                  ["TurnChange",1,0,0,0],["PhaseChange",1,0,0,0],["CardMove",9<<16,31,155,0]]
        def read(fn,*args):
            if fn=="DuelGetCardNum":
                return 11 if args[1]==d.DECK else len(self.zones[args[1]])
            return {"DuelWhichTurnNow":0,"DuelGetTurnNum":3,"DuelGetCurrentPhase":5}[fn]
        s.e = read
        ask = ["RunDialog",4,1,0]
        counts = [[0]*18 for _ in range(2)]
        counts[1][d.GRAVE],counts[1][d.HAND],counts[1][d.DECK] = 2,3,10
        self.cells = [dict(player=1,locate=d.GRAVE,index=i,face_up=True,card_id=90) for i in (0,1)]
        self.board = dict(my_player=0,turn_player=1,turn=4,phase=0,cards=self.cells,counts=counts)
        self.facts = dict(ask=ask,hand=[],locked=[],activating=None,resolving=None,chain=[],happened=[],
                          pile_refs=[[0,2],[4,2]])
        self.frame = dict(window="RunDialog",subtype=4,board=self.board)
        s.asked = [dict(end=11,ask=ask,said=[dict(frame=self.frame,facts=self.facts)])]

    def test_the_middle_copy_activated_and_left_for_the_hand(self):
        s = self.s
        self.assertEqual(piles.resolved_pickup(s),(5,90,d.GRAVE,12))
        self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",1,d.NOWHERE,1,3)])
        self.items[0],self.items[1] = self.items[1],self.items[0]
        self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",1,d.NOWHERE,0,3)])
        self.items[0][3] -= 1<<16
        self.assertIsNone(piles.phase_activation(s))
        self.items[0][3] += 1<<16
        self.items.append([*self.items[0]])
        self.assertIsNone(piles.phase_activation(s))

    def test_our_draw_prompt_cannot_follow_their_completed_draw(self):
        self.s.asked[0]["ask"] = self.facts["ask"] = ["WaitInput",1,0,-1]
        self.frame.update(window="WaitInput",subtype=1)
        self.assertIsNone(piles.phase_activation(self.s))

    def test_our_draw_prompt_precedes_the_draw_after_their_end_phase(self):
        s = self.s
        s.want[8:10] = [["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0]]
        s.asked[0]["end"] = 10
        s.asked[0]["ask"] = self.facts["ask"] = ["WaitInput",1,0,-1]
        self.frame.update(window="WaitInput",subtype=1)
        self.board.update(turn_player=0)
        counts = self.board["counts"][1]
        counts[d.HAND],counts[d.DECK] = 2,11
        read = s.e
        self.assertIsNone(piles.phase_activation(s))
        s.e = lambda op,*args: 1 if op=="DuelWhichTurnNow" else read(op,*args)
        self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",1,d.NOWHERE,1,3)])
        for obj,change in ((s.asked[0],dict(end=11)),(self.board,dict(turn_player=1)),
                           (self.frame,dict(subtype=4)),(self.facts,dict(pile_refs=[[0,1],[4,2]]))):
            with patch.dict(obj,change):
                self.assertIsNone(piles.phase_activation(s))
        for z in (d.HAND,d.DECK):
            counts[z] += 1
            self.assertIsNone(piles.phase_activation(s))
            counts[z] -= 1

    def test_independent_end_phase_links_recover_distinct_copies_before_our_draw(self):
        s = self.s
        s.asked[0]["ask"] = self.facts["ask"] = ["WaitInput",1,0,-1]
        self.frame.update(window="WaitInput",subtype=1)
        self.board.update(turn_player=0)
        read = s.e
        s.e = lambda op,*args:1 if op=="DuelWhichTurnNow" else read(op,*args)
        counts = self.board["counts"][1]
        counts[d.DECK] = 11
        s.want[8:] = [["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0]]
        self.facts.update(log_at=0,log=s.want)
        for n,u in enumerate((7,3),1):
            at = 8*n
            block = [row[:] for row in s.want[:8]]
            block[0][1] -= n<<6
            block[4][2] -= n<<6
            block[4][3] += n<<6
            block[5][2] += n<<8
            s.want[at:at] = block
            s.asked[0]["end"] = len(s.want)
            for i in (at,at+4):
                s.arrivals.by_row[i] = s.seat.stays[u]
                self.facts["pile_refs"].append([i,s.seat.stays[u][0]])
            counts[d.HAND],counts[d.GRAVE] = n+2,2-n
            self.cells.pop()
            self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",1,d.NOWHERE,1,3)])
            with patch.dict(s.arrivals.by_row,{at+4:s.seat.stays[5]}):
                self.assertIsNone(piles.phase_activation(s))
            reused = self.facts["pile_refs"][:-2]+[[at,2],[at+4,2]]
            with patch.dict(s.arrivals.by_row,{at:s.seat.stays[5],at+4:s.seat.stays[5]}), \
                    patch.dict(self.facts,pile_refs=reused):
                self.assertIsNone(piles.phase_activation(s))
            with patch.dict(self.facts,log=s.want[:-1]):
                self.assertIsNone(piles.phase_activation(s))
            with patch.dict(self.facts,pile_refs=self.facts["pile_refs"][:-1]):
                self.assertIsNone(piles.phase_activation(s))
            for i,j in ((0,1),(1,3),(4,3),(5,2),(6,4),(7,1)):
                block[i][j] ^= 1
                self.assertIsNone(piles.phase_activation(s),(n,i,j))
                block[i][j] ^= 1

    def test_hand_limit_discards_are_new_grave_stays_after_shuffle(self):
        s = self.s
        s.asked[0]["ask"] = self.facts["ask"] = ["WaitInput",1,0,-1]
        self.frame.update(window="WaitInput",subtype=1)
        self.board.update(turn_player=0)
        read = s.e
        s.e = lambda op,*args:1 if op=="DuelWhichTurnNow" else read(op,*args)
        counts = self.board["counts"][1]
        counts[d.DECK],counts[d.HAND] = 11,6
        s.shown,s.real = {},lambda u:0
        s.seat.pile_entry = {3:1,5:2,7:3}
        for n in (1,3):
            self.zones[d.HAND] = [9+2*i for i in range(5+n)]
            s.want[4][3] = 27 | (5+n)<<6
            s.want[5][2] = 13 | (5+n)<<8
            s.want[8:] = [["CardMove",10<<16,27 | 5<<6,1<<14 | (2+i)<<6 | 33,90+i] for i in range(n)]
            s.want.extend([["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0]])
            s.arrivals.entered = {4+i:9+i for i in range(n)}
            s.arrivals.movement = {4+i:4+i for i in range(n)}
            s.asked[0]["end"] = len(s.want)
            counts[d.GRAVE] = 2+n
            self.cells[2:] = [dict(player=1,locate=d.GRAVE,index=2+i,face_up=True,card_id=90+i)
                              for i in range(n)]
            self.facts.update(log_at=0,log=s.want,pile_names=[[1,d.GRAVE,2,90,91,4]])
            self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",1,d.NOWHERE,1,3)])
            with patch.object(s,"real",lambda u:72):
                if n==1:
                    s.want[8][4] = self.cells[2]["card_id"] = 91
                    with patch.dict(self.facts,pile_names=[]):
                        self.assertIsNone(piles.phase_activation(s))
                    s.want[8][4] = self.cells[2]["card_id"] = 90
                else:
                    with patch.dict(s.shown,{9:92,11:91}):
                        self.assertIsNotNone(piles.phase_activation(s))
                    s.want[9][4] = self.cells[3]["card_id"] = 90
                    with patch.dict(s.shown,{9:92}):
                        self.assertIsNone(piles.phase_activation(s))
                    with patch.dict(s.shown,{9:92}),patch.object(s,"real",lambda u:0 if u==11 else 72):
                        self.assertIsNotNone(piles.phase_activation(s))
                    s.want[9][4] = self.cells[3]["card_id"] = 91
            with patch.dict(self.facts,pile_names=[[1,d.GRAVE,2,90,91,2]]):
                self.assertIsNone(piles.phase_activation(s))
            for key,bad in ((1,8<<16),(2,27 | 7<<6),(3,1<<14 | 33),(4,99)):
                row = s.want[-3]
                old,row[key] = row[key],bad
                self.assertIsNone(piles.phase_activation(s),(n,key))
                row[key] = old

    def test_temporary_banishment_can_expire_after_the_pickup_before_draw(self):
        s = self.s
        s.want[8:] = [["CardHappen",37,91,0,91],["CardMove",0,16483,16387,91],
                      ["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0]]
        s.asked[0]["end"] = 12
        s.asked[0]["ask"] = self.facts["ask"] = ["WaitInput",1,0,-1]
        self.facts.update(log_at=0,log=s.want,pile_refs=[[0,2],[4,2],[9,4]])
        self.frame.update(window="WaitInput",subtype=1)
        self.board.update(turn_player=0)
        counts = self.board["counts"][1]
        counts[d.HAND],counts[d.DECK],counts[d.BANISHED],counts[1] = 2,11,1,1
        self.cells.extend([dict(player=1,locate=1,index=0,face_up=True,card_id=91),
                           dict(player=1,locate=d.BANISHED,index=0,face_up=True,card_id=92)])
        self.zones.update({d.BANISHED:[11,13],1:[]})
        s.seat.stays[11] = s.arrivals.by_row[9] = (4,1,d.BANISHED,91)
        s.card = lambda u:{11:91,13:92}.get(u,90)
        s.up = lambda *_:True
        read = s.e
        s.e = lambda op,*args:1 if op=="DuelWhichTurnNow" else read(op,*args)
        self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",1,d.NOWHERE,1,3)])
        for obj,k,bad in ((self.cells[-1],"card_id",91),(self.cells[-2],"face_up",False),
                          (self.cells[-2],"locate",2),(s.want[9],4,92),(s.want[8],4,92),
                          (self.facts["pile_refs"][-1],1,2),(self.facts,"log_at",1)):
            old,obj[k] = obj[k],bad
            self.assertIsNone(piles.phase_activation(s),k)
            obj[k] = old

    def test_a_current_turn_receipt_is_valid_without_reading_the_next_turn(self):
        s = self.s
        s.asked[0]["end"] = 8
        self.board.update(turn=3,turn_player=0,phase=5)
        self.board["counts"][1][d.HAND] = 2
        self.facts.update(happened=[dict(turn=3,player=1,zone=d.GRAVE,card=90,effect=12)])
        self.assertIsNone(piles.resolved_pickup(s))
        self.board["counts"][1][d.DECK] = 11
        self.assertEqual(piles.resolved_pickup(s),(5,90,d.GRAVE,12))
        s.battle_steps = {0:(3,1)}
        self.assertIsNone(piles.phase_activation(s))
        self.board["phase"] = 3
        read = s.e
        s.e = lambda op,*args: 3 if op=="DuelGetCurrentPhase" else 2 if op=="DuelGetCurrentStep" else read(op,*args)
        self.assertIsNone(piles.phase_activation(s))
        s.battle_steps.clear()
        self.assertIsNone(piles.phase_activation(s))
        s.battle_steps = {0:(2,0)}
        self.assertEqual(piles.resolved_pickup(s),(5,90,d.GRAVE,12))
        self.facts["happened"][-1]["effect"] = 11
        self.assertIsNone(piles.resolved_pickup(s))

    def test_ambiguous_and_cross_window_sources_are_not_reassigned(self):
        s = self.s
        for obj,change in ((s.arrivals.by_row,{4:s.seat.stays[3]}),(self.cells[0],dict(card_id=91)),
                           (self.facts,dict(pile_refs=[[0,2],[4,3]])),(self.facts,dict(chain=[{}])),
                           (self.facts,dict(hand=[[1,90]])),(self.facts,dict(happened=[{}])),
                           (self.board,dict(turn=3)),(self.frame,dict(subtype=1)),(s.asked[0],dict(end=10))):
            with patch.dict(obj,change):
                self.assertIsNone(piles.phase_activation(s),change)
        for i,k in ((0,1),(1,3),(2,4),(3,2),(4,2),(4,3),(5,2),(6,4),(7,1),(8,1),(9,2),(10,2)):
            s.want[i][k] ^= 1
            self.assertIsNone(piles.phase_activation(s),(i,k))
            s.want[i][k] ^= 1
        s.next = 1
        s.asked.insert(0,dict(end=1))
        self.assertIsNone(piles.phase_activation(s))
