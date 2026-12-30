"""Public counter deltas, including several counters on the same source."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import eligibility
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
