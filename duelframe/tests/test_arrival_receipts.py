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

    def test_trigger_after_a_chain_is_the_just_banished_instance(self):
        s = self.s
        s.public.activating = None
        s.cursor = 3
        s.pile = lambda p,z:[4,2] if (p,z)==(0,piles.OUT) else []
        s.want = [["CardMove",0,16388,16418,72],["CardMove",0,49158,16482,71],
                  ["ChainEnd",257,4,1,81],["CardHappen",16482,72,12<<16,72],["ChainSet",0,17,1,72]]
        s.uids = [4,2,11,0,0]
        s.seat.stays = {4:(21,0,17,72),2:(22,0,17,71)}
        s.arrivals.by_row = {3:s.seat.stays[4]}
        link = dict(player=0,zone=17,now=[0,17,1],number=1,state=0,card=72,effect=12,targets=[])
        ask = ["RunDialog",4,1,3]
        facts = dict(ask=ask,chain=[link],locked=[],resolving=None,activating=None,pile_refs=[[3,21]],
                     happened=[dict(player=0,zone=17,turn=3,card=72,effect=12)])
        counts = [[0]*18,[0]*18]
        counts[0][17] = 2
        shown = [dict(player=0,locate=17,index=i,card_id=mid,face_up=True) for i,mid in enumerate((71,72))]
        frame = dict(window="RunDialog",subtype=4,board=dict(cards=shown,counts=counts,my_player=1,turn=3))
        s.asked = [dict(end=5,ask=ask,said=[dict(facts=facts,frame=frame)])]
        self.assertEqual(piles.just_banished(s),4)
        s.uid = lambda p,z,i: 2 if (p,z,i)==(0,piles.OUT,1) else 0
        s.pushed = set()
        self.assertEqual(s.next_used(0),(0,[4]))
        self.assertEqual(s.next_used(4),(0,[]))
        s.pushed = {3}
        self.assertEqual(s.next_used(0),(4,[4]))
        self.assertEqual(s.next_used(4),(4,[]))
        self.assertEqual(s.next_used(2),(4,[4]))
        s.asked[0]["end"] = 3
        self.assertIsNone(piles.just_banished(s))
        s.asked[0]["end"] = 4
        self.assertEqual(s.next_used(0),(0,[]))
        self.assertEqual(s.next_used(4),(0,[]))
        s.asked[0]["end"] = 5
        s.arrivals.movement = {21:101,22:102}
        s.seat.pile_entry = {4:101,2:102}
        for entry in ([],[[0,17,0,71,71]],[[0,17,0,71,73,102]]):
            facts["pile_names"] = entry
            self.assertEqual(piles.just_banished(s),4)
        for entry in ([[0,17,0,71,73,103]],[[0,17,0,72,72]],[[0,17,2,71,71]],
                      [[0,17,0,71,71],[0,17,0,71,71]],[[0,17,0,71,73,102],[0,17,1,72,74,102]]):
            facts["pile_names"] = entry
            self.assertEqual(piles.just_banished(s),0)
            self.assertEqual(s.next_used(0),(0,[]))
            self.assertEqual(s.next_used(4),(0,[]))
        facts["pile_names"] = [[0,17,0,71,73,102]]
        s.seat.pile_entry[2] = 103
        self.assertFalse(piles.just_banished(s))
        s.seat.pile_entry[2] = 102
        s.arrivals.movement[22] = 103
        self.assertFalse(piles.just_banished(s))
        s.arrivals.movement[22] = 102
        for i,j in ((0,1),(0,2),(0,3),(1,3),(2,1),(2,3),(2,4),(3,1),(3,2),(3,4),(4,2),(4,3)):
            with self.subTest(row=i,field=j):
                s.want[i][j] ^= 1
                self.assertFalse(piles.just_banished(s))
                s.want[i][j] ^= 1
        for idx in (0,1,2):
            uid,s.uids[idx] = s.uids[idx],0
            self.assertFalse(piles.just_banished(s))
            s.uids[idx] = uid
        for obj,key,value in ((shown[0],"card_id",72),(shown[0],"face_up",False),
                              (link,"effect",11),(link,"targets",[[0,17,0]]),(link,"state",1),
                              (facts,"pile_refs",[[3,22]]),(facts,"pile_refs",[[3,21],[3,22]]),
                              (facts,"happened",[]),(facts,"locked",[[0,17,0]]),
                              (s.asked[0],"end",4),(frame,"subtype",3)):
            with self.subTest(key=key,value=value):
                old,obj[key] = obj[key],value
                self.assertFalse(piles.just_banished(s))
                obj[key] = old
        self.assertEqual(piles.just_banished(s),4)
        s.asked.insert(0,dict(end=1))
        s.next = 1
        self.assertFalse(piles.just_banished(s))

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
