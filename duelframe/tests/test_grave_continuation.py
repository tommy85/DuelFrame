"""A hidden hand cannot add an unwitnessed member to a public grave group."""
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch

from duelframe.shadow import eligibility as el
from duelframe.shadow.base import GRAVE, HAND, TRAP
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class GraveContinuation(TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,4,0
        s.want = [["HandShuffle",1,0,0,0],["CardMove",5<<16,91,32777,0],
                  ["ChainRun",257,9,1,80],["ChainStep",257,9,0,80]]
        s.uids = [0,7,17,0]
        s.excluded,s.shown,s.held = {},{},set()
        s.public = Obj(said=dict(text=285,mix=[]),chain=[dict(number=1,player=1,zone=9,card=80,
                       uid=17,state=1,targets=[])],locked=[],activating=None,resolving=1)
        b = s.book = Ledger(lambda *args:True)
        initial = [b.new(0),b.new(0)]
        b.learn(initial[0],91)
        b.learn(initial[1],92)
        self.stays = b.mix(0,initial)
        b.kind[self.stays[1]] = "m2"
        b.about = [0,self.stays[1],0,0]
        s.owner = {1:5,2:7}.get
        s.way = {5:1,7:2}.get
        s.suits = lambda mid,kind:kind=="m2" and mid in (91,92)
        self.cards = {5:91,7:92,9:93,11:93,13:94}
        s.card = s.real = self.cards.get
        s.first = lambda mid:mid
        self.piles = {HAND:[5],GRAVE:[9,11,13]}
        s.pile = lambda p,z:self.piles[z][:]
        s.uid = lambda p,z,i:7 if (p,z,i)==(1,4,0) else 0
        s.e = lambda *args:0
        s.seat = Obj(stays={9:(1,1,GRAVE,93),11:(2,1,GRAVE,93),13:(3,1,GRAVE,94)})
        s.arrivals = Obj(by_row={4:s.seat.stays[11],7:s.seat.stays[13]})
        self.point = Obj(cursor=4,waiting=("RunList",1,6,0,1),next=0,offer=[5,9,11,13],n=1,
                         ways=[[("DuelListSetCardExData",2,1),("DuelListSetIndex",2)]])
        s.stack = [self.point]
        board = self.board = dict(my_player=0,counts=[[0]*18 for _ in (0,1)],cards=[])
        for z,mid in ((0,93),(2,94)):
            dst = 1|z<<1|3<<14
            s.want += [["CardMove",3<<16,16481,dst,mid],["RunSpSummon",dst,0,0,mid],
                       ["CutinSuccess",1,0,132,mid]]
            board["counts"][1][z] = 1
            board["cards"].append(dict(player=1,locate=z,index=0,card_id=mid,face_up=True))
        s.want.append(["ChainEnd",257,9,1,80])
        board["counts"][1][GRAVE] = board["counts"][1][HAND] = 1
        board["cards"].append(dict(player=1,locate=GRAVE,index=0,card_id=93,face_up=True))
        board["counts"][1][4] = 1
        board["cards"].append(dict(player=1,locate=4,index=0,card_id=0,face_up=False))
        self.facts = dict(log_at=2,log=deepcopy(s.want[2:]),hand=[],pile_refs=[[4,2],[7,3]])
        s.asked = [dict(end=11,said=[dict(frame=dict(board=board),facts=self.facts)])]

    def role(self):
        return el.unresolved_hand_candidate(self.s,4,self.s.asked[0]["end"])

    def test_only_the_unresolved_hand_slot_is_temporarily_excluded(self):
        s = self.s
        snapshot = deepcopy((s.want,s.book.ways,s.book.of,self.piles,self.cards))
        self.assertEqual(self.role(),{5:TRAP})
        self.assertEqual(snapshot,(s.want,s.book.ways,s.book.of,self.piles,self.cards))
        s.stack.append(Obj(cursor=4,waiting=self.point.waiting,next=0,offer=[13],n=1,
                           ways=[[("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]]))
        self.assertEqual(self.role(),{5:TRAP})

    def test_no_inference_without_continuous_identity_and_complete_group(self):
        s = self.s
        for obj,changes in ((s.asked[0],dict(end=10)),(self.facts,dict(pile_refs=[[4,1],[7,3]])),
                            (self.facts,dict(hand=[[0,91]])),(self.board["cards"][0],dict(face_up=False)),
                            (vars(self.point),dict(offer=[5,11,9,13])),
                            (vars(self.point),dict(waiting=("RunList",1,39,0,1))),
                            (s.public.chain[0],dict(targets=[dict(uid=5)])),(s.excluded,{(4,5):{91}}),
                            (s.public.chain[0],dict(targets=[dict(uid=7)])),(s.excluded,{(4,7):{92}}),
                            (vars(s),dict(suits=lambda mid,kind:mid==91)),
                            (vars(s),dict(suits=lambda mid,kind:mid==92)),
                            (self.board["cards"][-1],dict(face_up=True)),(self.board["cards"][-1],dict(card_id=92)),
                            (s.shown,{7:92}),(vars(s),dict(held={5})),(vars(s),dict(suits=lambda *x:False))):
            with patch.dict(obj,changes):
                self.assertFalse(self.role(),changes)
        s.arrivals.by_row[4] = s.seat.stays[9]
        self.assertFalse(self.role())
        s.arrivals.by_row[4] = s.seat.stays[11]
        for i in self.stays:
            s.book.name[i] = s.book.label(s.book.of[i])
            self.assertFalse(self.role())
            s.book.name[i] = 0
        s.book.excluded[self.stays[0]] = {2}
        self.assertFalse(self.role())

    def test_reentry_before_the_same_snapshot_does_not_certify_the_original_stay(self):
        s = self.s
        for z in (0,2,4):
            origin = 1|z<<1|1<<14
            s.want = s.want[:11]+[["CardMove",0,origin,16417,93],["CardMove",3<<16,16417,origin,93]]
            self.facts["log"] = deepcopy(s.want[2:])
            s.asked[0]["end"] = len(s.want)
            self.assertFalse(self.role())
