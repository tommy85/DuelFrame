"""Only a proven public grave target can require an anonymous Xyz class."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.cards import Cards
from duelframe.shadow import eligibility as checks
from duelframe.shadow.base import DECK, EXTRA, GRAVE, LARGE, MONSTER, OUT, xyz_classes
from duelframe.shadow.shadow import Shadow


class TargetGate(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.him, s.me, s.next, s.cursor, s.excluded = 1, 0, 0, 0, {}
        self.chain = dict(number=1, state=0, player=1, zone=3, effect=14, card=41,
                          now=[1, 3, 0], targets=[[1, GRAVE, 1]])
        s.public = SimpleNamespace(shown={EXTRA: [{}, {}]}, activating=None, chain=[], resolving=None)
        s.e = Mock(side_effect=lambda op,p,z,i: int(z != EXTRA))
        s.e.basic.side_effect = lambda p,z,i: [0]*7 + [2, 0, 0, int(z == GRAVE)*3]
        s.loose = lambda uid: uid == 7
        s.way = lambda uid: 0
        cards = {3: 41, 5: 55, 7: LARGE, 9: 56}
        s.card = cards.get
        s.first = lambda mid: mid
        s.uid = lambda p,z,i: 3 if (p,z,i) == (1,3,0) else 0
        s.pile = lambda p,z: {GRAVE: [5,9], EXTRA: [7]}[z]
        self.visible = [dict(player=1, locate=GRAVE, index=i, card_id=c, face_up=True)
                        for i,c in enumerate((56,55))]
        s.want = [["CardHappen", 16391, 41, 14 << 16, 41], ["CardLockon", 1, 272, 0, 0],
                  ["ChainSet", 257, 3, 1, 41]]
        self.visible.append(dict(player=1, locate=3, index=0, card_id=41, face_up=True))
        self.packet = dict(frame=dict(board=dict(my_player=0, cards=self.visible)), facts=dict(chain=[self.chain]))
        s.asked = [dict(end=3, said=[self.packet])]
        for table, values in ((checks.SERIES, {41:{91}, 55:{91}, 888:{91}}), (checks.XYZ_LISTED, {55:{888}}),
                              (checks.CARD_TYPES, {41:1,55:2}), (checks.XYZ_PRODUCTS, {}), (checks.XYZ_RANKS, {})):
            mock = patch.dict(table, values, clear=True)
            mock.start()
            self.addCleanup(mock.stop)

    def test_public_promotion_identifies_the_target_before_and_during_its_lock(self):
        s = self.s
        self.assertEqual(checks.constraints(s), {7: 888})
        s.cursor, s.public.activating = 1, dict(uid=3)
        self.assertEqual(checks.constraints(s), {7: 888})
        s.public.activating["uid"] = 4
        self.assertFalse(checks.constraints(s))
        s.public.activating = None
        s.cursor = 2
        self.assertFalse(checks.constraints(s))

    def test_consecutive_recruits_require_the_reserved_instances_and_final_positions(self):
        s = self.s
        s.cursor = 2
        s.public.chain = [dict(player=1,zone=3,number=1,card=41,state=1)]
        s.public.resolving = 1
        s.want = [["ChainRun",257,3,1,41],["ChainStep",257,3,0,41]]
        s.held_by_row = {2:5,5:9}
        s.pile = lambda p,z:[5,9,11]
        s.e = Mock(return_value=0)
        cells = []
        for i,name in enumerate((55,56)):
            dest = 49153+2*i
            s.want.extend([["CardMove",3<<16,31,dest,name],["RunSpSummon",dest,0,0,name],
                           ["CutinSuccess",1,0,132,name]])
            cells.append(dict(player=1,locate=i,index=0,card_id=name,face_up=True))
        s.want.extend([["DeckShuffle",1,0,0,0],["ChainEnd",257,3,1,41]])
        counts = [[1]*18 for _ in range(2)]
        self.packet["frame"]["board"].update(counts=counts,cards=cells)
        self.packet["facts"].update(log_at=0,log=s.want)
        s.asked[0].update(end=len(s.want),ask=None)
        with patch.dict(checks.PRINTED,{55:(1,1,1,2),56:(1,1,1,3)}),patch.object(checks,"TUNERS",{55,56}):
            self.assertTrue(checks.complete_recruits(s,2))
            with patch.dict(s.held_by_row,{5:5}):
                self.assertFalse(checks.complete_recruits(s,2))
            with patch.dict(cells[0],card_id=56):
                self.assertFalse(checks.complete_recruits(s,2))
            counts[1][DECK] = 3
            self.assertFalse(checks.complete_recruits(s,2))

    def test_a_higher_negation_preserves_the_exact_earlier_grave_target(self):
        s = self.s
        s.public.locked = []
        s.public.activating = dict(player=1,zone=9,uid=3,card=41,effect=14)
        s.uid = lambda p,z,i:3 if (p,z,i)==(1,9,0) else 0
        s.uids,s.told = [3,3],set()
        s.seat = SimpleNamespace(stays={5:(6,1,GRAVE,55)},visible={},met=set())
        s.arrivals = SimpleNamespace(by_row={2:s.seat.stays[5]})
        s.want = [["CardFlipTurn",16403,1,0,41],["CardHappen",16403,41,14<<16,41],
                  ["CardLockon",1,272,0,0],["ChainSet",257,9,1,41],
                  ["CardFlipTurn",16405,1,0,45],["CardHappen",16405,45,11<<16,45],
                  ["ChainSet",257,10,2,45],["ChainRun",257,10,2,45],["ChainStep",257,10,0,45],
                  ["CardDisable",0,0,1,41],["CardMove",6<<16,16403,16545,41],
                  ["ChainEnd",257,10,2,45],["ChainRun",257,9,1,41],["ChainEnd",257,9,1,41]]
        ask = ["WaitInput",1,0,-1]
        s.cursor = 2
        s.asked[0].update(end=len(s.want),ask=ask)
        self.packet["facts"].update(ask=ask,log_at=0,log=s.want,chain=[],pile_refs=[[2,6]],extra=[])
        counts = self.packet["frame"]["board"]["counts"] = [[0]*18 for _ in range(2)]
        counts[1][EXTRA],counts[1][GRAVE] = 1,3
        self.visible.append(dict(player=1,locate=GRAVE,index=2,face_up=True,card_id=41))
        checks.XYZ_RANKS[55] = 4
        checks.CARD_TYPES.update({41:2,55:1})
        checks.XYZ_PRODUCTS[91,5] = {888}
        role = lambda:checks.negated_rank_target(s,2,len(s.want))
        self.assertEqual(role(),{7:888})
        with patch.dict(self.visible[-1],index=0):
            self.assertFalse(role())
        with patch.dict(self.visible[0],index=1),patch.dict(self.visible[1],index=0):
            self.assertFalse(role())
        for i,j in ((2,1),(3,4),(7,2),(9,3),(10,2),(10,3),(12,4)):
            s.want[i][j] ^= 1
            self.assertFalse(role(),(i,j))
            s.want[i][j] ^= 1
        s.seat.met.add(7)
        self.assertFalse(role())

    def test_trigger_requires_an_actual_next_link_receipt(self):
        s = self.s
        s.public.locked = []
        s.want = [["CardHappen",16390,80,11<<16,80],["ChainSet",0,3,1,80],
                  ["CardHappen",16391,41,14<<16,41],["ChainSet",257,3,2,41]]
        s.told = set()
        s.seat = SimpleNamespace(stays={},visible={},met=set())
        ask = ["RunDialog",4,1,3]
        self.chain.update(number=2,targets=[])
        first = dict(number=1,state=0,player=0,zone=3,effect=11,card=80,now=[0,3,0],targets=[])
        self.packet["facts"].update(ask=ask,log_at=2,log=s.want[2:],chain=[first,self.chain],extra=[])
        self.packet["frame"]["board"]["counts"] = [[1]*18 for _ in range(2)]
        prior = dict(frame=self.packet["frame"],facts=dict(ask=ask,log_at=0,log=s.want[:2],chain=[first]))
        s.asked = [dict(end=2,ask=ask,said=[prior]),dict(end=4,ask=ask,said=[self.packet])]
        with patch.dict(checks.PRINTED,{41:(0x4000021,1,1,2)}),patch.object(checks,"trigger_classes",return_value=(888,)):
            self.assertEqual(checks.trigger_products(s,0),{7:888})
            with patch.dict(self.packet["facts"],extra=[[1,0,888]]):
                self.assertFalse(checks.trigger_products(s,0))
            with patch.dict(s.asked[-1],end=5):
                self.assertFalse(checks.trigger_products(s,0))
            with patch.dict(s.asked[0],said=[]):
                self.assertFalse(checks.trigger_products(s,0))
            self.chain["effect"] = 11
            self.assertFalse(checks.trigger_products(s,0))
            self.chain["effect"] = 14
            s.asked.pop()
            self.assertFalse(checks.trigger_products(s,0))

    def test_hidden_slot_must_be_available_for_this_check(self):
        s = self.s
        s.public.shown[EXTRA][1][7] = 0
        self.assertFalse(checks.constraints(s))
        s.public.shown[EXTRA][1].clear()
        s.excluded[0,7] = {888}
        self.assertFalse(checks.constraints(s))
        s.excluded.clear()
        s.e.side_effect = None
        s.e.return_value = 1
        self.assertFalse(checks.constraints(s))
        s.e.side_effect = lambda op,p,z,i: int(z != EXTRA)
        s.loose = lambda uid: False
        self.assertFalse(checks.constraints(s))

    def test_two_equal_printings_still_require_the_observed_public_target(self):
        s = self.s
        s.card = {3:41,5:55,7:LARGE,9:55}.get
        self.visible[0]["card_id"] = 55
        self.assertFalse(checks.constraints(s))
        labels = {5:(6,1,GRAVE,55),9:(7,1,GRAVE,55)}
        s.seat = SimpleNamespace(stays=labels,pile_entry={5:3,9:4})
        s.arrivals = SimpleNamespace(by_row={1:labels[5]},movement={6:3,7:4})
        self.assertEqual(checks.constraints(s),{7:888})
        self.packet["facts"]["pile_names"] = [[1,GRAVE,1,55,56,4]]
        self.assertFalse(checks.constraints(s))
        self.packet["facts"]["pile_names"][0][5] = 3
        self.assertEqual(checks.constraints(s),{7:888})
        s.cursor,s.public.activating = 1,dict(uid=3)
        self.assertEqual(checks.constraints(s),{7:888})
        for stamp in ((8,1,GRAVE,55),(6,0,GRAVE,55),(6,1,OUT,55),(6,1,GRAVE,56)):
            s.arrivals.by_row[1] = stamp
            self.assertFalse(checks.constraints(s))
        s.arrivals.by_row[1] = labels[5]
        labels[9] = labels[5]
        self.assertFalse(checks.constraints(s))

    def test_banished_target_must_be_public_before_and_after_promotion(self):
        s = self.s
        s.pile = lambda p,z: {OUT:[5,9], EXTRA:[7]}[z]
        self.chain["targets"] = [[1, OUT, 1]]
        s.want[1][2] = 1 << 8 | OUT
        for item in self.visible[:2]:
            item["locate"] = OUT
        self.assertEqual(checks.constraints(s), {7:888})
        self.visible[1]["face_up"] = False
        self.assertFalse(checks.constraints(s))
        self.visible[1]["face_up"] = True
        s.up = lambda p,i: i == 1
        self.assertFalse(checks.constraints(s))
        s.up = lambda p,i: True
        self.chain["targets"] = [[1, GRAVE, 1]]
        self.assertFalse(checks.constraints(s))

    def test_mixed_banishment_keeps_the_other_slot_opaque(self):
        s = self.s
        s.pile = lambda p,z: {OUT:[5,9], EXTRA:[7]}[z]
        self.chain["targets"] = [[1,OUT,1]]
        s.want[1][2] = 1 << 8 | OUT
        self.visible[0].update(locate=OUT,card_id=0,face_up=False)
        self.visible[1].update(locate=OUT)
        s.up = lambda p,i: i == 0
        # No reading a bystander's identity to find the target.
        s.card = {3:41,5:55,7:LARGE}.__getitem__
        proof = (6,1,OUT,55)
        s.seat = SimpleNamespace(stays={5:proof},pile_entry={5:3})
        self.assertFalse(checks.constraints(s))
        s.arrivals = SimpleNamespace(by_row={1:proof},movement={6:3})
        names = self.packet["facts"]["pile_names"] = [[1,OUT,1,55,55]]
        self.assertEqual(checks.constraints(s), {7:888})
        with patch.dict(s.seat.stays,{9:proof}):
            self.assertEqual(checks.constraints(s), {7:888})
        names[0].append(3)
        self.assertFalse(checks.constraints(s))
        names[0][4] = 56
        self.assertEqual(checks.constraints(s), {7:888})
        with patch.dict(s.arrivals.movement,{6:4}):
            self.assertFalse(checks.constraints(s))
        with patch.dict(s.seat.pile_entry,{5:4}):
            self.assertFalse(checks.constraints(s))
        # Same order, with the public target already on top.
        s.pile = lambda p,z: {OUT:[9,5], EXTRA:[7]}[z]
        s.up = lambda p,i: i == 1
        self.assertEqual(checks.constraints(s), {7:888})
        with patch.dict(s.seat.stays,{5:(7,1,OUT,55)}):
            self.assertFalse(checks.constraints(s))
        with patch.dict(self.visible[0],card_id=55):
            self.assertFalse(checks.constraints(s))
        with patch.dict(self.visible[1],face_up=False,card_id=0):
            self.assertFalse(checks.constraints(s))
        with patch.dict(self.visible[1],index=0):
            self.assertFalse(checks.constraints(s))
        names.append([1,OUT,0,0,0])
        self.assertFalse(checks.constraints(s))
        names.pop()
        s.up = lambda p,i: False
        self.assertFalse(checks.constraints(s))

    def test_public_record_must_identify_the_same_effect_target_and_link(self):
        s = self.s
        for item,key,value in ((self.chain,"number",2), (self.chain,"state",1), (self.chain,"effect",15),
                               (self.chain,"targets",[]), (self.chain,"now",None), (self.visible[0],"card_id",55),
                               (self.visible[1],"face_up",False), (s.want[0],2,42), (s.want[0],1,7),
                               (s.want[1],2,16), (s.want[2],1,0), (s.asked[0],"end",2)):
            with self.subTest(key=key,value=value):
                old = item[key]
                item[key] = value
                self.assertFalse(checks.constraints(s))
                item[key] = old

    def test_immediately_disabled_effect_still_required_its_grave_target(self):
        s = self.s
        self.packet["facts"]["chain"] = []
        s.want.extend([["ChainRun",257,3,1,41], ["CardDisable",0,0,1,41], ["ChainEnd",257,3,1,41],
                       ["CardMove",0,16399,16545,57]])
        s.asked[0]["end"] = len(s.want)
        self.visible.append(dict(player=1,locate=GRAVE,index=2,card_id=57,face_up=True))
        self.assertEqual(checks.constraints(s), {7: 888})
        labels = {5:(6,1,GRAVE,55),9:(7,1,GRAVE,56)}
        s.seat = SimpleNamespace(stays=labels,pile_entry={5:3,9:4})
        s.arrivals = SimpleNamespace(by_row={1:labels[5]},movement={6:3,7:4})
        pairs = self.packet["facts"]["pile_names"] = [[1,GRAVE,1,55,56,3]]
        for bad in ([1,GRAVE,2,57,58,3],[1,GRAVE,2,57,58,4],[1,GRAVE,1,55,55]):
            pairs.append(bad)
            self.assertFalse(checks.constraints(s))
            pairs.pop()
        pairs.append([1,GRAVE,2,57,58,5])
        self.assertEqual(checks.constraints(s),{7:888})
        for orphan in (["ChainRun",257,3,99,41], ["ChainStep",257,3,0,41],
                       ["CardDisable",0,0,1,41], ["ChainEnd",257,3,1,41]):
            s.want.append(orphan)
            s.asked[0]["end"] += 1
            self.assertFalse(checks.constraints(s))
            s.asked[0]["end"] -= 1
            s.want.pop()
        s.want[-1][2] = 16417
        self.assertFalse(checks.constraints(s))
        s.want[-1][2] = 16399
        s.want[4][0] = "ChainStep"
        self.assertFalse(checks.constraints(s))

    def test_reject_duplicate_unknown_cards_stale_counts_and_mismatching_sources(self):
        s = self.s
        for x in (self.visible[0], self.visible[2]):
            self.visible.append(dict(x, face_up=False))
            self.assertFalse(checks.constraints(s))
            self.visible.pop()
        self.visible[2]["card_id"] = 99
        self.assertFalse(checks.constraints(s))
        self.visible[2]["card_id"] = 41
        counts = [[0]*18, [0]*18]
        self.packet["frame"]["board"]["counts"] = counts
        counts[1][GRAVE] = 2
        self.assertFalse(checks.constraints(s))
        counts[1][3] = 1
        self.assertEqual(checks.constraints(s), {7: 888})
        counts[1][GRAVE] = 1
        self.assertFalse(checks.constraints(s))

    def test_later_links_do_not_cross_phases(self):
        completed = [["ChainSet",257,3,1,41], ["ChainRun",257,3,1,41],
                     ["ChainStep",257,3,0,41], ["ChainEnd",257,3,1,41]]
        for boundary in (["TurnChange",0,0,0,0], ["PhaseChange",1,3,0,0]):
            self.assertFalse(checks.later_links([completed[0],boundary,*completed[1:]], []))
            self.assertTrue(checks.later_links([*completed,boundary,*completed], []))

    def test_only_a_common_series_can_establish_a_single_rank(self):
        checks.XYZ_RANKS[55] = 3
        checks.CARD_TYPES.update({41: 2, 55: 1})
        checks.SERIES[55] = {91, 92}
        checks.XYZ_PRODUCTS[92,4] = {888}
        self.assertEqual(checks.xyz_options(self.s,41,55,9), {888})
        checks.SERIES[41] = {23}
        self.assertFalse(checks.xyz_options(self.s,41,55,9))

    def test_reference_of_the_actual_public_target_can_enable_the_complete_list(self):
        s = self.s
        s.public.locked = []
        s.public.shown[DECK] = [{},{}]
        s.pile = lambda p,z: {OUT:[5,9],GRAVE:[],DECK:[13],EXTRA:[7]}[z]
        s.uid = lambda p,z,i: (3,15,17)[i] if (p,z)==(1,3) else 0
        s.card = {3:41,5:55,7:LARGE,9:56,13:MONSTER,15:72,17:73}.get
        s.loose = lambda u:u==13
        self.visible[2].update(rank=7,overlay=2)
        for cell in self.visible[:2]:
            cell["locate"] = OUT
        self.chain["targets"] = [[1,OUT,1]]
        counts = [[0]*18 for _ in (0,1)]
        counts[1][3],counts[1][DECK],counts[1][OUT] = 3,1,2
        self.packet["frame"]["board"]["counts"] = counts
        self.packet["facts"].update(field=[dict(at=[1,3],under=[72,73])],pile_refs=[[4,8]])
        s.seat = SimpleNamespace(stays={5:(8,1,OUT,55),9:(3,1,OUT,56)})
        s.arrivals = SimpleNamespace(by_row={4:s.seat.stays[5]})
        s.want[1][2] = 1 << 8 | OUT
        s.want[:0] = [["CardMove",3<<16,29,16391,41],["RunSpSummon",16391,0,0,41],
                      ["CutinSuccess",1,0,0x805,41]]
        s.cursor,s.uids,s.asked[0]["end"] = 3,[3]*4,6
        def values(op,p,z,*args):
            if op == "DuelGetCardNum":
                return counts[p][z]
            return 2 if op=="DuelGetThisCardOverlayNum" else 1
        s.e.side_effect = values
        s.e.basic.return_value = [0]*10+[7]
        s.e.basic.side_effect = None
        checks.CARD_TYPES[55] = 1
        checks.XYZ_RANKS[41] = 7
        traits = {55:(3,4,4,100,200),81:(3,4,7,200,300)}
        with (patch.dict(checks.REFERENCED_MONSTERS,{55:81},clear=True),
              patch.dict(checks.MONSTER_TRAITS,traits,clear=True),
              patch.dict(checks.SERIES,{81:{91}})):
            self.assertEqual(checks.constraints(s),{13:81})
            s.cursor = 4
            s.public.activating = dict(player=1,zone=3,uid=3,card=41,effect=14)
            self.assertEqual(checks.constraints(s),{13:81})
            self.assertEqual(s.card(13),MONSTER)
            def guarded(u):
                self.assertNotEqual(u,15,"unavailable material")
                return card(u)
            card = s.card
            s.card = guarded
            for key in (("DuelGetThisCardOverlayNum",1,3),("DuelGetCardFace",1,3,1)):
                s.e.side_effect = lambda *args: 0 if args == key else values(*args)
                self.assertFalse(checks.constraints(s))
            s.e.side_effect = values
            with patch.dict(self.packet["facts"],field=[dict(at=[1,3],under=[0,73])]):
                self.assertFalse(checks.constraints(s))
            s.card = card
            for obj,change in (
                    (s.seat.stays,{5:(9,1,OUT,55)}), (self.visible[2],dict(rank=6)),
                    (self.visible[2],dict(overlay=1)),(self.visible[1],dict(face_up=False)),
                    (s.public.activating,dict(uid=9)),(s.public.shown[DECK][1],{13:0}),
                    (checks.SERIES,{55:{90}}),(checks.REFERENCED_MONSTERS,{55:0}),
                    (checks.MONSTER_TRAITS,{81:(3,4,6,200,300)}),
                    (self.packet["facts"],dict(field=[dict(at=[1,3],under=[73,72])])),
                    (self.packet["facts"],dict(pile_refs=[[4,3]])), (self.chain,dict(number=2))):
                with patch.dict(obj,change):
                    self.assertFalse(checks.constraints(s),change)
            s.uids[1] = 17
            self.assertFalse(checks.constraints(s))


class Catalogue(unittest.TestCase):
    def test_single_reference_uses_the_original_illustration(self):
        from duelframe.shadow.base import referenced_monsters
        cards = SimpleNamespace(md={1:20,2:21,3:30,4:40,5:50,6:60,7:70},
                                art={21:20,31:30,41:40},
                                references={20:{31},30:{30},40:{41},50:{20,30},60:{70}})
        by_code = {code:mid for mid,code in cards.md.items()}
        self.assertEqual(referenced_monsters(cards,by_code,{1,2,3,4,5,6}),{1:3,2:3})

    def test_only_printed_properties_and_literal_references(self):
        from tools.mf_runtime_card_relations import references
        self.assertEqual(references("""function s.initial_effect(c)
            -- aux.AddCodeList(c,123)
            aux.AddCodeList(c,77, 78)
            local str="aux.AddCodeList(c,123)"
            if cond then
              aux.AddCodeList(c,99)
            end
        end"""), [77,78])
        cards = Cards([[9,0x800021,1,1,3,9,9],[77,2,0,0,0,0,0]], artworks=[(78,77)],
                      md=[(6,9),(7,77),(8,78)], series=[(9,31),(77,31)], references=[(9,77)])
        series, ranks, named, products = xyz_classes(cards)
        self.assertEqual(series[8], {31})
        self.assertEqual(named[8], named[7])
        self.assertEqual(named[7], {6})
        self.assertEqual(ranks, {6:3})
        self.assertEqual(products, {(31,3):{6}})
