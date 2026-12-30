"""The shadow may need an eligibility class before a payment becomes possible."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from duelframe.shadow import public_costs as costs
from duelframe.shadow.base import DECK, EXTRA, HAND, GRAVE, OUT, LARGE, MONSTER
from duelframe.shadow.eligibility import available
from duelframe.shadow.rules import Rules


def slot(p,z,i=0):
    return p | z<<1 | i<<6 | 1<<14


class PaidSpell(unittest.TestCase):
    def setUp(self):
        values = {10:(2,0,0,0),11:(0x1021,2,8,3),12:(0x21,2,8,5),13:(0x4011,2,8,1),
                  14:(0x20004,0,0,0),20:(0x61,2,8,6),21:(0x2021,2,8,8),22:(0x2021,2,8,7),
                  30:(17,2,8,1),31:(33,2,8,2),32:(33,2,8,2),33:(33,2,8,3)}
        for name,v in (("PRINTED",values),("SERIES",{m:{55} for m in values}),
                       ("TUNERS",{11}),("FUSION_LEVELS",{3:20}),("FUSION_GROUPS",{55:{20}}),
                       ("SYNCHROS",{21,22})):
            ctx = patch.object(costs,name,v)
            ctx.start()
            self.addCleanup(ctx.stop)
        costs.recruits.cache_clear()
        self.addCleanup(costs.recruits.cache_clear)

    def state(self,part,attached=False):
        counts = [[0]*18 for _ in range(2)]
        counts[0][DECK] = counts[0][EXTRA] = 3
        counts[0][8] = 1
        visible = [dict(player=0,locate=8,index=0,face_up=True,card_id=10)]
        cells = {(0,8,0):2}
        names = {2:10,20:MONSTER,22:MONSTER,24:MONSTER,30:LARGE,32:LARGE,34:LARGE}
        rows = [["CardMove",4<<16,26,slot(0,8),10],["CardHappen",slot(0,8),10,11<<16,10]]
        for i,(reason,mid,u,z) in enumerate(part):
            names[u] = mid
            cells[0,i,0] = u
            p = u & 1
            where = slot(p,z,counts[p][z]) if z!=18 else slot(p,18)
            if z!=18:
                visible.append(dict(player=p,locate=z,index=counts[p][z],face_up=True,card_id=mid))
                counts[p][z] += 1
            rows.append(["CardMove",reason,slot(0,i),where,mid])
        if attached:
            cells[1,10,0] = 9
            names[9] = 14
            rows.append(["CardMove",6<<16,slot(1,10),slot(1,GRAVE),14])
            counts[1][GRAVE] += 1
            visible.append(dict(player=1,locate=GRAVE,index=0,face_up=True,card_id=14))
        rows.append(["ChainSet",0,8,1,10])
        link = dict(player=0,zone=8,number=1,card=10,effect=11,state=0,now=[0,8,0],targets=[])
        ask = ["RunDialog",4,1,3]
        facts = dict(ask=ask,log_at=0,log=[list(x) for x in rows],chain=[link],locked=[],resolving=None,activating=None)
        packet = dict(frame=dict(board=dict(my_player=1,counts=counts,cards=visible)),facts=facts)
        locs = {DECK:[20,22,24],EXTRA:[30,32,34],HAND:[]}
        def read(op,p,z,*tail):
            if op == "DuelGetCardNum":
                return len(locs[z]) if z in locs else int((p,z,0) in cells)
            if op == "DuelGetCardFace":
                return int((p,z,0) in cells)
            raise AssertionError(op)
        read.basic = lambda p,z,i:[0]*9+[3 if z==0 else 4]
        s = self.s = Obj(him=0,me=1,cursor=2,next=0,want=rows,own={},e=read,excluded={},
            asked=[dict(end=len(rows),ask=ask,said=[packet])],uids=[2,2],way=lambda u:0,
            uid=lambda *k:cells.get(k,0),card=names.get,pile=lambda p,z:locs[z],
            public=Obj(chain=[],resolving=None,locked=[],equips={},shown={EXTRA:({},{}),DECK:({},{})},
                       activating=dict(player=0,zone=8,uid=2,card=10,effect=11)),
            loose=lambda u:True,first=lambda m:31 if m==32 else m,same_monster=Rules.same_monster)
        self.names,self.cells,self.packet = names,cells,packet
        return s

    def classes(self):
        return costs.classes(self.s,self.s.cursor,len(self.s.want),available)

    def test_tribute_returns_to_the_original_owner_or_is_banished_face_up(self):
        for u,z in ((5,GRAVE),(4,OUT)):
            s = self.state([(costs.RELEASE,11,u,z)])
            self.assertEqual(self.classes(),{30:20})
            with patch.dict(self.cells,{(0,0,0):u^1}),patch.dict(self.names,{u^1:11}):
                self.assertFalse(self.classes())
            self.packet["frame"]["board"]["cards"][-1]["face_up"] = False
            self.assertFalse(self.classes())

    def test_release_count_requires_distinct_names_and_anonymous_slots(self):
        s = self.state([(costs.RELEASE,13,4,18),(costs.RELEASE,13,6,18),(costs.RELEASE,12,8,GRAVE)])
        self.assertEqual(self.classes(),{20:30,22:31,24:33})
        self.assertEqual([self.names[u] for u in (20,22,24)],[MONSTER]*3)
        with patch.dict(self.names,{24:33}):
            self.assertEqual(self.classes(),{20:30,22:31})
        s.excluded[2,20] = {30}
        self.assertFalse(self.classes())
        s.excluded.clear()
        s.public.shown[DECK][0][20] = 0
        self.assertFalse(self.classes())
        s.public.shown[DECK][0].clear()
        with patch.dict(costs.SERIES,{10:{66}}):
            self.assertFalse(self.classes())

    def test_two_sends_use_the_printed_total_after_leaving_the_field(self):
        s = self.state([(costs.SEND,11,4,GRAVE),(costs.SEND,12,6,GRAVE)])
        self.assertEqual(self.classes(),{30:20,32:21})
        with patch.object(costs,"TUNERS",{11,12}):
            self.assertFalse(self.classes())
        with patch.object(s,"loose",lambda u:u==30):
            self.assertFalse(self.classes())
        for i,k in ((0,1),(1,1),(2,2),(2,3),(3,2),(3,4),(4,2),(4,3)):
            for rows in (s.want,self.packet["facts"]["log"]):
                rows[i][k] ^= 1
            self.assertFalse(self.classes(),(i,k))
            for rows in (s.want,self.packet["facts"]["log"]):
                rows[i][k] ^= 1
        for obj,field,value in ((self.packet["facts"],"log_at",1),(self.packet["facts"],"locked",[1]),
                                (self.packet["facts"]["chain"][0],"targets",[[0,3,0]]),
                                (self.packet["frame"]["board"],"my_player",0),
                                (s.public.activating,"uid",8)):
            with patch.dict(obj,{field:value}):
                self.assertFalse(self.classes())

    def test_a_continuous_exit_must_have_an_unbroken_connection_to_the_payment(self):
        s = self.state([(costs.SEND,11,4,GRAVE),(costs.SEND,12,6,GRAVE)],attached=True)
        self.assertFalse(self.classes())
        s.public.equips[9] = 4
        self.assertEqual(self.classes(),{30:20,32:21})
        s.public.equips.clear()
        history = [["CardHappen",slot(1,10),14,0,14],["CardLockon",0,0,0,0],["ChainSet",257,10,1,14],
                   ["ChainRun",257,10,1,14],["ChainStep",257,10,0,14],["ChainEnd",257,10,1,14]]
        s.want[:0] = history
        s.cursor += 6
        s.asked[0]["end"] += 6
        self.packet["facts"]["log_at"] += 6
        s.uids[:0] = [9,4,9,9,0,9]
        self.assertEqual(self.classes(),{30:20,32:21})
        s.uids[1] = 6
        self.assertFalse(self.classes())
        s.uids[1] = 4
        s.want[4][0] = "CardDisable"
        self.assertFalse(self.classes())

    def test_earlier_hand_source_must_exist_even_when_the_spell_is_now_on_the_field(self):
        s = self.state([(costs.RELEASE,11,5,GRAVE)])
        for value in (26 | 6<<6,26 | 1<<15,27):
            self.packet["facts"]["log"][0][2] = s.want[0][2] = value
            self.assertFalse(self.classes())
        self.packet["facts"]["log"][0][2] = s.want[0][2] = 26
        s.cursor = 1
        s.public.activating = None
        self.assertEqual(self.classes(),{30:20})
        s.uids[0] = 100
        self.assertFalse(self.classes())

    def test_alternate_products_for_one_class_do_not_consume_extra_slots(self):
        s = self.state([(costs.SEND,11,4,GRAVE),(costs.SEND,12,6,GRAVE)])
        with patch.dict(costs.PRINTED,{22:costs.PRINTED[21]}):
            self.assertEqual(self.classes(),{30:20,32:21})
            self.names[30] = 22
            self.assertEqual(self.classes(),{32:20})
            self.names[32] = 20
            self.assertFalse(self.classes())

    def test_hand_index_and_identity_are_checked_before_the_placement(self):
        s = self.state([(costs.RELEASE,11,5,GRAVE)])
        s.cursor = 0
        s.public.activating = None
        self.cells.pop((0,8,0))
        self.cells[0,HAND,0] = 2
        read = s.e
        s.e = lambda op,p,z,*a:1 if op=="DuelGetCardNum" and z==HAND else read(op,p,z,*a)
        s.e.basic = read.basic
        original = s.pile
        s.pile = lambda p,z:[2] if z==HAND else original(p,z)
        self.assertEqual(self.classes(),{30:20})
        s.pile = lambda p,z:[6] if z==HAND else original(p,z)
        self.assertFalse(self.classes())
