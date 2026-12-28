"""A numeric payment is backed by an entire observed chain link."""
from collections import Counter
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import payments,pending
from duelframe.shadow.base import GRAVE,DECK,OUT,Lost
from duelframe.shadow.shadow import Shadow


def slot(z,i=0,up=True):
    return z<<1 | i<<6 | int(up)<<14


@patch.dict(payments.PRINTED,{101:(0x40002,),102:(0x40002,)},clear=True)
class Numeric(unittest.TestCase):
    def prepare(self, equip=True):
        s = self.s = Shadow.__new__(Shadow)
        s.him,s.me,s.next = 0,1,0
        s.room,s.stats,s.whose,s.announced_option = True,Counter(),lambda at:0,Mock(return_value=0)
        active = dict(player=0,zone=3,uid=10,card=100,effect=12)
        s.public = SimpleNamespace(locked=[],resolving=None,activating=active,chain=[])
        link = {k:v for k,v in active.items() if k!="uid"}
        self.link = dict(link,number=1,state=0,now=[0,3,0],targets=[])
        cost,dest = (DECK,GRAVE) if equip else (GRAVE,OUT)
        self.zones = {3:[10],cost:[12,14,16],dest:[18]}
        s.uid = lambda p,z,i:self.zones.get(z,[0])[i]
        s.pile = lambda p,z:self.zones.get(z,[])
        s.first = lambda mid:mid
        s.card = {10:100,12:101,14:102,16:103,18:104}.get
        s.waiting = ("RunDialog",13,330 if equip else 97,1<<20 | 331,0)
        s.e = Mock(return_value=1,waiting=s.waiting,work=bytearray(pending.COST_MASK+4))
        for off,word in ((pending.DIALOG_KIND,13),(pending.OPERATION,13),(pending.STAGE,2)):
            struct.pack_into("<I",s.e.work,off,word)
        s.want = [["CardHappen",slot(3),100,12<<16,100]]
        if not equip:
            s.want.append(["RunDialog",0,4,11<<16 | 100,0])
        s.cursor = len(s.want)
        s.seat = SimpleNamespace(stays={12:(1,0,GRAVE,101),14:(2,0,GRAVE,102)})
        s.arrivals = SimpleNamespace(by_row={s.cursor+i:s.seat.stays[uid] for i,uid in enumerate((12,14))})
        cards = [dict(player=0,locate=3,index=0,face_up=True,card_id=100)]
        for i,mid in enumerate((101,102)):
            old = slot(DECK,0,False) if equip else slot(GRAVE,2-i)
            s.want.append(["CardMove",1<<24,old,slot(dest,i+1),mid])
            cards.append(dict(player=0,locate=dest,index=i+1,face_up=True,card_id=mid))
        if equip:
            s.want.append(["DeckShuffle",0,0,0,0])
        s.want.append(["ChainSet",0,3,1,100])
        counts = [[0]*18 for _ in range(2)]
        counts[0][cost],counts[0][dest],counts[0][3] = 1,3,1
        self.board = dict(my_player=1,counts=counts,cards=cards)
        packet = dict(frame=dict(board=self.board),facts=dict(chain=[self.link]))
        s.asked = [dict(end=len(s.want),said=[packet])]
        return s

    def test_set_only_the_confirmed_size_in_the_private_numeric_dialog(self):
        for equip in (True,False):
            for op,stage in ((13,2),(20,3)):
                s = self.prepare(equip)
                struct.pack_into("<II",s.e.work,pending.OPERATION,op,stage)
                before = s.e.work.copy()
                self.assertEqual(payments.amount(s),2)
                self.assertFalse(pending.observed_payment(s,[("DuelDlgSetResult",1)]))
                self.assertEqual(s.e.work,before)
                self.assertTrue(pending.observed_payment(s,[("DuelDlgSetResult",2)]))
                self.assertEqual(pending.word(s.e.work,pending.COST_MASK),4)
                self.assertEqual(s.e.work[:pending.COST_MASK],before[:pending.COST_MASK])
                self.assertFalse(pending.observed_payment(s,[("DuelDlgSetResult",2)]))

    def test_reject_mismatched_dialog_or_cost_without_modifying_the_mask(self):
        for field,word in ((pending.OPERATION,0),(pending.STAGE,7),(pending.DIALOG_PLAYER,1),
                           (pending.DIALOG_KIND,1),(pending.COST_MASK,2)):
            s = self.prepare()
            struct.pack_into("<I",s.e.work,field,word)
            old = s.e.work.copy()
            self.assertFalse(pending.observed_payment(s,[("DuelDlgSetResult",2)]))
            self.assertEqual(s.e.work,old)
        s = self.prepare()
        for i,j in ((0,2),(0,3),(1,1),(1,2),(2,3),(2,4),(3,1),(4,3)):
            s.want[i][j] ^= 1
            self.assertIsNone(payments.amount(s))
            s.want[i][j] ^= 1
        s.first = lambda name:101
        self.assertIsNone(payments.amount(s))
        s.first = lambda name:name
        self.link["now"] = [0,2,0]
        self.assertIsNone(payments.amount(s))
        self.link["now"] = [0,3,0]
        self.board["counts"][0][DECK] = 2
        self.assertIsNone(payments.amount(s))

    def test_grave_cost_checks_both_arrivals_and_the_observation_boundary(self):
        s = self.prepare(False)
        for k in (2,3):
            entry = s.arrivals.by_row.pop(k)
            self.assertIsNone(payments.amount(s))
            s.arrivals.by_row[k] = entry
        self.link["targets"] = [[0,1,0]]
        self.assertIsNone(payments.amount(s))
        self.link["targets"] = []
        s.asked[0]["end"] -= 1
        self.assertIsNone(payments.amount(s))
        s.asked[0]["end"] += 1
        s.asked.insert(0,dict(end=1))
        s.next = 1
        self.assertIsNone(payments.amount(s))

    def test_incomplete_field_cost_cannot_fall_through_to_the_grave_dialog(self):
        for equip in (True,False):
            for bad in ("mask","sequence","cut","source","missing","zone","hint"):
                with self.subTest(equip=equip,bad=bad):
                    s = self.prepare(equip)
                    struct.pack_into("<II",s.e.work,pending.OPERATION,1,10)
                    self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
                    if bad=="mask":
                        struct.pack_into("<I",s.e.work,pending.COST_MASK,8)
                    elif bad=="sequence":
                        s.e.waiting = ("RunDialog",13,97,0,1)
                    elif bad=="cut":
                        s.asked[0]["end"] = s.cursor+1
                    elif bad=="source":
                        self.board["counts"][0][3] = 0
                    elif bad=="zone":
                        s.public.activating["zone"] = GRAVE
                    elif bad=="hint":
                        s.waiting = s.e.waiting = (*s.waiting[:3],1<<20 | 330,0)
                    elif equip:
                        s.want[1][4] = 0
                    else:
                        s.arrivals.by_row.clear()
                    self.assertEqual(s.paid_count(),0)
                    self.assertEqual(s.ways(),[])
                    old = s.e.work.copy()
                    with patch.object(pending,"payment") as prior,self.assertRaises(Lost):
                        s.run([("DuelDlgSetResult",2)])
                    prior.assert_not_called()
                    self.assertEqual(s.e.work,old)

    def test_public_target_has_one_host_with_its_own_overlay_count(self):
        s = self.prepare(False)
        s.want.insert(-1,["CardLockon",0,1,0,0])
        s.asked[0]["end"] += 1
        self.link["targets"] = [[0,1,0]]
        self.zones[1] = [20,22,24]
        s.card = lambda u:{10:100,12:101,14:102,16:103,18:104,20:105}.get(u)
        s.e.side_effect = lambda fn,p,z,*args:len(self.zones[z]) if fn=="DuelGetCardNum" else 1
        target = dict(player=0,locate=1,index=0,face_up=True,card_id=105,overlay=2)
        self.board["cards"].append(target)
        self.board["counts"][0][1] = 3
        self.assertEqual(pending.observed_count(s),2)
        self.board["counts"][0][1] = 1
        self.assertIsNone(pending.observed_count(s))
        self.board["counts"][0][1] = 3
        target["locate"] = 4
        self.assertIsNone(pending.observed_count(s))
        target["locate"] = 1
        target["card_id"] = 101
        self.zones[1][0] = 12
        self.assertIsNone(pending.observed_count(s))

    def test_an_empty_grave_selector_requires_the_activation_and_the_same_source(self):
        s = self.prepare(False)
        s.public.activating = dict(uid=14,player=0,zone=GRAVE,effect=12,card=102)
        self.zones[GRAVE] = [12,14]
        s.cursor = 1
        s.want = [["CardHappen",slot(GRAVE,1),102,12<<16,102],
                  ["CardMove",1<<24,slot(GRAVE,1),slot(OUT,1),102],
                  ["CardMove",1<<24,slot(GRAVE),slot(OUT,2),101],
                  ["ChainSet",0,GRAVE,1,102]]
        s.asked[0]["end"] = 4
        self.link.update(zone=GRAVE,card=102,now=[0,OUT,1])
        self.board["counts"][0][GRAVE] = 0
        self.board["cards"][1]["card_id"] = 102
        self.board["cards"][2]["card_id"] = 101
        s.arrivals.by_row = {0:s.seat.stays[14],1:s.seat.stays[14],2:s.seat.stays[12]}
        struct.pack_into("<II",s.e.work,pending.OPERATION,1,10)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
        self.link["now"] = [0,3,0]
        self.assertEqual(s.ways(),[])
        self.link["now"] = [0,OUT,1]
        self.board["counts"][0][GRAVE] = 1
        self.assertEqual(s.ways(),[])
        self.board["counts"][0][GRAVE] = 0
        self.board["cards"][1]["card_id"] = 101
        self.assertEqual(s.ways(),[])
        self.board["cards"][1]["card_id"] = 102
        s.arrivals.by_row[0] = s.seat.stays[12]
        self.assertEqual(s.ways(),[])
        s.arrivals.by_row[0] = s.seat.stays[14]
        with patch.dict(s.arrivals.by_row,{},clear=True):
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
        with patch.dict(self.zones,{GRAVE:[16,12,14]}),patch.dict(s.seat.stays,{16:(3,0,GRAVE,102)}):
            names = {12:101,14:102,16:102}
            with patch.object(s,"card",names.get):
                self.board["counts"][0][GRAVE] = 1
                s.want[0][1] = s.want[1][2] = slot(GRAVE,2)
                s.want[2][2] = slot(GRAVE,1)
                self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
                s.arrivals.by_row[0] = s.arrivals.by_row[1] = s.seat.stays[16]
                self.assertEqual(s.ways(),[])
        self.board["counts"][0][GRAVE] = 0
        s.want[0][1] = s.want[1][2] = slot(GRAVE,1)
        s.want[2][2] = slot(GRAVE)
        s.arrivals.by_row[0] = s.arrivals.by_row[1] = s.seat.stays[14]
        for i,j in ((0,2),(0,3),(1,4),(1,2),(2,3),(3,1)):
            s.want[i][j] ^= 1
            self.assertEqual(s.ways(),[])
            s.want[i][j] ^= 1
        self.assertTrue(pending.observed_payment(s,[("DuelDlgSetResult",2)]))
