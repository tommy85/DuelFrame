"""A public choice of all survivors can identify an otherwise anonymous transfer."""
from copy import deepcopy
import unittest

from duelframe.shadow.display import transferred_name
from duelframe.shadow.base import DECK, HAND
from duelframe.shadow.course import Course
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.piles import Arrivals


def fixture(p=0):
    other = 1-p
    ask = ["RunList",p,9,0]
    chain = [dict(player=p,number=1,state=1,card=84,zone=10,effect=11,targets=[])]
    step = [["ChainRun",257*p,10,1,84],["ChainStep",257*p,10,0,84]]
    board = dict(my_player=p,turn=1,turn_player=0,phase=2,counts=[[0]*18 for _ in (0,1)])
    board["counts"][p][DECK],board["counts"][other][HAND] = 31,4
    start = dict(ask=ask,chain=chain,said=dict(text=59,mix=[]),locked=[],resolving=1)
    order, group = [2,0,1], [81,32,42]
    previous = dict(end=9,ask=ask,said=[])
    for i in range(4):
        choices = [dict(card_id=name,api="pick",args=[j],own_deck_candidate=True)
                   for j,name in enumerate(group) if j not in order[:i]]
        if not choices:
            choices.append(dict(api="multi",args=order))
        selection = dict(min=3,max=3,multi=True,count=3,picked=order[:i])
        frame = dict(board=board,choices=choices,window="RunList",subtype=9,selection=selection)
        facts = dict(start,log=step if not i else [],log_at=7 if not i else 9)
        previous["said"].append(dict(row=2 if not i else 0,facts=facts,frame=frame))
    view = deepcopy(board)
    view["counts"][p][DECK] -= 1
    view["counts"][other][HAND] += 1
    log = [["CardLockon",p,DECK|i<<8,2,name] for i,name in enumerate(group)]
    log.append(["CardMove",11<<16,2*DECK+p,other|HAND<<1|4<<6,0])
    after = dict(start,ask=["RunList",p,6,0],said=dict(text=51,mix=[]),log_at=9,log=log,chain=deepcopy(chain))
    remaining = [dict(api="list",args=[i],card_id=mid,own_deck_candidate=True) for i,mid in enumerate([42,81])]
    final = dict(board=view,window="RunList",subtype=6,choices=remaining,
                 selection=dict(min=1,max=1,multi=False,count=2,picked=[]))
    return previous,dict(frame=final,facts=after)


class Transfer(unittest.TestCase):
    def test_course_preserves_explicit_names_and_checks_the_new_hand_slot(self):
        for origin,expected in (("menu",32),("hand",81),("board",42),("missing",0)):
            with self.subTest(origin=origin):
                prev,q = fixture()
                s = Course()
                s.him,s.me,s.first = 1,0,int
                s.asked,s.battle_steps = [prev],{}
                s.book,s.arrivals = Ledger(lambda *_:True),Arrivals()
                count = 3 if origin=="missing" else 4
                s.want = [["CardMove",9<<16,31,27+64*i,0] for i in range(count)]
                s.want += [["PhaseChange",0,2,0,0] for _ in range(7-count)]
                s.want += prev["said"][0]["facts"]["log"]
                s.uids = [0]*len(s.want)
                s.book.read(s.want)
                q["frame"]["board"]["cards"] = []
                q["facts"]["hand"] = [[4,81]] if origin=="hand" else []
                if origin=="board":
                    q["frame"]["board"]["cards"].append(dict(player=1,locate=HAND,index=4,card_id=42))
                s.tell(q)
                self.assertEqual(s.book.card(len(s.want)-1)[0],expected)
                self.assertEqual(s.book.odd,[])
                self.assertEqual(s.want[-1][4],0)

    def test_complete_group_and_current_menu_alone_for_both_seats(self):
        for p in (0,1):
            prev,q = fixture(p)
            before = deepcopy((prev,q))
            self.assertEqual(transferred_name(prev,q,p,int),32)
            self.assertEqual((prev,q),before)
            self.assertIsNone(transferred_name(prev,q,1-p,int))
            self.assertIsNone(transferred_name(prev,q,p,lambda name:42 if name==32 else name))
            q["row"] = 0
            self.assertEqual(transferred_name(prev,q,p,int),32)

    def test_unrelated_choice_or_chain_cannot_supply_a_name(self):
        prev,q = fixture()
        frame,facts = q["frame"],q["facts"]
        for obj,field,bad in ((prev,"end",8),(prev,"said",prev["said"][:-1]),
                              (prev["said"][0],"row",True),(prev["said"][1],"row",1),
                              (prev["said"][1]["frame"]["selection"],"picked",[1]),
                              (prev["said"][-1]["frame"]["choices"][0],"args",[0,1,2]),
                              (facts,"resolving",2),(facts["chain"][0],"card",31),
                              (facts,"said",dict(text=246,mix=[])),(facts,"locked",[1]),
                              (frame["board"],"turn",2),(frame["board"]["counts"][0],DECK,31),
                              (frame["board"]["counts"][1],HAND,4),
                              (frame["choices"][0],"own_deck_candidate",False),
                              (frame["choices"][0],"candidate_slot",[1,13,0]),
                              (frame["choices"][0],"card_id",81),(frame["choices"][0],"card_id",9),
                              (frame["selection"],"min",0),(frame["selection"],"picked",[1])):
            with self.subTest(field=field,bad=bad):
                old,obj[field] = obj.get(field) if isinstance(obj,dict) else obj[field],bad
                self.assertIsNone(transferred_name(prev,q,0,int))
                obj[field] = old
        for i,j in ((0,1),(0,2),(0,3),(1,4),(3,1),(3,2),(3,3),(3,4)):
            facts["log"][i][j] ^= 1
            self.assertIsNone(transferred_name(prev,q,0,int))
            facts["log"][i][j] ^= 1

    def test_incomplete_or_mislabelled_rows_are_not_evidence(self):
        for stage in (0,1,2,4):
            for field,bad in (("candidate_pile",[1,16]),("candidate_slot",[0,13,0]),("origin","other"),
                              ("text_id",5),("own_deck_candidate",False),("args",[False])):
                prev,q = fixture()
                row = (q if stage==4 else prev["said"][stage])["frame"]["choices"][0]
                row[field] = bad
                self.assertIsNone(transferred_name(prev,q,0,int),(stage,field))
        for stage in (0,1):
            prev,q = fixture()
            row = prev["said"][stage]["frame"]["choices"]
            row[0] = row[-1]
            self.assertIsNone(transferred_name(prev,q,0,int))
            row.pop(0)
            self.assertIsNone(transferred_name(prev,q,0,int))
