"""A full banished list, the acknowledged single pick and its public result."""
from types import SimpleNamespace
import unittest

from duelframe.room import covered, wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import Standing
from duelframe.room.tell import Teller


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
            wire.pack("<I4B",0,0,wire.REMOVED,i,pos) for i,pos in enumerate((wire.CLOSED,wire.CLOSED,wire.OPEN)))
        self.reply = [([raw],bytes([1,0]))]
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

    def post(self,at=12):
        fake = SimpleNamespace(covered_pick=self.confirmed(),departures={},pending_events=[])
        self.assertIsNotNone(fake.covered_pick)
        self.t.rows = Standing.conversion_rows(fake,at,[self.move,self.end])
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
