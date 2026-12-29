"""Use the arrival of each public payment, including equal copies."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from duelframe.shadow import payments, piles
from duelframe.shadow.base import EXTRA,GRAVE,HAND,OUT


def slot(z,i=0,face=True):
    return z<<1 | i<<6 | int(face)<<14


@patch.dict(payments.CARD_TYPES,{101:1,102:1,103:1,104:1,105:1},clear=True)
@patch.dict(payments.PRINTED,{104:(0x61,)},clear=True)
@patch.object(payments,"RITUAL_MONSTERS",frozenset({103}))
@patch.object(payments,"EXTRA_MONSTERS",frozenset({104}))
class PaymentGroup(unittest.TestCase):
    def prepare(self, origin=GRAVE, direct=False):
        dest = OUT if origin == GRAVE else GRAVE
        self.zones = {origin:[10,12,14,16],dest:[18],HAND:[20],EXTRA:[22]}
        names = {10:101,12:101,14:102,16:105,18:102,20:103,22:104}
        zone = GRAVE if direct else HAND if origin==GRAVE else EXTRA
        card = {HAND:103,EXTRA:104,GRAVE:105}[zone]
        link = dict(player=0,number=1,zone=8,card=201,state=1)
        public = SimpleNamespace(resolving=None if direct else 1,chain=[] if direct else [link],
                                 activating=None,locked=[],
                                 said=dict(text=70,mix=[]) if direct else dict(text=1,mix=[[1,12],[8,2]]))
        rows = [["ChainRun",0,8,1,201],["ChainStep",0,8,0,201],
                ["CardMove",0,slot(origin,3),slot(dest,1),101],
                ["CardMove",0,slot(origin,2),slot(dest,2),102],
                ["CardMove",3<<16,slot(zone,int(direct),face=direct),slot(2),card],
                ["RunSpSummon",slot(2),0,0,card],
                ["CutinSuccess",0,0,0x805 if zone==EXTRA else 5,card],
                ["ChainEnd",0,8,1,201]]
        if direct:
            rows[:2] = [["PhaseChange",0,1,0,0],["PhaseChange",0,2,0,0]]
            rows.pop()
        wait = (("RunList",0,42,0,0) if direct else ("WaitInput",8,201,2,0) if origin==GRAVE
                else ("RunList",0,39,0,0))
        stays = {u:(i+1,0,origin,names[u]) for i,u in enumerate(self.zones[origin])}
        evidence = {2:stays[10],3:stays[14]}
        if direct:
            evidence[4] = stays[16]
        def field(name,*args):
            if name == "DuelGetCurrentPhase":
                return 2
            if name == "DuelGetCardNum":
                return len(self.zones.get(args[1],[]))
            return 0
        self.s = SimpleNamespace(him=0,public=public,next=0,asked=[dict(end=len(rows))],cursor=2,want=rows,
                    seat=SimpleNamespace(stays=stays),arrivals=SimpleNamespace(by_row=evidence),
                    waiting=wait,pile=lambda p,z:self.zones[z],uid=lambda p,z,i:self.zones[z][i],
                    e=field,card=names.get,up=lambda *args:True)
        self.menu = [(101,12,origin),(102,14,origin),(101,10,origin)]
        return self.s

    def test_field_and_grave_fusion_preserves_the_order_of_two_identical_materials(self):
        s = self.prepare()
        s.waiting = ("RunList",0,39,0,0)
        s.public.chain[0].update(uid=26,targets=[])
        s.public.said = dict(text=1,mix=[[1,12],[8,3]])
        self.zones[4] = [24]
        names = {10:101,12:101,14:102,16:105,18:102,22:104,24:102,26:201}
        s.card = names.get
        s.e = lambda fn,p,z,*args: len(self.zones.get(z,())) if fn=="DuelGetCardNum" else int(z==4)
        s.uids = [26,0]
        s.want[2:] = [["CardMove",0,slot(4),slot(OUT,1),102],
                      ["CardMove",0,slot(GRAVE,3),slot(OUT,2),101],
                      ["CardMove",0,slot(GRAVE,2),slot(OUT,3),101],
                      ["CardMove",3<<16,slot(EXTRA,face=False),slot(4),104],
                      ["RunSpSummon",slot(4),0,0,104],["CutinSuccess",0,0,0x805,104],["ChainEnd",0,8,1,201]]
        s.asked[0]["end"] = len(s.want)
        s.arrivals.by_row = {3:s.seat.stays[12],4:s.seat.stays[10]}
        a,b,c = (102,24,4),(101,12,GRAVE),(101,10,GRAVE)
        pick = lambda menu,prior=():payments.menu(s,menu,prior,1,1,False)
        def receipt(kind,offer,i):
            calls = [("DuelDlgSetResult",1)] if kind == 39 else []
            calls += [("DuelListSetCardExData",i,1),("DuelListSetIndex",i)]
            return SimpleNamespace(cursor=2,next=0,waiting=("RunList",0,kind,0,0),why=f"RunList 0 {kind}",
                                   offer=offer,n=1,ways=[calls])
        s.stack = []
        self.assertIsNone(pick([a,c,b]))
        self.zones[EXTRA].append(28)
        names[28] = 105
        s.stack.append(receipt(6,[22,28],1))
        self.assertIsNone(pick([a,c,b]))
        s.stack[0] = receipt(6,[22,28],0)
        s.stack[0].next = 1
        self.assertIsNone(pick([a,c,b]))
        s.stack[0].next = 0
        self.assertEqual(pick([a,c,b]),[0])
        self.assertIsNone(pick([a,b,a,c]))
        s.stack.append(receipt(39,[24,10,12],0))
        self.assertEqual(pick([c,b],[24]),[1])
        for calls in ([("DuelListSetCardExData",0,1),("DuelListSetIndex",0)],
                      [("DuelDlgSetResult",0),("DuelListSetCardExData",0,1),("DuelListSetIndex",0)],
                      [("DuelDlgSetResult",1),("DuelListSetCardExData",0,1),("DuelListSetIndex",1)]):
            with patch.object(s.stack[1],"ways",[calls]):
                self.assertIsNone(pick([c,b],[24]))
        self.assertIsNone(pick([a,b,c],[24]))
        s.stack.append(receipt(39,[10,12],1))
        self.assertEqual(pick([c],[24,12]),[0])
        self.assertIsNone(pick([b],[24,10]))
        del s.stack[1:]
        for i,j in ((0,4),(1,2),(2,1),(2,3),(3,3),(4,2),(5,3),(6,4),(7,3),(8,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(pick([a,c,b]),(i,j))
            s.want[i][j] ^= 1
        s.asked[0]["end"] -= 1
        self.assertIsNone(pick([a,c,b]))
        s.asked[0]["end"] += 1
        s.waiting = ("RunList",0,6,0,0)
        s.public.said = dict(text=91,mix=[])
        self.assertIsNone(pick([(104,22,EXTRA)]))
        s.stack.clear()
        self.assertEqual(pick([(104,22,EXTRA)]),[0])
        names[28] = 104
        self.assertIsNone(pick([(104,22,EXTRA),(104,28,EXTRA)]))

    def test_ritual_uses_the_original_command_slot_then_the_remaining_entry(self):
        s = self.prepare()
        choices = {(0,GRAVE,i):(0,GRAVE,i+1) for i in range(3)}
        first,second = (0,GRAVE,1),(0,GRAVE,3)
        self.assertEqual(payments.ritual(s,choices,[]),first)
        self.assertEqual(payments.ritual(s,choices,[first]),second)
        self.assertIsNone(payments.ritual(s,choices,[(0,GRAVE,2)]))
        self.assertIsNone(payments.ritual(s,choices,[second,first]))
        choices.pop((0,GRAVE,0))
        self.assertIsNone(payments.ritual(s,choices,[]))
        self.zones[2] = [40]
        self.assertIsNone(payments.ritual(s,choices,[first]))

    @patch.dict(piles.CARD_TYPES,{101:1,102:1},clear=True)
    @patch.object(piles,"RITUAL_MONSTERS",frozenset({103}))
    def test_ritual_in_the_grave_is_separate_from_its_banished_materials(self):
        s = self.prepare()
        # The monster summoned and the one left behind share a name.
        names = {10:101,12:103,14:102,16:103,18:102,26:201}
        s.card = names.get
        s.public.chain[0].update(uid=26,targets=[])
        s.want.insert(2,["CardLockon",0,GRAVE | 3<<8,1,0])
        s.want[5][2] = slot(GRAVE,1)
        s.uids = [26,0,16] + [0]*6
        s.seat.stays.update({12:(2,0,GRAVE,103),16:(4,0,GRAVE,103)})
        s.arrivals.by_row = {3:s.seat.stays[10],4:s.seat.stays[14],5:s.seat.stays[16]}
        s.arrivals.raised = {}
        s.asked[0]["end"] = len(s.want)
        s.waiting,s.public.said = ("WaitInput",8,48,0,0),dict(text=285,mix=[])
        picks = [(0,GRAVE,1),(0,GRAVE,3)]
        self.assertEqual(piles.revival_command(s,picks),picks[1])
        self.assertIsNone(piles.revival_command(s,picks[:1]))
        s.waiting = ("RunList",0,39,0,0)
        menu = [(103,12,GRAVE),(103,16,GRAVE)]
        self.assertEqual(piles.selection(s,menu,1,1,False,[]),[1])
        self.assertIsNone(piles.selection(s,menu*2,1,1,False,[]))
        s.arrivals.raised[2] = s.seat.stays[12]
        self.assertIsNone(piles.selection(s,menu,1,1,False,[]))
        s.arrivals.raised[2] = s.seat.stays[16]
        s.cursor,s.waiting,s.public.said = 3,("WaitInput",8,201,2,0),None
        available = {(0,GRAVE,i):(0,GRAVE,i+1) for i in (0,1,2)}
        one,two = (0,GRAVE,1),(0,GRAVE,3)
        self.assertEqual(payments.ritual(s,available,[]),one)
        self.assertEqual(payments.ritual(s,available,[one]),two)
        self.assertIsNone(payments.ritual(s,available,[two]))
        self.assertIsNone(payments.ritual(s,available,[two,one]))
        for i,j in ((0,4),(1,1),(2,2),(3,2),(3,3),(4,4),(5,2),(6,1),(7,3),(8,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(payments.ritual(s,available,[]),(i,j))
            s.want[i][j] ^= 1
        for k in (0,2):
            s.uids[k] ^= 2
            self.assertIsNone(payments.ritual(s,available,[]))
            s.uids[k] ^= 2
        s.arrivals.by_row[5] = s.seat.stays[12]
        self.assertIsNone(payments.ritual(s,available,[]))
        s.arrivals.by_row[5] = s.seat.stays[16]
        s.asked[0]["end"] -= 1
        self.assertIsNone(payments.ritual(s,available,[]))
        s.want = s.want[:s.cursor]
        s.asked[0]["end"] = s.cursor
        self.assertIsNone(payments.ritual(s,available,[]))
        self.assertEqual(self.zones[GRAVE],[10,12,14,16])

    def test_reverse_transfer_only_uses_the_exposed_materials_in_the_current_link(self):
        s = self.prepare(OUT)
        self.assertEqual(payments.menu(s,self.menu,[],1,1,False),[2])
        self.assertEqual(payments.menu(s,self.menu,[10],1,1,False),[1])
        self.assertIsNone(payments.menu(s,self.menu,[12],1,1,False))
        self.assertIsNone(payments.menu(s,self.menu*2,[],1,1,False))
        with patch.dict(payments.PRINTED,{104:(0x4000021,)}):
            self.assertIsNone(payments.menu(s,self.menu,[],1,1,False))
        scalar = s.e
        s.e = lambda fn,*args:1 if fn=="DuelGetCardFace" else scalar(fn,*args)
        self.assertIsNone(payments.menu(s,self.menu,[],1,1,False))
        s.e = scalar
        for i,j in ((0,3),(1,4),(2,1),(2,2),(3,3),(3,4),(4,2),(5,1),(6,3),(7,3)):
            s.want[i][j] ^= 1
            self.assertIsNone(payments.menu(s,self.menu,[],1,1,False))
            s.want[i][j] ^= 1
        s.up = lambda p,i:i!=0
        self.assertIsNone(payments.menu(s,self.menu,[],1,1,False))

    def test_three_payments_verify_the_two_previous_picks_in_chronological_order(self):
        s = self.prepare()
        s.want.insert(4,["CardMove",0,slot(GRAVE,1),slot(OUT,3),101])
        s.arrivals.by_row[4] = s.seat.stays[12]
        s.asked[0]["end"] += 1
        choices = {(0,GRAVE,1):(0,GRAVE,2)}
        first,second = (0,GRAVE,1),(0,GRAVE,3)
        self.assertEqual(payments.ritual(s,choices,[second,first]),(0,GRAVE,2))
        self.assertIsNone(payments.ritual(s,choices,[first,second]))

    def test_fixed_batch_needs_a_separate_summon_receipt_and_all_materials(self):
        s = self.prepare(direct=True)
        self.assertEqual(payments.menu(s,self.menu,[],2,2,True),[2,1])
        self.assertIsNone(payments.menu(s,self.menu,[],1,2,True))
        self.assertIsNone(payments.menu(s,self.menu,[],3,3,True))
        s.want[4][2] -= 64
        self.assertIsNone(payments.menu(s,self.menu,[],2,2,True))
        s.want[4][2] += 64
        for row in (2,3,4):
            old = s.arrivals.by_row.pop(row)
            self.assertIsNone(payments.menu(s,self.menu,[],2,2,True))
            s.arrivals.by_row[row] = old
        s.asked[0]["end"] -= 1
        self.assertIsNone(payments.menu(s,self.menu,[],2,2,True))

    def test_each_direct_banishing_prompt_uses_the_original_arrival(self):
        s = self.prepare(direct=True)
        s.waiting = ("RunList",0,39,0,0)
        s.public.said = dict(text=86,mix=[])
        self.assertEqual(payments.menu(s,self.menu,[],1,1,False),[2])
        self.assertEqual(payments.menu(s,self.menu,[10],1,1,False),[1])
        self.assertIsNone(payments.menu(s,self.menu,[12],1,1,False))
        s.public.said = dict(text=70,mix=[])
        self.assertIsNone(payments.menu(s,self.menu,[],1,1,False))
