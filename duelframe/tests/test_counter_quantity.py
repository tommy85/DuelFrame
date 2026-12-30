"""Public counter deltas, including several counters on the same source."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility, payments
from duelframe.shadow.base import DECK, MONSTER
from duelframe.shadow.shadow import Shadow


class CounterQuantity(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.cursor, s.him, s.me, s.next = 1, 1, 0, 0
        s.waiting = ("RunDialog",13,317,0x611013e,1)
        source = dict(player=1,zone=10,card=95,effect=12)
        s.public = SimpleNamespace(chain=[],resolving=None,activating=dict(source,uid=7),shown={DECK:({}, {})})
        self.payer = dict(at=[1,4],current_id=96,counters={"0":3})
        self.link = dict(source, number=1, state=0, now=[1,10,0])
        self.facts = dict(field=[self.payer],chain=[self.link])
        s.want = [["CardHappen",16405,95,12 << 16,95],
                  *[["ManaSet",1025,-1,65536,0] for _ in range(6)],["ChainSet",257,10,1,95]]
        self.counts = [[0]*18 for _ in range(2)]
        self.counts[1][4] = self.counts[1][10] = 1
        self.card = dict(player=1,locate=4,index=0,face_up=True,card_id=96)
        board = dict(my_player=0,cards=[self.card,dict(self.card,locate=10,card_id=95)],counts=self.counts)
        s.asked = [dict(end=8,said=[dict(facts=self.facts,frame=dict(board=board))])]
        s.card = {7:95,9:96,11:MONSTER}.__getitem__
        s.uid = lambda p,z,i:{(1,10,0):7,(1,4,0):9}.get((p,z,i),0)
        s.e = Mock(side_effect=lambda op,*args:9 if op=="DuelGetThisCardCounter" else 1)
        s.e.basic.return_value = [96]
        s.pile = lambda p,z:[11] if z == DECK else []
        s.loose = lambda uid:True
        s.way = lambda uid:0
        s.excluded = {}

    def test_single_amount_known_even_when_local_max_is_too_small(self):
        self.assertEqual(self.s.counter_quantity(),6)
        self.s.waiting = ("RunDialog",13,317,0x411013e,1)
        self.assertIsNone(self.s.counter_quantity())
        self.assertEqual(self.s.counter_quantity(offered=False),6)
        with patch.dict(eligibility.SERIES,{96:{3},97:{3}},clear=True), \
             patch.dict(eligibility.PRINTED,{96:(33,1,2,8),97:(33,4,2,6)}):
            self.assertEqual(eligibility.constraints(self.s),{11:97})
            self.s.public.shown[DECK][1][11] = 0
            self.assertEqual(eligibility.constraints(self.s),{})

    def delayed(self):
        s = self.s
        s.public.locked = []
        s.e.waiting = s.waiting
        s.uids = [7]+[0]*6
        s.want.extend([["ChainRun",257,10,1,95],["ChainStep",257,10,0,95],["ChainEnd",257,10,1,95],
                       ["PhaseChange",1,5,0,0],["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0]])
        ask = ["WaitInput",1,0,-1]
        self.facts.update(log_at=0,log=s.want,chain=[],ask=ask)
        s.asked[0].update(end=len(s.want),ask=ask)
        return s

    def test_separate_removals_use_only_the_next_debit(self):
        s = self.delayed()
        self.assertEqual(payments.active_counters(s),6)
        slot = (1,4,0)
        s.waiting = s.e.waiting = ("WaitInput",9,95,-1,1)
        s.public.said = dict(text=1,mix=[[1,284],[8,6]])
        for i in range(6):
            s.cursor = i+1
            s.e.side_effect = lambda op,*args:9-i if op=="DuelGetThisCardCounter" else 1
            self.assertEqual(payments.active_counters(s,{slot:slot}),slot)
            self.assertIsNone(payments.active_counters(s,{}))
            self.assertIsNone(payments.active_counters(s,{slot:(1,3,0)}))
        s.public.said["mix"][1][1] = 1
        self.assertIsNone(payments.active_counters(s,{slot:slot}))

    def test_numbers_and_repeated_targets_are_final_engine_commands(self):
        s = self.delayed()
        s.say,s.room,s.stats,s.stack = None,True,Counter(),[]
        s.whose = lambda n:0
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",6)]])
        s.waiting = s.e.waiting = ("WaitInput",9,95,-1,1)
        s.public.said = dict(text=1,mix=[[1,284],[8,6]])
        s.e.slots.return_value = [(1,4,0),(1,10,0)]
        s.e.side_effect = lambda op,*args: {"DuelGetThisCardCounter":9,"DuelComGetCommandMask":1<<12}.get(op,1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,4,0,12)]])

    def test_multiple_holders_and_subsequent_additions_or_exits(self):
        s = self.delayed()
        s.want[1][1] = 769
        s.uid = lambda p,z,i:{10:7,4:9,3:13}.get(z)
        s.card = {7:95,9:96,13:100}.get
        s.e.side_effect = lambda op,*args:9 if op=="DuelGetThisCardCounter" and args[1]==4 else 1
        s.want[11:11] = [["ManaSet",1025,2,0,0],["CardMove",0,16391,16417,100]]
        s.asked[0]["end"] = len(s.want)
        self.payer["counters"] = {"0":6}
        self.assertEqual(payments.active_counters(s),6)
        s.want[12][4] = 97
        self.assertIsNone(payments.active_counters(s))
        s.want[12][4] = 100
        s.want[11][2] = 1
        self.assertIsNone(payments.active_counters(s))

    def test_face_up_position_change_keeps_the_counter_holder(self):
        s = self.delayed()
        s.want.insert(11,["CardFlipTurn",49161,0,2,96])
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(payments.active_counters(s),6)
        s.want[11][1] = 32777
        self.assertIsNone(payments.active_counters(s))
        s.want[11][1] = 49161
        s.want[11][4] = 97
        self.assertIsNone(payments.active_counters(s))

    def test_finished_holder_still_needs_an_exact_balance(self):
        s = self.delayed()
        s.cursor = 2
        s.want[1][1] = 2561
        s.waiting = s.e.waiting = ("WaitInput",9,95,-1,1)
        s.public.said = dict(text=1,mix=[[1,284],[8,6]])
        s.e.basic.side_effect = lambda p,z,i:[95 if z==10 else 96]
        s.e.side_effect = lambda op,*args: (4 if args[1]==10 else 8) if op=="DuelGetThisCardCounter" else 1
        old = dict(at=[1,10],current_id=95,counters={"0":4})
        self.facts["field"].append(old)
        slot = (1,4,0)
        self.assertEqual(payments.active_counters(s,{slot:slot}),slot)
        old["counters"]["0"] = 3
        self.assertIsNone(payments.active_counters(s,{slot:slot}))

    def test_inconsistent_source_or_intervening_prompt_is_rejected(self):
        s = self.delayed()
        source = s.asked[0]["said"][0]["frame"]["board"]["cards"][1]
        source["card_id"] = 96
        self.assertIsNone(payments.active_counters(s))
        source["card_id"] = 95
        s.asked.insert(0,dict(end=1))
        s.next = 1
        self.assertIsNone(payments.active_counters(s))

    def test_only_an_actual_field_exit_can_end_the_balance_check(self):
        s = self.delayed()
        s.want.insert(11,["CardMove",1<<16,16393,16393,96])
        s.asked[0]["end"] = len(s.want)
        self.payer["counters"] = {"0":4}
        self.assertIsNone(payments.active_counters(s))
        s.want[11][3] = 16391
        self.assertIsNone(payments.active_counters(s))
        s.want[11][3] = 16417
        self.assertIsNone(payments.active_counters(s))
        self.counts[1][4] = 0
        self.assertIsNone(payments.active_counters(s))
        s.asked[0]["said"][0]["frame"]["board"]["cards"].pop(0)
        self.assertIsNone(payments.active_counters(s))
        self.facts["field"].clear()
        self.assertEqual(payments.active_counters(s),6)
        s.want.insert(12,["CardMove",3<<16,16417,16393,96])
        s.asked[0]["end"] += 1
        self.assertIsNone(payments.active_counters(s))

    def test_delayed_numeric_payment_requires_the_exact_resolution(self):
        s = self.delayed()
        self.facts["resolving"] = None
        for obj,key,value in ((s.want[1],2,1),(s.want[6],3,65538),(s.want[7],3,2),
                              (s.want[8],1,1),(s.want[9],1,1),(self.facts,"resolving",1),
                              (s.want[8],4,99),(s.want[10],3,2),(self.facts,"log_at",1),
                              (s.asked[0],"end",7),(self.facts,"log",s.want[:-1]),(s.uids,0,9),
                              (self.payer,"counters",{"0":4}),(self.payer,"current_id",99),
                              (self.card,"face_up",False),(self.card,"card_id",93)):
            with self.subTest(key=key,value=value):
                old,obj[key] = obj[key],value
                self.assertIsNone(payments.active_counters(s))
                obj[key] = old
        s.waiting = s.e.waiting = ("RunDialog",13,317,0x511013e,1)
        self.assertIsNone(payments.active_counters(s))

    def test_permission_and_level_use_the_printed_class_for_all_artworks(self):
        from duelframe.shadow.base import counter_classes
        cards = SimpleNamespace(md={42:101,43:102,41:201},art={201:101},
                                counter_permits={101:{17},102:{17}})
        allowed, choices = counter_classes(cards,{41:(3,2,4),42:(3,2,4)})
        self.assertEqual(choices,{(17,4):42})
        self.assertEqual(allowed,{41:{17},42:{17},43:{17}})

    def test_multiple_holders_do_not_imply_a_common_race_or_series(self):
        s = self.s
        s.want[1][1] = 2561
        self.facts["field"].append(dict(at=[1,10],current_id=95,counters={}))
        s.e.side_effect = lambda op,p,z,*a: ({4:8,10:1}[z] if op=="DuelGetThisCardCounter" else 1)
        s.e.basic.side_effect = lambda p,z,i:[{4:96,10:95}[z]]
        with patch.dict(eligibility.COUNTER_TYPES,{95:{42},96:{42}},clear=True), \
             patch.dict(eligibility.COUNTER_SAMPLE,{(42,6):193},clear=True):
            self.assertEqual(eligibility.constraints(s),{11:193})
            with patch.dict(eligibility.COUNTER_TYPES,{96:{43}}):
                self.assertEqual(eligibility.constraints(s),{})
            with patch.dict(eligibility.COUNTER_TYPES,{95:{42,43},96:{42,43}}):
                self.assertEqual(eligibility.constraints(s),{})
            self.payer["counters"]["0"] += 1
            self.assertEqual(eligibility.constraints(s),{})
            self.payer["counters"]["0"] -= 1
            s.public.shown[DECK][1][11] = 0
            self.assertEqual(eligibility.constraints(s),{})

    def test_a_single_spell_can_pay_the_whole_amount(self):
        s = self.s
        for event in s.want[1:7]:
            event[1] = 2561
        self.payer.update(at=[1,10],current_id=95)
        s.e.basic.return_value = [95]
        with patch.dict(eligibility.COUNTER_TYPES,{95:{12}},clear=True), \
             patch.dict(eligibility.COUNTER_SAMPLE,{(12,6):171},clear=True):
            self.assertEqual(eligibility.constraints(s),{11:171})
            with patch.dict(eligibility.COUNTER_SAMPLE,{(12,5):171},clear=True):
                self.assertEqual(eligibility.constraints(s),{})

    def test_printed_permissions_ignore_computed_or_conditional_declarations(self):
        from tools.mf_runtime_card_relations import counter_permits
        def read(body):
            return counter_permits("function s.initial_effect(c)\n"+body+"\nend")
        self.assertEqual(read("c:EnableCounterPermit(0x34,LOCATION_PZONE+LOCATION_MZONE)"),[52])
        self.assertEqual(read("c:EnableCounterPermit(52)\nc:EnableCounterPermit(0x35)"),[52,53])
        for body in ("c:EnableCounterPermit(2+1)", "c:EnableCounterPermit(kind)",
                     "c:EnableCounterPermit(0)", "c:EnableCounterPermit(65536)",
                     "--c:EnableCounterPermit(4)", "if b then\n c:EnableCounterPermit(4)\nend",
                     "c = other\nc:EnableCounterPermit(4)", "p,c=other,thing\nc:EnableCounterPermit(4)",
                     "local message=[=[\nc:EnableCounterPermit(4)\n]=]",
                     'local message="c:EnableCounterPermit(4)"'):
            self.assertEqual(read(body),[],body)

    def test_unaffiliated_holder_only_admits_normal_class_of_matching_race(self):
        printing = {96:(33,1,2,4),97:(33,1,2,6),98:(17,1,2,6),99:(17,1,4,6)}
        with patch.dict(eligibility.SERIES,{},clear=True), \
             patch.dict(eligibility.PRINTED,printing,clear=True):
            self.assertEqual(eligibility.constraints(self.s),{11:98})
            self.s.public.shown[DECK][1][11] = 0
            self.assertEqual(eligibility.constraints(self.s),{})
            self.s.public.shown[DECK][1].clear()
            del eligibility.PRINTED[98]
            self.assertEqual(eligibility.constraints(self.s),{})

    def test_require_matching_link_slot_and_every_observed_debit(self):
        s = self.s
        for obj,key,bad in ((s.want[2],2,1),(s.want[1],3,0),(s.want[2],3,65537),
                            (s.want[0],2,91),(s.want[-1],4,91),(s.public.activating,"uid",11),
                            (self.link,"effect",11),(self.link,"state",1),(self.link,"now",None),
                            (self.payer,"counters",{"0":4}),(self.payer,"current_id",97),
                            (s.asked[0],"end",7),(self.payer,"at",[0,4]),(self.facts,"field",None),
                            (self.payer,"counters",None),(self.counts[1],4,0),
                            (self.card,"card_id",19),(self.card,"face_up",False)):
            with self.subTest(key=key,value=bad):
                old,obj[key] = obj[key],bad
                self.assertIsNone(s.counter_quantity())
                obj[key] = old
        self.facts["field"].append(self.payer.copy())
        self.assertIsNone(s.counter_quantity())

    def test_absent_source_and_conflicting_prefix_are_rejected(self):
        s = self.s
        board = s.asked[0]["said"][0]["frame"]["board"]
        source = board["cards"].pop()
        self.assertIsNone(s.counter_quantity())
        board["cards"].append(source)
        self.counts[1][10] = 0
        self.assertIsNone(s.counter_quantity())
        self.counts[1][10] = 1
        previous = dict(self.link, card=10, zone=3, player=0)
        s.public.chain = [previous]
        self.link["number"] = 2
        s.want[-1][3] = 2
        self.facts["chain"] = [self.link, self.link]
        self.assertIsNone(s.counter_quantity())
        self.facts["chain"][0] = previous.copy()
        self.assertEqual(s.counter_quantity(),6)

    def test_number_requires_the_same_instruction_seat_and_range(self):
        for instruction,spec,player in ((97,0x611013e,1),(317,0x611013f,1),(317,0x611013e,0),
                                        (317,0x621013e,1),(317,0x717013e,1)):
            self.s.waiting = ("RunDialog",13,instruction,spec,player)
            self.assertIsNone(self.s.counter_quantity())
        self.s.waiting = ("RunDialog",13,317,0x611013e,1)
        self.payer["current_id"] = 0
        for row in ([0], [], None):
            self.s.e.basic.return_value = row
            self.assertIsNone(self.s.counter_quantity())
