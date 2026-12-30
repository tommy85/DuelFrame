"""One activated copy and an anonymous namesake in a shuffled hand."""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock, patch

from duelframe.shadow.base import HAND
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class ClosedSummon(TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        b = s.book = Ledger(lambda *_:True)
        s.me,s.him,s.cursor,s.next,s.stats = 0,1,2,0,Counter()
        self.have = [3,5,7,9]
        self.want = list(self.have)
        before = self.before = [b.new(0) for _ in self.have]
        b.learn(before[0],70)
        b.learn(before[1],90)
        after = self.after = b.mix(1,before)
        b.learn(after[0],70)
        b.about = [before[0],0,0,0,0,0,after[0],0,0,0]
        s.owner = lambda w:self.have[w-1]
        self.names = {3:70,5:90,7:200,9:200}
        s.card = self.names.__getitem__
        s.real = {3:70,5:90}.get
        s.loose = lambda u:u in (7,9)
        s.name = Mock(side_effect=self.names.__setitem__)
        s.excluded = {}
        link = self.link = dict(player=1,zone=HAND,number=1,card=70,uid=3,state=0,targets=[])
        s.public = Obj(chain=[link],resolving=None,activating=None)
        s.e = lambda fn,p,*args:int(fn=="DuelGetCardFace" and args[1]==0)
        s.want = [["ChainSet",257,HAND,1,70],["HandShuffle",1,0,0,0],["HandShuffle",0,0,0,0],
                  ["ChainRun",257,HAND,1,70],["ChainStep",257,HAND,0,70],
                  ["CardMove",6<<16,16388,16416,45],
                  ["CardMove",3<<16,27,16393,70],["RunSpSummon",16393,0,0,70],
                  ["CutinSuccess",1,0,132,70],["ChainEnd",257,HAND,1,70]]
        board = self.board = dict(my_player=0,counts=[[0]*18 for _ in range(2)],
                                  cards=[dict(player=1,locate=4,index=0,face_up=True,card_id=70)])
        board["counts"][1][HAND] = 3
        board["counts"][1][4] = 1
        self.facts = dict(log_at=1,log=s.want[1:],hand=[])
        s.asked = [dict(end=10,said=[dict(frame=dict(board=board),facts=self.facts)])]

    def bind(self):
        self.s.hand_faces(0,1,self.have,self.want)

    def test_only_a_previously_unknown_instance_takes_the_revealed_name(self):
        self.link["targets"] = [dict(uid=7)]
        self.bind()
        self.assertEqual(self.want,[9,5,7,3])
        self.assertEqual(self.names,{3:70,5:90,7:200,9:70})
        self.s.name.assert_called_once_with(9,70)
        self.assertEqual(self.s.book.excluded,{self.after[0]:{self.before[0]}})
        self.assertTrue(all(self.s.book.sound(w) for w in self.s.book.ways))
        self.bind()
        self.s.name.assert_called_once()

    def unchanged(self):
        before = deepcopy(self.s.book.of)
        self.bind()
        self.assertEqual(self.s.book.of,before)
        self.assertEqual(self.have,self.want)
        self.assertFalse(self.s.book.excluded)
        self.s.name.assert_not_called()

    def test_no_hidden_binding_from_a_later_or_inconsistent_interval(self):
        s = self.s
        for target,changes in ((s.asked[0],dict(end=9)),(self.link,dict(state=2)),
                               (self.link,dict(uid=7)),(self.link,dict(card=71)),
                               (self.facts,dict(hand=[[0,70]])),(self.facts,dict(log_at=2)),
                               (self.board["cards"][0],dict(face_up=False)),
                               (self.board["cards"][0],dict(card_id=71))):
            with patch.dict(target,changes):
                self.unchanged()
        for k,i,v in ((3,3,2),(4,4,90),(5,2,27),(6,2,16411),(6,3,16395),(7,4,71),(8,3,5),(9,3,2)):
            old,s.want[k][i] = s.want[k][i],v
            self.unchanged()
            s.want[k][i] = old
        self.s.want += [["CardMove",0,16393,16417,70],["CardMove",3<<16,31,16393,70]]
        self.s.asked[0]["end"] += 2
        self.facts["log"] = self.s.want[1:]
        self.unchanged()

    def test_cannot_reassign_a_chain_target_or_an_excluded_copy(self):
        self.link["targets"] = [dict(uid=7)]
        self.s.excluded = {(6,9):{70}}
        self.unchanged()
        self.s.excluded.clear()
        self.link["targets"].append(dict(uid=9))
        self.unchanged()

    def test_simulation_name_is_not_prior_evidence_of_identity(self):
        self.names[7] = 70
        self.link["targets"] = [dict(uid=7)]
        with patch.dict(self.s.asked[0],end=6):
            self.unchanged()
        self.board["counts"][1][4] = 0
        self.unchanged()
        self.board["counts"][1][4] = 1
        for number in (1,2):
            other = dict(self.link,uid=5,number=number)
            with patch.dict(vars(self.s.public),chain=[self.link,other]):
                self.unchanged()
        self.bind()
        self.assertEqual(self.want,[9,5,7,3])
        self.s.name.assert_called_once_with(9,70)

    def test_previously_disclosed_twin_still_requires_an_unreserved_slot(self):
        self.names[7] = 70
        self.s.book.learn(self.before[2],70)
        self.link["targets"] = [dict(uid=7)]
        self.unchanged()
        self.link["targets"] = []
        self.s.excluded = {(6,7):{70}}
        self.unchanged()
        self.s.excluded = {}
        self.bind()
        self.assertEqual(self.want,[7,5,3,9])
        self.s.name.assert_not_called()
