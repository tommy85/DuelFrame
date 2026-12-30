"""A chain exposes two deck identities but no original hand identity."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from duelframe.shadow import eligibility as rule
from duelframe.shadow.base import DECK,HAND,OUT,MONSTER,comparison_traits
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class OpenHandCard(unittest.TestCase):
    def test_the_open_flag_face_and_handle_must_all_agree_before_reading_a_name(self):
        opened,faces,handles = [0,1],[0,0],[92,94]
        def read(op,p,*args):
            if op == "DuelGetCardNum":
                return len(handles)
            if op == "DuelGetHandCardOpen":
                return opened[args[0]]
            self.assertEqual(opened[args[1]],1)
            if op == "DuelGetCardFace":
                return faces[args[1]]
            self.assertEqual((op,faces[args[1]]),("DuelGetCardUniqueID",1))
            return handles[args[1]]
        e = Mock(side_effect=read)
        e.card.return_value = 71
        public = rule.d.Public(e)
        for owner,mode,uid in ((0,3,0),(2,3,94),(0,3,94),(0,2,94),(0,4,94)):
            public.event("HandOpen",owner,mode,uid)
            self.assertEqual(public.told,[])
        faces[1] = 1
        public.event("HandOpen",0,3,92)
        self.assertEqual(public.told,[])
        handles[0],opened[0],faces[0] = 94,1,1
        public.event("HandOpen",0,3,94)
        self.assertEqual(public.told,[])
        e.card.assert_not_called()
        opened[0] = 0
        public.event("HandOpen",0,3,94)
        e.card.assert_called_once_with(94)
        self.assertEqual(public.told,[["CardLockon",0,269,2,71]])
        self.assertEqual(Shadow.about(("HandOpen",0,3,94)),94)
        e.card.return_value = 0
        public.event("HandOpen",0,3,94)
        self.assertEqual(public.told,[])

    def test_single_open_and_its_immediate_confirmation_name_the_same_instance_once(self):
        for gap,change,expected in ((False,None,1),(True,None,2),(False,"uid",2),
                                    (False,"slot",2),(False,"printing",2),(False,"player",2),
                                    (False,"notice",2)):
            handles = [92,94]
            def read(op,p,*args):
                if op == "DuelGetCardNum":
                    return 2
                if op == "DuelGetCardUniqueID":
                    return handles[args[1]]
                return 1
            e = Mock(side_effect=read)
            e.card.return_value = 71
            public = rule.d.Public(e)
            public.event("HandOpen",1,3,94)
            seen = public.told.copy()
            if gap:
                public.event("CardUpdate",0,0,0)
            if change == "uid":
                handles[1] = 96
            if change == "printing":
                e.card.return_value = 72
            public.event("CardLockon",1,13 if change=="slot" else 269,2)
            public.event("RunDialog",2,1 if change=="notice" else 590,
                         handles[1] if change=="player" else 1<<16 | handles[1])
            seen += public.told
            self.assertEqual(len(seen),expected,(gap,change))
            public.event("CardLockon",1,269,2)
            public.event("RunDialog",2,590,1<<16 | handles[1])
            self.assertEqual(len(public.told),1)

    def test_only_the_old_unreported_display_can_be_local_to_the_simulator(self):
        s = Shadow.__new__(Shadow)
        s.public = SimpleNamespace(resolving=1,chain=[dict(number=1,state=1,player=0,zone=7,card=42)])
        s.cursor,s.next,s.me = 2,0,1
        reveal = ["CardLockon",0,269,2,71]
        s.want = [["ChainRun",0,7,1,42],["ChainStep",0,7,0,42],
                  ["CardLockon",0,15,2,51],["CardMove",0,16474,34,0]]
        s.asked = [dict(end=4,ask=["RunDialog",4,1,1])]
        self.assertTrue(s.legacy_hand_display(reveal))
        s.want[3][2] = 16410
        self.assertFalse(s.legacy_hand_display(reveal))
        s.want[3][2] = 16474
        s.want[2] = ["CardLockon",0,269,2,52]
        self.assertFalse(s.legacy_hand_display(reveal))
        s.me = 0
        s.asked[0] = dict(end=2,ask=["RunList",0,6,0])
        self.assertTrue(s.legacy_hand_display(reveal))
        for bad in (["RunList",0,6,1],["RunDialog",0,6,0],["RunList",1,6,0]):
            with patch.dict(s.asked[0],ask=bad):
                self.assertFalse(s.legacy_hand_display(reveal))
        with patch.dict(s.public.chain[0],card=43):
            self.assertFalse(s.legacy_hand_display(reveal))
        s.asked[0]["end"] = 3
        self.assertFalse(s.legacy_hand_display(reveal))


class RevealedSearch(unittest.TestCase):
    def setUp(self):
        self.names = {10:MONSTER,12:MONSTER,14:101,16:102}
        self.traits = {101:(1,2,4,300,1000),102:(1,8,2,800,500)}
        self.zones = {HAND:[10,12],OUT:[],DECK:[14,16]}
        self.rows = [["HandShuffle",0,0,0,0],
                     ["ChainRun",0,8,1,80],["ChainStep",0,8,0,80],
                     ["CardLockon",0,DECK,2,101],["CardMove",0,16474,34,0],
                     ["CardMove",11<<16,30,90,0],["CardLockon",0,269,2,102],
                     ["CardMove",0,30,98,0],["DeckShuffle",0,0,0,0],["ChainEnd",0,8,1,80]]
        self.s = s = Shadow.__new__(Shadow)
        s.him,s.me,s.cursor,s.next,s.stats = 0,1,3,0,Counter()
        s.waiting = "WaitInput",8,80,0,0
        s.public = SimpleNamespace(resolving=1,said=dict(text=341,mix=[]),
            chain=[dict(number=1,zone=8,card=80,state=1,player=0)],shown={DECK:({},{})})
        s.want,s.asked = self.rows,[dict(end=10)]
        s.excluded,s.held,s.stay = {},set(),{}
        s.pile = lambda p,z:self.zones[z]
        s.uid = lambda p,z,i:self.zones[z][i]
        s.e = lambda op,*args:rule.d.TARGET if op=="DuelComGetCommandMask" else 0
        s.card = lambda u:self.names[u]
        s.loose = lambda u:self.names[u]==MONSTER
        s.way = lambda u:0
        s.real = lambda u:0
        s.uids = [0]*10
        s.up = lambda p,i:False
        self.calls = [("DuelComDoCommand",0,HAND,1,12)]
        props = patch.dict(rule.MONSTER_TRAITS,self.traits,clear=True)
        props.start()
        self.addCleanup(props.stop)
        normals = patch.dict(rule.NORMAL_TRAITS,{103:(1,4,7,800,200)},clear=True)
        normals.start()
        self.addCleanup(normals.stop)
        rule.comparison_class.cache_clear()
        self.addCleanup(rule.comparison_class.cache_clear)

    def test_only_the_unnamed_payment_in_this_interval_gets_a_class(self):
        s = self.s
        self.assertEqual(rule.comparison_payment(s,self.calls),{12:103})
        self.assertEqual(rule.constraints(s),{12:103})
        self.assertEqual(self.names[12],MONSTER)
        self.assertEqual(self.rows[4][4],0)
        self.assertFalse(rule.comparison_payment(s,[("DuelComDoCommand",0,HAND,0,12)]))
        s.asked[0]["end"] -= 1
        self.assertFalse(rule.comparison_payment(s,self.calls))
        s.asked[0]["end"] += 1
        for i,j in ((1,4),(2,1),(3,2),(4,2),(4,4),(5,2),(6,2),(7,3),(8,1),(9,3)):
            self.rows[i][j] ^= 1
            self.assertFalse(rule.comparison_payment(s,self.calls))
            self.rows[i][j] ^= 1
        s.e = lambda *args:1
        self.assertFalse(rule.comparison_payment(s,self.calls))
        s.e = lambda *args:0
        s.excluded[3,12] = True
        self.assertFalse(rule.comparison_payment(s,self.calls))
        s.excluded.clear()
        self.names[12] = 102
        self.assertFalse(rule.comparison_payment(s,self.calls))

    def test_one_property_and_both_public_deck_candidates_are_required(self):
        s = self.s
        self.assertTrue(rule.one_trait(*self.traits.values()))
        printed = comparison_traits((33,1,8,0x05050004,800,500))
        self.assertEqual(printed[2],4)
        self.assertFalse(rule.one_trait(self.traits[101],printed))
        for wrong in ((1,2,2,800,500),(16,8,2,800,500)):
            with patch.dict(rule.MONSTER_TRAITS,{102:wrong}):
                self.assertFalse(rule.comparison_payment(s,self.calls))
        self.zones[DECK] = [14,14]
        self.assertFalse(rule.comparison_payment(s,self.calls))
        self.zones[DECK] = [14,12]
        self.assertFalse(rule.comparison_payment(s,self.calls))

    def test_the_two_menu_indices_follow_distinct_disclosures(self):
        s = self.s
        s.waiting = ("RunList",0,6,0,0)
        s.public.said = dict(text=293,mix=[])
        menu = [(102,16,DECK),(101,14,DECK)]
        self.assertEqual(rule.disclosed_index(s,menu),1)
        self.assertIsNone(rule.disclosed_index(s,menu+[menu[1]]))
        self.assertIsNone(rule.disclosed_index(s,[(101,14,HAND)]))
        s.public.said = dict(text=51,mix=[])
        s.cursor = 5
        self.zones[OUT].append(self.zones[HAND].pop())
        self.assertIsNone(rule.disclosed_index(s,menu))
        s.public.shown[DECK][0][14] = 0
        self.assertIsNone(rule.disclosed_index(s,menu))
        s.uids[4] = 12
        self.assertIsNone(rule.disclosed_index(s,menu))
        s.uids[3] = 14
        self.assertEqual(rule.disclosed_index(s,menu),0)
        s.uids[4] = 10
        self.assertIsNone(rule.disclosed_index(s,menu))
        s.uids[4] = 12
        self.assertIsNone(rule.disclosed_index(s,menu+[menu[0]]))
        s.up = lambda p,i:True
        self.assertIsNone(rule.disclosed_index(s,menu))

    def companions(self):
        s = self.s
        book = s.book = Ledger(lambda *args:True)
        first,second,third = book.new(None),book.new(None),book.new(None)
        book.name[second] = 101
        a,b,c = book.mix(0,[first,second,third])
        book.about = [0]*len(s.want)
        book.about[4] = b
        self.names[12],self.names[18] = 101,MONSTER
        self.zones[HAND].append(18)
        self.rows[5][3],self.rows[6][2] = 154,525
        by_uid = {10:1,12:2,18:3}
        s.way,s.owner = by_uid.get, {1:10,2:12,3:18}.get
        s.real = lambda u:book.label(s.way(u))
        s.shown,s.told = {},set()
        s.seat = SimpleNamespace(visible={},met=set(),stays={})
        def exchange(p,z,i,j):
            pile = self.zones[z]
            pile[i],pile[j] = pile[j],pile[i]
        s.exchange = Mock(side_effect=exchange)
        return s,book,a,b,c

    def test_only_a_unique_companion_of_the_same_shuffle_can_replace_a_bad_slot(self):
        s,book,a,b,c = self.companions()
        book.never[c].add(500)
        self.assertFalse(rule.shuffled_comparison(s))
        self.assertFalse(rule.eligible_comparison(s,rule.two_disclosures(s,3,10)))
        book.never[c].add(101)
        book.never[a].add(101)
        self.assertFalse(rule.shuffled_comparison(s))
        self.assertEqual(book.swaps,0)
        book.never[a].clear()
        self.assertTrue(rule.shuffled_comparison(s))
        self.assertEqual([book.of[k] for k in (a,b,c)],[2,1,3])
        self.assertEqual(book.name[b],0)
        s.exchange.assert_called_once_with(0,HAND,1,0)

    def test_indistinguishable_slots_share_a_single_anonymous_payment(self):
        s,book,a,b,c = self.companions()
        s.e = lambda op,p,z,i=0: rule.d.TARGET if op=="DuelComGetCommandMask" and self.zones[z][i]!=12 else 0
        self.assertTrue(rule.shuffled_comparison(s))
        self.assertEqual(self.zones[HAND],[12,10,18])
        self.assertEqual([book.of[k] for k in (a,b,c)],[2,1,3])
        self.assertEqual((book.label(book.of[b]),self.rows[4][4],s.real(10)),(0,0,0))
        self.assertEqual(rule.comparison_payment(s,self.calls),{10:103})
        s.exchange.assert_called_once_with(0,HAND,1,0)

    def test_a_later_disclosure_or_a_public_instance_breaks_the_symmetry(self):
        s,book,a,b,c = self.companions()
        book.confirmed_names[c] = 101
        self.assertFalse(rule.shuffled_comparison(s))
        book.confirmed_names.clear()
        book.excluded[99] = {c}
        self.assertFalse(rule.shuffled_comparison(s))
        book.excluded.clear()
        s.excluded[4,10] = {102}
        self.assertFalse(rule.shuffled_comparison(s))
        s.excluded.clear()
        book.about[7] = c
        self.assertFalse(rule.shuffled_comparison(s))
        book.about[7] = 0
        book.mix(8,[c])
        self.assertFalse(rule.shuffled_comparison(s))
        s.exchange.assert_not_called()
        self.assertEqual(book.swaps,0)

    def test_a_unique_candidate_must_still_be_concealed_and_unreserved(self):
        s,book,a,b,c = self.companions()
        book.never[c].add(101)
        def command(op,p,z,i=0):
            return rule.d.TARGET if op=="DuelComGetCommandMask" and self.zones[z][i]!=12 else 0
        s.e = command
        for facts in (s.seat.visible,s.seat.stays,s.shown):
            with patch.dict(facts,{10:15}):
                self.assertFalse(rule.shuffled_comparison(s))
        for facts in (s.seat.met,s.told,s.held):
            facts.add(10)
            self.assertFalse(rule.shuffled_comparison(s))
            facts.remove(10)
        for call in ("DuelGetCardFace","DuelGetHandCardOpen"):
            s.e = lambda op,*args: int(args[-1]==0) if op==call else command(op,*args)
            self.assertFalse(rule.shuffled_comparison(s))
        s.exchange.assert_not_called()
        self.assertEqual(book.swaps,0)
        s.e = command
        self.assertTrue(rule.shuffled_comparison(s))

    def test_a_rejected_command_restores_the_hand_and_leaves_the_ledger_untouched(self):
        s,book,a,b,c = self.companions()
        s.e = lambda op,p,z,i=0: rule.d.TARGET if op=="DuelComGetCommandMask" and i!=1 else 0
        self.assertFalse(rule.shuffled_comparison(s))
        self.assertEqual(self.zones[HAND],[10,12,18])
        self.assertEqual(book.swaps,0)
        self.assertEqual(s.stats,Counter())
