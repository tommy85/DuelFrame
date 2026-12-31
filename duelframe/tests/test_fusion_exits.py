"""One public Fusion group can include several copies from the hand."""
from collections import Counter
from contextlib import contextmanager
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import engine, payments
from duelframe.shadow.base import HAND, EXTRA
from duelframe.shadow.shadow import Shadow


def point(prompt, calls, offer=()):
    return Obj(cursor=2,next=0,waiting=prompt,ways=[calls],n=1,applied={tuple(calls)},offer=offer)


class FusionExits(unittest.TestCase):
    def setUp(self):
        self.slots = [(1,2,0),(1,HAND,0),(1,HAND,2)]
        self.members = [7,9,13]
        self.offered = {pos:pos for pos in self.slots}
        self.ids = {**dict(zip(self.slots,self.members)),(1,HAND,1):11}
        self.piles = {EXTRA:[15,17],HAND:[9,11,13]}
        self.exposed = set()
        self.occupied = {(1,2)}
        self.moves = [("CardMove",7,16389,16417),("CardMove",9,27,16481),("CardMove",13,91,16545)]
        link = dict(number=1,state=1,zone=11,player=1,card=66,uid=5)
        self.want = [["ChainRun",257,11,1,66],["ChainStep",257,11,0,66],
                     ["CardMove",0,16389,16417,67],["CardMove",0,27,16481,68],
                     ["CardMove",0,91,16545,68],["CardMove",3<<16,29,16391,69],
                     ["RunSpSummon",16391,0,0,69],["CutinSuccess",1,0,0x805,69],["ChainEnd",257,11,1,66]]
        self.request = dict(ask=["RunDialog",4,1,3],log_at=0,log=self.want)
        frame = dict(board=dict(my_player=0))
        q = dict(end=9,ask=self.request["ask"],said=[dict(facts=self.request,frame=frame)])
        def query(op,*args):
            if op=="DuelGetCardNum":
                return len(self.piles[args[1]]) if args[1] in self.piles else int(args in self.occupied)
            if op=="DuelGetCardFace" and args[1]==EXTRA:
                return int(self.piles[EXTRA][args[2]] in self.exposed)
            return engine.TARGET if op=="DuelComGetCommandMask" else 1
        e = Mock(side_effect=query)
        public = Obj(activating=None,resolving=1,locked=[],chain=[link],said=dict(text=92,mix=[]))
        self.s = Obj(e=e,public=public,want=self.want,uids=[5,0],him=1,me=0,cursor=2,next=0,asked=[q],
                     pile=lambda p,z:self.piles[z],card={5:66,7:67,9:68,11:70,13:68,15:69,17:69}.get,
                     uid=lambda *pos:self.ids.get(pos),whose=lambda i:self.members[i-2])
        self.finish = ("RunFusion",1,15,3)
        self.choice = point(("RunList",1,6,0,1),[("DuelListSetCardExData",0,1),("DuelListSetIndex",0)],[15,17])
        self.picks = [point(("WaitInput",8,66,2,1),[("DuelComDoCommand",*slot,12)]) for slot in self.slots]
        for guard in (patch.dict(payments.PRINTED,{69:(0x41,0,0,1)}),
                      patch.object(engine,"aside",self.aside),patch.object(engine,"after",self.after)):
            guard.start()
            self.addCleanup(guard.stop)

    @contextmanager
    def aside(self,e):
        prompt = e.waiting
        try:
            yield
        finally:
            e.waiting = prompt

    def after(self,e,calls,seen,*,stop_at=None):
        if stop_at:
            self.assertEqual(stop_at,"RunFusion")
            self.assertEqual(calls,[("DuelComCancelCommand2",1)])
            seen.extend([*self.moves,self.finish])
            return
        slot = calls[0][1:4]
        i = self.slots.index(slot)
        ask = ("WaitInput",8,66,4 if i==2 else 2)
        seen.extend([("MaterialSet",1,slot[1],i<<16|self.members[i]),ask])
        e.waiting = (*ask,1)
        return ask

    def check(self,n=0):
        s = self.s
        s.stack = [self.choice,*self.picks[:n]]
        s.e.waiting = s.waiting = ("WaitInput",8,66,4 if n==3 else 2,1)
        result = payments.fusion_exits(s,self.offered,self.slots[:n][::-1])
        self.assertEqual(s.e.waiting,s.waiting)
        return result

    def test_compaction_does_not_merge_two_copies(self):
        for i,slot in enumerate(self.slots):
            self.assertEqual(self.check(i),[("DuelComDoCommand",*slot,12)])
        self.assertEqual(self.check(3),[("DuelComCancelCommand2",1)])

    def test_each_confirmed_prefix_yields_only_the_next_command(self):
        s = Shadow.__new__(Shadow)
        s.__dict__.update(vars(self.s))
        s.stats,s.room,s.say = Counter(),True,None
        s.whose = lambda i:self.members[i-2] if 2<=i<5 else 0
        self.choice.why = "RunList 1 6"
        for p in self.picks:
            p.why = "WaitInput 8 66"
        for i in range(4):
            s.stack = [self.choice,*self.picks[:i]]
            s.e.waiting = s.waiting = ("WaitInput",8,66,4 if i>=2 else 2,1)
            s.e.slots.return_value = self.slots[i:]+[(1,HAND,1)]
            expected = (self.picks[i].ways[0] if i<3 else [("DuelComCancelCommand2",1)])
            self.assertEqual(s.ways(),[expected])
        self.assertEqual(s.stats["fusion selection verified by public exits"],4)

    def test_reject_changed_source_question_product_and_prefix(self):
        for obj,k,v in ((self.want[3],2,91),(self.want[4],2,155),(self.want[4],4,67),
                        (self.want[3],3,16545),(self.want[1],2,9),(self.want[7],3,5),
                        (self.want[8],3,2),(self.s.uids,0,3),(self.s.asked[0],"end",8),
                        (self.choice.offer,0,17),(self.request,"log_at",1)):
            old,obj[k] = obj[k],v
            self.assertIsNone(self.check(),(k,v))
            obj[k] = old
        self.picks[0].applied.clear()
        self.assertIsNone(self.check(1))

    def test_changed_native_receipt_cannot_commit_a_choice(self):
        self.offered.pop(self.slots[0])
        self.assertIsNone(self.check())
        self.finish = ("RunFusion",1,17,3)
        self.assertIsNone(self.check(1))
        self.finish = ("RunFusion",1,15,3)
        self.moves[1] = ("CardMove",13,27,16481)
        self.assertIsNone(self.check(2))

    def test_only_the_selected_product_can_supply_the_closed_exit(self):
        self.exposed.add(15)
        self.assertIsNone(self.check())
        self.exposed = {17}
        self.assertTrue(self.check())
        self.occupied.add((1,3))
        self.assertIsNone(self.check())
        self.want[5][3] = self.want[6][1] = 16389
        self.assertTrue(self.check())
        self.want[5][3] = self.want[6][1] = 16395
        self.occupied.add((0,6))
        self.assertIsNone(self.check())
