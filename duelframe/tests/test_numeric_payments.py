"""A numeric payment is backed by an entire observed chain link."""
from collections import Counter
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import payments,pending
from duelframe.shadow.base import GRAVE,DECK,HAND,OUT,Lost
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
        s.uids = [10]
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

    def test_hidden_level_does_not_override_the_confirmed_equipment_count(self):
        for lo,step,hi,indices in ((0,1,0,()),(1,1,1,(1,)),(1,2,3,(1,3)),(3,1,3,(3,)),(1,1,2,(1,2))):
            s = self.prepare()
            spec = hi<<24|step<<20|lo<<16|331
            s.e.waiting = s.waiting = ("RunDialog",13,330,spec,0)
            struct.pack_into("<II",s.e.work,pending.OPERATION,6,6)
            mask = sum(1<<i for i in indices)
            struct.pack_into("<I",s.e.work,pending.COST_MASK,mask)
            original = s.e.work.copy()
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
            self.assertIsNone(pending.equipment_count(s,[("DuelDlgSetResult",1)]))
            self.assertEqual(s.e.work,original)
            self.assertEqual(pending.equipment_count(s,[("DuelDlgSetResult",2)]),2)
            self.assertEqual(pending.word(s.e.work,pending.COST_MASK),mask|4)
            self.assertEqual(s.e.work[:pending.COST_MASK],original[:pending.COST_MASK])

    def test_irregular_level_set_requires_matching_endpoints_and_step(self):
        s = self.prepare()
        s.e.waiting = s.waiting = ("RunDialog",13,330,6<<24|1<<20|1<<16|331,0)
        for mask in (0x50,0x53,0x12,0x152,0x42):
            struct.pack_into("<I",s.e.work,pending.COST_MASK,mask)
            self.assertIsNone(pending.equipment_count(s))
        struct.pack_into("<I",s.e.work,pending.COST_MASK,0x52)
        self.assertEqual(pending.equipment_count(s),2)
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),0x52)
        self.assertEqual(pending.equipment_count(s,[("DuelDlgSetResult",2)]),2)
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),0x56)

    def test_quantity_after_the_previous_operation_still_needs_its_own_receipt(self):
        s = self.prepare()
        s.e.waiting = s.waiting = ("RunDialog",13,330,1<<24|1<<20|1<<16|331,0)
        struct.pack_into("<II",s.e.work,pending.OPERATION,4,3)
        struct.pack_into("<I",s.e.work,pending.COST_MASK,2)
        self.assertEqual(pending.equipment_count(s),2)
        struct.pack_into("<II",s.e.work,pending.OPERATION,4,2)
        self.assertIsNone(pending.equipment_count(s))
        struct.pack_into("<II",s.e.work,pending.OPERATION,4,3)
        s.want[1][4] = 0
        self.assertIsNone(pending.equipment_count(s))

    def test_a_live_single_number_and_public_payment_do_not_need_a_mask_override(self):
        s = self.prepare()
        s.e.waiting = s.waiting = ("RunDialog",13,330,2<<24|1<<20|2<<16|331,0)
        struct.pack_into("<II",s.e.work,pending.OPERATION,7,3)
        struct.pack_into("<I",s.e.work,pending.COST_MASK,1<<2)
        original = s.e.work.copy()
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
        self.assertEqual(pending.equipment_count(s,[("DuelDlgSetResult",2)]),2)
        self.assertIsNone(pending.equipment_count(s,[("DuelDlgSetResult",1)]))
        self.assertEqual(s.e.work,original)
        s.e.waiting = tuple(list(s.waiting))
        self.assertIsNone(pending.equipment_count(s))
        s.e.waiting = s.waiting
        single = s.waiting
        s.e.waiting = s.waiting = ("RunDialog",13,330,2<<24|1<<20|1<<16|331,0)
        struct.pack_into("<I",s.e.work,pending.COST_MASK,6)
        self.assertEqual(s.ways(),[])
        self.assertIsNone(pending.equipment_count(s,[("DuelDlgSetResult",2)]))
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),6)
        s.e.waiting = s.waiting = single
        struct.pack_into("<I",s.e.work,pending.COST_MASK,4)
        s.want[1][4] = 102
        self.assertEqual(s.ways(),[])
        self.assertEqual(s.e.work,original)

    def test_stale_equipment_count_and_incomplete_receipt_are_rejected(self):
        s = self.prepare()
        s.e.waiting = s.waiting = ("RunDialog",13,330,3<<24|1<<20|1<<16|331,0)
        for mask in (0,2,6,10,30):
            struct.pack_into("<I",s.e.work,pending.COST_MASK,mask)
            self.assertIsNone(pending.equipment_count(s))
        struct.pack_into("<I",s.e.work,pending.COST_MASK,14)
        self.assertEqual(pending.equipment_count(s),2)
        s.asked[0]["end"] -= 1
        self.assertIsNone(pending.equipment_count(s))
        s.asked[0]["end"] += 1
        s.want[1][4] = 102
        self.assertIsNone(pending.equipment_count(s))

    def resolved(self):
        s = self.prepare()
        payments.PRINTED[103] = (33,1,1,2)
        packet = s.asked[0]["said"][0]
        packet["facts"]["chain"] = []
        summon = slot(4) | 1<<15
        s.want.extend([["ChainRun",0,3,1,100],["ChainStep",0,3,0,100],
                       ["CardMove",3<<16,slot(DECK,up=False),summon,103],
                       ["RunSpSummon",summon,0,0,103],["CutinSuccess",0,0,4,103],
                       ["DeckShuffle",0,0,0,0],["ChainEnd",0,3,1,100],
                       ["CardHappen",slot(GRAVE,2),101,11<<16,101],["ChainSet",0,GRAVE,1,101],
                       ["ChainRun",0,GRAVE,1,101],["ChainStep",0,GRAVE,0,101],
                       ["CardMove",0,slot(GRAVE,2),26,101],["ChainEnd",0,GRAVE,1,101]])
        # The first paid card is promoted and taken back. The visible
        # index of that departure was the second paid card's old slot.
        s.asked[0]["end"] = len(s.want)
        s.seat.stays = {18:(1,0,GRAVE,104)}
        s.arrivals = SimpleNamespace(entered={1:1,2:2,3:3}, movement={1:1,2:2,3:3},raised={},
                                    by_row={i:(2,0,GRAVE,101) for i in (12,16)})
        self.board["counts"][0][DECK] = 0
        self.board["counts"][0][GRAVE] = 2
        self.board["counts"][0][4] = 1
        self.board["cards"][1:] = [dict(player=0,locate=GRAVE,index=i,face_up=True,card_id=c)
                                   for i,c in enumerate((104,102))]
        self.board["cards"].append(dict(player=0,locate=4,index=0,face_up=True,card_id=103))
        return s

    def recorded(self,resolved):
        s = self.resolved() if resolved else self.prepare()
        q = s.asked[0]
        q["ask"] = ["RunDialog",4,1,1]
        q["said"][0]["facts"].update(ask=q["ask"],log_at=0,log=[x.copy() for x in s.want])
        s.seat.stay_count,s.seat.pile_serial = 1,0
        s.arrivals.entered = {2:2,3:3}
        s.arrivals.movement = {2:1,3:2}
        s.e.side_effect = lambda op,p,z,*rest:len(self.zones[z]) if op=="DuelGetCardNum" else 1
        return s

    def test_recorded_payment_closes_before_a_later_material_transfer(self):
        s = self.recorded(True)
        # The monster summoned on resolution later becomes an Xyz material.
        # Verification of this next action belongs to the later callback.
        extra = [["CardMove",0,slot(4)|1<<15,slot(4,1),103],
                 ["CardMove",3<<16,28,slot(4)|1<<15,105],
                 ["RunSpSummon",slot(4)|1<<15,0,0,105],["CutinSuccess",0,0,2053,105]]
        q = s.asked[0]
        s.want.extend(extra)
        q["end"] += len(extra)
        q["said"][0]["facts"]["log"].extend(extra)
        self.zones[14] = [20]
        self.board["cards"][-1].update(card_id=105,overlay=1)
        self.board["counts"][0][4] = 2
        original = s.e.work.copy()
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
        self.assertEqual(s.e.work,original)
        for n in (1,2,3,4,5,6,7,8,9,10,11):
            s.want[n][4] ^= 1
            q["said"][0]["facts"]["log"][n][4] ^= 1
            self.assertIsNone(payments.amount(s),n)
            s.want[n][4] ^= 1
            q["said"][0]["facts"]["log"][n][4] ^= 1

    def test_surviving_source_summon_and_inventory_are_still_checked(self):
        s = self.recorded(True)
        self.assertEqual(payments.amount(s),2)
        with patch.dict(s.asked[0]["said"][0]["facts"],chain=[self.link]):
            self.assertIsNone(payments.amount(s))
        for c in self.board["cards"]:
            with patch.dict(c,card_id=105):
                self.assertIsNone(payments.amount(s))
        self.zones[DECK].pop()
        self.assertIsNone(payments.amount(s))

    def test_only_a_separately_published_chain_can_be_live_after_resolution(self):
        s = self.recorded(True)
        q = s.asked[0]
        facts = q["said"][0]["facts"]
        additions = [["ChainSet",0,3,1,100],["ChainSet",257,4,2,105],
                     ["ChainRun",257,4,2,105],["ChainEnd",257,4,2,105]]
        facts["chain"] = [self.link,dict(player=1,zone=4,number=2,card=105,state=2)]
        s.want.extend(additions)
        facts["log"].extend(additions)
        q["end"] += len(additions)
        self.assertEqual(payments.amount(s),2)
        facts["chain"][1]["state"] = 0
        self.assertIsNone(payments.amount(s))

    def test_live_recording_and_movement_ledger_must_both_agree(self):
        s = self.recorded(False)
        q = s.asked[0]
        f = q["said"][0]["facts"]
        for obj,k,v in ((f,"ask",[]),(f,"log_at",1),(f,"log",s.want[1:]),
                        (s.arrivals.entered,2,3),(s.arrivals.movement,2,7),
                        (s.arrivals.entered,3,4)):
            with patch.dict(obj,{k:v}):
                self.assertIsNone(payments.amount(s))
        self.assertEqual(payments.amount(s),2)
        with patch.object(s.arrivals,"movement",{2:91,3:92}):
            self.assertIsNone(payments.amount(s))
        with patch.object(s.arrivals,"entered",{91:2,92:3}),patch.object(s.arrivals,"movement",{91:1,92:2}):
            self.assertIsNone(payments.amount(s))
        s.e.side_effect = lambda *args:1
        self.assertIsNone(payments.amount(s))

    def test_previous_operation_can_only_fill_a_live_blank_for_the_exact_receipt(self):
        s = self.recorded(False)
        struct.pack_into("<II",s.e.work,pending.OPERATION,7,3)
        self.assertEqual(pending.equipment_count(s),2)
        self.assertFalse(pending.observed_payment(s,[("DuelDlgSetResult",1)]))
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),0)
        s.e.waiting = tuple(list(s.waiting))
        self.assertIsNone(pending.equipment_count(s))
        s.e.waiting = s.waiting
        self.assertTrue(pending.observed_payment(s,[("DuelDlgSetResult",2)]))
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),4)
        self.assertIsNone(pending.equipment_count(s))

    def test_later_links_do_not_change_the_paid_quantity(self):
        s = self.resolved()
        self.assertEqual(pending.equipment_count(s),2)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
        self.assertTrue(pending.observed_payment(s,[("DuelDlgSetResult",2)]))
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),4)

    def summon_trigger(self, *, grave=False, replacement=False):
        s = self.resolved()
        s.want = s.want[:12]
        s.arrivals.by_row.clear()
        self.board["counts"][0][GRAVE] = 3
        self.board["cards"][-2]["card_id"] = 101
        self.board["cards"].append(dict(player=0,locate=GRAVE,index=2,card_id=102,face_up=True))
        self.board.update(turn=1,turn_player=0,phase=2)
        s.e.side_effect = lambda op,*args: {"DuelGetCurrentPhase":2,"DuelWhichTurnNow":0}.get(op,1)
        name = 103
        if replacement:
            name = 105
            payments.PRINTED[name] = (33,1,1,3)
            self.zones[DECK].append(20)
            self.board["cards"][-2]["card_id"] = name
            self.board["counts"][0][GRAVE] += 1
            self.board["cards"].append(dict(player=0,locate=GRAVE,index=3,card_id=103,face_up=True))
            s.arrivals.entered[4] = 14
            s.want.extend([["CardHappen",slot(4),103,11<<16,103],
                           ["CardMove",1<<24 | 8<<16,slot(4),slot(GRAVE,3),103],
                           ["ChainSet",0,4,1,103],["ChainRun",0,4,1,103],["ChainStep",0,4,0,103],
                           ["CardMove",3<<16,slot(DECK,up=False),slot(4),name],
                           ["RunSpSummon",slot(4),0,0,name],["CutinSuccess",0,0,4,name],
                           ["DeckShuffle",0,0,0,0],["ChainEnd",0,4,1,103]])
        s.want.append(["CardHappen",slot(4),name,12<<16,name])
        link = dict(number=1,state=0,card=name,effect=12,player=0,zone=4,now=[0,4,0],targets=[])
        if grave:
            # The first payment, not the last, moves to the top.
            s.arrivals.by_row[len(s.want)] = (2,0,GRAVE,101)
            s.want.append(["CardLockon",0,GRAVE | 2<<8,0,0])
            link["targets"] = [[0,GRAVE,2]]
            for row in self.board["cards"]:
                if row["locate"] == GRAVE and row["index"] in (1,2):
                    row["index"] = 3-row["index"]
        s.want.append(["ChainSet",0,4,1,name])
        s.asked[0]["end"] = len(s.want)
        s.asked[0]["said"][0]["facts"].update(locked=[],chain=[link],
            happened=[dict(turn=1,card=name,player=0,zone=4,effect=12)])
        if replacement:
            s.asked[0]["said"][0]["facts"]["happened"].insert(0,dict(turn=1,card=103,player=0,zone=4,effect=11))
        return s,link

    def test_a_new_activation_can_belong_to_the_replacement_in_the_summoned_zone(self):
        for replaced in (False,True):
            s,link = self.summon_trigger(replacement=replaced)
            self.assertEqual(pending.equipment_count(s),2)
            for field,value in (("targets",[[0,3,0]]),("effect",13),("now",[0,2,0])):
                with patch.dict(link,{field:value}):
                    self.assertIsNone(pending.equipment_count(s))
            for at in (7,-2,-1):
                s.want[at][4] += 1
                self.assertIsNone(pending.equipment_count(s))
                s.want[at][4] -= 1
            if replaced:
                for at,index in ((12,1),(12,2),(12,3),(12,4),(13,4),(14,2),(17,4),(18,4),(19,4),(21,4)):
                    s.want[at][index] += 1
                    self.assertIsNone(pending.equipment_count(s),(at,index))
                    s.want[at][index] -= 1
                s.want[13][1] = 0
                self.assertIsNone(pending.equipment_count(s))
                s.want[13][1] = 1<<24 | 8<<16
                s.want[12][0] = "CardUpdate"
                self.assertIsNone(pending.equipment_count(s))

    def test_the_new_grave_target_requires_a_live_arrival_and_the_exact_promoted_order(self):
        s, link = self.summon_trigger(grave=True)
        self.assertEqual(pending.equipment_count(s),2)
        for target in ([],[[1,GRAVE,2]],[[0,GRAVE,1]]):
            with patch.dict(link,{"targets":target}):
                self.assertIsNone(pending.equipment_count(s))
        for ref in (None,(3,0,GRAVE,102),(2,1,GRAVE,101),(2,0,GRAVE,102)):
            with patch.dict(s.arrivals.by_row,{len(s.want)-2:ref}):
                self.assertIsNone(pending.equipment_count(s))
        with patch.dict(self.board["cards"][-1],{"card_id":101}):
            self.assertIsNone(pending.equipment_count(s))
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),0)

    def new_field_link(self):
        s = self.resolved()
        self.zones[9] = [20]
        card = s.card
        s.card = lambda u:112 if u == 20 else card(u)
        s.want.extend([["PhaseChange",1,3,0,0],["CardHappen",slot(9),112,13<<16,112],
                       ["CardLockon",0,3,0,0],["ChainSet",0,9,1,112]])
        s.asked[0]["end"] = len(s.want)
        self.board.update(turn=1,turn_player=1,phase=3)
        s.e.side_effect = lambda op,*args: 2 if op=="DuelGetCurrentPhase" else 1
        self.board["cards"].append(dict(player=0,locate=9,index=0,face_up=True,card_id=112))
        self.board["counts"][0][9] = 1
        facts = s.asked[0]["said"][0]["facts"]
        link = dict(number=1,state=0,now=[0,9,0],targets=[[0,3,0]],card=112,player=0,zone=9,effect=13)
        facts.update(locked=[],chain=[link],happened=[dict(turn=1,card=112,player=0,zone=9,effect=13)])
        return s, facts, link

    def test_a_new_field_effect_has_a_separate_target_and_announcement(self):
        s, facts, link = self.new_field_link()
        self.assertEqual(pending.equipment_count(s),2)
        for obj,key,bad in ((self.board,"phase",2),(link,"number",2),(link,"effect",12),(link,"targets",[]),
                            (link,"now",[0,7,0]),(facts,"happened",[]),(facts,"locked",[[0,3,0]]),
                            (facts,"resolving",1),(facts,"activating",{}),
                            (self.board["cards"][-1],"face_up",False),(self.board["cards"][-1],"card_id",113)):
            with patch.dict(obj,{key:bad}):
                self.assertIsNone(pending.equipment_count(s),key)
        for n,k in ((-5,3),(-4,1),(-4,3),(-4,4),(-3,1),(-3,2),(-3,3),(-2,1),(-2,2),(-1,1),(-1,2),(-1,3),(-1,4)):
            s.want[n][k] ^= 1
            self.assertIsNone(pending.equipment_count(s),(n,k))
            s.want[n][k] ^= 1
        s.want.insert(-4,["PhaseChange",1,4,0,0])
        s.asked[0]["end"] += 1
        self.assertIsNone(pending.equipment_count(s))
        s.want.pop(-5)
        s.asked[0]["end"] -= 1
        with patch.dict(self.zones,{9:[0]}):
            self.assertIsNone(pending.equipment_count(s))

    def test_a_new_field_source_must_have_really_entered_and_paid(self):
        s, facts, link = self.new_field_link()
        del self.zones[9]
        self.zones[HAND] = [20]
        self.board["counts"][0][HAND] = 1
        # The original hand card is set. The publicly recovered card
        # entered at index 1 and stays in hand.
        s.want[-6][3] = slot(HAND,1,False)
        link["targets"] = []
        n = len(s.want)-3
        s.want[n:n] = [["CardMove",5<<16,26,18,0],["CardSet",0,9,0,0],
                       ["CardFlipTurn",slot(9),1,0,112],["CardHappen",slot(9),112,0,112],
                       ["ChainSet",0,9,1,112],["ChainRun",0,9,1,112],
                       ["ChainStep",0,9,0,112],["ChainEnd",0,9,1,112]]
        s.want[-2] = ["CardMove",1<<24,slot(3),slot(GRAVE,2),100]
        s.arrivals.entered[4] = len(s.want)-1
        s.asked[0]["end"] = len(s.want)
        self.board["counts"][0][3] = 0
        self.board["counts"][0][GRAVE] = 3
        self.board["cards"][0].update(locate=GRAVE,index=2)
        self.assertEqual(pending.equipment_count(s),2)
        # Only the subsequent flip discloses the former hand card.
        lookup, engine = s.card, s.e.side_effect
        def visible(uid):
            self.assertNotEqual(uid,20)
            return lookup(uid)
        with patch.object(s,"card",visible), patch.object(s.e,"side_effect",
                lambda op,*args:0 if op=="DuelGetHandCardOpen" else engine(op,*args)):
            self.assertEqual(pending.equipment_count(s),2)
        with patch.dict(self.zones,{9:[22]}):
            self.assertIsNone(pending.equipment_count(s))
        for index in (1,200):
            s.want[n][2] = slot(HAND,index,False)
            self.assertIsNone(pending.equipment_count(s))
        s.want[n][2] = slot(HAND,0,False)
        for i,j in ((n,3),(n+1,2),(n+2,4),(n+3,1),(n+5,3),(n+6,2),(n+7,3),(-2,1),(-2,2),(-2,3),(-2,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(pending.equipment_count(s),(i,j))
            s.want[i][j] ^= 1
        s.arrivals.entered.clear()
        self.assertIsNone(pending.equipment_count(s))

    def grave_trigger(self):
        s = self.resolved()
        packet = s.asked[0]["said"][0]
        s.want = s.want[:14]
        s.asked[0]["end"] = len(s.want)
        link = dict(number=1,state=0,card=101,effect=11,player=0,zone=GRAVE,now=[0,GRAVE,2],targets=[])
        packet["facts"]["chain"] = [link]
        self.board["counts"][0][GRAVE] = 3
        self.board["cards"].append(dict(player=0,locate=GRAVE,index=2,card_id=101,face_up=True))
        return s, packet, link

    def test_only_verified_automatic_draws_can_precede_the_grave_trigger(self):
        s,pkt,link = self.grave_trigger()
        s.want[12:12] = [["ManaSet",2816,2,6,0],["CardHappen",37,115,0,115],
                         ["CardMove",9<<16,31,91,107]]
        s.arrivals.by_row = {15:(2,0,GRAVE,101)}
        s.asked[0]["end"] = 17
        self.zones[HAND] = [20]
        self.zones[11] = [22]
        card = s.card
        s.card = lambda u:{20:106,22:117}.get(u,card(u))
        self.board.update(turn=1,turn_player=1,phase=1)
        self.board["counts"][0][11] = 1
        self.board["counts"][1][HAND] = 2
        self.board["cards"].append(dict(player=0,locate=11,index=0,face_up=True,card_id=117))
        self.board["cards"] += [dict(player=1,locate=HAND,index=i,card_id=name)
                                 for i,name in enumerate((106,107))]
        pkt["facts"].update(locked=[],field=[dict(at=[0,11],counters={"6":2})],
                            happened=[dict(player=1,zone=18,turn=1,card=115,effect=0),
                                      dict(player=0,zone=GRAVE,turn=1,card=101,effect=11)])
        self.assertEqual(pending.equipment_count(s),2)
        for i in range(12,17):
            for j in range(1,5):
                s.want[i][j] ^= 1
                self.assertIsNone(pending.equipment_count(s),(i,j))
                s.want[i][j] ^= 1
        with patch.dict(pkt["facts"]["happened"][-1],effect=12):
            self.assertIsNone(pending.equipment_count(s))
        with patch.dict(self.zones,{11:[0]}):
            self.assertIsNone(pending.equipment_count(s))
        with patch.dict(self.board["cards"][-3],card_id=118):
            self.assertIsNone(pending.equipment_count(s))
        self.board["counts"][1][DECK] += 1
        self.assertIsNone(pending.equipment_count(s))

    def test_next_prompt_inside_the_paid_cards_new_link_uses_the_original_grave_entry(self):
        s,packet,link = self.grave_trigger()
        self.assertEqual(pending.equipment_count(s),2)
        with patch.dict(packet["facts"],{"chain":[]}):
            self.assertIsNone(pending.equipment_count(s))
            s.want[-1][3] = 2
            self.assertIsNone(pending.equipment_count(s))
            s.want[-1][3] = 1
        for name,bad in (("number",2),("state",1),("targets",[[0,GRAVE,2]]),("player",1),
                         ("card",102),("zone",3),("effect",12),("now",[0,GRAVE,1])):
            with self.subTest(name=name),patch.dict(link,{name:bad}):
                self.assertIsNone(pending.equipment_count(s))
        with patch.dict(s.arrivals.by_row,{12:(1,0,GRAVE,101)}):
            self.assertIsNone(pending.equipment_count(s))
        with patch.dict(s.arrivals.by_row,{12:(3,0,GRAVE,101)}):
            self.assertIsNone(pending.equipment_count(s))
        s.want[12][1] -= 1<<6
        self.assertIsNone(pending.equipment_count(s))

    def test_hand_summon_reuses_a_material_slot_only_with_the_exact_public_counts(self):
        for flag in (0x84,0x4005):
            s = self.resolved()
            packet = s.asked[0]["said"][0]
            n = len(s.want)
            s.e.side_effect = lambda op,*args:int(op!="DuelGetHandCardOpen")
            self.zones[HAND] = [20]
            # The revealed equipment joins an earlier anonymous card.
            s.want[16][3] = slot(HAND,1,False)
            self.board["counts"][0][HAND] = 1
            payments.PRINTED[105] = (33,1,1,3)
            s.want.extend([["CardMove",0,slot(4),slot(GRAVE,2),103],
                           ["CardMove",3<<16,slot(HAND,up=False),slot(4),105],
                           ["RunSpSummon",slot(4),0,0,105],["CutinSuccess",0,0,flag,105]])
            s.arrivals.entered[4] = n+1
            s.asked[0]["end"] = len(s.want)
            self.board["counts"][0][GRAVE] = 3
            self.board["cards"][-1].update(locate=GRAVE,index=2)
            self.board["cards"].append(dict(player=0,locate=4,index=0,card_id=105,face_up=True))
            self.assertEqual(pending.equipment_count(s),2)
            for i,j,value in ((1,2,slot(HAND,1,False)),(1,2,slot(HAND,up=False)|1),(1,3,slot(3)),
                              (2,4,104),(3,3,0x805),(3,4,104)):
                old,s.want[n+i][j] = s.want[n+i][j],value
                self.assertIsNone(pending.equipment_count(s),(i,j))
                s.want[n+i][j] = old
            self.board["counts"][0][HAND] = 2
            self.assertIsNone(pending.equipment_count(s))

    def test_revealed_hand_summon_must_be_its_own_activation(self):
        s = self.resolved()
        n = len(s.want)
        s.e.side_effect = lambda op,*a:int(op!="DuelGetHandCardOpen")
        self.zones[HAND] = [20]
        s.want[16][3] = slot(HAND,1,False)
        self.board["counts"][0][HAND] = 1
        payments.PRINTED[105] = (33,1,1,3)
        s.want.extend([["CardMove",0,slot(4),slot(GRAVE,2),103],
                       ["CardHappen",slot(HAND),105,11<<16,105],
                       ["ChainSet",0,HAND,1,105],["ChainRun",0,HAND,1,105],
                       ["ChainStep",0,HAND,0,105],["CardMove",3<<16,slot(HAND),slot(4),105],
                       ["RunSpSummon",slot(4),0,0,105],["CutinSuccess",0,0,4,105],["ChainEnd",0,HAND,1,105]])
        s.arrivals.entered[4] = n+1
        s.asked[0]["end"] = len(s.want)
        self.board["counts"][0][GRAVE] = 3
        self.board["cards"][-1].update(locate=GRAVE,index=2)
        self.board["cards"].append(dict(player=0,locate=4,index=0,card_id=105,face_up=True))
        self.assertEqual(pending.equipment_count(s),2)
        for i,j in ((1,1),(1,2),(1,3),(1,4),(2,1),(2,3),(3,2),(4,3),(8,3)):
            s.want[n+i][j] ^= 64 if (i,j)==(1,1) else 1
            self.assertIsNone(pending.equipment_count(s),(i,j))
            s.want[n+i][j] ^= 64 if (i,j)==(1,1) else 1
        del s.want[n+1:n+3]
        s.asked[0]["end"] -= 2
        self.assertIsNone(pending.equipment_count(s))

    def test_hand_link_banishes_an_identified_grave_cost(self):
        s = self.resolved()
        n = len(s.want)
        s.e.side_effect = lambda op,*a:int(op!="DuelGetHandCardOpen" and not
                                             (op=="DuelGetCardNum" and a==(0,OUT)))
        self.zones[HAND] = [20]
        s.want[16][3] = slot(HAND,1,False)
        self.board["counts"][0][HAND] = 1
        payments.PRINTED[105] = (33,1,1,3)
        s.want.extend([["CardMove",0,slot(4),slot(GRAVE,2),103],
                       ["CardHappen",slot(HAND),105,11<<16,105],
                       ["CardMove",1<<24,slot(GRAVE),slot(OUT),104],
                       ["ChainSet",0,HAND,1,105],["ChainRun",0,HAND,1,105],
                       ["ChainStep",0,HAND,0,105],["CardMove",3<<16,slot(HAND),slot(4),105],
                       ["RunSpSummon",slot(4),0,0,105],["CutinSuccess",0,0,4,105],["ChainEnd",0,HAND,1,105]])
        s.arrivals.entered.update({4:n+1,5:n+3})
        s.arrivals.by_row[n+2] = 1,0,GRAVE,104
        s.asked[0]["end"] = len(s.want)
        self.board["counts"][0][OUT] = 1
        self.board["cards"][1].update(locate=OUT,index=0)
        self.board["cards"][2]["index"] = 0
        self.board["cards"][-1].update(locate=GRAVE,index=1)
        self.board["cards"].append(dict(player=0,locate=4,index=0,card_id=105,face_up=True))
        self.assertEqual(pending.equipment_count(s),2)
        for k in range(1,5):
            s.want[n+2][k] ^= 1
            self.assertIsNone(pending.equipment_count(s),k)
            s.want[n+2][k] ^= 1
        s.arrivals.by_row[n+2] = 3,0,GRAVE,104
        self.assertIsNone(pending.equipment_count(s))

    def test_a_hand_can_only_summon_a_card_still_present_after_its_public_changes(self):
        s = self.prepare()
        s.e.side_effect = lambda *args:0
        packet = s.asked[0]["said"][0]
        s.cursor = 0
        add = ["CardMove",0,slot(GRAVE),slot(HAND,up=False),101]
        shuffle = ["HandShuffle",0,0,0,0]
        leave = ["CardMove",3<<16,slot(HAND,up=False),slot(4),105]
        for middle in ([],[shuffle]):
            s.want = [add,*middle,leave]
            self.assertFalse(payments.hand_origin(s,packet,len(s.want)-1,len(s.want)))
            s.want[0] = [*add[:4],105]
            self.assertTrue(payments.hand_origin(s,packet,len(s.want)-1,len(s.want)))
        self.board["counts"][0][HAND] = 1
        s.want = [add,["CardMove",0,slot(GRAVE),slot(HAND,1,False),105],shuffle,leave]
        self.assertTrue(payments.hand_origin(s,packet,3,4))
        s.want[1][-1] = 106
        self.assertFalse(payments.hand_origin(s,packet,3,4))
        s.want[1][-1] = 0
        self.assertTrue(payments.hand_origin(s,packet,3,4))
        s.want.insert(3,["CardLockon",0,HAND,2,101])
        self.assertFalse(payments.hand_origin(s,packet,4,5))

    def test_an_unknown_exit_cannot_spend_a_card_added_afterwards(self):
        s = self.prepare()
        s.e.side_effect = lambda *args:0
        packet = s.asked[0]["said"][0]
        s.cursor = 0
        self.board["counts"][0][HAND] = 1
        add = lambda name,i:["CardMove",0,slot(GRAVE),slot(HAND,i,False),name]
        shuffle = ["HandShuffle",0,0,0,0]
        s.want = [add(101,0),add(105,1),shuffle,["CardMove",0,slot(HAND,up=False),slot(3,up=False),0],
                  add(106,1),shuffle,["CardLockon",0,HAND|1<<8,2,101],
                  ["CardMove",3<<16,slot(HAND,up=False),slot(4),105]]
        self.assertFalse(payments.hand_origin(s,packet,7,8))
        s.want[7][4] = 106
        self.assertTrue(payments.hand_origin(s,packet,7,8))
        s.want[7][4] = 105
        s.want[4][4] = 101
        self.assertTrue(payments.hand_origin(s,packet,7,8))

    def test_hand_capacity_keeps_multiple_copies_separate(self):
        self.assertTrue(payments.hand_capacity([101,101,102],[(0,2),(101,3),(102,3)]))
        self.assertFalse(payments.hand_capacity([101,101,102],[(0,2),(101,3),(101,3)]))
        self.assertTrue(payments.hand_capacity([101,0,102],[(0,2),(104,3),(102,3)]))

    def test_negation_before_the_next_prompt_does_not_refund_a_public_cost(self):
        s = self.prepare()
        s.want.extend([["ChainRun",0,3,1,100],["CardDisable",0,0,1,100],["ChainEnd",0,3,1,100]])
        s.asked[0]["end"] = len(s.want)
        s.asked[0]["said"][0]["facts"]["chain"] = []
        s.seat.stays = {18:(1,0,GRAVE,104)}
        s.arrivals = SimpleNamespace(entered={1:1,2:2,3:3},movement={1:1,2:2,3:3},by_row={},raised={})
        self.board["cards"].append(dict(player=0,locate=GRAVE,index=0,face_up=True,card_id=104))
        self.assertEqual(pending.equipment_count(s),2)
        for n,i in ((5,4),(6,3),(6,4),(7,2),(7,4)):
            s.want[n][i] ^= 1
            self.assertIsNone(pending.equipment_count(s))
            s.want[n][i] ^= 1
        self.board["counts"][0][DECK] += 1
        self.assertIsNone(pending.equipment_count(s))

    def test_later_departure_binds_the_summoned_card_even_when_its_slot_is_reused(self):
        s = self.resolved()
        n = len(s.want)
        s.want.append(["CardMove",1<<24,slot(4),slot(GRAVE,2),103])
        s.arrivals.entered[4] = n+1
        s.arrivals.movement[4] = 4
        s.asked[0]["end"] = len(s.want)
        # The original snapshot still has this monster on the field.
        self.assertIsNone(pending.equipment_count(s))
        self.board["cards"][-1].update(locate=GRAVE,index=2)
        counts = self.board["counts"][0]
        counts[4],counts[GRAVE] = 0,3
        self.assertEqual(pending.equipment_count(s),2)
        s.want.extend([["CardMove",3<<16,slot(GRAVE,2),slot(4),104],
                       ["RunSpSummon",slot(4),0,0,104],["CutinSuccess",0,0,4,104]])
        s.asked[0]["end"] = len(s.want)
        self.board["cards"].append(dict(player=0,locate=4,index=0,face_up=True,card_id=104))
        counts[4],counts[GRAVE] = 1,2
        del self.board["cards"][1]
        self.board["cards"][1]["index"] = 0
        self.board["cards"][2]["index"] = 1
        self.assertIsNone(pending.equipment_count(s))
        s.arrivals.by_row[n+1] = (1,0,GRAVE,104)
        self.assertEqual(pending.equipment_count(s),2)
        for i,j in ((n,4),(n,2),(n+1,4),(n+1,3),(n+2,1),(n+3,3),(n+3,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(pending.equipment_count(s),(i,j))
            s.want[i][j] ^= 1
        s.arrivals.by_row[n+1] = (2,0,GRAVE,104)
        self.assertIsNone(pending.equipment_count(s))

    def materials(self):
        s = self.resolved()
        self.zones.update({2:[24],9:[26]})
        s.uid = lambda p,z,i: (self.zones.get(z) or [0])[i] if p == 0 else 0
        before = s.card
        s.card = lambda uid:{24:111,26:102}.get(uid,before(uid))
        s.public.equips = {26:24}
        n = len(s.want)
        s.want += [["CardMove",0,slot(2),slot(4,1),111],
                   ["CardMove",6<<16,slot(9),slot(GRAVE,2),102],
                   ["CardMove",0,slot(4),slot(4,2),103],
                   ["CardMove",3<<16,28,slot(4),222],["RunSpSummon",slot(4),0,0,222],
                   ["CutinSuccess",0,0,0x805,222]]
        s.arrivals.entered[4] = n+2
        s.asked[0]["end"] = len(s.want)
        self.board["cards"][-1].update(card_id=222,overlay=2)
        self.board["cards"].append(dict(player=0,locate=GRAVE,index=2,face_up=True,card_id=102))
        self.board["counts"][0][GRAVE] += 1
        self.board["counts"][0][4] = 3
        s.asked[0]["said"][0]["facts"]["field"] = [dict(at=[0,4],under=[111,103])]
        return s,n

    @patch.dict(payments.XYZ_RANKS,{222:4})
    @patch.dict(payments.CARD_TYPES,{111:1,103:1})
    def test_xyz_material_can_leave_its_zone_before_the_paid_link_is_checked(self):
        s,n = self.materials()
        with patch.object(payments,"EXTRA_MONSTERS",{222}):
            self.assertEqual(pending.equipment_count(s),2)
            for i,j in ((0,3),(0,4),(1,1),(1,3),(2,1),(2,3),(2,4),(3,1),(3,2),
                        (3,3),(3,4),(4,1),(4,4),(5,1),(5,2),(5,3),(5,4)):
                with self.subTest(row=i,column=j):
                    s.want[n+i][j] ^= 1
                    self.assertIsNone(pending.equipment_count(s))
                    s.want[n+i][j] ^= 1
            materials = s.asked[0]["said"][0]["facts"]["field"][0]
            for under in ([103,111],[111,111],[103],[],[111,103,103]):
                with patch.dict(materials,{"under":under}):
                    self.assertIsNone(pending.equipment_count(s))
            for origin in (0,1,5):
                s.want[n][2] = slot(origin)
                self.assertIsNone(pending.equipment_count(s))
            s.want[n][2] = slot(2)
            for uid in (10,26,0):
                with patch.dict(s.public.equips,{26:uid}):
                    self.assertIsNone(pending.equipment_count(s))
            with patch.dict(self.zones,{9:[]}):
                self.assertIsNone(pending.equipment_count(s))
            s.want[n][2] = slot(4)
            self.assertIsNone(pending.equipment_count(s))
            s.want[n][2] = slot(2)
            s.want[n][3] = slot(4,2)
            self.assertIsNone(pending.equipment_count(s))
            s.want[n][3] = slot(4,1)
            s.want[n+1][1] = 0
            self.assertIsNone(pending.equipment_count(s))
            s.want[n+1][1] = 6<<16
            with patch.object(payments,"XYZ_RANKS",{}):
                self.assertIsNone(pending.equipment_count(s))

    @patch.dict(payments.XYZ_RANKS,{222:4})
    @patch.dict(payments.CARD_TYPES,{111:1,103:1})
    def test_no_implicit_loss_of_a_known_equip(self):
        s,n = self.materials()
        packet = s.asked[0]["said"][0]
        del s.want[n+1]
        self.board["cards"].pop()
        self.board["counts"][0][GRAVE] -= 1
        s.arrivals.entered.pop(4)
        s.asked[0]["end"] -= 1
        with patch.object(payments,"EXTRA_MONSTERS",{222}):
            self.assertIsNone(pending.equipment_count(s))
            s.want.insert(n,["CardEquip",9<<8,0,0,102])
            s.asked[0]["end"] += 1
            self.assertIsNone(pending.equipment_count(s))
            s.want[n][2] = 3<<8
            self.assertEqual(pending.equipment_count(s),2)
            s.want.pop(n)
            s.asked[0]["end"] -= 1
            s.public.equips.clear()
            self.assertEqual(pending.equipment_count(s),2)
            s.want.insert(n,["CardEquip",9<<8,2<<8,0,102])
            self.assertFalse(payments.xyz_material(s,packet,n+2,len(s.want)))

    @patch.dict(payments.XYZ_RANKS,{222:4})
    @patch.dict(payments.CARD_TYPES,{111:1,103:1})
    def test_materials_must_leave_in_their_updated_slots(self):
        s,n = self.materials()
        packet = s.asked[0]["said"][0]
        def valid():
            return payments.xyz_material(s,packet,n+2,len(s.want))
        self.assertTrue(valid())
        s.want.append(["CardMove",0,slot(4,1),slot(GRAVE,3),111])
        self.assertFalse(valid())
        self.board["cards"][-2]["overlay"] = 1
        self.board["counts"][0][4] = 2
        packet["facts"]["field"][0]["under"] = [103]
        self.assertTrue(valid())
        s.want.append(["CardMove",0,slot(4),slot(GRAVE,4),222])
        self.assertFalse(valid())
        s.want.append(["CardMove",0,slot(4,2),slot(GRAVE,5),103])
        self.assertFalse(valid())
        s.want[-1][2] = slot(4,1)
        self.assertFalse(valid())  # old host still present on the reported board
        self.board["counts"][0][4] = 0
        self.board["cards"].pop(-2)
        self.assertFalse(valid())  # stale material list
        packet["facts"]["field"].clear()
        self.assertTrue(valid())
        s.want.append(["CardMove",0,slot(4,1),slot(GRAVE,6),103])
        self.assertFalse(valid())
        s.want.pop()
        s.want[-1][4] = 111
        self.assertFalse(valid())
        s.want[-1][4] = 103
        self.board["counts"][0][4] = 1
        self.board["cards"].append(dict(player=0,locate=4,index=0,face_up=True,card_id=104))
        packet["facts"]["field"].append(dict(at=[0,4],under=[]))
        self.assertFalse(valid())
        s.want.extend([["CardMove",3<<16,slot(GRAVE,0),slot(4),104],
                       ["RunSpSummon",slot(4),0,0,104],["CutinSuccess",0,0,4,104]])
        self.assertTrue(valid())

    def banished(self):
        s = self.resolved()
        pkt = s.asked[0]["said"][0]
        self.zones[OUT] = [20,22]
        card = s.card
        s.card = lambda uid:103 if uid in (20,22) else card(uid)
        s.seat.stays.update({20:(6,0,OUT,103),22:(7,0,OUT,103)})
        s.e.side_effect = lambda op,*args:2 if op=="DuelGetCardNum" and args==(0,OUT) else 1
        s.arrivals.movement.update({6:4,7:5,8:6})
        n = len(s.want)
        s.want.extend([["CardMove",1<<24,slot(4),slot(OUT,2),103],
                       ["CardLockon",0,OUT,0,0],["CardMove",0,slot(OUT),26,103]])
        s.arrivals.entered[8] = n+1
        s.arrivals.by_row.update({n+i:(6,0,OUT,103) for i in (1,2)})
        s.asked[0]["end"] = len(s.want)
        self.board["counts"][0][4] = 0
        self.board["counts"][0][OUT] = 2
        self.board["cards"][-1].update(locate=OUT,index=0)
        self.board["cards"].append(dict(player=0,locate=OUT,index=1,face_up=True,card_id=103))
        pkt["facts"]["pile_names"] = [[0,OUT,0,103,107,5],[0,OUT,1,103,107,6]]
        return s,pkt,n

    def test_banished_duplicates_keep_their_stays_after_compaction(self):
        s,pkt,n = self.banished()
        self.assertEqual(pending.equipment_count(s),2)
        for event in (n+1,n+2):
            with patch.dict(s.arrivals.by_row,{event:(7,0,OUT,103)}):
                self.assertIsNone(pending.equipment_count(s))
        for i,j in ((0,3),(0,4),(1,2),(2,2),(2,4)):
            s.want[n+i][j] ^= (64 if j==3 or i==2 and j==2 else 256 if i==1 else 1)
            self.assertIsNone(pending.equipment_count(s),(i,j))
            s.want[n+i][j] ^= (64 if j==3 or i==2 and j==2 else 256 if i==1 else 1)
        pkt["facts"]["pile_names"][0][5] = 4
        self.assertIsNone(pending.equipment_count(s))

    def test_opaque_survivor_never_supplies_a_name(self):
        s,pkt,n = self.banished()
        s.up = lambda p,i:i==0
        original = s.card
        def known(uid):
            self.assertNotEqual(uid,22)
            return original(uid)
        s.card = known
        self.board["cards"][-2].update(face_up=False,card_id=0)
        pkt["facts"]["pile_names"].pop(0)
        self.assertEqual(pending.equipment_count(s),2)
        self.board["cards"][-2]["card_id"] = 103
        self.assertIsNone(pending.equipment_count(s))

    def test_temporary_banishment_returns_only_the_identified_stay(self):
        s,pkt,n = self.banished()
        engine = s.e.side_effect
        s.e.side_effect = lambda op,*a: {"DuelWhichTurnNow":0,"DuelGetCurrentPhase":2}.get(op,engine(op,*a))
        self.board.update(phase=5,turn=1,turn_player=0)
        s.want.extend([["PhaseChange",0,5,0,0],["CardHappen",36,103,0,103],
                       ["CardMove",0,slot(OUT),slot(4),103]])
        s.arrivals.by_row[n+5] = (7,0,OUT,103)
        s.asked[0]["end"] = len(s.want)
        self.board["cards"][-2].update(locate=4,index=0)
        self.board["cards"][-1]["index"] = 0
        self.board["counts"][0][4] = self.board["counts"][0][OUT] = 1
        pkt["facts"]["pile_names"] = [[0,OUT,0,103,107,6]]
        self.assertEqual(pending.equipment_count(s),2)
        for i,j in ((3,1),(3,2),(4,1),(4,2),(4,4),(5,1),(5,2),(5,4)):
            s.want[n+i][j] ^= 1
            self.assertIsNone(pending.equipment_count(s),(i,j))
            s.want[n+i][j] ^= 1
        for change in (dict(turn_player=1),dict(phase=2),dict(turn=2)):
            with patch.dict(self.board,change):
                self.assertIsNone(pending.equipment_count(s))
        s.want.extend([["TurnChange",1,0,0,0],["PhaseChange",1,0,0,0]])
        s.asked[0]["end"] += 2
        self.assertIsNone(pending.equipment_count(s))
        self.board.update(phase=0,turn=2,turn_player=1)
        self.assertEqual(pending.equipment_count(s),2)
        s.want[-2][1] = 0
        self.assertIsNone(pending.equipment_count(s))
        s.want[-2][1] = 1
        s.arrivals.by_row[n+5] = (8,0,OUT,103)
        self.assertIsNone(pending.equipment_count(s))

    def trap(self):
        s = self.prepare()
        payments.PRINTED[200] = (0x20004,)
        s.public.equips = {}
        self.zones[HAND] = [24]
        s.e.side_effect = lambda op,*args:int(op!="DuelGetHandCardOpen")
        s.want = [["CardMove",13<<16,30,slot(9),200],
                  ["CardHappen",slot(9),200,12<<16,200],
                  ["CardMove",266<<16,26,slot(GRAVE),111],
                  ["ChainSet",0,9,1,200],["ChainRun",0,9,1,200],["ChainStep",0,9,0,200],
                  ["CardMove",3<<16,slot(9),slot(4),200],["RunSpSummon",slot(4),0,0,200],
                  ["CutinSuccess",0,0,5,200],["ChainEnd",0,9,1,200]]
        s.cursor = 0
        self.board["counts"][0][4] = 1
        self.board["cards"].append(dict(player=0,locate=4,index=0,face_up=True,card_id=200,overlay=0))
        return s,s.asked[0]["said"][0]

    def test_trap_becomes_a_monster_only_after_its_own_public_chain(self):
        s,pkt = self.trap()
        def valid():
            return payments.trap_move(s,pkt,6,len(s.want))
        self.assertTrue(valid())
        for i,j in ((0,3),(0,4),(1,1),(1,3),(2,2),(2,3),(3,3),(4,4),
                    (5,1),(6,1),(6,2),(6,3),(7,1),(8,3),(9,4)):
            s.want[i][j] ^= 1
            self.assertFalse(valid(),(i,j))
            s.want[i][j] ^= 1
        with patch.dict(self.zones,{9:[31]}):
            self.assertFalse(valid())
        for event in (["CardMove",0,slot(9),slot(GRAVE,1),200],
                      ["CardMove",13<<16,slot(4),slot(9),200]):
            s.want.append(event)
            self.assertFalse(valid())
            s.want.pop()
        for j,bad in ((1,1<<24|3<<16),(2,2<<14|26),(2,3<<14|26)):
            original = s.want[2][j]
            s.want[2][j] = bad
            self.assertFalse(valid())
            s.want[2][j] = original
        self.board["counts"][0][9] = 1
        self.assertFalse(valid())
        self.board["counts"][0][9] = 0
        with patch.dict(payments.PRINTED,{200:(4,)}):
            self.assertFalse(valid())

    def test_trap_returns_to_a_vacant_spell_zone_with_a_new_effect(self):
        s,pkt = self.trap()
        s.want.extend([["CardHappen",slot(4),200,1<<16,200],["ChainSet",0,4,1,200],
                       ["ChainRun",0,4,1,200],["ChainStep",0,4,0,200],
                       ["CardMove",13<<16,slot(4),slot(9),200],["ChainEnd",0,4,1,200]])
        self.board["counts"][0][4],self.board["counts"][0][9] = 0,1
        self.board["cards"][-1].update(locate=9)
        def valid():
            return payments.field_history(s,pkt,0,len(s.want),(0,4,0),None)
        self.assertTrue(valid())
        for i,j in ((0,4),(6,3),(10,1),(11,1),(12,3),(14,1),(15,4)):
            s.want[i][j] ^= 1
            self.assertFalse(valid(),(i,j))
            s.want[i][j] ^= 1
        self.board["cards"][-1]["card_id"] += 1
        self.assertFalse(valid())

    @patch.dict(payments.XYZ_RANKS,{222:4})
    @patch.dict(payments.CARD_TYPES,{200:4})
    def test_a_printed_trap_requires_a_proven_monster_stay_to_become_material(self):
        s,pkt = self.trap()
        s.want.extend([["CardMove",0,slot(4),slot(4,1),200],
                       ["CardMove",3<<16,28,slot(4),222],["RunSpSummon",slot(4),0,0,222],
                       ["CutinSuccess",0,0,0x805,222]])
        self.board["cards"][-1].update(card_id=222,overlay=1)
        self.board["counts"][0][4] = 2
        pkt["facts"]["field"] = [dict(at=[0,4],under=[200])]
        self.assertTrue(payments.xyz_material(s,pkt,10,len(s.want)))
        s.want[8][3] = 4
        self.assertFalse(payments.xyz_material(s,pkt,10,len(s.want)))

    def test_stationary_source_keeps_its_actual_occupancy(self):
        s = self.resolved()
        self.board["cards"][0]["overlay"] = 1
        self.board["counts"][0][3] = 2
        self.assertIsNone(pending.equipment_count(s))

    def test_only_an_extra_summon_can_reuse_the_slot_with_an_extra_success_flag(self):
        s = self.resolved()
        n = len(s.want)
        s.want += [["CardMove",0,slot(4),slot(GRAVE,2),103],
                   ["CardMove",3<<16,28,slot(4),222],["RunSpSummon",slot(4),0,0,222],
                   ["CutinSuccess",0,0,0x805,222]]
        s.arrivals.entered[4] = n+1
        s.asked[0]["end"] = len(s.want)
        self.board["cards"][-1]["card_id"] = 222
        self.board["cards"].append(dict(player=0,locate=GRAVE,index=2,face_up=True,card_id=103))
        self.board["counts"][0][GRAVE] += 1
        with patch.object(payments,"EXTRA_MONSTERS",set()):
            self.assertIsNone(pending.equipment_count(s))
        with patch.object(payments,"EXTRA_MONSTERS",{222}):
            self.assertEqual(pending.equipment_count(s),2)
            self.board["counts"][0][14] = 1
            self.assertIsNone(pending.equipment_count(s))
            self.board["counts"][0][14] = 0
            for flags in (0,4,5,0x800,0x84):
                s.want[-1][3] = flags
                self.assertIsNone(pending.equipment_count(s))
            s.want[-1][3] = 0x805
            s.want[-3][2] = 30
            self.assertIsNone(pending.equipment_count(s))
            s.want[-1][3] = 4
            with patch.dict(payments.PRINTED,{222:(33,1,1,2)}):
                self.assertFalse(payments.field_history(s,s.asked[0]["said"][0],n,len(s.want),(0,4,0),103))
        with patch.object(payments,"EXTRA_MONSTERS",set()),patch.dict(payments.PRINTED,{222:(33,1,1,2)}):
            self.assertTrue(payments.field_history(s,s.asked[0]["said"][0],n,len(s.want),(0,4,0),103))
            s.want[-3][2] |= 1<<6
            self.assertFalse(payments.field_history(s,s.asked[0]["said"][0],n,len(s.want),(0,4,0),103))

    def test_two_identical_grave_copies_have_different_surviving_orders(self):
        s = self.resolved()
        s.seat.stays[18] = (1,0,GRAVE,103)
        s.card = {10:100,12:101,14:102,16:103,18:103}.get
        n = len(s.want)
        s.want += [["CardMove",0,slot(4),slot(GRAVE,2),103],
                   ["CardMove",0,slot(GRAVE,2),26,103]]
        s.arrivals.entered[4] = n+1
        s.asked[0]["end"] = len(s.want)
        self.board["counts"][0][4] = 0
        self.board["cards"].pop()
        first,second = self.board["cards"][1:]
        first["card_id"] = 103
        # Removing the last arrival leaves [103,102]. Promoting the
        # earlier copy to the same final depth leaves [102,103].
        for entry in (4,1):
            s.arrivals.by_row[n+1] = (entry,0,GRAVE,103)
            self.assertEqual(pending.equipment_count(s),2)
            first["index"],second["index"] = second["index"],first["index"]
            self.assertIsNone(pending.equipment_count(s))

    def test_a_later_departure_of_the_source_needs_its_exact_grave_entry(self):
        s = self.resolved()
        s.want.append(["CardMove",0,slot(3),slot(GRAVE,2),100])
        s.asked[0]["end"] = len(s.want)
        self.board["cards"][0].update(locate=GRAVE,index=2)
        counts = self.board["counts"][0]
        counts[3],counts[GRAVE] = 0,3
        self.assertIsNone(pending.equipment_count(s))
        s.arrivals.entered[4] = len(s.want)
        self.assertEqual(pending.equipment_count(s),2)
        self.board["cards"][0]["card_id"] = 103
        self.assertIsNone(pending.equipment_count(s))

    def test_complete_link_is_required_when_the_response_window_was_skipped(self):
        s = self.resolved()
        for i,j in ((1,3),(3,1),(4,2),(5,4),(6,3),(7,1),(8,1),(9,4),(10,1),(11,4),(16,4)):
            s.want[i][j] ^= 1
            self.assertIsNone(pending.equipment_count(s),(i,j))
            s.want[i][j] ^= 1
        with patch.dict(payments.PRINTED,{103:(33,1,1,3)}):
            self.assertIsNone(pending.equipment_count(s))
        s.asked[0]["end"] = 11
        self.assertIsNone(pending.equipment_count(s))

    def test_later_grave_exits_require_the_original_public_arrival(self):
        s = self.resolved()
        for entry in ((3,0,GRAVE,101),(2,1,GRAVE,101),(2,0,GRAVE,102)):
            with patch.dict(s.arrivals.by_row,{16:entry}):
                self.assertIsNone(pending.equipment_count(s))
        s.arrivals.by_row.clear()
        self.assertIsNone(pending.equipment_count(s))
        self.assertEqual(pending.word(s.e.work,pending.COST_MASK),0)

    def test_resolved_count_tracks_the_original_summon(self):
        s = self.resolved()
        for attr in (dict(card_id=104),dict(face_up=False),dict(player=1),dict(index=1)):
            with patch.dict(self.board["cards"][-1],attr):
                self.assertIsNone(pending.equipment_count(s))
        self.board["counts"][0][4] = 0
        self.assertIsNone(pending.equipment_count(s))
        self.board["counts"][0][4] = 1
        for kind in (2,0x4001):
            with patch.dict(payments.PRINTED,{103:(kind,1,1,2)}):
                self.assertIsNone(pending.equipment_count(s))
        with patch.object(payments,"EXTRA_MONSTERS",{103}):
            self.assertIsNone(pending.equipment_count(s))
        for row in (["MonstShuffle",0,1<<4,0,0],["CardFlipTurn",slot(3),0,0,100],
                    ["CardSwap",0,slot(4),slot(1),103]):
            s.want.append(row)
            s.asked[0]["end"] += 1
            self.assertIsNone(pending.equipment_count(s))
            s.want.pop()
            s.asked[0]["end"] -= 1
        s.want += [["CardMove",0,slot(4),26,103],["CardMove",3<<16,26,slot(4),103]]
        s.asked[0]["end"] += 2
        self.assertIsNone(pending.equipment_count(s))

    def test_unchanged_occupancy_does_not_override_receipts(self):
        s = self.resolved()
        for z in (DECK,GRAVE):
            self.board["counts"][0][z] += 1
            self.assertIsNone(pending.equipment_count(s))
            self.board["counts"][0][z] -= 1
        for attr in (dict(card_id=101),dict(index=0),dict(face_up=False)):
            with patch.dict(self.board["cards"][2],attr):
                self.assertIsNone(pending.equipment_count(s))
        s.asked[0]["said"][0]["facts"]["pile_names"] = [[0,GRAVE,1,102,105,4]]
        self.assertIsNone(pending.equipment_count(s))

    def test_only_a_top_reference_promotes_a_surviving_arrival(self):
        s = self.resolved()
        del s.want[16]
        s.asked[0]["end"] -= 1
        s.arrivals.by_row.pop(16)
        self.board["counts"][0][GRAVE] += 1
        promoted = dict(player=0,locate=GRAVE,index=2,face_up=True,card_id=101)
        self.board["cards"].append(promoted)
        self.assertEqual(pending.equipment_count(s),2)
        promoted["index"],self.board["cards"][2]["index"] = 1,2
        self.assertIsNone(pending.equipment_count(s))
        s.want[12][1] = slot(GRAVE,1)
        self.assertEqual(pending.equipment_count(s),2)
        s.want[12] = ["CardLockon",0,GRAVE,0,0]
        self.assertIsNone(pending.equipment_count(s))
        s.want[12][2] += 1<<8
        self.assertEqual(pending.equipment_count(s),2)
        s.want[12][2] += 1<<8
        self.assertIsNone(pending.equipment_count(s))

    def test_inconsistent_nonempty_payment_is_not_a_free_number(self):
        for issue in ("mask","operation","truncated","uid","amount"):
            s = self.prepare()
            s.e.waiting = s.waiting = ("RunDialog",13,330,3<<24|1<<20|1<<16|331,0)
            struct.pack_into("<I",s.e.work,pending.COST_MASK,14)
            if issue=="mask":
                struct.pack_into("<I",s.e.work,pending.COST_MASK,2)
            elif issue=="operation":
                struct.pack_into("<I",s.e.work,pending.STAGE,77)
            elif issue=="truncated":
                s.asked[0]["end"] -= 1
            elif issue=="uid":
                s.uids[0] = 18
            else:
                self.board["counts"][0][DECK] = 2
            original = s.e.work.copy()
            self.assertTrue(pending.equipment_prompt(s))
            self.assertEqual(s.ways(),[])
            with self.assertRaisesRegex(Lost,"unconfirmed equipment"):
                s.run([("DuelDlgSetResult",2)])
            s.e.respond.assert_not_called()
            self.assertEqual(s.e.work,original)
        s.public.activating = None
        self.assertFalse(pending.equipment_prompt(s))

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

    def test_grave_payment_on_a_response_requires_the_same_open_chain(self):
        for depth in (1,2,3):
            s = self.prepare(False)
            q = s.asked[0]
            q["ask"] = ["RunDialog",4,1,3]
            prior = [dict(number=i+1,player=i%2,zone=i,card=110+i,effect=11,state=0)
                     for i in range(depth)]
            s.public.chain = [dict(link,uid=30+i) for i,link in enumerate(prior)]
            self.link["number"] = s.want[-1][3] = depth+1
            facts = q["said"][0]["facts"]
            facts.update(log_at=0,log=[r[:] for r in s.want],ask=q["ask"],chain=prior+[self.link])
            self.assertEqual(pending.observed_count(s),2)
            for field in ("number","player","zone","card","effect","state"):
                prior[0][field] ^= 1
                self.assertFalse(pending.observed_payment(s,[("DuelDlgSetResult",2)]))
                prior[0][field] ^= 1
            facts["log"].pop()
            self.assertIsNone(pending.observed_count(s))
            facts["log"].append(s.want[-1][:])
            facts["log"][-1][3] = s.want[-1][3] = 1
            self.assertIsNone(pending.observed_count(s))
            facts["log"][-1][3] = s.want[-1][3] = depth+1
            self.assertEqual(pending.word(s.e.work,pending.COST_MASK),0)
            self.assertTrue(pending.observed_payment(s,[("DuelDlgSetResult",2)]))
            self.assertEqual(pending.word(s.e.work,pending.COST_MASK),4)

    def grave_selector(self):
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
        return s

    def test_an_empty_grave_selector_requires_the_activation_and_the_same_source(self):
        s = self.grave_selector()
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

    def sparse(self, spec=0x743014b, mask=0x88):
        s = self.grave_selector()
        s.waiting = s.e.waiting = ("RunDialog",13,97,spec,0)
        struct.pack_into("<I",s.e.work,pending.COST_MASK,mask)
        struct.pack_into("<II",s.e.work,pending.OPERATION,0,0)
        before = SimpleNamespace(next=0,cursor=1,waiting=("RunDialog",2,1,14,0),n=1,
                                 ways=[[("DuelDlgSetResult",1)]])
        s.stack = [before,SimpleNamespace(next=0,cursor=1,waiting=s.waiting)]
        return s

    def test_sparse_private_selector_accepts_only_the_receipted_amount(self):
        for spec,mask in ((0x743014b,0x88),(0x723014b,0xa8)):
            s = self.sparse(spec,mask)
            before = s.e.work.copy()
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",2)]])
            self.assertTrue(pending.restore_payment(s,2))
            self.assertEqual(pending.word(s.e.work,pending.COST_MASK),mask | 4)
            self.assertEqual(sum(a != b for a,b in zip(before,s.e.work)),1)
            self.assertFalse(pending.restore_payment(s,2))

    def test_sparse_mask_and_every_source_must_agree(self):
        for bad in ("wrong seat","wrong owner","wrong window","no reply","stale reply"):
            s = self.sparse()
            before = s.e.work.copy()
            prior,current = s.stack
            if bad=="wrong seat":
                prior.waiting = ("RunDialog",2,1,14,1)
            elif bad=="wrong owner":
                prior.waiting = ("RunDialog",2,1,65550,0)
            elif bad=="wrong window":
                prior.next = current.next = 1
            else:
                prior.n = 0 if bad=="no reply" else 2
            self.assertFalse(pending.restore_payment(s,2),bad)
            self.assertEqual(s.e.work,before)
        for spec,mask in ((0x743014b,0x8a),(0x743014b,0xa8),(0x743014b,8),
                          (0x643014b,0x48),(0x743014b,0),(0x743014a,0x88)):
            s = self.sparse(spec,mask)
            before = s.e.work.copy()
            self.assertFalse(pending.restore_payment(s,2))
            self.assertEqual(s.e.work,before)
        for bad in ("origin","arrival","link","owner","dialog","confirmation","cut","step","different"):
            s = self.sparse()
            if bad=="origin":
                s.want[0][2] += 1
            elif bad=="arrival":
                s.arrivals.by_row[1] = s.seat.stays[12]
            elif bad=="link":
                self.link["now"] = [0,OUT,2]
            elif bad=="owner":
                struct.pack_into("<I",s.e.work,pending.DIALOG_PLAYER,1)
            elif bad=="dialog":
                struct.pack_into("<I",s.e.work,pending.DIALOG_KIND,2)
            elif bad=="confirmation":
                s.stack[0].ways = [[("DuelDlgSetResult",0)]]
            elif bad=="cut":
                s.asked[0]["end"] -= 1
            elif bad=="step":
                s.e.waiting = ("RunDialog",13,97,0x723014b,0)
            before = s.e.work.copy()
            self.assertFalse(pending.restore_payment(s,1 if bad=="different" else 2),bad)
            self.assertEqual(s.e.work,before)

    def test_missing_amount_requires_proof_before_engine_response(self):
        for bad in ("other confirmation","mask","receipt","reply","extra bit"):
            s = self.sparse()
            if bad=="other confirmation":
                s.stack[0].ways = [[("DuelDlgSetResult",0)]]
            elif bad=="mask":
                struct.pack_into("<I",s.e.work,pending.COST_MASK,0xa8)
            elif bad=="extra bit":
                struct.pack_into("<I",s.e.work,pending.COST_MASK,0x8c)
            elif bad=="receipt":
                self.link["now"] = [0,OUT,2]
            before = s.e.work.copy()
            with self.assertRaisesRegex(Lost,"unconfirmed sparse payment"):
                s.run([("DuelDlgSetResult",1 if bad=="reply" else 2)])
            s.e.respond.assert_not_called()
            self.assertEqual(s.e.work,before)
        for spec,mask in ((0x642014b,0x44),(0x743014b,0x88)):
            s = self.sparse(spec,mask)
            s.e.respond.side_effect = RuntimeError("received")
            with self.assertRaisesRegex(RuntimeError,"received"):
                s.run([("DuelDlgSetResult",2)])
            s.e.respond.assert_called_once_with(s.waiting,[("DuelDlgSetResult",2)])
            self.assertEqual(pending.word(s.e.work,pending.COST_MASK),mask | 4)
