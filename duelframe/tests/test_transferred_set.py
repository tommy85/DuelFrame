"""The original owner of an anonymous Set can survive a hand shuffle."""
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace

from duelframe.shadow.ledger import Ledger,HAND,DECK
from duelframe.shadow.shadow import Shadow


def position(p,zone,index=0):
    return p | zone<<1 | index<<6


class TransferredSet(unittest.TestCase):
    def prepare(self,me=0,seen=None):
        p = 1-me
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = me,p,1,3
        s.waiting = ("WaitInput",2,0,2,p)
        s.e = Mock(waiting=s.waiting,side_effect=lambda api,*args:
                   {"DuelGetTurnNum":5,"DuelWhichTurnNow":p,"DuelGetCurrentPhase":2}.get(api,0))
        s.public = SimpleNamespace(chain=[],activating=None,resolving=None,locked=[])
        s.uid,s.loose,s.exchange = lambda *a:0,lambda u:u==10+p,Mock()
        s.excluded,s.here = set(),{}
        self.hand = [10+p,20+me]
        s.pile = lambda a,z:self.hand.copy() if (a,z)==(p,HAND) else []
        s.card = {10+p:65,20+me:77}.get
        s.uids = self.hand + [0,0,0,0]
        s.want = [["CardMove",9<<16,position(p,DECK),position(p,HAND),0],
                  ["CardMove",11<<16,position(me,DECK),position(p,HAND,1),0],
                  ["HandShuffle",p,0,0,0],
                  ["CardMove",5<<16,position(p,HAND),position(p,2)|32768,0],
                  ["CardSet",p,2,1,0],["CutinSuccess",p,0,4096,0]]
        s.book = Ledger(lambda *_:True)
        s.book.read(s.want[:2])
        s.book.learn(s.book.about[1],77)
        s.book.read(s.want[2:3])
        if seen == "show":
            mark = ["CardLockon",p,HAND | 1<<8,2,77]
            s.book.read([mark])
            s.want.insert(3,mark)
            s.uids.insert(3,self.hand[1])
            s.cursor += 1
        if seen == "slot":
            s.book.lie(dict(my_player=me,cards=[]),[[1,77]])
        previous = [(p,HAND,k,stay) for k,stay in enumerate(s.book.at[p,HAND])]
        s.book.read(s.want[s.cursor:])
        board = dict(my_player=me,turn=5,turn_player=p,phase=2,counts=[[0]*18 for _ in range(2)],
                     cards=[dict(player=p,locate=2,index=0,face_up=False,card_id=0)])
        board["counts"][p][2] = board["counts"][p][HAND] = 1
        facts = dict(log_at=s.cursor,log=s.want[s.cursor:],hand=[],chain=[],locked=[])
        s.asked = [dict(end=s.cursor,lies=previous),dict(end=s.cursor+3,said=[dict(frame=dict(board=board),facts=facts)])]
        if seen == "slot":
            s.asked[0]["said"] = [dict(facts=dict(hand=[[1,77]]),frame=dict(board=dict(cards=[])))]
        self.calls = [("DuelComDoCommand",p,HAND,0,6)]
        return s

    def test_only_the_proven_transfer_is_bound_to_a_face_down_set(self):
        for me in (0,1):
            s = self.prepare(me)
            self.assertTrue(s.transferred_set(self.calls))
            s.exchange.assert_called_once_with(1-me,HAND,0,1)
            self.assertEqual(s.book.card(3)[0],77)
            self.assertEqual(s.want[3][4],0)
            self.assertFalse(s.transferred_set(self.calls))
            s.exchange.assert_called_once()

    def test_cannot_rebind_a_known_card_or_cross_the_current_interval(self):
        s = self.prepare()
        q = s.asked[-1]
        packet = q["said"][0]
        board,facts = packet["frame"]["board"],packet["facts"]
        for obj,change in ((q,dict(end=5)),(s.asked[0],dict(end=2)),
                           (facts,dict(hand=[[0,67]])),(facts,dict(chain=[{}])),
                           (board["cards"][0],dict(face_up=True)),(board["cards"][0],dict(card_id=67)),
                           (board,dict(phase=3)),(board,dict(my_player=1))):
            with patch.dict(obj,change):
                self.assertFalse(s.transferred_set(self.calls))
        for k,i in ((5,3),(5,4),(4,2),(3,3),(3,2),(1,2),(2,1)):
            s.want[k][i] ^= 1
            self.assertFalse(s.transferred_set(self.calls))
            s.want[k][i] ^= 1
        with patch.object(s,"loose",lambda u:False):
            self.assertFalse(s.transferred_set(self.calls))
        s.book.name[s.book.about[1]] = 0
        self.assertFalse(s.transferred_set(self.calls))
        self.assertEqual(s.book.card(3)[0],0)
        s.exchange.assert_not_called()

    def test_a_previous_reveal_or_open_slot_remains_fixed_after_the_panel_closes(self):
        for evidence in ("show","slot"):
            s = self.prepare(seen=evidence)
            was = tuple(s.book.of),tuple(s.book.name)
            self.assertFalse(s.transferred_set(self.calls))
            self.assertEqual(was,(tuple(s.book.of),tuple(s.book.name)))
            s.exchange.assert_not_called()
