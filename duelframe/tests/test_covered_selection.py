"""A full banished list, the acknowledged single pick and its public result."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.room import covered, wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import PublicMove, Standing
from duelframe.room.tell import DISABLED, PROPER, Teller


def snapshot(order, under=0):
    counts = [[0]*18,[0]*18]
    counts[0][17] = len(order)
    cards = [dict(player=0,locate=17,index=i,face_up=bool(mid),card_id=mid) for i,mid in enumerate(order)]
    cards.append(dict(player=1,locate=5,index=0,face_up=True,card_id=11,overlay=under))
    counts[1][5] = 1+under
    return dict(my_player=1,counts=counts,cards=cards)


class CoveredSelection(unittest.TestCase):
    def setUp(self):
        t = self.t = Teller(SimpleNamespace(md={8:80,9:90,11:110},art={}))
        t.me,t.field,t.out = 1,Field(0),[]
        self.a,self.b,self.open = Card(),Card(80),Card(90,wire.OPEN,arrival=1)
        t.field.pile(0,17).extend([self.a,self.b,self.open])
        self.host = Card(110,1)
        t.field.zones[1,wire.MZONE,5] = self.host
        t.resolving,t.applied_link,t.running_link = 1,1,(1,5,110)
        t.chain_cards[1] = (1,5,110,12)
        self.board = snapshot([0,0,9])
        self.link = dict(number=1,state=1,player=1,zone=5,card=11,effect=12,now=[1,5,0])
        facts = dict(chain=[self.link],resolving=1,ask=["RunList",1,7,0],log_at=12,log=[],field=[dict(at=[1,5])])
        bounds = dict(min=1,max=1,count=3,multi=True,picked=[])
        self.rows = [dict(api="pick",args=[i],card_id=0,candidate_pile=[0,17]) for i in (0,1)]
        self.rows.append(dict(api="pick",args=[2],card_id=9,candidate_slot=[0,17,2]))
        self.first = dict(seq=56,armed=True,facts=facts,frame=dict(board=self.board,subtype=7,choices=self.rows,selection=bounds))
        self.second = dict(seq=57,armed=True,facts=facts,frame=dict(board=self.board,subtype=7,
                         choices=[dict(api="multi",args=[0])],selection=dict(bounds,picked=[0])))
        raw = bytes([wire.SELECT_CARD,1,0,1,1,3])+b"".join(
            wire.pack("<I4B",0,0,wire.REMOVED,i,pos)
            for i,pos in ((2,wire.OPEN),(1,wire.CLOSED),(0,wire.CLOSED)))
        self.reply = [([raw],bytes([1,2]))]
        self.picked = [dict(name="Picked",choice=0,request=56)]
        self.events = [dict(name="Submitted",choice=0,request=57),dict(name="CardMove"),dict(name="ChainEnd")]
        self.move = ["CardMove",0,34+128,16384+64+11,8]
        self.end = ["ChainEnd",257,5,1,11]
        t.board = snapshot([0,9],1)
        t.facts = dict(field=[dict(at=[1,5],under=[8])])

    def picked_row(self):
        return covered.acknowledge(self.t,None,self.first,(56,self.picked[0]["choice"]),self.picked,self.reply)[0]

    def confirmed(self):
        return covered.acknowledge(self.t,self.picked_row(),self.second,(57,0),self.events,[])[1]

    def post(self,at=12,tail=()):
        fake = SimpleNamespace(covered_pick=self.confirmed(),departures={},pending_events=[],
                               blind_groups={},selected_groups={})
        self.assertIsNotNone(fake.covered_pick)
        self.t.rows = Standing.conversion_rows(fake,at,[self.move,self.end,*tail])
        self.assertIsNone(fake.covered_pick)
        self.t.skip = 1
        self.t.CardMove(0,*self.t.rows[0][1:])

    def test_revealed_overlay_uses_the_selected_sdk_address_without_naming_other_cards(self):
        self.post()
        self.assertEqual(self.host.under,[self.a])
        self.assertEqual(self.t.field.pile(0,17),[self.b,self.open])
        self.assertEqual(self.t.out[0][0],wire.MOVE)
        self.assertEqual(self.t.out[0][5:9],bytes([0,wire.REMOVED,0,wire.CLOSED]))
        self.assertEqual(self.b.position,wire.CLOSED)
        self.assertTrue(all(not row["card_id"] for row in self.rows[:2]))
        self.assertFalse(hasattr(self.move,"covered_pick"))

    def test_incomplete_or_reordered_menu_and_wrong_acknowledgements_do_not_bind(self):
        for obj,key,bad in ((self.rows[1],"args",[2]),(self.rows[0],"candidate_pile",[0,16]),
                            (self.link,"state",0),(self.link,"effect",13),(self.events[0],"choice",1),
                            (self.picked[0],"request",55),(self.events[2],"name","ChainStep"),
                            (self.second,"seq",58),(self.second["frame"]["selection"],"picked",[1]),
                            (self.reply,0,([self.reply[0][0][0]],bytes([1,1])))):
            old,obj[key] = obj[key],bad
            self.assertIsNone(self.confirmed())
            obj[key] = old
        self.rows.pop()
        self.assertIsNone(self.picked_row())

    def test_pick_one_and_submit_row_zero_use_different_indices(self):
        self.picked[0]["choice"] = 1
        self.second["frame"]["selection"]["picked"] = [1]
        self.second["frame"]["choices"][0]["args"] = [1]
        self.reply[0] = (self.reply[0][0],bytes([1,1]))
        self.post()
        self.assertEqual(self.host.under,[self.b])
        self.assertEqual(self.t.field.pile(0,17),[self.a,self.open])
        self.assertEqual(self.a.code,0)
        self.assertEqual(self.t.out[0][5:9],bytes([0,wire.REMOVED,1,wire.CLOSED]))

    def test_completed_summon_follows_the_acknowledged_back(self):
        self.a.code = 80
        self.a.status = PROPER
        self.a.back, self.b.back = 3, 5
        self.move = PublicMove(self.move)
        for wrong in (0,5):
            self.move.back = wrong
            with self.assertRaisesRegex(ValueError, "previous disclosure"):
                self.post()
        self.move.back = 3
        for wrong in (DISABLED,DISABLED | PROPER):
            self.a.status = wrong
            with self.assertRaisesRegex(ValueError, "previous disclosure"):
                self.post()
        self.a.status = PROPER
        self.a.code = 0
        with self.assertRaisesRegex(ValueError, "previous disclosure"):
            self.post()
        self.a.code = 80
        self.assertFalse(self.t.out)
        self.post()
        self.assertEqual(self.host.under,[self.a])
        self.assertEqual(self.a.status, PROPER)
        self.assertEqual(self.a.back, 0)
        self.assertEqual(self.b.back, 5)
        self.assertEqual(self.t.out[0][5:9],bytes([0,wire.REMOVED,0,wire.CLOSED]))

    def test_completed_summon_requires_the_same_printing_throughout(self):
        self.a.status, self.a.back = PROPER, 3
        self.move = PublicMove(self.move)
        self.move.back = 3
        for old, status in ((0,PROPER),(90,PROPER),(80,0)):
            self.a.code, self.a.status = old, status
            first = self.picked_row()
            confirmed = self.confirmed()
            self.assertIsNotNone(first)
            self.assertIsNotNone(confirmed)
            self.a.code, self.a.status = 80, PROPER
            self.assertIsNone(covered.acknowledge(self.t,first,self.second,(57,0),self.events,[])[1])
            self.t.rows = [self.move,self.end]
            with self.assertRaisesRegex(ValueError,"visible pile"):
                covered.attached(self.t,confirmed,0,self.move[2],(1,5,1),80,self.host)
        self.assertFalse(self.host.under)

    def test_previously_promoted_back_uses_its_own_sdk_index(self):
        # Original SDK order A, B, open. MD moved A to the end.
        # The user chose B, row zero in MD and row one in the SDK.
        t = self.t
        self.a.back, self.b.back = 1, 2
        t.field.promoted[0,wire.REMOVED] = [self.b,self.open,self.a]
        t.slots = {(0,17,i): (0,wire.REMOVED,index,face)
                   for i,(index,face) in enumerate(((1,wire.CLOSED),(2,wire.OPEN),(0,wire.CLOSED)))}
        self.board.update(snapshot([0,9,0]))
        self.rows[1] = dict(api="pick",args=[1],candidate_slot=[0,17,1],card_id=9)
        self.rows[2] = dict(api="pick",args=[2],candidate_pile=[0,17],card_id=0)
        self.assertIsNone(self.confirmed())
        self.reply[0] = (self.reply[0][0],bytes([1,1]))
        self.assertEqual(self.confirmed().index,0)
        t.slots[0,17,0] = (0,wire.REMOVED,0,wire.CLOSED)
        self.assertIsNone(self.confirmed())
        t.slots[0,17,0] = (0,wire.REMOVED,1,wire.CLOSED)
        t.board.update(snapshot([9,0],under=1))
        self.post()
        self.assertEqual(self.host.under,[self.b])
        self.assertEqual(t.field.pile(0,17),[self.a,self.open])
        self.assertEqual(t.out[0][5:9],bytes([0,wire.REMOVED,1,wire.CLOSED]))
        self.assertEqual(self.a.code,0)

    def test_two_piles_share_the_menu_but_not_the_slot_numbers(self):
        t = self.t
        for board in (self.board,t.board):
            board["counts"][1][17] = 1
            board["cards"].append(dict(player=1,locate=17,index=0,face_up=True,card_id=9))
        t.field.pile(1,17).append(Card(90,wire.OPEN,arrival=2))
        self.first["frame"]["selection"]["count"] = 4
        self.second["frame"]["selection"] = dict(min=1,max=1,count=4,multi=True,picked=[1])
        self.second["frame"]["choices"][0]["args"] = [1]
        self.rows.insert(0,dict(api="pick",args=[0],candidate_slot=[1,17,0],card_id=9))
        for i,row in enumerate(self.rows):
            row["args"] = [i]
        self.picked[0]["choice"] = 1
        self.events.extend([dict(name="TurnChange"),dict(name="PhaseChange")])
        raw = self.reply[0][0][0]
        packet = raw[:5]+bytes([4])+wire.pack("<I4B",90,1,wire.REMOVED,0,wire.OPEN)+raw[6:]
        self.reply = [([packet],bytes([1,3]))]
        self.board.update(turn=5,turn_player=1,phase=5)
        self.board["counts"][0][15] = 12
        t.board.update(turn=6,turn_player=0,phase=0)
        t.board["counts"][0][15] = 11
        t.board["counts"][0][13] = 1
        self.assertEqual(self.confirmed().index,0)
        self.rows[0]["candidate_slot"][2] = 1
        self.assertIsNone(self.confirmed())
        self.rows[0]["candidate_slot"][2] = 0
        tail = [["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0],["CardMove",9 << 16,30,26,0]]
        with self.assertRaisesRegex(ValueError,"another link"):
            self.post(tail=tail[:2])
        tail[-1][-1] = 7
        with self.assertRaisesRegex(ValueError,"another link"):
            self.post(tail=tail)
        self.assertFalse(t.out)
        tail[-1][-1] = 0
        for obj,key,bad in ((tail[-1],3,26 | 255 << 6),(self.board["counts"][0],15,0),
                            (t.board["counts"][0],13,0),(t.board["counts"][0],15,12),
                            (t.board,"turn",5),(t.board,"turn_player",1),(t.board,"phase",1)):
            old,obj[key] = obj[key],bad
            with self.assertRaisesRegex(ValueError,"another link"):
                self.post(tail=tail)
            obj[key] = old
        self.assertFalse(t.out)
        self.post(tail=tail)
        self.assertEqual(self.host.under,[self.a])
        self.assertEqual(self.t.out[0][5:9],bytes([0,wire.REMOVED,0,wire.CLOSED]))

    def test_draw_then_one_shuffle_of_the_same_hand_keeps_the_selected_back(self):
        self.events.extend([dict(name="TurnChange"),dict(name="PhaseChange")])
        self.board.update(turn=20,turn_player=1,phase=5)
        self.board["counts"][0][15] = 15
        self.board["counts"][0][13] = 6
        after = self.t.board
        after.update(turn=21,turn_player=0,phase=0)
        after["counts"][0][15] = 14
        after["counts"][0][13] = 7
        tail = [["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0],
                ["CardMove",9<<16,30,26|6<<6,0],["HandShuffle",0,0,0,0]]
        for bad in ([*tail,tail[3]], [*tail[:2],tail[3],tail[2]], [*tail[:3],["DeckShuffle",0,0,0,0]]):
            with self.assertRaisesRegex(ValueError,"another link"):
                self.post(tail=bad)
        for k in (1,2,3,4):
            tail[3][k] ^= 1
            with self.assertRaisesRegex(ValueError,"another link"):
                self.post(tail=tail)
            tail[3][k] ^= 1
        after["counts"][0][2] = 1
        with self.assertRaisesRegex(ValueError,"another link"):
            self.post(tail=tail)
        after["counts"][0][2] = 0
        self.assertFalse(self.host.under)
        self.assertEqual(self.b.code,80)
        self.post(tail=tail)
        self.assertEqual(self.host.under,[self.a])
        self.assertEqual(self.t.out[0][5:9],bytes([0,wire.REMOVED,0,wire.CLOSED]))
        self.assertEqual(self.t.field.pile(0,17),[self.b,self.open])

    def test_an_unlisted_pile_does_not_shift_the_menu(self):
        for board in (self.board,self.t.board):
            board["counts"][1][17] = 1
            board["cards"].append(dict(player=1,locate=17,index=0,face_up=True,card_id=9))
        self.assertEqual(self.confirmed().prefix,())
        for board in (self.board,self.t.board):
            board["cards"][-1]["face_up"] = False
        self.post()
        self.assertEqual(self.host.under,[self.a])

    def test_the_next_request_can_be_at_attack_declaration(self):
        self.board.update(turn=3,turn_player=0,phase=2)
        t = self.t
        t.board.update(turn=3,turn_player=0,phase=3)
        for board in (self.board,t.board):
            board["cards"].append(dict(player=0,locate=4,index=0,card_id=9,face_up=True))
            board["counts"][0][4] = 1
        tail = [["PhaseChange",0,3,0,0],["BattleAttack",1024,1,-1,0],["BattleAttack",1024,1,5,0]]
        with self.assertRaisesRegex(ValueError,"another link"):
            self.post(tail=tail[:-1])
        before = self.board["cards"].pop()
        self.board["counts"][0][4] = 0
        with self.assertRaisesRegex(ValueError,"another link"):
            self.post(tail=tail)
        self.board["cards"].append(before)
        self.board["counts"][0][4] = 1
        now = t.board["cards"][-1]
        for change in ({"card_id":0},{"card_id":8},{"face_up":False},{"overlay":-1}):
            with patch.dict(now,change),self.assertRaisesRegex(ValueError,"another link"):
                self.post(tail=tail)
        for key,value in (("turn",4),("phase",4),("turn_player",1)):
            old = t.board[key]
            t.board[key] = value
            with self.assertRaisesRegex(ValueError,"another link"):
                self.post(tail=tail)
            t.board[key] = old
        for row,key,change in ((0,1,1),(1,1,256),(1,3,5),(2,2,0),(2,3,3)):
            old = tail[row][key]
            tail[row][key] = change
            with self.assertRaisesRegex(ValueError,"another link"):
                self.post(tail=tail)
            tail[row][key] = old
        for event in (self.move,self.end,tail[1],["CardFlipTurn",0,1,0,0],["BattleRun",0,0,0,0]):
            with self.assertRaisesRegex(ValueError,"another link"):
                self.post(tail=[*tail,event])
        self.assertFalse(self.host.under)
        self.post(tail=tail)
        self.assertEqual(self.host.under,[self.a])
        self.assertEqual(self.a.code,80)
        self.assertEqual(len(t.out),1)

    def test_set_target_only_supplies_an_occupied_position(self):
        class Back(dict):
            def get(self,key,*default):
                if key=="card_id":
                    raise AssertionError("a set target has no public name")
                return super().get(key,*default)
        for board in (self.board,self.t.board):
            board.update(turn=4,turn_player=0,phase=3)
            board["cards"].extend([dict(player=0,locate=0,index=0,card_id=9,face_up=True),
                                   Back(player=1,locate=2,index=0,face_up=False)])
            board["counts"][0][0] = board["counts"][1][2] = 1
        self.post(tail=[["BattleAttack",0,1,-1,0],["BattleAttack",0,1,2,0]])
        self.assertEqual(self.host.under,[self.a])

    def test_wrong_movement_survivor_and_host_are_rejected_before_placement(self):
        for obj,key,bad in ((self.move,2,34),(self.move,3,16384+128+11),(self.end,3,2),
                            (self.t.facts["field"][0],"under",[9]),(self.t.board["cards"][2],"card_id",9),
                            (self.t.board["cards"][2],"overlay",2),(self.t.board["counts"][1],5,1),
                            (self.t.board["cards"][1],"card_id",8)):
            old,obj[key] = obj[key],bad
            with self.assertRaises(ValueError):
                self.post()
            obj[key] = old
            self.assertFalse(self.t.out)
            self.assertFalse(self.host.under)
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            self.post(13)
