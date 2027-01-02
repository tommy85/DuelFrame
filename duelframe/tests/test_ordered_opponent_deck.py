"""An actual order prompt discloses a deck prefix, not a complete hidden deck."""
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import base, whose
from duelframe.shadow.shadow import Shadow


class OrderedView(unittest.TestCase):
    def test_higher_link_shuffle_changes_order_but_preserves_every_instance(self):
        s = self.s
        self.point.cursor = 0
        s.want[1] = ["HandShuffle",0,0,0,0]
        self.deck[:] = [2,8,6,4,12]
        self.items[1][:2] = [base.MONSTER,8]
        saved = bytes(self.point.low)
        self.deck[-1] = 16
        self.assertFalse(s.ordered_top(self.q,self.items))
        self.deck[-1] = 12
        self.assertTrue(s.ordered_top(self.q,self.items))
        self.assertEqual(bytes(self.point.low),saved)
        self.assertEqual(s.shown,{2:91,8:92,6:91})
        self.assertEqual(self.names[4],99)

    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor = 1,0,5
        s.asked,s.held,s.stay,s.excluded,s.shown,s.stats = [],set(),{},{},{},Counter()
        s.want = [["DeckShuffle",0,0,0,0],["CardMove",1<<26,16416,30,98],
                  ["ChainSet",257,4,1,77],["ChainRun",257,4,1,77],["ChainStep",257,4,0,77]]
        s.uids = [0,12,7,7,0]
        s.waiting = ("RunList",1,9,0,1)
        self.point = SimpleNamespace(cursor=3,ways=[[]],low=bytearray(base.LOW))
        s.stack = [self.point]
        s.e = Mock(return_value=5)
        s.e.list.return_value = dict(multi=1,min=3,max=3)
        link = dict(number=1,player=1,zone=4,card=77,effect=11,state=1)
        s.public = SimpleNamespace(said=dict(text=245,mix=[]),resolving=1,chain=[dict(link,uid=7)],
                                   shown={base.DECK:({}, {})})
        self.deck = [2,4,6,8,12]
        self.names = {2:base.MONSTER,4:99,6:base.MONSTER,8:base.MONSTER,12:98}
        s.pile = lambda p,z:self.deck[:]
        s.card,s.name = self.names.__getitem__,self.names.__setitem__
        s.real = {4:99,12:98}.get
        s.way,s.loose = lambda u:0,lambda u:self.names[u]==base.MONSTER and u not in s.shown
        self.start = base.SLOTS[base.DECK][0]
        for i,u in enumerate(self.deck):
            struct.pack_into("<HBB",self.point.low,self.start+4*i,self.names[u],0,u>>1)
        def exchange(p,z,i,j,point):
            self.assertIs(self.point,point)
            self.deck[i],self.deck[j] = self.deck[j],self.deck[i]
            a,b = self.start+4*i,self.start+4*j
            point.low[a:a+4],point.low[b:b+4] = point.low[b:b+4],point.low[a:a+4]
        s.exchange = exchange
        self.items = [[self.names[u],u,base.DECK,0,0x8804,0] for u in self.deck[:3]]
        s.items = lambda:self.items
        counts = [[0]*18 for _ in range(2)]
        counts[0][base.DECK] = 5
        self.rows = [dict(api="pick",args=[i],own_deck_candidate=False,card_id=mid)
                     for i,mid in enumerate([91,92,91])]
        self.q = dict(seq=9,facts=dict(ask=list(s.waiting[:4]),chain=[link],resolving=1,said=s.public.said),
                      frame=dict(window="RunList",subtype=9,board=dict(my_player=1,counts=counts),choices=self.rows,
                                 selection=dict(count=3,min=3,max=3,multi=True,picked=[])))
        table = patch.dict(whose.CARD_TYPES,{91:1,92:1,98:1,99:1})
        table.start()
        self.addCleanup(table.stop)

    def test_bound_copy_can_move_but_cannot_change_identity(self):
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck,[2,6,8,4,12])
        self.assertEqual([self.names[u] for u in self.deck],[91,92,91,99,98])
        self.assertEqual(self.s.shown,{2:91,6:92,8:91})
        self.assertEqual([self.point.low[self.start+4*i+3]*2 for i in range(5)],self.deck)

    def test_later_search_does_not_preempt_a_received_order_menu_during_replay(self):
        s = self.s
        self.names.update({2:91,4:92,6:91,8:99})
        s.cursor,s.next = 3,0
        s.want += [["CardMove",3<<16,30,16384,99]]
        s.book = SimpleNamespace(about=[0]*6)
        s.asked = [dict(ask=self.q["facts"]["ask"],end=5,said=[self.q])]
        s.exchange = lambda *args:self.fail("a later exit crossed the observed order")
        s.rig(0)
        self.assertEqual(self.deck,[2,4,6,8,12])
        # Comparison advances the pointer before the saved callback is
        # submitted. That pending menu still protects the same offset.
        s.cursor,s.next = 5,1
        s.e.waiting = s.waiting
        s.rig(0)
        self.assertEqual(self.deck,[2,4,6,8,12])
        # After submission the next unknown segment remains available.
        s.waiting = s.e.waiting = None
        exchanged = []
        s.exchange = lambda p,z,i,j,pt:exchanged.append((i,j))
        s.rig(0)
        self.assertEqual(exchanged,[(0,3)])

    def test_incomplete_or_different_order_is_not_an_opponent_deck_boundary(self):
        s = self.s
        request = dict(ask=self.q["facts"]["ask"],end=5,said=[self.q])
        self.assertTrue(s.ordered_deck(request,0))
        for obj,change in ((self.rows[0],dict(own_deck_candidate=True)),(self.rows[0],dict(candidate_pile=[1,15])),
                            (self.rows[0],dict(args=[1])),(self.q["facts"],dict(said=dict(text=94,mix=[]))),
                            (self.q["frame"]["selection"],dict(picked=[1])),(self.q["frame"],dict(subtype=10)),
                            (self.q["frame"]["board"],dict(my_player=0))):
            with patch.dict(obj,change):
                self.assertFalse(s.ordered_deck(request,0))

    def test_an_earlier_sort_of_my_deck_does_not_pin_the_other_deck(self):
        s = self.s
        first = deepcopy(self.q)
        first["frame"]["board"]["counts"][1][base.DECK] = 5
        entries = first["frame"]["choices"]
        for r in entries:
            r["own_deck_candidate"] = True
        s.asked = [dict(end=2,ask=["RunList",1,9,0],said=[first])]
        for dst,changes in ((entries[0],dict(own_deck_candidate=False)),
                            (entries[2],dict(card_id=next(iter(whose.EXTRA_MONSTERS)))),
                            (entries[1],dict(candidate_pile=[0,base.DECK])),
                            (entries[2],dict(args=[1])), (first["frame"]["selection"],dict(min=1)),
                            (first["frame"]["board"],dict(my_player=0))):
            with patch.dict(dst,changes):
                self.assertFalse(s.ordered_top(self.q,self.items))
        first["frame"]["board"]["counts"][1][base.DECK] = 2
        self.assertFalse(s.ordered_top(self.q,self.items))
        first["frame"]["board"]["counts"][1][base.DECK] = 5
        self.assertTrue(s.ordered_top(self.q,self.items))
        self.assertEqual([self.names[u] for u in self.deck],[91,92,91,99,98])

    def after_direction(self,choice):
        s,p = self.s,self.point
        board = self.q["frame"]["board"]
        board["counts"][s.me][base.HAND] = 1
        board["cards"] = [dict(player=1,locate=base.HAND,index=0,card_id=55)]
        s.pile = lambda side,z:[13] if (side,z)==(1,base.HAND) else self.deck[:]
        self.names[13] = 55
        s.want += [["CardMove",9<<16,31,27,55],["CardLockon",1,13,2,55],
                   ["RunDialog",1,4,438+choice,0]]
        s.uids += [13,13,0]
        s.cursor,s.next = len(s.want),2
        ask = ["RunDialog",6,294,0]
        p.waiting,p.cursor,p.next,p.n,p.why = (*ask,1),7,1,1,"mine"
        p.ways = [[("DuelDlgSetResult",choice)]]
        self.q["facts"].update(log_at=7,log=deepcopy(s.want[7:]))
        dialog = deepcopy(self.q)
        dialog["frame"].update(window="RunDialog",subtype=6,selection=None,
                                choices=[dict(api="dialog",args=[i],text_id=438+i) for i in range(2)])
        dialog["facts"].update(ask=ask,log_at=3,log=deepcopy(s.want[3:7]),said=dict(text=357,mix=[]))
        dialog["row"] = choice
        s.asked = [dict(ask=ask,end=7,said=[dialog]),dict(ask=s.waiting[:4],end=8,said=[self.q])]
        return dialog

    def after_display(self):
        dialog = self.after_direction(1)
        ask = ["RunList",1,5,0]
        display = deepcopy(dialog)
        display.pop("row")
        display.update(unoffered=ask,calls=[])
        display["facts"]["ask"] = ask
        display["frame"].update(window="RunList",subtype=5,choices=[])
        dialog["facts"].update(log_at=7,log=[])
        self.s.next = 3
        self.point.next = 2
        self.s.asked.insert(0,dict(ask=ask,end=7,said=[display]))
        return display

    def test_an_inherited_sort_hint_does_not_make_a_display_a_second_order(self):
        display = self.after_display()
        display["facts"]["said"] = dict(text=245,mix=[])
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertTrue(self.s.display_only(self.s.asked[0]))
        for change in (dict(row=0),dict(calls=[["DuelListSetIndex",0]])):
            with patch.dict(display,change):
                self.assertFalse(self.s.display_only(self.s.asked[0]))

    def test_the_room_acknowledgement_also_binds_the_complete_order(self):
        display = self.after_display()
        self.s.room = True
        display["calls"] = [["DuelDlgSetResult",0]]
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertEqual([self.names[u] for u in self.deck],[91,92,91,99,98])
        self.assertEqual(display["calls"],[["DuelDlgSetResult",0]])

    def test_top_or_bottom_direction_precedes_the_displayed_order(self):
        display = self.after_display()
        with patch.dict(display["facts"],log=[]):
            self.assertFalse(self.s.ordered_top(self.q,self.items))
        with patch.dict(display["frame"],subtype=9):
            self.assertFalse(self.s.ordered_top(self.q,self.items))
        link = [257,4,1,77]
        with patch.dict(display,calls=[["DuelDlgSetResult",0]]):
            self.assertIsNone(self.s.order_start(self.q,link,self.point))
            self.s.room = True
            self.assertEqual(self.s.order_start(self.q,link,self.point),3)
            for change in (dict(row=0),dict(copies=[0]),dict(calls=[["DuelDlgSetResult",False]]),
                           dict(calls=[["DuelDlgSetResult",1]]),dict(calls=[["DuelListSetIndex",0]]),
                           dict(calls=[["DuelDlgSetResult",0]]*2),dict(unoffered=["RunList",0,5,0])):
                with patch.dict(display,change):
                    self.assertIsNone(self.s.order_start(self.q,link,self.point),change)
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertEqual([self.names[u] for u in self.deck],[91,92,91,99,98])

    def test_only_a_confirmed_direction_of_this_link_extends_the_window(self):
        dialog = self.after_direction(0)
        s = self.s
        for where,changes in ((dialog,dict(row=1)),(dialog["facts"],dict(resolving=2)),
                              (dialog["facts"],dict(log_at=4)),(self.names,{13:56}),
                              (dialog["frame"]["board"],dict(my_player=0)),
                              (self.q["facts"],dict(log_at=6)), (vars(self.point),dict(n=0))):
            with patch.dict(where,changes):
                self.assertFalse(s.ordered_top(self.q,self.items))
        for row,i,value in ((5,2,30),(6,4,98),(7,3,439),(3,4,78)):
            was = s.want[row][i]
            s.want[row][i] = value
            self.assertFalse(s.ordered_top(self.q,self.items))
            s.want[row][i] = was
        s.uids[5:7] = [2,2]
        self.assertFalse(s.ordered_top(self.q,self.items))
        s.uids[5:7] = [13,13]
        self.assertTrue(s.ordered_top(self.q,self.items))

    def test_first_order_after_the_deal_requires_no_explicit_shuffle(self):
        self.s.want[0] = ["DuelStart",0,0,0,0]
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertEqual([self.names[u] for u in self.deck],[91,92,91,99,98])

    def insert(self, rows, uids):
        s = self.s
        s.want[2:2] = rows
        s.uids[2:2] = uids
        s.cursor += len(rows)
        self.point.cursor += len(rows)

    def test_a_still_shown_top_is_pinned_while_the_rest_can_be_ordered(self):
        s = self.s
        self.names[2] = self.items[0][0] = 91
        self.insert([["CardLockon",0,base.DECK,2,91]],[2])
        s.public.shown[base.DECK][0][2] = 0
        self.assertTrue(s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck,[2,6,8,4,12])
        self.assertEqual([self.names[u] for u in self.deck],[91,92,91,99,98])
        self.assertEqual(s.public.shown[base.DECK][0],{2:0})

    def test_consumed_reveal_and_a_further_deck_exit_do_not_pin_the_next_draw(self):
        self.insert([["CardLockon",0,base.DECK,2,100],["CardMove",9<<16,30,26,0],
                     ["CardMove",3<<16,30,16388,101]],[16,16,18])
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertEqual([self.names[u] for u in self.deck],[91,92,91,99,98])

    def test_an_ambiguous_departure_does_not_unpin_a_known_top(self):
        s = self.s
        self.insert([["CardLockon",0,base.DECK,2,100],["CardMove",9<<16,30,26,0]],[16,18])
        before = self.names.copy()
        self.assertFalse(s.listed(self.q,Counter()))
        s.uids[3] = 16
        s.want[3][4] = 101
        self.assertFalse(s.listed(self.q,Counter()))
        s.want[3][4] = 0
        s.public.shown[base.DECK][0][16] = 0
        self.assertFalse(s.listed(self.q,Counter()))
        self.assertEqual(self.names,before)
        self.assertEqual(self.deck,[2,4,6,8,12])

    def test_a_disclosed_copy_must_be_in_the_pile_for_each_appearance(self):
        for last in (["CardMove",3<<16,30,16388,100],["CardLockon",0,base.DECK,2,100]):
            self.setUp()
            self.insert([["CardLockon",0,base.DECK,2,100],["CardMove",9<<16,30,26,0],last],[16,16,16])
            self.assertFalse(self.s.listed(self.q,Counter()))
            self.assertFalse(self.s.shown)
        self.s.want[4] = ["CardMove",3<<16,30,16388,100]
        self.s.uids[4] = 18
        self.s.want[2][2] = (8<<8)|base.DECK
        self.assertFalse(self.s.listed(self.q,Counter()))
        self.assertFalse(self.s.shown)

    def test_a_named_return_to_the_top_preserves_its_slot_in_an_opposing_order(self):
        s = self.s
        s.want[1] = ["CardMove",1<<25,16392,30,99]
        s.uids[1] = 4
        self.deck[:2] = [4,2]
        self.items[0],self.items[1] = self.items[1],self.items[0]
        for i,u in enumerate(self.deck[:2]):
            struct.pack_into("<HBB",self.point.low,self.start+4*i,self.names[u],0,u>>1)
        self.assertFalse(s.ordered_top(self.q,self.items))
        self.rows[0]["card_id"] = 99
        for i,value in ((1,3<<25),(2,30),(2,8),(2,26),(2,16410),(2,34),(3,94),(4,0),(4,92)):
            old,s.want[1][i] = s.want[1][i],value
            self.assertFalse(s.ordered_top(self.q,self.items))
            s.want[1][i] = old
        self.assertTrue(s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck[0],4)
        self.assertEqual([self.names[u] for u in self.deck[:3]],[99,92,91])

    def display(self):
        s = self.s
        s.waiting = s.e.waiting = ("RunList",0,10,0,0)
        s.public.chain = [dict(number=1,player=0,zone=3,card=82,effect=12,state=1,uid=22)]
        s.public.resolving = 1
        self.names[2] = self.names[6] = 90
        shown = [["CardLockon",0,15|i<<8,2,self.names[u]] for i,u in enumerate(self.deck[:4])]
        self.display_rows = shown
        s.want = [["ChainRun",0,3,1,82],["ChainStep",0,3,0,82],*shown,["RunDialog",0,4,438,0],
                  ["ChainEnd",0,3,1,82],["CardHappen",16386,83,11<<16,83],["ChainSet",0,1,1,83],
                  ["ChainRun",0,1,1,83],["ChainStep",0,1,0,83],shown[2][:],shown[0][:],
                  ["RunDialog",0,4,439,0],["ChainEnd",0,1,1,83],
                  ["CardHappen",16388,84,11<<16,84],["ChainSet",0,2,1,84],
                  ["ChainRun",0,2,1,84],["ChainStep",0,2,0,84],shown[3][:],shown[1][:],
                  ["RunDialog",0,4,439,0],["ChainEnd",0,2,1,84]]
        s.uids = [22,0,2,4,6,8,0]
        s.cursor,s.next = 7,0
        s.public.shown[base.DECK][0].update({u:i for i,u in enumerate(self.deck[:4])})
        ask = ["WaitInput",1,0,-1]
        self.f = dict(ask=ask,log_at=0,log=s.want)
        packet = dict(frame=dict(board=dict(my_player=1)),facts=self.f)
        s.asked = [dict(ask=ask,said=[packet],end=len(s.want))]
        return [[self.names[u],u,15,0,0x804,0] for u in self.deck[:4]]

    def test_subsequent_reveals_after_moving_a_prefix_to_bottom_use_ordinals(self):
        cards = self.display()
        s = self.s
        self.assertEqual(s.disclosed_order(cards),[2,0,3,1])
        self.assertEqual(s.disclosed_order(cards[::-1]),[1,3,0,2])
        for i,bad in ((14,["CardMove",11<<16,30,26,0]),(15,["ChainEnd",0,1,1,999]),
                      (17,["ChainSet",0,2,1,999])):
            old,s.want[i] = s.want[i],bad
            self.assertIsNone(s.disclosed_order(cards))
            s.want[i] = old
        s.asked[0]["end"] = 16
        self.f["log"] = s.want[:16]
        self.assertEqual(s.disclosed_order(cards),[2,0,1,3])
        s.asked[0]["end"] = 7
        self.f["log"] = s.want[:7]
        self.assertIsNone(s.disclosed_order(cards))

    def test_a_shuffle_or_movement_ends_the_previous_display(self):
        cards = self.display()
        s = self.s
        for event in (["DeckShuffle",0,0,0,0],["CardMove",0,30,26,0],
                      ["CardMove",0,26,30,0],["TurnChange",1,0,0,0]):
            s.want[8] = event
            self.assertIsNone(s.disclosed_order(cards))
        s.want[8] = ["CardHappen",16386,83,11<<16,83]
        s.want[12] = s.want[13].copy()
        self.assertIsNone(s.disclosed_order(cards))
        s.want[12] = self.display_rows[2][:]
        s.want[12][4] = 93
        self.assertIsNone(s.disclosed_order(cards))
        s.want[12][4] = 90
        s.want[6][3] = 439
        self.assertIsNone(s.disclosed_order(cards))

    def test_complete_excavation_can_fix_only_the_redisplayed_prefix(self):
        cards = self.display()
        s = self.s
        s.want[14:] = [["CardMove",3<<16,30,49160,90],["RunSpSummon",49160,0,0,90],
                       ["CutinSuccess",0,0,132,90],["CardMove",0,30,34,0],["ChainEnd",0,1,1,83]]
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(s.disclosed_order(cards),[2,0,1,3])
        for n,k in ((14,4),(15,1),(16,3),(17,4),(17,3),(18,4)):
            s.want[n][k] ^= 1
            self.assertIsNone(s.disclosed_order(cards))
            s.want[n][k] ^= 1
        s.want.insert(14,self.display_rows[1][:])
        s.want.insert(19,["CardMove",0,30,98,0])
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(s.disclosed_order(cards),[2,0,1,3])
        s.want[19][3] = 34
        self.assertIsNone(s.disclosed_order(cards))

    def test_entire_revealed_group_enters_the_field_in_another_order(self):
        cards = self.display()
        s = self.s
        # The two copies are distinguished by public display ordinal.
        # The remaining cards are not identified by their summon order.
        s.want[14:] = [self.display_rows[3][:]]
        for slot,index in enumerate((2,3,0)):
            mid = self.display_rows[index][4]
            dst = 3<<14 | slot<<1
            s.want.extend([["CardMove",3<<16,30,dst,mid],["RunSpSummon",dst,0,0,mid],
                           ["CutinSuccess",0,0,132,mid]])
        s.want.append(["ChainEnd",0,1,1,83])
        s.asked[0]["end"] = len(s.want)
        self.assertEqual(s.disclosed_order(cards),[2,0,3,1])
        self.assertEqual(s.disclosed_order(cards[::-1]),[1,3,0,2])
        for n,col in ((12,2),(13,4),(15,1),(16,1),(17,3),(18,4),(20,4),(22,1),(24,4)):
            s.want[n][col] ^= 1
            self.assertIsNone(s.disclosed_order(cards),(n,col))
            s.want[n][col] ^= 1
        s.want[21][3] = s.want[22][1] = s.want[15][3]
        self.assertIsNone(s.disclosed_order(cards))
        s.want[21][3] = s.want[22][1] = 3<<14 | 4
        s.want.pop()
        s.asked[0]["end"] = len(s.want)
        self.assertIsNone(s.disclosed_order(cards))

    def test_a_single_summoned_reveal_does_not_prove_a_prefix(self):
        cards = self.display()
        s = self.s
        s.want[13:] = [["CardMove",3<<16,30,49160,90],["RunSpSummon",49160,0,0,90],
                       ["CutinSuccess",0,0,132,90],["ChainEnd",0,1,1,83]]
        s.asked[0]["end"] = len(s.want)
        self.assertIsNone(s.disclosed_order(cards))

    def test_our_pending_top_order_precedes_the_next_public_reveal(self):
        s = self.s
        self.q["frame"]["board"]["counts"][1][base.DECK] = 5
        for row in self.rows:
            row["own_deck_candidate"] = True
        s.next = 1
        s.asked = [dict(end=5,ask=self.q["facts"]["ask"],said=[self.q])]
        s.want.append(["CardLockon",1,15,2,99])
        s.e.waiting = s.waiting
        s.book = None
        swaps = []
        s.exchange = lambda p,z,i,j,pt:swaps.append((i,j))
        for kind in (9,10,11):
            s.e.waiting = s.waiting = ("RunList",1,kind,0,1)
            self.q["frame"]["subtype"] = self.q["facts"]["ask"][2] = kind
            s.rig(1)
            self.assertEqual(swaps,[])
        s.e.waiting = s.waiting = None
        s.rig(1)
        self.assertEqual(swaps,[(0,1)])

    def test_two_successive_public_displays_bind_the_order_including_duplicate_printings(self):
        s = self.s
        s.waiting = ("RunList",0,9,0,0)
        s.public.chain = [dict(number=i,state=i-1,player=0,zone=16,card=82,effect=12,uid=20+i*2)
                          for i in (1,2)]
        s.public.resolving = 2
        self.names[2] = self.names[6] = 90
        shown = [["CardLockon",0,base.DECK | i<<8,2,self.names[u]] for i,u in enumerate(self.deck[:3])]
        s.want = [["ChainRun",0,16,2,82],["ChainStep",0,16,0,82],*shown,
                  ["ChainEnd",0,16,2,82],["ChainRun",0,16,1,82],["ChainStep",0,16,0,82],
                  *[shown[i][:] for i in (2,0,1)],["ChainEnd",0,16,1,82]]
        s.uids = [24,0,2,4,6]
        s.next,s.cursor = 0,5
        s.asked = [dict(end=len(s.want))]
        s.public.shown[base.DECK][0].update({2:0,4:1,6:2})
        cards = [[self.names[u],u,base.DECK,0,0x804,0] for u in (4,2,6)]
        s.e.waiting = s.waiting
        self.assertEqual(s.repeated_display_order(cards),[2,1,0])
        s.items = lambda:cards
        s.stack,s.say,s.whose = [],None,lambda i:0
        self.assertEqual(s.ways(),[[("DuelListSetCardExData",i,j) for j,i in enumerate([2,1,0],1)]
                                   + [("DuelListSetIndex",3)]])
        for value in (0x8804,0x802):
            cards[0][4] = value
            self.assertIsNone(s.repeated_display_order(cards))
        cards[0][4] = 0x804
        self.assertIsNone(s.repeated_display_order([cards[1],*cards[1:]]))
        for at,col in ((0,3),(2,2),(4,4),(5,2),(6,4),(7,3),(8,2),(9,4),(10,3),(11,3)):
            s.want[at][col] ^= 1
            self.assertIsNone(s.repeated_display_order(cards),(at,col))
            s.want[at][col] ^= 1
        with patch.dict(s.public.chain[0],effect=11):
            self.assertIsNone(s.repeated_display_order(cards))
        with patch.dict(s.public.shown[base.DECK][0],{6:0}):
            self.assertIsNone(s.repeated_display_order(cards))
        s.asked[0]["end"] -= 1
        self.assertIsNone(s.repeated_display_order(cards))
        s.asked[0]["end"] += 1
        s.want[9][2] = s.want[8][2]
        self.assertIsNone(s.repeated_display_order(cards))

    def test_a_disclosed_return_reenters_as_the_same_copy_at_the_bottom(self):
        self.s.want[1:2] = [["CardLockon",0,base.DECK,2,98],["CardMove",9<<16,30,26,0],
                           ["CardMove",1<<26,26,30,98]]
        self.s.uids[1:2] = [12,12,12]
        self.s.cursor += 2
        self.point.cursor += 2
        self.s.want[1][4] = 99
        self.assertFalse(self.s.listed(self.q,Counter()))
        self.s.want[1][4] = 98
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck[-1],12)

    def test_display_ordinals_can_repeat_and_restart_but_are_not_physical_depths(self):
        show = ["CardLockon",0,base.DECK,2,99]
        self.rows[1]["card_id"] = 99
        self.insert([show,show.copy(),["CardMove",9<<16,30,26,0],show.copy()],[4,4,18,4])
        self.s.public.shown[base.DECK][0][4] = 0
        for k in (2,3,5):
            self.s.want[k][2] += 256
            self.assertFalse(self.s.listed(self.q,Counter()))
            self.s.want[k][2] -= 256
        self.assertTrue(self.s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck[1],4)
        self.assertEqual(self.names[4],99)

    def test_concealed_return_only_pins_the_immediately_disclosed_instance(self):
        s = self.s
        s.want[1] = ["CardMove",1<<25,26,30,0]
        s.uids[1] = 2
        self.names[2] = self.items[0][0] = 91
        self.assertFalse(s.ordered_top(self.q,self.items))
        self.insert([["CardLockon",0,15,2,91]],[2])
        s.public.shown[15][0][2] = 0
        for seq,k,v in ((s.uids,2,4),(s.want[2],4,92),(s.want[2],3,1),(s.want[1],2,27),
                        (s.want[1],1,3<<25),(s.want[1],3,94)):
            prev,seq[k] = seq[k],v
            self.assertFalse(s.ordered_top(self.q,self.items))
            seq[k] = prev
        self.rows[0]["card_id"] = 92
        self.assertFalse(s.ordered_top(self.q,self.items))
        self.rows[0]["card_id"] = 91
        self.assertTrue(s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck[0],2)

    def test_an_unlocated_class_moves_as_one_instance_without_changing_its_name(self):
        s = self.s
        self.names[2] = self.items[0][0] = 100
        self.assertFalse(s.ordered_top(self.q,self.items))  # no spare slot
        self.rows[1]["card_id"] = 99
        s.excluded[s.cursor,2] = True
        self.assertFalse(s.ordered_top(self.q,self.items))
        s.excluded.clear()
        self.assertTrue(s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck,[6,4,8,2,12])
        self.assertEqual(self.names[2],100)
        self.assertNotIn(2,s.shown)

    def test_a_reserved_exit_can_move_but_cannot_pay_for_a_display(self):
        s = self.s
        self.names[2] = self.items[0][0] = 100
        self.rows[1]["card_id"] = 99
        s.held.add(2)
        s.held_by_row = {s.cursor:2}
        self.assertFalse(s.ordered_top(self.q,self.items))
        s.want.append(["CardMove",0,30,16416,100])
        self.assertTrue(s.ordered_top(self.q,self.items))
        self.assertEqual(self.deck,[6,4,8,2,12])
        self.assertEqual(s.held_by_row,{s.cursor:2})
        self.assertEqual(s.held,{2})
        self.assertEqual(self.names[2],100)
        self.assertNotIn(2,s.shown)

    def test_prior_view_or_overlapping_reservation_cannot_be_replaced(self):
        s = self.s
        self.names[2] = self.items[0][0] = 91
        self.insert([["CardLockon",0,base.DECK,2,91]],[2])
        s.public.shown[base.DECK][0][2] = 0
        self.rows[0]["card_id"] = 92
        self.assertFalse(s.listed(self.q,Counter()))
        self.rows[0]["card_id"] = 91
        s.asked.append(dict(end=3,ask=["RunList",1,9,0],said=[self.q]))
        self.assertFalse(s.listed(self.q,Counter()))
        s.asked.clear()
        s.want[0] = ["Idle",0,0,0,0]
        self.assertFalse(s.listed(self.q,Counter()))
        self.assertFalse(s.shown)

    def test_inconsistent_list_or_bottom_history_cannot_fall_back_to_naming(self):
        before = self.names.copy()
        for obj,k,v in ((self.items[0],1,0),(self.items[1],2,base.HAND),(self.items[0],4,4),
                        (self.items[0],0,101),(self.q["frame"],"subtype",7),(self.q["frame"],"window","WaitInput"),
                        (self.rows[1],"card_id",next(iter(whose.EXTRA_MONSTERS))),
                        (self.s.uids,1,8),(self.s.want[1],4,99)):
            with self.subTest(key=k,value=v):
                old = obj[k]
                obj[k] = v
                self.assertFalse(self.s.listed(self.q,Counter()))
                obj[k] = old
                self.assertEqual(self.names,before)
                self.assertFalse(self.s.shown)
                self.assertEqual(self.deck,[2,4,6,8,12])

    def test_conflicting_previous_disclosures_never_rename_an_instance(self):
        self.s.shown[4] = 91
        for names in ([99,92,91],[91,99,92],[x[0] for x in self.items]):
            for row,name in zip(self.rows,names):
                row["card_id"] = name
            self.assertFalse(self.s.listed(self.q,Counter()))
            self.assertEqual(self.s.shown,{4:91})
            self.assertEqual(self.names[4],99)
            self.assertEqual(self.deck,[2,4,6,8,12])

    def test_whole_group_planned_before_any_binding(self):
        frame = self.q["frame"]
        before = self.names.copy()
        for obj,change in ((self.rows[0],dict(own_deck_candidate=True)),(self.rows[2],dict(args=[1])),
                           (frame["selection"],dict(picked=[0])),(self.q["facts"],dict(resolving=2)),
                           (self.s.e.list.return_value,dict(min=1)),(self.q["facts"]["chain"][0],dict(state=2)),
                           (self.names,{8:100}),(self.s.public.shown[base.DECK][0],{2:0})):
            with patch.dict(obj,change):
                self.assertFalse(self.s.ordered_top(self.q,self.items))
            self.assertEqual(self.deck,[2,4,6,8,12])
            self.assertEqual(self.names,before)
        self.s.held.add(4)
        self.assertFalse(self.s.ordered_top(self.q,self.items))
        self.s.held.clear()
        self.s.want[1][1] = 0
        self.assertFalse(self.s.ordered_top(self.q,self.items))
        self.s.want[1][1] = 1<<26
        self.point.low[self.start+3] = 19
        self.assertFalse(self.s.ordered_top(self.q,self.items))
        self.assertFalse(self.s.shown)
