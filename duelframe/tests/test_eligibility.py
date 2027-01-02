"""Public costs can establish eligibility without identifying a hidden card."""
import ctypes as C
from collections import Counter
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.cards import Cards
from duelframe.shadow import eligibility as checks
from duelframe.shadow.base import (
    DECK, DISTINCT_MONSTER, EXTRA, FUSION_LEVELS, GRAVE, HAND, IDS, LARGE, LOW, MONSTER, OUT, SLOTS, TRAP,
)
from duelframe.shadow.shadow import Shadow


def slot(player, zone, index=0, face=False):
    return player | zone << 1 | index << 6 | int(face) << 14


class Conditions(unittest.TestCase):
    def setUp(self):
        self.s = s = Shadow.__new__(Shadow)
        s.me, s.him, s.next, s.cursor = 0, 1, 0, 0
        s.public = SimpleNamespace(shown={DECK: [{}, {}], EXTRA: [{}, {}]}, resolving=None, chain=[], activating=None)
        s.e = Mock(return_value=0)
        s.e.basic.return_value = [0] * 9 + [1]
        s.excluded = {}
        s.loose = lambda uid: uid in (5, 7, 11)
        s.way = lambda u: 0
        s.book = SimpleNamespace(must=lambda way: None)
        s.pile = lambda p, z: {(1, DECK): [3, 5, 7], (1, EXTRA): [9, 11]}[p, z]
        s.uid = lambda p, z, i: {(1, 9, 0): 17, (1, 1, 0): 15, (1, HAND, 0): 17,
                                 (1, HAND, 1): 19}.get((p, z, i), 0)
        s.card = {3: MONSTER, 5: MONSTER, 7: MONSTER, 9: LARGE, 11: LARGE, 15: 450, 17: 451, 19: 333}.get
        self.effect = ["CardHappen", slot(1, 9, face=True), 451, 11 << 16, 451]
        self.discard = ["CardMove", (1 << 24) | (10 << 16), slot(1, HAND, 1), slot(1, GRAVE), 333]
        self.tribute = ["CardMove", (1 << 24) | (8 << 16), slot(1, 1, face=True), slot(1, GRAVE), 450]
        self.link = ["ChainSet", 257, 9, 1, 451]
        self.trace(self.effect, self.discard, self.link)

    def trace(self, *rows):
        self.s.want = list(rows)
        self.s.asked = [dict(end=len(rows))]

    def exclusions(self, count):
        s = self.s
        s.public.resolving = 1
        s.public.chain = [dict(number=1,state=1,player=0,zone=9,card=450)]
        s.public.shown[DECK][1][7] = 0
        self.trace(["ChainRun",0,9,1,450],["ChainStep",0,9,0,450],
                   ["CardMove",0,slot(0,DECK),slot(0,OUT),333],
                   *[["CardMove",0,slot(1,DECK),slot(1,OUT,i),0] for i in range(count)],
                   ["DeckShuffle",0,0,0,0])
        if count:
            s.want.append(["DeckShuffle",1,0,0,0])
        s.cursor = 3+count
        counts = [[0]*18 for _ in (0,1)]
        counts[0][OUT] = 1
        counts[1][DECK],counts[1][OUT] = 3,count
        cards = [dict(player=0,locate=OUT,index=0,card_id=333,face_up=False)]
        cards.extend(dict(player=1,locate=OUT,index=i,card_id=0,face_up=False) for i in range(count))
        s.told = set()
        s.seat = SimpleNamespace(met=set(),visible={},stays={})
        board = dict(my_player=0,counts=counts,cards=cards)
        facts = dict(log_at=0,log=list(s.want))
        s.asked[0].update(end=len(s.want),said=[dict(frame=dict(board=board),facts=facts)])
        s.e.side_effect = lambda fn,p,z: counts[p][z]
        return s

    def test_private_exclusion_probe_checks_source_instance_and_restores_state(self):
        from duelframe.shadow import pending
        for change in ("valid","other deck","known","visible","event","empty"):
            e = SimpleNamespace(work=C.create_string_buffer(LOW),waiting=None,events=[],busy={})
            def step():
                e.busy["active"] = True
                e.events.append((checks.d.VIEWS.index("CardMove" if change=="event" else "CardUpdate"),))
                command = 0x400f0032 if change=="other deck" else 0x400f8032
                data = (7 if change=="known" else 5)<<16 | (0 if change=="visible" else 128)
                struct.pack_into("<II",e.work,pending.QUEUE,command,data)
                struct.pack_into("<I",e.work,pending.LENGTH,int(change!="empty"))
                return 0
            e.step = step
            self.assertEqual(checks.excess_exclusion(e,1,{5:TRAP}),change=="valid")
            self.assertEqual((e.work.raw,e.events,e.busy),(bytes(LOW),[],{}))

    @patch.object(checks,"excess_exclusion",return_value=True)
    def test_filter_ends_at_the_confirmed_departure_count(self,excess):
        for n in (0,1,4):
            s = self.exclusions(n)
            # Only the unrestricted placeholder may change during this evaluation.
            self.assertEqual(checks.completed_exclusions(s,s.cursor,len(s.want)),{5:TRAP})
            if n:
                self.assertEqual(checks.completed_exclusions(s,s.cursor-1,len(s.want)),{})

            for protected in (s.told,s.seat.met):
                protected.add(5)
                self.assertEqual(checks.completed_exclusions(s,s.cursor,len(s.want)),{})
                protected.clear()

    @patch.object(checks,"excess_exclusion",return_value=True)
    def test_only_our_cards_left_the_deck(self,excess):
        for issue in ("slot","name","link","extra","count","unrelated"):
            s = self.exclusions(0)
            board = s.asked[0]["said"][0]["frame"]["board"]
            if issue=="slot": s.want[2][3] += 64
            if issue=="name": s.want[2][4] += 1
            if issue=="link": s.want[0][3] += 1
            if issue=="extra":
                s.want.append(s.want[-1])
                s.asked[0]["said"][0]["facts"]["log"] = s.want[:]
            if issue=="count": board["counts"][0][OUT] = 0
            if issue=="unrelated": excess.return_value = False
            self.assertEqual(checks.completed_exclusions(s,s.cursor,len(s.want)),{},issue)

    @patch.object(checks,"excess_exclusion",return_value=True)
    def test_filter_requires_the_whole_public_group(self,excess):
        for issue in ("source","visible","slot","missing shuffle","snapshot","stale"):
            s = self.exclusions(2)
            said = s.asked[0]["said"][0]
            if issue=="source": s.want[1][4] += 1
            if issue=="visible": s.want[3][4] = 333
            if issue=="slot": s.want[4][3] += 64
            if issue=="missing shuffle": s.want[-1][1] = 0
            if issue=="snapshot": said["frame"]["board"]["counts"][1][OUT] += 1
            if issue=="stale": said["facts"]["log_at"] = 1
            self.assertEqual(checks.completed_exclusions(s,s.cursor,len(s.want)),{},issue)

    def hand_replacement(self,lethal):
        s = self.s
        result = ["DuelEnd",1,1,0,0] if lethal else ["CardMove",0,slot(1,HAND,1,True),slot(1,17,0,True),91]
        self.trace(["CardHappen",slot(1,HAND,1),91,0,91],["BattleRun",0,500,1024,0],
                   ["LifeDamage",1,-500,257,0],["LifeDamage",1,-500,256,0],result)
        ask = result[:4] if lethal else ["RunDialog",4,1,3]
        facts = dict(ask=ask,log_at=0,log=[x[:] for x in s.want])
        counts = [[0]*18,[0]*18]
        counts[1][HAND],counts[1][17] = (2,0) if lethal else (1,1)
        cells = [] if lethal else [dict(player=1,locate=17,index=0,face_up=True,card_id=91)]
        board = dict(my_player=0,phase=3,turn=2,turn_player=0,lp=[8000,0 if lethal else 100],counts=counts,cards=cells)
        s.asked[0].update(ask=ask,said=[dict(frame=dict(board=board),facts=facts)])
        s.battle_steps = {0:(3,3)}
        s.waiting = s.e.waiting = ("RunDialog",3,1,7,1)
        s.e.dialog.return_value = dict(mix=[[1,226],[5,91]])
        s.announced_option = lambda:0
        s.stats = Counter()
        s.whose = lambda n:7
        s.card = lambda u:91
        s.real = lambda u:91 if u==7 else 0
        s.pile = lambda p,z:[5,7] if (p,z)==(1,HAND) else []
        s.uid = lambda p,z,i:s.pile(p,z)[i]
        values = {("DuelGetCurrentPhase",):3,("DuelGetCurrentStep",):3,("DuelGetCurrentDmgStep",):3,
                  ("DuelGetLP",1):300 if lethal else 600,("DuelGetCardNum",1,HAND):2,
                  ("DuelGetLP",0):8000,("DuelGetTurnNum",):2}
        s.e.side_effect = lambda *args:values.get(args,0)
        return s

    def test_public_replacement_selects_the_observed_slot_even_on_lethal_damage(self):
        for lethal in (False,True):
            s = self.hand_replacement(lethal)
            self.assertEqual(checks.constraints(s),{5:MONSTER})
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            s.real = lambda u:91
            self.assertEqual(checks.other_hand_roles(s,0,5),{})
            s.waiting = s.e.waiting = ("RunDialog",3,1,5,1)
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",0)]])
            self.assertEqual(s.card(5),91)

    def test_incomplete_or_contradictory_hand_replacement_is_rejected(self):
        for lethal in (True,False):
            s = self.hand_replacement(lethal)
            facts = s.asked[0]["said"][0]["facts"]
            for n,k in ((0,1),(0,4),(1,2),(2,2),(3,3),(4,3)):
                s.want[n][k] ^= 1
                facts["log"][n][k] ^= 1
                self.assertIsNone(checks.hand_replacement(s,0,5))
                s.want[n][k] ^= 1
                facts["log"][n][k] ^= 1
            with patch.dict(facts,log_at=1):
                self.assertIsNone(checks.hand_replacement(s,0,5))
            with patch.dict(s.battle_steps,{0:(3,2)}):
                self.assertIsNone(checks.hand_replacement(s,0,5))
            s.real = lambda u:0
            self.assertIsNone(checks.hand_replacement(s,0,5))

    def test_replacement_requires_the_same_turn_damage_and_banished_stay(self):
        for lethal in (False,True):
            s = self.hand_replacement(lethal)
            board = s.asked[0]["said"][0]["frame"]["board"]
            for k,v in (("phase",4),("turn",3),("turn_player",1),("lp",[7000,0]),("lp",[8000,600])):
                with patch.dict(board,{k:v}):
                    self.assertIsNone(checks.hand_replacement(s,0,5))
            for z in (HAND,17):
                board["counts"][1][z] += 1
                self.assertIsNone(checks.hand_replacement(s,0,5))
                board["counts"][1][z] -= 1
            if not lethal:
                with patch.dict(board,lp=[8000,0]):
                    self.assertIsNone(checks.hand_replacement(s,0,5))
                for k,v in (("card_id",92),("face_up",False),("index",1)):
                    with patch.dict(board["cards"][0],{k:v}):
                        self.assertIsNone(checks.hand_replacement(s,0,5))
                board["cards"].clear()
                self.assertIsNone(checks.hand_replacement(s,0,5))

    def test_replacement_then_trigger_keeps_the_arrival_separate(self):
        s = self.hand_replacement(False)
        q = s.asked[0]
        s.want += [["CardHappen",slot(1,17,0,True),91,12<<16,91],["ChainSet",257,17,1,91]]
        q["end"] = len(s.want)
        link = dict(player=1,zone=17,number=1,card=91,effect=12,state=0,now=[1,17,0],targets=[])
        q["said"][0]["facts"].update(chain=[link],log=s.want)
        s.seat = SimpleNamespace(stay_count=2)
        s.arrivals = SimpleNamespace(by_row={5:(3,1,17,91)})
        self.assertEqual(checks.hand_replacement(s,0,7),(7,91))
        with patch.dict(link,effect=11):
            self.assertIsNone(checks.hand_replacement(s,0,7))
        s.arrivals.by_row[5] = (1,1,17,91)
        self.assertIsNone(checks.hand_replacement(s,0,7))

    def test_replacement_discard_keeps_the_grave_instance_across_a_new_chain(self):
        s = self.hand_replacement(False)
        old,dst = slot(1,HAND,1,True),slot(1,GRAVE,0,True)
        s.want[4:] = [["CardMove",10<<16,old,dst,91],
                      ["CardHappen",dst,91,13<<16,91],["ChainSet",257,GRAVE,1,91],
                      ["ChainRun",257,GRAVE,1,91],["ChainStep",257,GRAVE,0,91],
                      ["CardMove",11<<16,31,slot(1,HAND,1),0],
                      ["CardLockon",1,HAND|1<<8,2,92],["DeckShuffle",1,0,0,0],
                      ["ChainEnd",257,GRAVE,1,91],["HandShuffle",1,0,0,0]]
        q = s.asked[0]
        q["end"] = len(s.want)
        f = q["said"][0]["facts"]
        f.update(log=s.want,pile_refs=[[5,11]],chain=[],locked=[])
        s.pile = lambda p,z:{DECK:[9],GRAVE:[],HAND:[5,7]}[z]
        s.seat = SimpleNamespace(stay_count=10,pile_serial=9,stays={})
        s.arrivals = SimpleNamespace(entered={11:5},movement={11:10},
                                     by_row={5:(11,1,GRAVE,91)},raised={})
        b = q["said"][0]["frame"]["board"]
        b["counts"][1][17] = 0
        b["counts"][1][GRAVE] = 1
        b["counts"][1][HAND] = 2
        b["cards"][0]["locate"] = GRAVE
        self.assertEqual(checks.hand_replacement(s,0,q["end"]),(7,91))
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        entire = s.want
        link = dict(player=1,zone=GRAVE,number=1,card=91,effect=13,now=[1,GRAVE,0],state=0,targets=[])
        for length in (5,7):
            s.want = entire[:length]
            b["counts"][1][HAND] = b["counts"][1][DECK] = 1
            with patch.dict(q,end=length),patch.dict(f,log=s.want,chain=[link] if length==7 else [],
                                                        pile_refs=[[5,11]] if length==7 else []):
                self.assertEqual(checks.hand_replacement(s,0,length),(7,91))
        s.want = entire
        b["counts"][1][HAND],b["counts"][1][DECK] = 2,0
        for n,k in ((4,1),(4,3),(5,4),(6,3),(7,2),(8,2),(9,3),(10,2),(12,4)):
            s.want[n][k] ^= 1
            self.assertIsNone(checks.hand_replacement(s,0,q["end"]))
            s.want[n][k] ^= 1
        for i,k,value in ((7,1,1),(9,3,slot(1,HAND,7)),(11,0,"BattleRun"),(11,0,"DuelEnd")):
            old,s.want[i][k] = s.want[i][k],value
            self.assertIsNone(checks.hand_replacement(s,0,q["end"]))
            s.want[i][k] = old
        recovery = s.want[5:12]+[["CardMove",10<<16,slot(1,HAND,1,True),slot(1,GRAVE,1,True),92]]+s.want[12:]
        self.assertTrue(checks.replacement_recovery(recovery,1,91,1))
        recovery[7][2] = slot(1,HAND,1)
        self.assertTrue(checks.replacement_recovery(recovery,1,91,1))
        recovery[7][2] = slot(1,HAND,0)
        self.assertFalse(checks.replacement_recovery(recovery,1,91,1))
        recovery[7][2] = slot(1,HAND,1)
        recovery[7][4] = 96
        self.assertFalse(checks.replacement_recovery(recovery,1,91,1))
        for table,changes in ((s.arrivals.movement,{11:9}),(s.arrivals.by_row,{5:(12,1,GRAVE,91)}),
                               (b["cards"][0],dict(card_id=92)),(s.battle_steps,{5:(2,0)})):
            with patch.dict(table,changes):
                self.assertIsNone(checks.hand_replacement(s,0,q["end"]))
        b["counts"][1][HAND] = 1
        self.assertIsNone(checks.hand_replacement(s,0,q["end"]))

    def test_only_a_unique_material_reference_gives_a_fusion_class(self):
        from duelframe.shadow.base import referenced_fusions
        data = SimpleNamespace(md={2:10,3:20,4:30,5:40}, art={40:10},
                               references={10:{27},20:{27,28},30:{33}})
        self.assertEqual(referenced_fusions(data,{27:{14,12},28:{16}}),{2:(12,14),5:(12,14)})

    def test_battle_replacement_when_damage_ends_the_duel_before_a_payment(self):
        s = self.s
        self.trace(["CardHappen",slot(1,9),451,0,451], ["BattleRun",0,1200,2,0],
                   ["LifeDamage",1,-1200,257,0], ["LifeDamage",1,-1200,256,0], ["DuelEnd",1,1,0,0])
        source = dict(player=1,locate=9,index=0,card_id=451,face_up=True)
        sizes = [[0]*18 for _ in (0,1)]
        sizes[1][EXTRA], sizes[1][9] = 2,1
        board = dict(turn=3,turn_player=0,phase=3,my_player=0,lp=[7100,0],cards=[dict(source)],counts=sizes)
        s.asked[0].update(ask=["DuelEnd",1,1,0],said=[dict(frame=dict(board=board))])
        s.seat = SimpleNamespace(visible={17:source},stays={})
        s.battle_steps = {0:(3,3)}
        s.first = lambda name:name
        values = {("DuelGetCurrentPhase",):3,("DuelGetCurrentStep",):3,("DuelGetCurrentDmgStep",):3,
                  ("DuelGetTurnNum",):3,("DuelGetLP",0):7100,("DuelGetLP",1):300,
                  ("DuelGetCardNum",1,9):1,("DuelGetCardNum",1,EXTRA):2,("DuelGetCardFace",1,9,0):1}
        s.e.side_effect = lambda *args:values.get(args,0)
        with patch.object(checks,"REFERENCED_FUSIONS",{451:(41,43)}):
            self.assertEqual(checks.constraints(s),{11:41})
            for index in (0,1,2,3,4):
                s.want[index][2] += 1
                self.assertFalse(checks.final_replacement(s,0,5))
                s.want[index][2] -= 1
            for obj,changed in ((source,dict(face_up=False)),(source,dict(locate=8)),(board,dict(turn=2)),
                                (board,dict(phase=4)),(board,dict(turn_player=1)),(board,dict(cards=[])),
                                (board,dict(counts=[[0]*18 for _ in (0,1)])),
                                (board["cards"][0],dict(card_id=452)),(board["cards"][0],dict(face_up=False)),
                                (s.battle_steps,{0:(3,1)}),(values,{("DuelGetCardNum",1,EXTRA):1}),
                                (board,dict(lp=[7100,300])),(values,{("DuelGetLP",1):1500}),
                                (values,{("DuelGetCardFace",1,EXTRA,1):1}),
                                (values,{("DuelGetCurrentStep",):2}),
                                (s.seat.stays,{11:(3,1,EXTRA,1)}),(s.excluded,{(0,11):True}),
                                (s.seat.visible,{11:dict(source,locate=EXTRA)})):
                with patch.dict(obj,changed):
                    self.assertFalse(checks.final_replacement(s,0,5))
            with patch.object(s, "pile", return_value=[17,11]):
                self.assertFalse(checks.final_replacement(s,0,5))
            self.assertFalse(checks.final_replacement(s,0,4))
            s.public.chain.append(dict(number=1))
            self.assertFalse(checks.final_replacement(s,0,5))
            s.public.chain.clear()
            s.loose = lambda uid:False
            self.assertFalse(checks.final_replacement(s,0,5))

    def test_paid_activation_requires_the_same_flipped_card_and_both_debits(self):
        s = self.s
        spot = slot(1, 9, face=True)
        self.trace(["CardFlipTurn", spot, 1, 0, 451], ["CardHappen", spot, 451, 0, 451],
                   ["LifeDamage", 1, -800, 513, 0], ["LifeDamage", 1, -800, 512, 0], self.link)
        self.assertTrue(checks.paid_flip(s, 0, 5))
        self.assertTrue(checks.paid_flip(s, 2, 5))
        self.assertFalse(checks.paid_flip(s, 3, 5))
        self.assertFalse(checks.paid_flip(s, 0, 4))
        s.public.chain = [dict(number=1)]
        self.assertFalse(checks.paid_flip(s, 0, 5))
        s.public.chain.clear()
        s.public.activating = dict(uid=19)
        self.assertFalse(checks.paid_flip(s, 2, 5))
        s.public.activating = dict(uid=17)
        self.assertTrue(checks.paid_flip(s, 2, 5))
        for i, k in ((0, 1), (1, 4), (2, 2), (3, 3), (4, 2), (4, 3)):
            with self.subTest(row=i, field=k):
                s.want[i][k] ^= 1
                self.assertFalse(checks.paid_flip(s, 1, 5))
                s.want[i][k] ^= 1

    def test_a_previous_public_fusion_can_establish_a_confirmed_grave_targets_eligibility(self):
        s = self.s
        printed = patch.dict(checks.PRINTED,{811:(0x61,1,1,6)})
        printed.start()
        self.addCleanup(printed.stop)
        face = slot(1, 1, face=True)
        self.trace(["ChainStep", 257, 9, 0, 333],
                   ["CardMove", 0, slot(1, HAND), slot(1, 17), 98],
                   ["CardMove", 3 << 16, slot(1, EXTRA), face, 811],
                   ["RunSpSummon", face, 0, 0, 811], ["CutinSuccess", 1, 0, 2053, 811],
                   ["ChainEnd", 257, 9, 1, 333], ["CardHappen", face, 450, 11 << 16, 450],
                   ["LifeDamage", 1, -800, 513, 0], ["LifeDamage", 1, -800, 512, 0],
                   ["CardLockon", 1, GRAVE, 0, 0], ["ChainSet", 257, 1, 1, 450])
        active = dict(number=1, state=0, card=450, zone=1, player=1, effect=11, targets=[[1, GRAVE, 0]])
        card = dict(player=1, locate=GRAVE, index=0, face_up=True, card_id=333)
        counts = [[0]*18 for _ in range(2)]
        counts[1][GRAVE],counts[1][EXTRA] = 1,2
        s.e.side_effect = lambda fn,*args: 2 if fn == "DuelGetCardNum" and args == (1,EXTRA) else 0
        s.asked[0]["said"] = [dict(facts=dict(chain=[active],extra=[]), frame=dict(board=dict(cards=[card],counts=counts)))]
        s.cursor = 8
        s.pile = lambda p, z: {GRAVE: [19], EXTRA: [9, 11]}[z]
        self.assertEqual(checks.constraints(s), {11: 811})
        s.public.activating = dict(uid=17)
        self.assertFalse(checks.constraints(s))
        s.public.activating = dict(uid=15)
        s.public.activating["effect"] = 99
        self.assertFalse(checks.constraints(s))
        s.public.activating.pop("effect")
        s.next = 1
        s.asked.insert(0,dict(end=8))
        self.assertFalse(checks.constraints(s))
        s.next = 0
        s.asked.pop(0)
        s.public.chain.append(dict(number=1))
        self.assertFalse(checks.constraints(s))
        s.public.chain.clear()
        self.assertEqual(checks.constraints(s), {11: 811})
        for i, k in ((0, 4), (2, 2), (4, 4), (5, 4), (6, 2), (8, 2), (9, 2), (10, 2)):
            with self.subTest(row=i, field=k):
                s.want[i][k] ^= 1
                self.assertFalse(checks.constraints(s))
                s.want[i][k] ^= 1
        s.public.shown[EXTRA][1][11] = 0
        self.assertFalse(checks.constraints(s))
        s.public.shown[EXTRA][1].clear()
        active["targets"] = []
        self.assertFalse(checks.constraints(s))

    def test_a_second_anonymous_slot_can_have_a_distinct_level_and_name(self):
        catalog = Cards.load()
        level = lambda mid: catalog.stats[catalog.md[mid]][3]
        self.assertNotEqual(level(DISTINCT_MONSTER), level(MONSTER))
        self.assertEqual(checks.constraints(self.s), {7: DISTINCT_MONSTER})
        self.s.cursor = 1
        self.assertFalse(checks.constraints(self.s))
        self.s.public.activating = dict(uid=17)
        self.assertEqual(checks.constraints(self.s), {7: DISTINCT_MONSTER})
        self.s.excluded[1, 7] = {MONSTER}
        self.assertFalse(checks.constraints(self.s))
        self.s.excluded.clear()
        self.s.public.shown[DECK][1][5] = 0
        self.assertFalse(checks.constraints(self.s))

    def test_paid_target_is_proved_by_its_own_promotion_and_both_lp_rows(self):
        s = self.s
        self.trace(["CardHappen",slot(1,1,face=True),450,11 << 16,450],
                   ["LifeDamage",1,-700,513,0],["LifeDamage",1,-700,512,0],
                   ["CardLockon",1,GRAVE | 1 << 8,0,0],["ChainSet",257,1,1,450])
        origin = dict(card=450,effect=11,player=1,zone=1)
        s.public.activating = dict(origin,uid=15)
        s.e.side_effect = lambda op,p,z,*args:int(z < HAND)
        s.seat = SimpleNamespace(stays={19:(2,1,GRAVE,333),17:(3,1,GRAVE,451)})
        s.arrivals = SimpleNamespace(by_row={3:s.seat.stays[19]})
        s.pile = lambda p,z:{GRAVE:[19,17],DECK:[5,7]}[z]
        link = dict(origin,number=1,state=0,now=[1,1,0],targets=[[1,GRAVE,1]])
        cards = [dict(player=1,locate=z,index=i,card_id=mid,face_up=True)
                 for z,i,mid in [(1,0,450),(GRAVE,0,451),(GRAVE,1,333)]]
        packet = dict(facts=dict(chain=[link]),frame=dict(board=dict(my_player=0,cards=cards)))
        s.asked[0]["said"] = [packet]
        with patch.dict(checks.CARD_TYPES,{333:2}):
            for s.cursor in range(1,4):
                self.assertTrue(checks.paid_grave(s,s.cursor,5))
            s.force = SimpleNamespace(wild=SimpleNamespace(value=1),unknown=frozenset({99}))
            s.public.shown[DECK][1][5] = 0
            s.eligibility_at(3,near=True)
            self.assertEqual(s.force.unknown,frozenset({7}))
            self.assertTrue(s.force.wild.value)
            s.excluded[3,7] = {MONSTER}
            s.eligibility_at(3,near=True)
            self.assertEqual(s.force.unknown,frozenset())
            self.assertFalse(s.force.wild.value)
            for obj,k in ((s.want[1],2),(s.want[2],3),(s.want[-1],3),(s.public.activating,"uid"),
                          (s.public.activating,"effect"),(link,"number"),(cards[2],"card_id")):
                obj[k] ^= 1
                self.assertFalse(checks.paid_grave(s,3,5))
                obj[k] ^= 1
            self.assertFalse(checks.paid_grave(s,3,4))
            s.want.extend([["ChainRun",257,1,1,450],["CardDisable",0,0,1,450],["ChainEnd",257,1,1,450]])
            s.asked[0]["end"] = 8
            packet["facts"]["chain"] = []
            self.assertTrue(checks.paid_grave(s,3,8))
            s.arrivals.by_row[3] = s.seat.stays[17]
            self.assertFalse(checks.paid_grave(s,3,8))

    def test_a_face_up_tribute_can_be_checked_without_placing_a_real_extra_deck_card(self):
        self.trace(["CardMove", 4 << 16, slot(1, HAND), self.effect[1], 451],
                   self.effect, self.tribute, self.link)
        self.assertFalse(checks.constraints(self.s))
        self.s.e.side_effect = lambda op, p, zone, *args: int(op == "DuelGetCardFace" and zone < HAND)
        self.assertEqual(checks.constraints(self.s), {11: FUSION_LEVELS[1]})
        self.s.e.side_effect = lambda op, *args: int(op == "DuelGetCardFace")
        self.assertFalse(checks.constraints(self.s))
        self.s.e.side_effect = lambda op, p, zone, *args: int(op == "DuelGetCardFace" and zone < HAND)
        self.tribute[4] += 1
        self.assertFalse(checks.constraints(self.s))
        self.tribute[4] -= 1
        self.s.public.shown[EXTRA][1][11] = 0
        self.assertFalse(checks.constraints(self.s))

    def test_equip_destruction_follows_its_own_host_and_graveyard(self):
        s = self.s
        self.tribute[3] = slot(1,GRAVE,face=True)
        equip = ["CardMove",6<<16,slot(0,10,face=True),slot(0,GRAVE,face=True),454]
        self.trace(self.effect,self.tribute,equip,self.link)
        s.public.equips = {22:15}
        uid,card = s.uid,s.card
        s.uid = lambda p,z,i:22 if (p,z,i)==(0,10,0) else uid(p,z,i)
        s.card = lambda u:454 if u==22 else card(u)
        s.e.side_effect = lambda op,p,z,*args:int(op=="DuelGetCardFace" and z<HAND)
        self.assertEqual(checks.constraints(s),{11:FUSION_LEVELS[1]})
        for i,j in ((2,1),(2,2),(2,3),(2,4),(1,3),(3,3)):
            s.want[i][j] ^= 1
            self.assertFalse(checks.constraints(s))
            s.want[i][j] ^= 1
        s.public.equips = {22:17}
        self.assertFalse(checks.constraints(s))
        s.public.equips = {22:15,24:15}
        self.assertFalse(checks.constraints(s))
        s.public.equips = {22:15}
        s.asked[0]["end"] -= 1
        self.assertFalse(checks.constraints(s))
        s.next,s.cursor = 1,1
        s.asked = [dict(end=1),dict(end=4)]
        s.public.activating = dict(player=1,zone=9,uid=17,card=451,effect=11)
        self.assertFalse(checks.constraints(s))
        s.asked[0]["end"] = 0
        self.assertEqual(checks.constraints(s),{11:FUSION_LEVELS[1]})
        for field in ("player","zone","uid","card","effect"):
            s.public.activating[field] ^= 1
            self.assertFalse(checks.constraints(s))
            s.public.activating[field] ^= 1
        del s.want[2]
        s.asked[1]["end"] = 3
        self.assertFalse(checks.constraints(s))

    def test_end_phase_without_a_transfer_does_not_create_a_search(self):
        s = self.s
        s.public.locked = []
        s.cursor,s.uids = 2,[0,17]
        self.trace(["PhaseChange",1,5,0,0],["CardHappen",37,451,0,451])
        counts = [[0]*18 for _ in range(2)]
        counts[1][DECK] = 3
        board = dict(my_player=0,turn_player=1,phase=5,turn=7,counts=counts)
        facts = dict(chain=[],ask=["RunDialog",4,1,1],locked=[],activating=None,resolving=None,
                     happened=[dict(turn=7,player=1,zone=18,card=451,effect=0)])
        packet = dict(frame=dict(board=board,window="RunDialog",subtype=4),facts=facts)
        s.asked[0].update(ask=["RunDialog",4,1,1],said=[packet])
        ack = SimpleNamespace(waiting=("RunDialog",2,1,65553,0),n=1,cursor=2,next=0,
                              ways=[[("DuelDlgSetResult",1)]])
        s.stack = [ack]
        def scalar(op,*args):
            if op == "DuelGetCardNum":
                return 3 if args==(1,DECK) else 0
            return {"DuelWhichTurnNow":1,"DuelGetCurrentPhase":5,"DuelGetTurnNum":7}[op]
        s.e.side_effect = scalar
        self.assertFalse(checks.constraints(s))
        s.loose = lambda uid:uid in (3,5,7)
        self.assertEqual(checks.constraints(s),{u:TRAP for u in (3,5,7)})
        self.assertTrue(all(s.card(u)==MONSTER for u in (3,5,7)))
        ack.waiting = ("RunDialog",2,1,65553,1)
        self.assertFalse(checks.constraints(s))
        ack.waiting = ("RunDialog",2,1,65553,0)
        for key,value in (("chain",[1]),("ask",["WaitInput",4,0,2]),("locked",[[0,2,0]]),
                          ("activating",dict(uid=22)),("resolving",1),("happened",[])):
            with patch.dict(facts,{key:value}):
                self.assertFalse(checks.constraints(s))
        with patch.dict(packet["frame"],window="WaitInput"):
            self.assertFalse(checks.constraints(s))
        for field,value in (("turn",8),("turn_player",0),("my_player",1),("phase",4)):
            with patch.dict(board,{field:value}):
                self.assertFalse(checks.constraints(s))
        s.public.shown[DECK][1][7] = 0
        self.assertFalse(checks.constraints(s))
        s.public.shown[DECK][1].clear()
        s.excluded[2,5] = True
        self.assertFalse(checks.constraints(s))
        s.excluded.clear()
        counts[1][HAND] = 1
        self.assertFalse(checks.constraints(s))
        counts[1][HAND] = 0
        for i,j in ((0,1),(0,2),(1,1),(1,2),(1,3),(1,4)):
            s.want[i][j] ^= 1
            self.assertFalse(checks.constraints(s))
            s.want[i][j] ^= 1
        ack.ways = [[("DuelDlgSetResult",0)]]
        self.assertFalse(checks.constraints(s))

    def test_end_phase_uses_the_resolving_controller_of_a_borrowed_monster(self):
        s = self.s
        s.public.locked = []
        s.cursor,s.uids = 7,[8,8,8,0,8,0,8]
        self.trace(["CardHappen",16387,91,11<<16,91],["ChainSet",257,1,1,91],
                   ["ChainRun",257,1,1,91],["ChainStep",257,1,0,91],["ChainEnd",257,1,1,91],
                   ["PhaseChange",1,5,0,0],["CardHappen",37,91,0,91])
        s.card = {8:91,3:MONSTER,5:MONSTER,7:MONSTER}.get
        s.uid = lambda p,z,i:8 if (p,z,i)==(1,1,0) else 0
        s.loose = lambda u:u in (3,5,7)
        counts = [[0]*18 for _ in (0,1)]
        counts[1][DECK],counts[1][1] = 3,1
        def engine(op,*args):
            if op=="DuelGetCardNum":
                return counts[args[0]][args[1]]
            return {"DuelWhichTurnNow":1,"DuelGetCurrentPhase":5,"DuelGetTurnNum":7,"DuelGetCardFace":1}[op]
        s.e.side_effect = engine
        card = dict(player=1,locate=1,index=0,card_id=91,face_up=True)
        board = dict(my_player=0,turn_player=1,phase=5,turn=7,counts=counts,cards=[card])
        facts = dict(chain=[],ask=["RunDialog",4,1,1],locked=[],activating=None,resolving=None,
                     log_at=0,log=s.want,happened=[dict(turn=7,player=1,zone=1,card=91,effect=11),
                                                        dict(turn=7,player=1,zone=18,card=91,effect=0)])
        frame = dict(board=board,window="RunDialog",subtype=4)
        s.asked[0].update(ask=facts["ask"],said=[dict(frame=frame,facts=facts)])
        s.stack = [SimpleNamespace(waiting=("RunDialog",2,1,65544,0),n=1,cursor=7,next=0,
                                  ways=[[("DuelDlgSetResult",1)]])]
        self.assertEqual(checks.constraints(s),{3:TRAP,5:TRAP,7:TRAP})
        for obj,key,bad in ((facts,"log_at",6),(facts["happened"][0],"player",0),
                            (facts["happened"][0],"effect",12),(card,"card_id",92),(card,"face_up",False)):
            with patch.dict(obj,{key:bad}):
                self.assertFalse(checks.constraints(s))
        for index in (0,1,2,4,6):
            s.uids[index] = 10
            self.assertFalse(checks.constraints(s))
            s.uids[index] = 8
        for index in (1,2,4):
            s.want[index][3] = 2
        self.assertFalse(checks.constraints(s))
        for index in (1,2,4):
            s.want[index][3] = 1
        for extra in (["ChainSet",0,3,2,95],["CardDisable",0,0,1,91]):
            s.want.insert(2,extra)
            s.uids.insert(2,0)
            self.assertFalse(checks.delayed_controller(s,s.asked[0]["said"][0],8,8,91))
            s.want.pop(2)
            s.uids.pop(2)
        s.want[3][0] = "CardDisable"
        self.assertFalse(checks.constraints(s))

    def test_delayed_end_phase_action_after_a_resolved_chain_on_either_turn(self):
        s = self.s
        s.public.locked = []
        s.next,s.cursor,s.uids = 1,3,[0,0,17]
        self.trace(["ChainEnd",0,GRAVE,1,82],["HandShuffle",0,0,0,0],["CardHappen",37,451,0,451])
        counts = [[0]*18 for _ in range(2)]
        counts[1][DECK] = 3
        board = dict(my_player=0,turn_player=0,phase=5,turn=0,counts=counts)
        prior = dict(board)
        log = dict(turn=0,player=1,zone=18,card=451,effect=0)
        def observation(ask,end,seen,last):
            packet = dict(frame=dict(board=seen,window=ask[0],subtype=ask[1]),
                          facts=dict(ask=ask,chain=[],locked=[],activating=None,resolving=None,happened=last))
            return dict(end=end,ask=ask,said=[packet])
        s.asked = [observation(["WaitInput",4,0,2],2,prior,[]),
                   observation(["RunDialog",4,1,1],3,board,[log])]
        command = SimpleNamespace(waiting=("WaitInput",4,0,2,1),n=1,cursor=2,next=1,
                                  offer=((451,0,18,0,0,0),),ways=[[("DuelComDoCommand",1,18,0,3)]])
        ack = SimpleNamespace(waiting=("RunDialog",2,1,65553,0),n=1,cursor=3,next=1,
                              ways=[[("DuelDlgSetResult",1)]])
        s.stack = [command,ack]
        s.loose = lambda u:u in (3,5,7)
        def scalar(op,*args):
            if op == "DuelGetCardNum":
                return 3 if args==(1,DECK) else 0
            return {"DuelWhichTurnNow":board["turn_player"],"DuelGetCurrentPhase":5,"DuelGetTurnNum":0}[op]
        s.e.side_effect = scalar
        for turn in (0,1):
            board["turn_player"] = prior["turn_player"] = turn
            self.assertEqual(checks.constraints(s),{3:TRAP,5:TRAP,7:TRAP})
        with patch.dict(vars(command),offer=((452,0,18,0,0,0),(451,17,18,0,0,0)),
                        ways=[[("DuelComDoCommand",1,18,1,3)]]):
            self.assertEqual(checks.constraints(s),{3:TRAP,5:TRAP,7:TRAP})
        for item in ((451,0,18),(452,0,18,0,0,0),(451,19,18,0,0,0),
                     (451,0,13,0,0,0),(451,0,18,1,0,0),(451,False,18,0,0,0)):
            with patch.dict(vars(command),offer=(item,)):
                self.assertFalse(checks.constraints(s),item)
        for obj,changes in (
                (prior,dict(phase=4)), (prior,dict(turn=1)), (prior,dict(turn_player=0)),
                (prior,dict(counts=[[0]*18 for _ in range(2)])),
                (s.asked[0],dict(end=1)), (s.asked[0],dict(ask=["WaitInput",5,0,2])),
                (s.asked[0]["said"][0]["facts"],dict(chain=[{}])),
                (vars(command),dict(waiting=("WaitInput",4,0,2,0))),
                (vars(command),dict(ways=[[("DuelComDoCommand",1,HAND,0,3)]])),
                (vars(command),dict(ways=[[("DuelComDoCommand",1,18,999,3)]])),
                (vars(command),dict(offer=())),
                (vars(command),dict(ways=[[("DuelComCancelCommand2",0)]])),
                (vars(command),dict(cursor=1)), (vars(command),dict(next=0)),
                (vars(ack),dict(ways=[[("DuelDlgSetResult",0)]])), (log,dict(card=452))):
            with patch.dict(obj,changes):
                self.assertFalse(checks.constraints(s),changes)
        s.public.shown[DECK][1][5] = 3
        self.assertFalse(checks.constraints(s))

    def test_public_field_payment_after_an_observed_recovery(self):
        s = self.s
        old = slot(1,GRAVE,0,True)
        recovered = slot(1,HAND,1)
        self.trace(["ChainRun",257,1,1,450],["ChainStep",257,1,0,450],
                   ["CardMove",0,old,recovered,451],["CardLockon",1,HAND|1<<8,2,451],
                   ["ChainEnd",257,1,1,450],["HandShuffle",1,0,0,0],
                   ["CardHappen",slot(1,1,face=True),450,12<<16,450],
                   ["CardMove",1<<24,slot(1,12,face=True),old,452],["ChainSet",257,1,1,450])
        s.uids = [15,0,17,17,15,0,15]
        s.arrivals = SimpleNamespace(by_row={2:(4,1,GRAVE,451)})
        s.public.locked = []
        s.uid = lambda p,z,i:{(1,1,0):15,(1,12,0):21,(1,HAND,0):5,(1,HAND,1):17}.get((p,z,i),0)
        s.card = {5:MONSTER,15:450,17:451,21:452}.get
        s.real = {5:0,17:451}.get
        s.pile = lambda p,z:[5,17] if z==HAND else []
        s.e.side_effect = lambda op,*args: (dict(DuelGetTurnNum=1,DuelWhichTurnNow=1,DuelGetCurrentPhase=2,
            DuelGetCardFace=int(len(args)>1 and args[1]!=HAND)).get(op,0)
            if op!="DuelGetCardNum" else {1:1,HAND:2,12:1}.get(args[1],0))
        counts = [[0]*18,[0]*18]
        counts[1][1],counts[1][GRAVE],counts[1][HAND] = 1,1,2
        cells = [dict(player=1,locate=z,index=0,face_up=True,card_id=m) for z,m in ((1,450),(GRAVE,452))]
        board = dict(my_player=0,counts=counts,cards=cells,turn=1,turn_player=1,phase=2)
        link = dict(player=1,zone=1,number=1,card=450,effect=12,now=[1,1,0],targets=[],state=0)
        ask = ["RunDialog",4,1,3]
        facts = dict(log_at=6,log=s.want[6:],chain=[link],ask=ask,locked=[],activating=None,resolving=None)
        s.asked[0].update(ask=ask,said=[dict(frame=dict(board=board),facts=facts)])
        s.asked.insert(0,dict(end=6))
        s.cursor,s.next = 6,1
        values = {450:(33,2,4,3),451:(33,2,4,8),452:(0x80002,0,0,0)}
        with patch.dict(checks.PRINTED,values),patch.dict(checks.NORMAL_TRAITS,{449:(2,4,2,0,0)},clear=True):
            self.assertEqual(checks.constraints(s),{5:449})
            s.cursor = 7
            s.public.activating = dict(player=1,zone=1,card=450,effect=12,uid=15)
            s.public.said = dict(text=58,mix=[])
            s.e.waiting = s.waiting = ("RunList",1,7,0,1)
            s.e.list.return_value = dict(min=1,max=1,multi=1)
            s.items = lambda:[[452,23,12,0,1,0],[452,21,12,0,1,0]]
            s.whose,s.stats,s.stack,s.say = lambda n:0,Counter(),[],None
            self.assertEqual(checks.constraints(s),{5:449})
            with patch.object(s,"real",{5:449,17:451}.get):
                self.assertEqual(checks.constraints(s),{})
            uid,card,read = s.uid,s.card,s.e.side_effect
            with patch.object(s,"uid",lambda p,z,i:22 if z==12 else uid(p,z,i)), \
                    patch.object(s,"card",lambda u:452 if u==22 else card(u)):
                self.assertIsNone(checks.recovered_field_cost(s,7,9))
            def visible(u):
                if u==21:
                    self.fail("face-down field name read")
                return card(u)
            with patch.object(s,"card",visible),patch.object(s.e,"side_effect",
                    lambda op,*args:0 if op=="DuelGetCardFace" and args[1]==12 else read(op,*args)):
                self.assertIsNone(checks.recovered_field_cost(s,7,9))
            s.e.side_effect = read
            self.assertEqual(s.ways(),[[("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]])
            s.items = lambda:[[452,23,12,0,1,0]]
            self.assertEqual(s.ways(),[])
            for obj,k,v in ((link,"effect",11),(cells[1],"card_id",451),(s.arrivals.by_row,2,(4,0,GRAVE,451)),
                            (s.asked[0],"end",5),(facts,"log_at",5),(checks.PRINTED,451,(33,2,8,8))):
                with patch.dict(obj,{k:v}):
                    self.assertIsNone(checks.recovered_field_cost(s,7,9))
            s.uids[4] = 23
            self.assertIsNone(checks.recovered_field_cost(s,7,9))

    def test_an_expired_spell_between_the_summon_and_its_payment(self):
        s = self.s
        src = slot(1,1,face=True)
        dest = slot(1,checks.OUT,face=True)
        self.trace(["RunSpSummon",src,0,0,450],["CutinSuccess",1,0,132,450],
                   ["DeckShuffle",1,0,0,0],["ChainEnd",257,10,1,555],
                   ["CardMove",12<<16,slot(1,10,face=True),slot(1,GRAVE,face=True),555],
                   ["CardHappen",src,450,11<<16,450],
                   ["CardMove",1<<24,slot(1,2,face=True),dest,333],["ChainSet",257,1,1,450])
        s.uids = [15,15,0,21,21,15,0,0]
        s.card = {3:MONSTER,5:MONSTER,7:MONSTER,15:450,17:333,19:333,21:555,23:555}.get
        s.uid = lambda p,z,i:{1:15,2:17,GRAVE:21,HAND:19}.get(z,0)
        pile = s.pile
        s.pile = lambda p,z:[] if z==checks.OUT else pile(p,z)
        s.e.side_effect = lambda op,p,z,*args: (checks.d.TARGET if op=="DuelComGetCommandMask"
                                               else 0 if z==checks.OUT else 1)
        s.e.waiting = s.waiting = ("WaitInput",8,38,0,1)
        s.stack,s.stats,s.whose = [],Counter(),lambda n:None
        s.public.said = dict(text=70,mix=[])
        s.public.activating = dict(player=1,zone=1,card=450,uid=15,effect=11)
        s.public.locked = []
        s.cursor = 6
        ask = ["RunDialog",4,1,3]
        counts = [[0]*18,[0]*18]
        counts[1][1] = counts[1][GRAVE] = counts[1][checks.OUT] = 1
        cells = [dict(player=1,locate=z,index=0,face_up=True,card_id=m)
                 for z,m in ((GRAVE,555),(checks.OUT,333),(1,450))]
        link = dict(player=1,zone=1,number=1,card=450,effect=11,now=[1,1,0],state=0,targets=[])
        board = dict(my_player=0,counts=counts,cards=cells)
        facts = dict(log=s.want,log_at=0,ask=ask,chain=[link])
        s.asked[0].update(ask=ask,said=[dict(facts=facts,frame=dict(board=board))])
        with patch.dict(checks.MONSTER_TRAITS,{450:(2,4,3,500,600),333:(2,4,3,800,700)}), \
                patch.dict(checks.NORMAL_TRAITS,{449:(2,4,3,0,0)},clear=True):
            self.assertEqual(checks.constraints(s),{5:449})
            s.e.slots.return_value = [(1,2,0),(1,HAND,1)]
            self.assertEqual(s.ways(),[[("DuelComDoCommand",1,2,0,12)]])
            with patch.object(s.e,"waiting",None):
                self.assertEqual(s.ways(),[])
            s.e.slots.return_value = [(1,HAND,1)]
            self.assertEqual(s.ways(),[])
            for obj,change in ((link,dict(effect=12)),(cells[1],dict(face_up=False)),
                               (cells[0],dict(card_id=333)),(cells[2],dict(card_id=333)),
                               (cells[2],dict(face_up=False)),(facts,dict(log_at=1))):
                with patch.dict(obj,change):
                    self.assertIsNone(checks.summoned_payment(s,6,8))
            counts[1][2] = 1
            self.assertIsNone(checks.summoned_payment(s,6,8))
            counts[1][2] = 0
            s.want[6][2] = slot(1,HAND)
            self.assertEqual(checks.summoned_payment(s,6,8)[0],(1,HAND,0))
            counts[1][HAND] = 1
            self.assertIsNone(checks.summoned_payment(s,6,8))
            counts[1][HAND] = 0
            s.want[6][2] = src
            s.want[6][4] = cells[1]["card_id"] = 450
            link["now"] = [1,checks.OUT,0]
            self.assertIsNone(checks.summoned_payment(s,6,8))
            counts[1][1] = 0
            cells.pop()
            self.assertEqual(checks.summoned_payment(s,6,8)[0],(1,1,0))
            s.uids[3] = 23
            self.assertIsNone(checks.summoned_payment(s,6,8))

    def test_public_banish_selects_the_paid_instance_after_a_summon(self):
        s = self.s
        face = slot(1,1,face=True)
        effect = ["CardHappen",face,450,11<<16,450]
        cost = ["CardMove",1<<24,slot(1,HAND,1),slot(1,checks.OUT,face=True),333]
        link = ["ChainSet",257,1,1,450]
        self.trace(["RunSpSummon",face,0,0,450], ["CutinSuccess",1,0,132,450],
                   ["ChainEnd",257,4,1,555], ["HandShuffle",1,0,0,0], effect, cost, link)
        s.uids = [15,15,0,0,15,0,0]
        pile = s.pile
        s.pile = lambda p,z: [] if z == checks.OUT else pile(p,z)
        s.card = {3:MONSTER,5:MONSTER,7:MONSTER,15:450,17:333,19:333}.get
        s.e.side_effect = lambda fn,*args: {"DuelGetCardFace":1,"DuelComGetCommandMask":checks.d.TARGET}.get(fn,0)
        s.e.slots.return_value = [(1,HAND,0),(1,HAND,1),(1,1,0)]
        s.e.waiting = s.waiting = ("WaitInput",8,38,0,1)
        s.stack, s.stats, s.whose = [], Counter(), lambda n: None
        s.public.said = dict(text=70,mix=[])
        traits = (2,4,3,500,600)
        with patch.dict(checks.MONSTER_TRAITS,{450:traits,333:(2,4,3,800,700)}), \
                patch.dict(checks.NORMAL_TRAITS,{449:traits},clear=True):
            s.cursor = 4
            self.assertEqual(checks.constraints(s), {5:449})
            s.cursor = 5
            self.assertFalse(checks.constraints(s))
            s.public.activating = dict(player=1,zone=1,uid=15,card=450,effect=11)
            self.assertEqual(checks.constraints(s), {5:449})
            self.assertEqual(s.ways(), [[("DuelComDoCommand",1,HAND,1,12)]])
            with patch.dict(s.public.activating,uid=17):
                self.assertFalse(checks.constraints(s))
            s.asked[0]["end"] = 6
            self.assertFalse(checks.constraints(s))
            s.asked[0]["end"] = 7
            with patch.dict(checks.MONSTER_TRAITS,{333:(2,4,4,500,600)}):
                self.assertFalse(checks.constraints(s))
            for idx in (0,1,4):
                s.uids[idx] = 17
                self.assertFalse(checks.constraints(s))
                s.uids[idx] = 15
            with patch.object(s,"uid",lambda p,z,i: 15 if z == 1 else 20), \
                    patch.object(s,"card",{15:450,20:333}.get):
                self.assertIsNone(checks.summoned_payment(s,5,7))
            with patch.object(s,"pile",lambda p,z:[19]), patch.object(s,"e",return_value=1):
                cost[3] = slot(1,checks.OUT,1,face=True)
                self.assertIsNone(checks.summoned_payment(s,5,7))
                cost[3] = slot(1,checks.OUT,face=True)
            s.want[0][1] ^= 1<<14
            self.assertFalse(checks.constraints(s))
            s.want[0][1] ^= 1<<14
            for i,j in ((0,1),(0,2),(0,3),(1,2),(1,3),(1,4),(2,3),(4,1),(4,2),(5,1),(5,3),(5,4),(6,2),(6,3),(6,4)):
                with self.subTest(i=i,j=j):
                    s.want[i][j] ^= 1
                    self.assertFalse(checks.constraints(s))
                    s.want[i][j] ^= 1
            cost[2],cost[4] = face,450
            self.assertEqual(s.ways(), [[("DuelComDoCommand",1,1,0,12)]])
            s.excluded = {(5,5),(5,7)}
            self.assertFalse(checks.constraints(s))

    def test_a_discard_after_activating_a_spell_uses_the_shorter_hand(self):
        self.trace(["CardMove", 4 << 16, slot(1, HAND), self.effect[1], 451],
                   self.effect, self.discard, self.link)
        self.assertFalse(checks.constraints(self.s))
        self.discard[2] = slot(1, HAND, 0)
        self.assertEqual(checks.constraints(self.s), {7: DISTINCT_MONSTER})

    def test_only_a_disclosed_face_down_tribute_supplies_its_printed_level(self):
        self.tribute[2] = slot(1, 1)
        self.tribute[3] = slot(1, GRAVE, face=True)
        self.trace(self.effect, self.tribute, self.link)
        self.s.e.basic.side_effect = AssertionError("a face-down card has no public values")
        with patch.dict(checks.PRINTED, {450:(0x21, 1, 4, 1)}):
            self.assertEqual(checks.constraints(self.s), {11: FUSION_LEVELS[1]})
            for kind in (0x800021, 0x4000021, 2):
                with patch.dict(checks.PRINTED, {450:(kind, 1, 4, 1)}):
                    self.assertFalse(checks.constraints(self.s))
            self.effect[2] = 999
            self.assertFalse(checks.constraints(self.s))
            self.effect[2] = 451
            self.tribute[3] = slot(1, GRAVE)
            self.assertFalse(checks.constraints(self.s))
            self.tribute[3] = slot(1, GRAVE, face=True)
            self.tribute[4] = 0
            self.assertFalse(checks.constraints(self.s))
            self.tribute[4] = 450
            self.tribute[2] = slot(1, 1, face=True)
            self.assertFalse(checks.constraints(self.s))

    def test_matching_fusion_class_uses_a_distinct_attribute_and_only_free_slots(self):
        self.trace(self.effect, self.tribute, self.link)
        self.s.e.side_effect = lambda op, p, zone, *args: int(op == "DuelGetCardFace" and zone < HAND)
        self.s.first = lambda mid: mid
        with (patch.dict(checks.PRINTED, {450:(0x61, 1, 4, 1), 452:(0x61, 2, 4, 5), 449:(0x61, 1, 8, 3)}),
              patch.dict(checks.SERIES, {450:{91},451:{91}}),
              patch.dict(checks.FUSION_GROUPS, {91:{449,450,452}})):
            self.assertEqual(checks.constraints(self.s), {11:452})
            self.effect[2] = 999
            self.assertEqual(checks.constraints(self.s), {11:FUSION_LEVELS[1]})
            self.effect[2] = 451
            self.s.excluded[0,11] = {452}
            self.assertFalse(checks.constraints(self.s))
            self.s.excluded.clear()
            checks.SERIES[451] = {92}
            self.assertEqual(checks.constraints(self.s), {11:FUSION_LEVELS[1]})

    def test_an_unrelated_tribute_can_use_a_class_revealed_by_the_same_field_source(self):
        s = self.s
        self.tribute[3] = slot(1,GRAVE,1,True)
        sent = ["CardMove",0,slot(1,EXTRA),slot(1,GRAVE,0,True),452]
        self.trace(["ChainRun",257,9,1,451],["ChainStep",257,9,0,451],sent,
                   ["ChainEnd",257,9,1,451],self.effect,self.tribute,self.link)
        s.uids = [17,0,21,17,17]
        s.cursor = 4
        s.public.locked = []
        s.first = lambda mid:mid
        s.told = set()
        s.seat = SimpleNamespace(stays={},visible={})
        pile,card = s.pile,s.card
        s.pile = lambda p,z:[21] if z==GRAVE else pile(p,z)
        s.card = lambda u:452 if u==21 else card(u)
        counts = [[0]*18 for _ in range(2)]
        counts[1][GRAVE],counts[1][EXTRA],counts[1][9] = 2,2,1
        s.e.side_effect = lambda op,p,z,*a: int(z<7 or z==9) if op=="DuelGetCardFace" else (
            1 if z==GRAVE else counts[p][z])
        cells = [dict(player=1,locate=z,index=i,card_id=mid,face_up=True)
                 for z,i,mid in [(9,0,451),(GRAVE,0,452),(GRAVE,1,450)]]
        board = dict(my_player=0,counts=counts,cards=cells)
        ask = ["RunDialog",4,1,3]
        link = dict(player=1,zone=9,card=451,effect=11,number=1,state=0,now=[1,9,0],targets=[])
        facts = dict(ask=ask,log_at=4,log=s.want[4:],chain=[link],extra=[])
        s.asked[0].update(ask=ask,said=[dict(facts=facts,frame=dict(board=board))])
        with (patch.dict(checks.PRINTED,{450:(0x61,1,4,1),452:(0x61,2,4,5)}),
              patch.dict(checks.SERIES,{451:{91},450:{92},452:{91}}),
              patch.object(checks,"EXTRA_MONSTERS",frozenset({450,452}))):
            def role():
                return checks.previous_fusion_class(s,s.cursor,7,9,451,self.tribute,1)
            self.assertEqual(role(),{11:452})
            self.assertEqual(checks.constraints(s),{11:452})
            s.seat.met = {11}
            self.assertFalse(role())
            self.assertFalse(checks.constraints(s))
            s.seat.met.clear()
            for obj,k,bad in ((s.uids,0,19),(s.uids,2,19),(sent,3,slot(1,GRAVE,1,True)),
                              (cells[1],"card_id",450),(cells[2],"face_up",False),
                              (facts,"log_at",5),(link,"number",2),(counts[1],EXTRA,3),
                              (self.effect,1,slot(1,8,face=True))):
                old,obj[k] = obj[k],bad
                self.assertFalse(role(),k)
                obj[k] = old
            s.cursor = 5
            s.public.activating = dict(player=1,zone=9,uid=17,card=451,effect=11)
            self.assertEqual(role(),{11:452})
            s.public.shown[EXTRA][1][11] = 0
            self.assertFalse(role())

    def test_only_the_matching_public_source_cost_and_link_before_our_input(self):
        for row, key, value in [(self.link, 1, 0), (self.link, 2, 8), (self.link, 3, 2),
                                (self.link, 4, 999), (self.effect, 1, slot(1, 9)),
                                (self.discard, 1, 10 << 16), (self.discard, 2, slot(0, HAND)),
                                (self.discard, 2, slot(1, HAND, 200)), (self.discard, 4, 0),
                                (self.discard, 3, slot(1, GRAVE, 99)), (self.discard, 3, slot(0, GRAVE))]:
            with self.subTest(key=key, value=value):
                old, row[key] = row[key], value
                self.assertFalse(checks.constraints(self.s))
                row[key] = old
        self.s.asked[0]["end"] -= 1
        self.assertFalse(checks.constraints(self.s))
        self.s.asked[0]["end"] += 1
        self.s.uid = lambda *a: 15
        self.assertFalse(checks.constraints(self.s))

    def test_no_other_activation_after_the_summon_or_duplicate_or_excluded_instance(self):
        self.s.way = lambda u: int(u == 7)
        self.s.book.ways = [[], [4]]
        self.s.book.never = {4: {DISTINCT_MONSTER}}
        self.assertFalse(checks.constraints(self.s))
        self.s.book.never = {}
        self.s.pile = lambda *a: [3, 5, 7, 7]
        self.assertFalse(checks.constraints(self.s))
        self.s.pile = lambda *a: [3, 5, 7]
        self.trace(["RunSpSummon", slot(1, 1, face=True), 0, 0, 451], ["CutinSuccess", 1, 0, 0, 451],
                   ["CardMove", 4 << 16, slot(1, HAND), self.effect[1], 451],
                   self.effect, self.discard, self.link)
        self.s.cursor = 1
        self.assertFalse(checks.constraints(self.s))

    def test_final_deck_comparison_excludes_only_free_placeholders(self):
        s = self.s
        table = patch.dict(checks.CARD_TYPES,{22:1,33:1})
        table.start()
        self.addCleanup(table.stop)
        s.uids = [24,31,24,31,0,0]
        s.card = {24:22,31:33,3:MONSTER,5:MONSTER,7:MONSTER}.get
        s.seat = SimpleNamespace(stays={},visible={})
        s.public.chain = [dict(player=0, card=300, zone=10, number=1, state=1)]
        s.public.resolving = 1
        self.trace(["CardLockon", 0, DECK, 2, 22], ["CardLockon", 1, DECK, 2, 33],
                   ["CardMove", 6 << 16, slot(0, DECK, face=True), slot(0, GRAVE), 22],
                   ["CardMove", 11 << 16, slot(1, DECK, face=True), slot(1, HAND), 0],
                   ["LifeDamage", 0, -100, 1, 0], ["LifeDamage", 0, -100, 0, 0],
                   ["DeckShuffle", 0, 0, 0, 0], ["DeckShuffle", 1, 0, 0, 0], ["ChainEnd", 0, 10, 1, 300])
        s.cursor = 6
        self.assertEqual(checks.constraints(s), {5: TRAP, 7: TRAP})
        s.public.shown[DECK][1][5] = 1
        self.assertEqual(checks.constraints(s), {7: TRAP})
        for source in (s.seat.stays,s.seat.visible):
            source[7] = 1
            self.assertEqual(checks.constraints(s), {})
            source.clear()
        for i, key, value in [(1, 1, 0), (2, 4, 44), (3, 3, slot(0, HAND)), (4, 0, "Choice"),
                              (5, 1, 1), (4, 2, 100), (5, 2, -200), (5, 3, 1), (7, 1, 0), (8, 4, 123)]:
            old, s.want[i][key] = s.want[i][key], value
            self.assertFalse(checks.constraints(s))
            s.want[i][key] = old
        s.public.chain[0]["state"] = 2
        self.assertFalse(checks.constraints(s))
        s.public.chain[0]["state"] = 1
        s.public.chain.append(dict(s.public.chain[0]))
        self.assertFalse(checks.constraints(s))
        s.public.chain.pop()
        s.asked[0]["end"] = 8
        self.assertFalse(checks.constraints(s))

    def test_restore_names_even_when_the_engine_moves_an_entry_or_raises(self):
        s = self.s
        data = C.create_string_buffer(LOW)
        s.at, s.names = C.addressof(data), []
        uid, initial, temporary = 5, MONSTER, DISTINCT_MONSTER
        s.forms = {mid: (mid.to_bytes(2, "little"), 0) for mid in (initial, temporary)}
        start, dest = SLOTS[DECK][1], SLOTS[HAND][1]
        s.card = lambda u: struct.unpack_from("<H", data, IDS + u * 8)[0]
        struct.pack_into("<H", data, IDS + uid * 8, initial)
        struct.pack_into("<HBB", data, start, initial, uid & 1, uid >> 1)
        def move():
            self.assertEqual(s.card(uid), temporary)
            data[dest:dest+4] = data[start:start+4]
            data[start:start+4] = bytes(4)
            raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            checks.evaluate(s, {uid: temporary}, move)
        self.assertEqual(s.card(uid), initial)
        self.assertEqual(struct.unpack_from("<H", data, dest)[0], initial)
        self.assertEqual(data[start:start+4], bytes(4))
        self.assertEqual(s.names, [])

    def test_a_disclosure_during_a_temporary_check_wins_even_if_the_names_match(self):
        s = self.s
        data = C.create_string_buffer(LOW)
        s.at, s.names, s.stats, s.say = C.addressof(data), [], Counter(), None
        s.released,s.prior_exits = {},{}
        uid = 5
        s.forms = {mid: (mid.to_bytes(2, "little"), 0) for mid in (MONSTER, DISTINCT_MONSTER, TRAP)}
        s.card = lambda u: struct.unpack_from("<H", data, IDS + u * 8)[0]
        for real in (DISTINCT_MONSTER, TRAP):
            struct.pack_into("<H", data, IDS + uid * 8, MONSTER)
            def reveal():
                s.name(uid, real)
                raise RuntimeError("after disclosure")
            with self.assertRaisesRegex(RuntimeError, "after disclosure"):
                checks.evaluate(s, {uid: DISTINCT_MONSTER}, reveal)
            self.assertEqual(s.card(uid), real)
            self.assertEqual(s.names[-1], (uid, real, 0))
        struct.pack_into("<H", data, IDS + uid * 8, MONSTER)
        checks.evaluate(s, {uid: TRAP}, lambda: struct.pack_into("<H", data, IDS + uid * 8, DISTINCT_MONSTER))
        self.assertEqual(s.card(uid), DISTINCT_MONSTER)
