"""Recover several graveyard cards before the next question to our seat."""
from collections import Counter
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from duelframe.shadow import engine, piles
from duelframe.shadow.base import DECK, GRAVE, HAND
from duelframe.shadow.shadow import Shadow


class Recoveries(TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor,s.stack = 0,1,0,2,[]
        self.grave = [3,5,7,9]
        self.order = [9,7,3]
        self.names = {3:50,5:50,7:51,9:52}
        s.public = SimpleNamespace(said=dict(text=88,mix=[]),chain=[
            dict(player=1,zone=9,number=1,card=40,state=1,uid=11)],resolving=1,activating=None,locked=[])
        s.e = Mock(side_effect=lambda api,p,z:len(self.grave) if z==GRAVE else 1)
        s.card,s.first = self.names.__getitem__,lambda n:n
        s.pile = lambda p,z:self.grave[:] if z==GRAVE else [13] if z==HAND else []
        s.seat = SimpleNamespace(stays={u:(u+1,1,GRAVE,c)for u,c in self.names.items()})
        s.uids = [11,0]
        s.want = [["ChainRun",257,9,1,40],["ChainStep",257,9,0,40]]
        s.arrivals = SimpleNamespace(by_row={})
        self.facts = dict(chain=[],locked=[],resolving=None,pile_refs=[])
        for i,u in enumerate(self.order):
            key,mid = len(s.want),s.card(u)
            s.arrivals.by_row[key] = s.seat.stays[u]
            self.facts["pile_refs"].append([key,u+1])
            s.want.extend([["CardMove",0,16417+(3-i)*64,27+(i+1)*64,mid],
                           ["CardLockon",1,HAND+(i+1)*256,2,mid]])
        s.want.extend([["ChainEnd",257,9,1,40],["HandShuffle",1,0,0,0]])
        self.counts = [[0]*18 for _ in range(2)]
        self.counts[1][GRAVE],self.counts[1][HAND] = 1,4
        self.left = dict(player=1,locate=GRAVE,index=0,card_id=50,face_up=True)
        self.board = dict(my_player=0,counts=self.counts,cards=[self.left])
        s.asked = [dict(end=len(s.want),said=[dict(frame=dict(board=self.board),facts=self.facts)])]
        s.waiting = self.prompt(6)

    def prompt(self,kind):
        return "RunList",1,kind,0,1

    def pick(self,offer,index):
        kind = self.s.waiting[2]
        calls = engine.submit(None,"RunList",kind,dict(api="list",args=[index]))
        self.s.stack.append(SimpleNamespace(next=0,cursor=2,waiting=self.s.waiting,
                            why=f"RunList 1 {kind}",offer=offer,ways=[calls],n=1))
        self.s.waiting = self.prompt(39)

    def lookup(self,offer):
        s = self.s
        actual = piles.recovered_group(s,[[s.card(u),u,GRAVE]for u in offer])
        if actual is None:
            return None
        if not actual:
            return []
        return next((x[1] for x in actual[0] if x[0]=="DuelListSetCardExData"),"pass")

    def test_after_public_group_no_fallback_to_same_name(self):
        s = self.s
        s.stats,s.whose,s.say = Counter(),lambda n:None,None
        s.e.list.side_effect = lambda:dict(min=1,max=1,multi=False,items=s.items())
        self.pick([3,5,9,7],2)
        self.pick([5,7,3],1)
        s.items = lambda:[[50,5,GRAVE,0,8,0]]
        self.assertEqual(s.ways(),[])
        s.first = lambda mid:50 if mid==150 else mid
        s.items = lambda:[[150,3,GRAVE,0,8,0]]
        self.assertEqual(s.ways(),[])
        s.items = lambda:[[50,3,GRAVE,0,8,0]]
        self.assertEqual(s.ways(),[engine.submit(None,"RunList",39,dict(api="list",args=[0]))])
        self.pick([3],0)
        s.items = lambda:[[50,5,GRAVE,0,8,0]]
        self.assertEqual(s.ways(),[engine.submit(None,"RunList",39,dict(api="pass",args=[]))])
        s.stack[-1].offer = [5]
        self.assertEqual(s.ways(),[])

    def test_unused_deck_rows_do_not_supply_a_public_grave_identity(self):
        s = self.s
        self.counts[1][DECK] = 1
        old = s.pile
        s.pile = lambda p,z:[15] if z==DECK else old(p,z)
        s.want.insert(8,["DeckShuffle",1,0,0,0])
        s.asked[0]["end"] += 1
        for offer,index in (([3,5,9,7],3),([5,7,3],2),([5,3],2),([5],None)):
            items = [[self.names[u],u,GRAVE] for u in offer]
            reply = dict(api="pass",args=[]) if index is None else dict(api="list",args=[index])
            calls = [engine.submit(None,"RunList",s.waiting[2],reply)]
            for mid in (0,50,52,99):
                self.assertEqual(piles.recovered_group(s,[[mid,15,DECK]]+items),calls)
            for row in ([52,15,GRAVE],[50,3,DECK],[0,17,DECK],[50,15,HAND]):
                self.assertEqual(piles.recovered_group(s,[row]+items),[])
            if index is not None:
                self.pick([15]+offer,index)
        self.counts[1][DECK] = 0
        self.assertEqual(self.lookup([5]),[])
        self.counts[1][DECK] = 1
        s.stack[0].offer[0] = 13
        self.assertEqual(self.lookup([5]),[])
        s.stack[0].offer[0] = 15
        s.stack[0].ways = [engine.submit(None,"RunList",6,dict(api="list",args=[0]))]
        self.assertEqual(self.lookup([5]),[])

    def test_verify_mixed_menu_within_the_active_observation_only(self):
        s = self.s
        old = s.pile
        s.pile = lambda p,z:[15] if z==DECK else old(p,z)
        items = [[92,15,DECK]]+[[s.card(u),u,GRAVE] for u in self.grave]
        s.e.list.return_value = dict(min=1,max=1,multi=False,items=items)
        s.stats,s.whose,s.say = Counter(),lambda n:self.assertLess(n,10) or None,None
        s.items = lambda:self.fail("private deck names")
        s.want.extend(s.want[2:4])
        s.asked.insert(0,dict(end=0))
        s.next = 1
        self.assertEqual(s.ways(),[])
        self.counts[1][DECK] = 1
        self.assertEqual(s.ways(),[engine.submit(None,"RunList",6,dict(api="list",args=[4]))])
        self.assertEqual(s.offer,[15,3,5,7,9])
        s.asked[0]["end"] = 1
        self.assertEqual(piles.recovered_group(s,items),[])
        self.assertEqual(s.ways(),[])

    def test_mandatory_then_optional_lists_follow_distinct_stays(self):
        for offer,index in (([3,5,9,7],2),([5,7,3],1),([5,3],1)):
            self.assertEqual(self.lookup(offer),index)
            self.pick(offer,index)
        self.assertEqual(self.lookup([5]),"pass")

    def test_old_choices_and_all_survivors_must_agree(self):
        self.pick([3,5,9,7],2)
        self.pick([5,7,3],1)
        s = self.s
        self.assertEqual(self.lookup([5,3,9]),[])
        self.assertEqual(self.lookup([3,3]),[])
        for field,key,bad in ((self.counts[1],HAND,3),(self.left,"card_id",51),(self.left,"face_up",False),
                              (s.want[5],4,52),(s.want[6],2,16417),(s.want[7],2,HAND+256),
                              (s.want[8],3,2),(s.uids,0,19),(s.asked[0],"end",9),
                              (s.stack[0].offer,2,7),(s.stack[1].offer,1,9)):
            old = field[key]
            field[key] = bad
            self.assertEqual(self.lookup([5,3]),[] if field is s.stack[0].offer or field is s.stack[1].offer else None)
            field[key] = old
        with patch.dict(s.arrivals.by_row,{6:s.seat.stays[5]}):
            self.assertIsNone(self.lookup([5,3]))
        s.stack[1].ways = [[("DuelDlgSetResult",0),("DuelListSetIndex",0)]]
        self.assertEqual(self.lookup([5,3]),[])

    def test_seen_deck_shuffle_and_later_attack_do_not_change_grave_order(self):
        self.s.want.insert(8,["DeckShuffle",1,0,0,0])
        self.s.want.append(["BattleAttack",1024,1,-1,0])
        self.s.asked[0]["end"] += 2
        self.assertEqual(self.lookup(self.grave),3)
        self.s.want[-1] = ["CardMove",0,16417,27,50]
        self.assertIsNone(self.lookup(self.grave))
