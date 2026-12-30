"""Confirmations of equivalent hidden copies must respect the published slot."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from duelframe.shadow import eligibility
from duelframe.shadow.base import HAND, MONSTER
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class ShownCost(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        p = s.him = 1
        s.me,s.cursor,s.next = 0,2,0
        s.stats,s.held,s.stay = Counter(),set(),{}
        s.want = [["HandShuffle",p,0,0,0],["CardHappen",16403,77,12<<16,77],
                  ["CardLockon",p,269,2,99],["ChainSet",257,9,1,77],["HandShuffle",p,0,0,0]]
        s.uids = [0,3,0,0,0]
        active = dict(player=p,zone=9,uid=3,card=77,effect=12)
        s.public = SimpleNamespace(chain=[],locked=[],resolving=None,activating=active,showing=(p,HAND,0))
        self.hand = [5,7]
        s.pile,s.card = lambda owner,z:self.hand[:],{3:77,5:99,7:99}.get
        s.uid = lambda owner,z,i:3 if (owner,z,i)==(1,9,0) else 0
        s.real = s.card
        self.word = 1<<16|5
        def engine(fn,*args):
            if fn=="DuelGetHandCardOpen":
                return int(args==(1,0))
            return {"DuelGetTurnNum":1,"DuelGetCurrentPhase":2,"DuelWhichTurnNow":1,
                    "DuelGetCardNum":1,"DuelGetLP":8000,"DuelGetCardFace":1}[fn]
        s.e = Mock(side_effect=engine)
        s.e.waiting = ("RunDialog",2,590,self.word,0)
        s.e.dialog.return_value = dict(mix=[[1,595],[5,77]])
        s.trail = [("HandOpen",1,2,5),("CardLockon",1,13,2)]
        s.waiting = ("RunDialog",3,351,0,1)
        s.stack = [SimpleNamespace(cursor=2,next=0,waiting=s.waiting,n=1,ways=[[("DuelDlgSetResult",1)]])]
        s.whose = lambda n:0
        book = s.book = Ledger(lambda *args:True)
        a,b = book.new(None),book.new(None)
        book.name[a] = book.name[b] = 99
        s.here = {book.of[a]:5,book.of[b]:7}
        s.way = lambda u:{5:1,7:2}[u]
        post = book.mix(0,[a,b])
        book.name[post[1]] = 99
        book.about = [0,0,post[1],0,0]
        counts = [[0]*18,[0]*18]
        counts[p][9],counts[p][HAND] = 1,2
        source = dict(player=p,locate=9,index=0,card_id=77,face_up=True)
        board = dict(my_player=0,turn_player=1,turn=1,phase=2,lp=[8000,8000],counts=counts,cards=[source])
        frame = dict(board=board,window="RunDialog",subtype=4)
        ask = ["RunDialog",4,1,3]
        chain = [dict(player=p,zone=9,number=1,card=77,effect=12,state=0,targets=[],now=[p,9,0])]
        self.facts = dict(hand=[],ask=ask,chain=chain,locked=[],activating=None,resolving=None,
                          happened=[dict(turn=1,player=p,zone=9,card=77,effect=12)])
        s.asked = [dict(end=5,ask=ask,said=[dict(frame=frame,facts=self.facts)])]
        def exchange(player,zone,i,j):
            self.assertEqual((player,zone),(1,HAND))
            self.hand[i],self.hand[j] = self.hand[j],self.hand[i]
        s.exchange = exchange

    def test_only_the_confirmed_copy_moves_and_the_ledger_agrees(self):
        s = self.s
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        self.assertTrue(eligibility.align_shown_cost(s,self.word))
        self.assertEqual(self.hand,[7,5])
        self.assertEqual(s.owner(s.book.of[s.book.about[2]]),5)
        self.assertFalse(s.book.crossed)
        self.assertFalse(eligibility.align_shown_cost(s,self.word))
        self.assertEqual(s.stats["hand disclosure bound at confirmation"],1)

    def test_the_current_reveal_cannot_certify_an_earlier_copy(self):
        s = self.s
        s.real = lambda uid:s.book.label(s.way(uid))
        for stay in (1,2):
            s.book.name[stay] = 0
            if stay == 2:
                self.assertEqual(s.real(7),99)
            self.assertFalse(eligibility.align_shown_cost(s,self.word))
            self.assertEqual(self.hand,[5,7])
            s.book.name[stay] = 99
        self.assertTrue(eligibility.align_shown_cost(s,self.word))

    def delayed_copy(self):
        s = self.s
        s.want.extend([["ChainRun",257,9,1,77],["ChainStep",257,9,0,77],
                       ["ChainEnd",257,9,1,77],["CardLockon",1,13,2,99]])
        self.facts.update(log_at=0,log=s.want[:])
        s.asked[0]["end"] = len(s.want)
        s.e.waiting = s.waiting
        s.public.showing = None
        s.shown,s.excluded = {},{}
        s.e.side_effect = lambda fn,*args:{"DuelGetCardNum":2,"DuelGetCardFace":int(args[1]!=HAND)
                                             if len(args)>1 else 0,"DuelGetHandCardOpen":0}[fn]
        s.book.name[1] = 0
        earlier = s.book.shuffles[0][1]
        later = s.book.mix(4,earlier)
        s.book.name[later[0]] = 99
        s.book.about += [0,0,0,later[0]]
        s.uids.extend([0]*4)
        return s

    def test_copy_only_identified_after_a_shuffle_does_not_preempt_the_reveal(self):
        s = self.delayed_copy()
        snapshot = s.book.of[:],s.book.name[:]
        self.assertEqual(eligibility.anonymous_before_disclosure(s),{5:MONSTER})
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        self.assertEqual((s.book.of,s.book.name),snapshot)
        self.assertEqual(self.hand,[5,7])
        s.book.name[1] = 99
        self.assertFalse(eligibility.anonymous_before_disclosure(s))

    def test_never_suppress_a_known_or_reserved_printing(self):
        s = self.delayed_copy()
        for attr,value in (("held",{5}),("shown",{5:99}),("stay",{5:2}),
                           ("excluded",{(2,5):{99}}),("excluded",{(2,7):{99}})):
            with patch.object(s,attr,value):
                self.assertFalse(eligibility.anonymous_before_disclosure(s))
        for obj,entry in ((s.asked[0],dict(end=6)),(self.facts,dict(log_at=1)),
                          (vars(s.public),dict(locked=[1])),(s.public.activating,dict(effect=13))):
            with patch.dict(obj,entry):
                self.assertFalse(eligibility.anonymous_before_disclosure(s))
        for i,j,value in ((1,1,16405),(2,2,13),(3,3,2),(4,1,0),(5,2,8),(6,4,79)):
            row = s.want[i]
            old,row[j] = row[j],value
            self.assertFalse(eligibility.anonymous_before_disclosure(s))
            row[j] = old
        self.assertEqual(eligibility.anonymous_before_disclosure(s),{5:MONSTER})

    def test_requires_the_later_printing_and_its_separate_public_reveal(self):
        s = self.delayed_copy()
        b = s.book
        with patch.dict(b.never,{1:{98}}):
            self.assertFalse(eligibility.anonymous_before_disclosure(s))
        with patch.dict(s.asked[0],end=8),patch.dict(self.facts,log=s.want[:8]):
            self.assertFalse(eligibility.anonymous_before_disclosure(s))
        t = b.about[8]
        b.name[t] = 98
        self.assertFalse(eligibility.anonymous_before_disclosure(s))
        b.name[t] = 99
        self.assertEqual(eligibility.anonymous_before_disclosure(s),{5:MONSTER})

    def test_require_the_callback_answer_complete_chain_and_same_shuffle(self):
        s = self.s
        self.assertFalse(eligibility.align_shown_cost(s,5))
        for obj,field,value in ((s.stack[0],"next",1),(s.stack[0],"ways",[[("DuelDlgSetResult",0)]]),
                                (s.e,"waiting",("RunDialog",2,590,self.word,1)),(s,"held",{7}),
                                (s,"real",{5:0,7:99}.get),(s,"trail",[]),(s.public,"locked",[7])):
            with patch.object(obj,field,value):
                self.assertFalse(eligibility.align_shown_cost(s,self.word),field)
        for obj,field,value in ((self.facts,"hand",[[0,99]]),(self.facts["chain"][0],"card",78),
                                (s.asked[0],"end",4),(s.public.activating,"uid",9)):
            with patch.dict(obj,{field:value}):
                self.assertFalse(eligibility.align_shown_cost(s,self.word))
        with patch.object(s,"mixed",lambda x,y:None):
            self.assertFalse(eligibility.align_shown_cost(s,self.word))
        s.book.excluded[s.book.about[2]] = {1}
        before = s.book.of[:]
        self.assertFalse(eligibility.align_shown_cost(s,self.word))
        self.assertEqual(s.book.of,before)
        self.assertEqual(self.hand,[5,7])
