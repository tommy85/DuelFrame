"""A blind choice can be followed by a filter before any move is visible."""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock,patch
import struct

from duelframe.shadow import display, pending
from duelframe.shadow.base import DECK, LOW
from duelframe.shadow.shadow import Shadow


class RemainingMenu(TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 0,1,3,5
        s.waiting = ("RunList",1,138,0,1)
        self.types = {11:1,12:1,30:4,31:4,32:4}
        self.names = {2:11,4:30,6:31,8:32,10:12}
        self.shown = {2:0,4:1,6:2}
        s.uids = [12,0,2,4,6]
        s.want = [["ChainRun",0,7,1,89],["ChainStep",0,7,0,89]]
        s.want.extend([["CardLockon",0,i<<8|DECK,2,code] for i,code in enumerate((11,30,31))])
        self.link = dict(player=0,number=1,card=89,zone=7,state=1,targets=[],effect=11)
        s.public = Obj(chain=[dict(self.link,uid=12)],shown={DECK:(self.shown,{})},locked=[],
                       said=dict(text=246,mix=[]),activating=None,resolving=1)
        s.e = Mock(waiting=s.waiting,work=bytearray(LOW))
        s.e.side_effect = lambda api,*args:{"DuelGetTurnNum":3,"DuelWhichTurnNow":0,
                                            "DuelGetCurrentPhase":2,"DuelGetCardNum":5}[api]
        s.card,s.first = self.names.__getitem__,lambda name:name
        s.pile = lambda p,z:list(self.names)
        s.e.list.return_value = dict(min=1,max=1,multi=False)
        s.items = lambda:[[0,0,DECK,0,0,0] for _ in range(3)]
        s.whose,s.stats,s.stack = lambda i:0,Counter(),[]
        struct.pack_into("<IIH3H",s.e.work,pending.OPERATION,pending.BLIND_GROUP,2,13,6,2,4)
        s.asked = [self.packet([12,11],1,0), self.packet([31,30,32],1,1),
                   self.packet([31,32],0,2),self.packet([30],None,3)]

    def packet(self,names,row,step):
        ask = ["RunList",0,6,0]
        board = dict(turn=3,phase=2,turn_player=0,my_player=0,counts=[[0]*18 for _ in range(2)])
        board["counts"][0][DECK] = 5
        choices = [dict(card_id=name,api="list",args=[i],own_deck_candidate=True,text_id=0)
                   for i,name in enumerate(names)]
        frame = dict(window="RunList",subtype=6,board=board,choices=choices,
                     selection=dict(min=1,max=1,count=len(names),multi=False,picked=[]))
        log = self.s.want[:2] if step==0 else self.s.want[2:5] if step==3 else []
        facts = dict(chain=[deepcopy(self.link)],ask=ask,locked=[],activating=None,resolving=1,
                     log=deepcopy(log),log_at=0 if step==0 else 2,said=dict(text=293 if step==3 else 59,mix=[]))
        item = dict(frame=frame,facts=facts)
        if row is not None:
            item["row"] = row
        return dict(ask=ask,end=2 if step<3 else 5,said=[item])

    def test_only_the_owners_submitted_group_and_remaining_choices(self):
        s = self.s
        for menu,result in (([30],31),([31],30),([31,30],11)):
            s.asked[-1] = self.packet(menu,None,3)
            self.assertEqual(display.remaining_choice(s,self.shown,self.types),result)
            # Neither a later submitted index nor the following public
            # event belongs to this question.
            s.asked[-1]["said"][0]["row"] = 99
            s.want.append(["CardMove",0,30,16418,32])
            self.assertEqual(display.remaining_choice(s,self.shown,self.types),result)
            s.want.pop()

    def test_repeat_names_preserve_multiplicity(self):
        s = self.s
        s.want[-1][-1] = self.names[6] = 30
        s.asked[1:] = [self.packet([30,30,32],0,1),self.packet([30,32],0,2),self.packet([30],None,3)]
        self.assertEqual(display.remaining_choice(s,self.shown,self.types),30)
        s.asked[-1] = self.packet([30,30],None,3)
        self.assertEqual(display.remaining_choice(s,self.shown,self.types),11)

    def test_four_reveals_check_each_intermediate_remaining_menu(self):
        s = self.s
        s.cursor,s.next = 6,4
        s.want.append(["CardLockon",0,3<<8|DECK,2,32])
        s.uids.append(8)
        self.shown[8] = 3
        def choice(rows,index):
            return self.packet(rows,index,2)
        last = self.packet([30,32],None,3)
        last["end"] = 6
        last["said"][0]["facts"]["log"] = deepcopy(s.want[2:])
        s.asked = [self.packet([12,11],1,0),choice([31,30,32],1),
                   choice([32,31],1),choice([32],0),last]
        self.assertEqual(display.remaining_choice(s,self.shown,self.types),31)
        for i,rows in ((2,[31,30]),(3,[32,31])):
            original = s.asked[i]
            s.asked[i] = choice(rows,0)
            self.assertIsNone(display.remaining_choice(s,self.shown,self.types))
            s.asked[i] = original

    def test_the_remaining_name_must_not_choose_an_illustration(self):
        s = self.s
        self.types[130] = 4
        s.first = lambda c:30 if c==130 else c
        s.want[-1][-1] = self.names[6] = 130
        s.asked[1:] = [self.packet([30,30,32],0,1),self.packet([30,32],0,2),self.packet([30],None,3)]
        self.assertIsNone(display.remaining_choice(s,self.shown,self.types))
        s.asked[-1] = self.packet([30,30],None,3)
        self.assertEqual(display.remaining_choice(s,self.shown,self.types),11)
        self.names[4] = s.want[-2][-1] = 130
        s.asked[-1] = self.packet([30],None,3)
        self.assertEqual(display.remaining_choice(s,self.shown,self.types),130)
        del self.types[130]
        self.assertIsNone(display.remaining_choice(s,self.shown,self.types))
        self.types[130] = 1
        self.assertIsNone(display.remaining_choice(s,self.shown,self.types))

    def test_declines_incomplete_or_conflicting_evidence(self):
        s = self.s
        for menu in ([],[11],[32],[30,30],[11,31]):
            s.asked[-1] = self.packet(menu,None,3)
            self.assertIsNone(display.remaining_choice(s,self.shown,self.types))
        s.asked[-1] = self.packet([30],None,3)
        last = s.asked[-1]["said"][0]
        for record,fields in ((last["frame"]["selection"],dict(min=0)),
                              (last["frame"]["choices"][0],dict(own_deck_candidate=False)),
                              (last["frame"]["choices"][0],dict(candidate_slot=[1,13,0])),
                              (last["facts"]["chain"][0],dict(effect=12)),
                              (last["facts"],dict(log_at=3)),(last["frame"]["board"],dict(turn=5)),
                              (s.asked[1]["said"][0],dict(row=0)),(s.asked[0],dict(end=3)),
                              (self.shown,{2:1,4:0}),(self.types,{30:1})):
            with patch.dict(record,fields):
                self.assertIsNone(display.remaining_choice(s,self.shown,self.types),fields)
        s.asked[2] = self.packet([31,31],0,2)
        self.assertIsNone(display.remaining_choice(s,self.shown,self.types))

    def test_one_private_reply_and_no_writes_to_the_ledger(self):
        s = self.s
        s.want.append(["CardMove",0,30,16418,30])
        s.whose = lambda n:self.assertLess(n,s.cursor)
        before = (bytes(s.e.work),deepcopy(self.shown),deepcopy(s.asked))
        with patch("duelframe.shadow.rules.CARD_TYPES",self.types):
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1),("DuelListSetIndex",0)]])
            self.assertEqual(before,(bytes(s.e.work),self.shown,s.asked))
            s.e.list.return_value["min"] = 0
            self.assertEqual(s.ways(),[])
