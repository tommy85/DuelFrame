"""An automatic hand exit names one physical copy in the local queue."""
from collections import Counter
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import pending
from duelframe.shadow.base import HAND,GRAVE
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class ShuffledExit(unittest.TestCase):
    def prepare(self,p=1):
        s = self.s = Shadow.__new__(Shadow)
        t = 1-p
        s.me,s.him,s.cursor,s.next,s.stats = p,t,5,0,Counter()
        self.hand = [p+2,p+4,p+6]
        self.grave = [p+8]
        self.names = {p+2:71,p+4:72,p+6:71,p+8:73,t+10:93}
        s.uid = lambda player,z,i:10+t if (player,z,i)==(t,7,0) else 0
        s.card = self.names.get
        s.pile = lambda owner,z:list({HAND:self.hand,GRAVE:self.grave}[z])
        s.e = Mock(waiting=None,work=bytearray(pending.LENGTH+4))
        s.e.side_effect = lambda fn,*a:{"DuelGetCardNum":1,"DuelGetTurnNum":1,"DuelWhichTurnNow":p,
                                        "DuelGetCurrentPhase":2}.get(fn,int(a[:2]==(t,7)))
        struct.pack_into("<I",s.e.work,pending.LENGTH,1)
        struct.pack_into("<II",s.e.work,pending.QUEUE,(2*HAND+p)<<15|0x30,(p+6)<<16|0x4310)
        s.public = SimpleNamespace(resolving=1,locked=[],activating=None,
                                   chain=[dict(number=1,state=1,player=t,uid=10+t,card=93,zone=7,effect=12,targets=[])])
        s.uids = [0,10+t,10+t,10+t,0,0,0]
        s.want = [["HandShuffle",p,0,0,0],["CardHappen",16398|t,93,12<<16,93],
                  ["ChainSet",257*t,7,1,93],["ChainRun",257*t,7,1,93],["ChainStep",257*t,7,0,93],
                  ["CardMove",6<<16,2*HAND+p,16480+p,71],["ChainEnd",257*t,7,1,93]]
        counts = [[0]*18 for _ in range(2)]
        counts[p][HAND] = counts[p][GRAVE] = 2
        counts[t][7] = 1
        self.board = dict(my_player=p,turn=1,phase=2,turn_player=p,counts=counts,cards=[
            dict(player=p,locate=z,index=i,card_id=name,face_up=z==GRAVE) for z,group in ((HAND,[72,71]),(GRAVE,[73,71]))
            for i,name in enumerate(group)])
        self.board["cards"].append(dict(player=t,locate=7,index=0,card_id=93,face_up=True))
        s.asked = [dict(end=7,said=[dict(frame=dict(board=self.board),facts=dict(chain=[],locked=[]))])]
        book = s.book = Ledger(lambda *_:True)
        self.prior = [book.new(None) for u in self.hand]
        s.here = {book.of[k]:u for k,u in zip(self.prior,self.hand)}
        for k,u in zip(self.prior,self.hand):
            book.name[k] = s.card(u)
        self.slots = book.mix(0,self.prior)
        book.about = [0,0,0,0,0,self.slots[0],0]
        def swap(player,z,i,j):
            self.assertEqual((player,z),(p,HAND))
            self.hand[i],self.hand[j] = self.hand[j],self.hand[i]
        s.exchange = Mock(side_effect=swap)
        return s

    def test_the_queued_copy_leaves_and_the_other_keeps_its_own_history(self):
        for p in (1,0):
            s = self.prepare(p)
            work = bytes(s.e.work)
            self.assertTrue(s.shuffled_hand_exit(5))
            self.assertEqual(self.hand,[p+6,p+4,p+2])
            self.assertEqual([s.owner(s.book.of[t]) for t in self.prior],[p+2,p+4,p+6])
            self.assertEqual([s.owner(s.book.of[t]) for t in self.slots],self.hand)
            self.assertFalse(s.shuffled_hand_exit(5))
            s.exchange.assert_called_once()
            self.assertEqual(s.book.swaps,1)
            self.assertEqual(work,bytes(s.e.work))

    def test_contradictory_history_never_changes_a_slot(self):
        s = self.prepare()
        for row,column in ((0,1),(1,1),(1,2),(1,3),(2,4),(3,3),(4,2),(5,1),(5,2),(5,3),(5,4),(6,1)):
            s.want[row][column] ^= 1
            self.assertFalse(s.shuffled_hand_exit(5),(row,column))
            s.want[row][column] ^= 1
        for table,change in ((self.board,dict(my_player=0)),(self.board["cards"][0],dict(card_id=71)),
                             (s.asked[0],dict(end=6)),(s.public.chain[0],dict(targets=[[0,1,0]])),
                             (s.book.excluded,{self.slots[0]:{self.prior[2]}})):
            with patch.dict(table,change):
                self.assertFalse(s.shuffled_hand_exit(5))
        with patch.object(s.e,"side_effect",lambda *a:1):
            self.assertFalse(s.shuffled_hand_exit(5))
        self.assertEqual(self.hand,[3,5,7])
        self.assertFalse(s.book.swaps)
        s.exchange.assert_not_called()

    def test_another_local_event_is_not_evidence(self):
        s = self.prepare()
        for pos in (pending.LENGTH,pending.QUEUE,pending.QUEUE+2,pending.QUEUE+4,pending.QUEUE+5,pending.QUEUE+6):
            s.e.work[pos] ^= 1
            self.assertFalse(s.shuffled_hand_exit(5))
            s.e.work[pos] ^= 1
        s.uids[1] = 21
        self.assertFalse(s.shuffled_hand_exit(5))
        s.exchange.assert_not_called()

    def test_published_effect_source_phase_and_faces_are_required(self):
        s = self.prepare()
        for table,change in ((self.board,dict(turn=2)),(self.board,dict(phase=4)),(self.board,dict(turn_player=0)),
                             (self.board["cards"][0],dict(face_up=True)),(self.board["cards"][3],dict(face_up=False)),
                             (self.board["cards"][4],dict(card_id=94)),
                             (s.asked[0]["said"][0]["facts"],dict(chain=[{}]))):
            with patch.dict(table,change):
                self.assertFalse(s.shuffled_hand_exit(5))
        s.want[1][1] += 64
        self.assertFalse(s.shuffled_hand_exit(5))
        s.want[1][1] -= 64
        s.uids[1:4] = [7]*3
        s.public.chain[0]["uid"] = 7
        self.assertFalse(s.shuffled_hand_exit(5))
        s.exchange.assert_not_called()
