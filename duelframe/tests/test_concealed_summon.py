"""Bind a face-down hand summon only by what this seat can see."""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow import eligibility, engine
from duelframe.shadow.base import Lost
from duelframe.shadow.ledger import Ledger, HAND
from duelframe.shadow.shadow import Shadow


class ConcealedSummon(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next = 0,1,5,0
        s.waiting = ("WaitInput",8,51,0,0)
        s.want = [
            ["CardHappen",16474,51,11<<16,51],["ChainSet",0,HAND,1,51],
            ["ChainRun",0,HAND,1,51],["ChainStep",0,HAND,0,51],["HandShuffle",0,0,0,0],
            ["CardMove",3<<16,26,32776,0],["RunSpSummon",32776,0,0,0],
            ["CutinSuccess",0,0,0x84,0],["ChainEnd",0,HAND,1,51],
        ]
        s.uids = [4,4,4,0,0,0,0,0,0]
        self.facts = dict(log_at=0,log=deepcopy(s.want))
        s.asked = [dict(end=len(s.want),said=[dict(facts=self.facts)])]
        self.link = dict(uid=4,player=0,zone=HAND,number=1,card=51,effect=11,state=1,targets=[])
        s.public = SimpleNamespace(chain=[self.link],resolving=1,locked=[],activating=None)
        s.seat = SimpleNamespace(stays={},visible={})
        b = s.book = Ledger(lambda *_:True)
        initial = [b.new(i) for i in range(4)]
        self.stays = b.mix(4,initial)
        b.about = [0]*5+[self.stays[0],self.stays[0],0,0]
        b.need(self.stays[0],"n")
        b.need(self.stays[2],"n")
        s.owner = lambda way:2*way
        s.loose = lambda uid:uid in (6,8)
        s.card = {2:50,4:51,6:52,8:53}.get
        s.name = Mock(side_effect=AssertionError("must not assign a name"))
        s.stats,s.excluded = Counter(),{}
        s.held,s.stay = set(),{}
        self.hand = [2,4,6,8]
        s.pile = lambda *args:self.hand.copy()
        s.uid = lambda p,z,i:self.hand[i] if z==HAND else 0
        s.exchange = self.exchange
        s.e = Mock(waiting=s.waiting,side_effect=self.query)
        s.e.slots.return_value = [(0,HAND,i) for i in range(4)]
        s.whose = Mock(return_value=0)

    def query(self,op,p,z,i=0):
        if op=="DuelGetCardNum":
            return len(self.hand) if z==HAND else 0
        if op=="DuelComGetCommandMask":
            return engine.TARGET if self.hand[i] != 2 else 0
        if op in ("DuelGetHandCardOpen","DuelGetCardFace"):
            return 0
        self.fail(op)

    def exchange(self,p,z,i,j):
        self.assertEqual((p,z),(0,HAND))
        self.hand[i],self.hand[j] = self.hand[j],self.hand[i]

    def test_single_free_tail_supplies_the_requested_slot_before_the_command(self):
        s = self.s
        self.assertTrue(eligibility.align_hidden_hand_summon(s))
        self.assertEqual(self.hand,[8,4,6,2])
        self.assertEqual([s.owner(s.book.of[t]) for t in self.stays],self.hand)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,HAND,0,12)]])
        s.whose.assert_not_called()
        self.assertFalse(eligibility.align_hidden_hand_summon(s))
        self.assertEqual(s.stats["hand exit bound by the shuffled summon"],1)
        self.assertEqual(s.want,self.facts["log"])
        self.assertEqual(s.book.crossed,[])

    def test_a_slot_cached_mask_cannot_change_the_assignment_or_the_saved_hand(self):
        s = self.s
        s.e.side_effect = lambda op,p,z,i=0: (engine.TARGET if i==3 else 0) if (
            op=="DuelComGetCommandMask") else self.query(op,p,z,i)
        self.assertFalse(eligibility.align_hidden_hand_summon(s))
        self.assertEqual(self.hand,[2,4,6,8])
        self.assertEqual([s.owner(s.book.of[t]) for t in self.stays],self.hand)
        self.assertEqual((s.book.swaps,s.book.crossed,s.stats),(0,[],Counter()))
        self.assertEqual(s.ways(),[])

    def test_a_legal_mask_still_requires_the_chain_source_and_unique_instances(self):
        for hand in ([8,2,6,10],[8,4,6,6],[8,4,6,0]):
            self.hand[:] = hand
            with self.assertRaisesRegex(Lost,"inconsistent hand"):
                self.s.ways()

    def test_the_displaced_card_cannot_be_reserved_in_another_ledger(self):
        s = self.s
        for table in (s.stay,s.seat.visible,s.seat.stays):
            table[2] = s.cursor
            self.assertFalse(eligibility.align_hidden_hand_summon(s))
            table.clear()
        s.held.add(2)
        self.assertFalse(eligibility.align_hidden_hand_summon(s))

    def test_neither_a_committed_slot_nor_an_ambiguous_choice_can_be_exchanged(self):
        s = self.s
        for item,key,value in ((s.book.kind,self.stays[2],None),(s.book.name,self.stays[3],21),
                               (s.book.name,self.stays[0],53),(s.uids,1,2),
                               (self.link,"targets",[[0,HAND,3]]),(self.link,"uid",2),
                               (self.facts,"log_at",1),(s.asked[0],"end",8)):
            with self.subTest(key=key,value=value):
                old,item[key] = item[key],value
                self.assertFalse(eligibility.align_hidden_hand_summon(s))
                item[key] = old
                self.assertEqual(self.hand,[2,4,6,8])
        s.seat.stays[8] = (1,0,HAND,53)
        self.assertFalse(eligibility.align_hidden_hand_summon(s))
        s.seat.stays.clear()
        s.excluded[5,8] = {53}
        self.assertFalse(eligibility.align_hidden_hand_summon(s))

    def test_proof_requires_the_complete_uninterrupted_link_and_the_real_hand_exit(self):
        for i,column in ((0,2),(0,3),(1,1),(2,2),(3,4),(4,1),(5,1),(5,2),(5,4),(6,1),(7,3),(8,3)):
            with self.subTest(row=i,column=column):
                s = self.s
                s.want[i][column] ^= 1
                self.facts["log"] = deepcopy(s.want)
                self.assertIsNone(eligibility.hidden_hand_summon(s))
                s.want[i][column] ^= 1
