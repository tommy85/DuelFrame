"""Timing options and reordered duplicate targets carry public arrival proofs."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow import engine as d,piles
from duelframe.shadow.shadow import Shadow


class Receipts(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 1,0,1,0
        self.names = {2:71,4:72,6:72,8:72,11:81}
        self.pile = [2,4,6,8]
        s.pile = lambda p,z:self.pile if (p,z)==(0,d.GRAVE) else []
        s.uid = lambda p,z,i:11 if (p,z,i)==(1,8,0) else 0
        s.card,s.first = self.names.get,lambda x:x
        s.seat = SimpleNamespace(stays={u:(u,0,d.GRAVE,self.names[u]) for u in self.pile})
        active = dict(player=1,zone=8,card=81,effect=12,uid=11)
        s.public = SimpleNamespace(activating=active,locked=[],resolving=None,chain=[])
        s.e = Mock(return_value=1)
        s.e.basic.side_effect = lambda p,z,i:[self.names[self.pile[i]]]
        s.waiting = ("RunList",1,9,0,1)
        self.items = [[self.names[u],u,d.GRAVE,0,32776,0] for u in self.pile]
        s.e.list.return_value = dict(multi=1,min=3,max=3,items=self.items)
        s.items = lambda:self.items
        s.want = [["CardHappen",16401,81,12<<16,81],
                  *[["CardLockon",0,3<<8 | d.GRAVE,0,0] for _ in range(3)],
                  ["ChainSet",257,8,1,81]]
        s.arrivals = SimpleNamespace(by_row={i:s.seat.stays[u] for i,u in enumerate((2,6,4),1)})
        self.link = dict(number=1,player=1,zone=8,card=81,state=0,effect=12,now=[1,8,0],targets=[[0,d.GRAVE,3]])
        counts = [[0]*18,[0]*18]
        counts[0][d.GRAVE] = 4
        counts[1][8] = 1
        board = dict(my_player=1,counts=counts,cards=[dict(player=1,locate=8,index=0,face_up=True,card_id=81),
                      dict(player=0,locate=d.GRAVE,index=3,face_up=True,card_id=72)])
        s.asked = [dict(end=5,said=[dict(facts=dict(chain=[self.link]),frame=dict(board=board))])]
        self.calls = d.submit(s.e,"RunList",9,dict(api="multi",args=[0,1,2]))

    def test_private_receipt_keeps_the_same_items_and_printings(self):
        original = list(self.calls)
        want = d.submit(self.s.e,"RunList",9,dict(api="multi",args=[0,2,1]))
        self.assertEqual(piles.target_group(self.s,self.calls),want)
        self.assertEqual(self.calls,original)
        self.assertIs(piles.target_group(self.s,want),want)
        self.s.arrivals.movement = {4:2,6:3}
        self.s.seat.pile_entry = {4:2,6:3}
        names = [[0,d.GRAVE,3,72,73,3]]
        self.s.asked[0]["said"][0]["facts"]["pile_names"] = names
        self.assertIs(piles.target_group(self.s,self.calls),self.calls)
        names[0][5] = 2
        self.assertEqual(piles.target_group(self.s,self.calls),want)

    def test_never_exchanges_an_unselected_copy_or_changes_a_distinct_option(self):
        for conflict in ("set","flags","face","stale","cut","count","reference","order","active","lock","link","target"):
            with self.subTest(conflict=conflict):
                self.setUp()
                s = self.s
                if conflict=="set":
                    s.arrivals.by_row[2] = s.seat.stays[8]
                if conflict=="flags":
                    self.items[1][4] += 1
                if conflict=="face":
                    s.e.return_value = 0
                if conflict=="stale":
                    s.e.basic.side_effect = lambda p,z,i:[10+i]
                if conflict=="cut":
                    s.asked[0]["end"] = 4
                if conflict=="count":
                    s.e.list.return_value["max"] = 4
                if conflict=="reference":
                    del s.arrivals.by_row[2]
                if conflict=="order":
                    self.calls[1] = self.calls[2]
                if conflict=="active":
                    s.public.activating["effect"] = 11
                if conflict=="lock":
                    s.want[2][2] -= 256
                if conflict=="link":
                    self.link["effect"] = 99
                if conflict=="target":
                    self.link["targets"] = []
                self.assertIs(piles.target_group(s,self.calls),self.calls)

    def test_complete_resolution_requires_all_three_matching_departures(self):
        s = self.s
        s.want.extend([["ChainRun",257,8,1,81],["ChainStep",257,8,0,81]])
        for i,k in enumerate((3,2,1)):
            proof = s.arrivals.by_row[k]
            s.arrivals.by_row[7+i] = proof
            s.want.append(["CardMove",0,16608-i*64,34+i*64,proof[3]])
        s.want.append(["ChainEnd",257,8,1,81])
        s.asked = [dict(end=len(s.want))]
        self.assertEqual(piles.target_group(s,self.calls),d.submit(s.e,"RunList",9,dict(api="multi",args=[0,2,1])))
        for field,value in ((2,32736),(3,s.want[7][2]),(3,98)):
            prev,s.want[7][field] = s.want[7][field],value
            self.assertIs(piles.target_group(s,self.calls),self.calls)
            s.want[7][field] = prev
        s.arrivals.by_row[7] = s.arrivals.by_row[2]
        self.assertIs(piles.target_group(s,self.calls),self.calls)

    def test_phase_copies_bind_to_the_announced_instance_and_effect(self):
        s = self.s
        s.public.activating = None
        s.waiting = ("WaitInput",4,0,2,0)
        self.items = [[72,u,d.GRAVE,12<<16|72,1<<16|8,0] for u in (4,6)]
        s.want = [None,["CardHappen",16608,72,13<<16,72],["ChainSet",0,d.GRAVE,1,72]]
        s.arrivals.by_row = {1:s.seat.stays[6]}
        link = dict(player=0,zone=d.GRAVE,now=[0,d.GRAVE,3],number=1,state=0,card=72,effect=13,targets=[])
        counts = [[0]*18,[0]*18]
        counts[0][d.GRAVE] = 4
        shown = dict(player=0,locate=d.GRAVE,index=3,card_id=72,face_up=True)
        q = dict(facts=dict(chain=[link]),frame=dict(board=dict(cards=[shown],counts=counts,my_player=1)))
        s.asked = [dict(end=3,said=[q])]
        self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",0,d.NOWHERE,1,3)])
        s.arrivals.movement = {6:3}
        s.seat.pile_entry = {4:2,6:3}
        q["facts"]["pile_names"] = [[0,d.GRAVE,3,72,73,2]]
        self.assertIsNone(piles.phase_activation(s))
        q["facts"]["pile_names"][0][-1] = 3
        self.assertEqual(piles.phase_activation(s),[("DuelComDoCommand",0,d.NOWHERE,1,3)])
        q["facts"]["pile_names"].append([0,d.GRAVE,1,72,73,3])
        self.assertIsNone(piles.phase_activation(s))
        q["facts"]["pile_names"].pop(0)
        self.assertIsNone(piles.phase_activation(s))
        q["facts"]["pile_names"] = []
        self.items[1][3] -= 1<<16
        self.assertIsNone(piles.phase_activation(s))
        self.items[1][3] += 1<<16
        link["now"][2] = 2
        self.assertIsNone(piles.phase_activation(s))
        link["now"][2] = 3
        s.arrivals.by_row = {}
        self.assertIsNone(piles.phase_activation(s))
