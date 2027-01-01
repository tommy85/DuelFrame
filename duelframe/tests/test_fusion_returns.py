"""A face-down hand return and promoted graveyard returns can share one name."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import payments
from duelframe.shadow.base import EXTRA, GRAVE, HAND


def receipt(kind, offer, index):
    calls = [("DuelDlgSetResult",1)] if kind==39 else []
    calls.extend([("DuelListSetCardExData",index,1),("DuelListSetIndex",index)])
    return Obj(cursor=2,next=0,waiting=("RunList",1,kind,0,1),why=f"RunList 1 {kind}",
               n=1,ways=[calls],offer=offer)


class Returns(unittest.TestCase):
    def scene(self, count):
        s = Obj(me=0,him=1,cursor=2,next=0,uids=[3,0])
        chain = dict(number=1,state=1,player=1,zone=9,uid=3,card=70,targets=[])
        s.public = Obj(said=dict(text=1,mix=[[1,12],[8,count]]),resolving=1,
                       chain=[chain],activating=None,locked=[])
        s.waiting = ("RunList",1,39,0,1)
        s.e = Mock(return_value=0,waiting=s.waiting)
        s.card = lambda u: {3:70,15:90}.get(u,55)
        s.whose = lambda k: 5
        piles = {HAND:[7,5],GRAVE:[9,11,13],EXTRA:[15]}
        s.pile = lambda p,z:piles[z]
        s.stack = [receipt(6,[15],0)]
        s.want = [["ChainRun",257,9,1,70],["ChainStep",257,9,0,70],
                  ["CardLockon",1,269,2,55],["CardMove",0,16475,31,0]]
        s.seat,s.arrivals = Obj(stays={}),Obj(by_row={})
        for i,u in enumerate([9,13,11][:count-1]):
            s.seat.stays[u] = s.arrivals.by_row[4+i] = (22+i,1,GRAVE,55)
            s.want.append(["CardMove",0,16545-i*64,31,55])
        s.want.extend([["CardMove",3<<16,29,16385,90],["RunSpSummon",16385,0,0,90],
                       ["CutinSuccess",1,0,0x805,90],["DeckShuffle",1,0,0,0],["ChainEnd",257,9,1,70]])
        ask = ["RunDialog",4,1,3]
        facts = dict(log_at=0,log=s.want,ask=ask)
        s.asked = [dict(ask=ask,end=len(s.want),said=[dict(facts=facts,frame=dict(board=dict(my_player=0)))])]
        return s

    @patch.dict(payments.PRINTED,{90:(0x41,)})
    def test_choose_by_origin_and_public_arrival_without_reordering_the_pile(self):
        for count in (2,3,4):
            s = self.scene(count)
            offered = [[55,u,z] for u,z in [(7,HAND),(11,GRAVE),(5,HAND),(13,GRAVE),(9,GRAVE)]]
            taken = []
            for u in [5,9,13,11][:count]:
                i = payments.returned_fusion(s,offered,taken)
                self.assertIsNotNone(i)
                self.assertEqual(offered[i][1],u)
                s.stack.append(receipt(39,[x[1] for x in offered],i))
                offered.pop(i)
                taken.append(u)
            self.assertEqual(s.pile(1,GRAVE),[9,11,13])

    @patch.dict(payments.PRINTED,{90:(0x41,)})
    def test_reject_unproved_or_stale_instance(self):
        for issue in ("stale","hand","product","shuffle","prefix","promotion","link","truncated"):
            s = self.scene(3)
            s.stack.append(receipt(39,[7,5,9,13],1))
            if issue=="stale": s.seat.stays[9] = (1,1,GRAVE,55)
            if issue=="hand": s.whose = lambda k:7
            if issue=="product": s.stack[0].offer[0] = 19
            if issue=="shuffle": s.want[-2][1] = 0
            if issue=="prefix": s.stack[-1].offer[1] = 7
            if issue=="promotion": s.want[4][2] -= 64
            if issue=="link": s.uids[0] = 17
            if issue=="truncated": s.asked[0]["end"] -= 1
            self.assertIsNone(payments.returned_fusion(s,[[55,13,GRAVE],[55,9,GRAVE]],[5]),issue)
